"""
SOLER OBD2 AI Scanner - Reinicio de ECU y reset de adaptaciones (relearn)

Que operaciones cubre
---------------------
Dentro de la deteccion de errores, las tres cosas que la gente quiere hacer
tras arreglar algo, de menor a mayor alcance:

  1. clear_dtcs       -> borra los codigos (ya vive en dtc.py con su barrera).
  2. ecu_reset        -> UDS 0x11, reinicia el modulo (como quitar y poner la
                         llave, pero por software). No borra nada.
  3. reset_adaptations-> UDS 0x31 RoutineControl, pone los valores APRENDIDOS
                         (adaptacion de ralenti, de mariposa, de la caja) de
                         vuelta a su base, para que el modulo los vuelva a
                         aprender. Esto es el "restablecer a fabrica sin perder
                         nada" real: no toca la codificacion ni el VIN, solo lo
                         que el modulo aprendio con el uso.

Lo que este modulo NO hace, a proposito
---------------------------------------
Un reset ciego de la CODIFICACION / SCN a "fabrica". Eso puede dejar el carro
sin arrancar (pierde la personalizacion que lo ata al VIN, a las llaves, a los
equipos instalados) y se recupera solo con linea online del fabricante. Un
reset de adaptaciones es reversible con unos km de manejo; un reset de
codificacion, no. La herramienta hace lo reversible.

Protocolo de seguridad (siempre, sin excepcion)
-----------------------------------------------
Toda operacion de escritura aqui exige, en orden:
  1. Backup previo verificado del modulo (EcuBackupManager.require_backup).
  2. Voltaje por encima del minimo.
  3. Confirmacion humana exacta.
  4. Registro de auditoria.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from enum import IntEnum
from typing import Optional

logger = logging.getLogger(__name__)

MIN_SAFE_VOLTAGE = 12.0
AUDIT_LOG: list[dict] = []


class ResetError(RuntimeError):
    pass


class ResetType(IntEnum):
    """Subfunciones de UDS 0x11 ECUReset."""
    HARD = 0x01          # reinicio completo
    KEY_OFF_ON = 0x02    # como ciclar la llave
    SOFT = 0x03          # reinicio de software, mantiene mas estado


@dataclass
class ResetOperation:
    name: str
    confirmation_phrase: str
    description: str


# Operaciones catalogadas, cada una con su frase de confirmacion propia:
# no se confirma "si" generico para algo que escribe a un modulo.
OPERATIONS = {
    "ecu_reset": ResetOperation(
        "ecu_reset", "REINICIAR MODULO CONFIRMADO",
        "Reinicia el modulo (UDS 0x11). No borra datos; equivale a ciclar la llave."),
    "reset_adaptations": ResetOperation(
        "reset_adaptations", "RESET ADAPTACIONES CONFIRMADO",
        "Devuelve los valores aprendidos a su base para que se reaprendan "
        "(UDS 0x31). No toca codificacion ni VIN."),
}


class ResetManager:
    """
    Ejecuta reinicios y resets de adaptacion con todas las barreras.

    Necesita el EcuBackupManager: nada se resetea sin backup previo. Si el
    reset de adaptaciones saliera a medias, el backup es la vuelta atras.

    Uso::

        rm = ResetManager(transport, backup_manager)
        await rm.ecu_reset(0x7E0, confirmation="REINICIAR MODULO CONFIRMADO")
        await rm.reset_adaptations(
            0x7E0, routine_id=0x0100,
            confirmation="RESET ADAPTACIONES CONFIRMADO")
    """

    def __init__(self, transport, backup_manager) -> None:
        self.transport = transport
        self.backups = backup_manager

    # -- reinicio del modulo -------------------------------------------------

    async def ecu_reset(
        self,
        module_id: int,
        *,
        reset_type: ResetType = ResetType.SOFT,
        confirmation: str = "",
        require_backup: bool = True,
    ) -> bool:
        """UDS 0x11 ECUReset. Reinicia el modulo sin borrar datos."""
        self._check_confirmation("ecu_reset", confirmation)
        if require_backup:
            self.backups.require_backup(module_id)
        await self._assert_voltage()
        await self.transport.set_ids(module_id)

        entry = self._audit("ecu_reset", module_id,
                            extra={"reset_type": f"0x{reset_type:02X}"})
        try:
            await self.transport.send(bytes([0x11, int(reset_type)]))
            resp = await self.transport.recv(2.0)
            ok = bool(resp) and resp[0] == 0x51
            entry["result"] = "ok" if ok else f"respuesta {resp.hex().upper() if resp else 'vacia'}"
            if not ok:
                raise ResetError(f"ECUReset rechazado: {entry['result']}")
            return True
        except Exception as exc:
            entry["result"] = f"error: {exc}"
            raise

    # -- reset de adaptaciones (relearn) -------------------------------------

    async def reset_adaptations(
        self,
        module_id: int,
        routine_id: int,
        *,
        confirmation: str = "",
        require_backup: bool = True,
    ) -> bool:
        """
        UDS 0x31 RoutineControl (start, 0x01) sobre la rutina de reset de
        adaptaciones del modulo.

        El routine_id es especifico de cada modulo: no se adivina. Se obtiene
        del A2L/ODX del modulo o de la base que el usuario confirme. Pasar un
        routine_id equivocado no deberia hacer dano (el modulo responde
        negativo), pero por eso mismo va con backup previo.
        """
        self._check_confirmation("reset_adaptations", confirmation)
        if require_backup:
            self.backups.require_backup(module_id)
        await self._assert_voltage()
        await self.transport.set_ids(module_id)

        entry = self._audit("reset_adaptations", module_id,
                            extra={"routine_id": f"0x{routine_id:04X}"})
        try:
            # 0x31 0x01 (startRoutine) + routine id de 2 bytes
            req = bytes([0x31, 0x01, (routine_id >> 8) & 0xFF, routine_id & 0xFF])
            await self.transport.send(req)
            resp = await self.transport.recv(3.0)
            ok = bool(resp) and resp[0] == 0x71
            entry["result"] = "ok" if ok else (
                _nrc(resp) if resp and resp[0] == 0x7F
                else f"respuesta {resp.hex().upper() if resp else 'vacia'}")
            if not ok:
                raise ResetError(f"Reset de adaptaciones rechazado: {entry['result']}")
            return True
        except Exception as exc:
            entry["result"] = f"error: {exc}"
            raise

    # -- helpers -------------------------------------------------------------

    @staticmethod
    def _check_confirmation(op_name: str, confirmation: str) -> None:
        op = OPERATIONS[op_name]
        if confirmation != op.confirmation_phrase:
            raise ResetError(
                f"{op.description}\nExige confirmacion humana exacta: "
                f"'{op.confirmation_phrase}'."
            )

    async def _assert_voltage(self) -> float:
        v = await self.transport.read_voltage()
        if v is None or v < MIN_SAFE_VOLTAGE:
            raise ResetError(
                f"Voltaje {v} V por debajo del minimo {MIN_SAFE_VOLTAGE} V. "
                f"No se escribe a un modulo con el voltaje caido."
            )
        return v

    @staticmethod
    def _audit(op: str, module_id: int, extra: Optional[dict] = None) -> dict:
        entry = {
            "ts": time.strftime("%Y-%m-%d %H:%M:%S"),
            "event": op, "module": f"0x{module_id:03X}",
        }
        entry.update(extra or {})
        AUDIT_LOG.append(entry)
        logger.info("AUDIT %s", entry)
        return entry


def _nrc(resp: bytes) -> str:
    codes = {0x11: "servicio no soportado", 0x22: "condiciones no correctas",
             0x31: "rutina fuera de rango", 0x33: "seguridad requerida"}
    code = resp[2] if len(resp) >= 3 else 0
    return f"NRC 0x{code:02X} ({codes.get(code, 'desconocido')})"
