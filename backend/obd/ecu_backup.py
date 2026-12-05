"""
SOLER OBD2 AI Scanner - Backup y punto de restauracion de la ECU

Para que
--------
Antes de escribir CUALQUIER cosa a un modulo -- reset de adaptaciones,
codificacion, flasheo de un mapa -- hay que poder volver atras. Este modulo
lee la calibracion/datos del modulo por UDS 0x23 (ReadMemoryByAddress), la
guarda con su hash, y ofrece el camino de restauracion.

La regla que protege el carro
-----------------------------
require_backup(): ninguna operacion de escritura procede sin un backup
previo verificado del modulo que se va a tocar. Es la red que convierte una
operacion irreversible en una reversible. Un flasheo sin backup es como
operar sin anestesia: puede salir bien, pero si sale mal no hay vuelta.

Integridad
----------
Cada backup guarda el hash SHA-256 de los bytes. Al restaurar se vuelve a
calcular: si no coincide, el archivo se corrompio y la restauracion se
aborta. Nunca se escribe al modulo un backup que no se pudo verificar.
"""

from __future__ import annotations

import hashlib
import json
import logging
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)

#: Voltaje minimo para leer o escribir un modulo con seguridad.
MIN_SAFE_VOLTAGE = 12.0


class BackupError(RuntimeError):
    pass


class NoBackupError(BackupError):
    """Se intento escribir sin un backup previo verificado."""


@dataclass
class EcuBackup:
    """Un volcado de la memoria de un modulo, con su procedencia."""
    module_id: int
    data: bytes
    start_address: int
    sha256: str
    timestamp: str
    vin: Optional[str] = None
    software_version: Optional[str] = None
    note: str = ""

    @property
    def size(self) -> int:
        return len(self.data)

    def verify(self) -> bool:
        """¿Los bytes siguen coincidiendo con su hash?"""
        return hashlib.sha256(self.data).hexdigest() == self.sha256

    def metadata(self) -> dict:
        return {
            "module_id": f"0x{self.module_id:03X}",
            "start_address": f"0x{self.start_address:X}",
            "size": self.size,
            "sha256": self.sha256,
            "timestamp": self.timestamp,
            "vin": self.vin,
            "software_version": self.software_version,
            "note": self.note,
            "verified": self.verify(),
        }


class EcuBackupManager:
    """
    Lee, guarda, restaura y -- lo mas importante -- exige backups.

    Uso::

        mgr = EcuBackupManager(transport, backup_dir="backups_ecu")
        bak = await mgr.create_backup(0x7E0, start=0x0000, length=0x8000)
        mgr.require_backup(0x7E0)     # lanza si no hay backup verificado
        # ... recien ahora una operacion de escritura ...
    """

    def __init__(self, transport, backup_dir: str | Path = "backups_ecu") -> None:
        self.transport = transport
        self.backup_dir = Path(backup_dir)
        self.backup_dir.mkdir(parents=True, exist_ok=True)
        self._backups: dict[int, EcuBackup] = {}

    # -- lectura / creacion --------------------------------------------------

    async def create_backup(
        self,
        module_id: int,
        start: int,
        length: int,
        *,
        block: int = 0xFE,
        vin: Optional[str] = None,
        note: str = "",
    ) -> EcuBackup:
        """
        Lee `length` bytes desde `start` del modulo por UDS 0x23 y los guarda.

        Aborta si el voltaje esta por debajo del minimo: una lectura larga
        con el voltaje caido puede salir corrupta, y un backup corrupto es
        peor que ninguno porque da falsa seguridad.
        """
        await self._assert_voltage()
        await self.transport.set_ids(module_id)

        data = bytearray()
        addr = start
        remaining = length
        while remaining > 0:
            chunk = min(block, remaining)
            # 0x23 ReadMemoryByAddress: formato addr 4 bytes + length 2 bytes
            req = bytes([0x23, 0x24,
                         (addr >> 24) & 0xFF, (addr >> 16) & 0xFF,
                         (addr >> 8) & 0xFF, addr & 0xFF,
                         (chunk >> 8) & 0xFF, chunk & 0xFF])
            await self.transport.send(req)
            resp = await self.transport.recv(2.0)
            if not resp or resp[0] != 0x63:
                raise BackupError(
                    f"Lectura fallida en 0x{addr:X} (modulo 0x{module_id:03X}): "
                    f"{resp.hex(' ').upper() if resp else 'sin respuesta'}. "
                    f"Backup abortado: no se guarda un volcado incompleto."
                )
            data += resp[1:]
            addr += chunk
            remaining -= chunk

        backup = EcuBackup(
            module_id=module_id, data=bytes(data), start_address=start,
            sha256=hashlib.sha256(bytes(data)).hexdigest(),
            timestamp=time.strftime("%Y-%m-%d %H:%M:%S"), vin=vin, note=note,
        )
        self._store(backup)
        logger.info("Backup de 0x%03X: %d bytes, sha %s",
                    module_id, backup.size, backup.sha256[:12])
        return backup

    def _store(self, backup: EcuBackup) -> None:
        self._backups[backup.module_id] = backup
        stamp = backup.timestamp.replace(":", "").replace(" ", "-")
        base = self.backup_dir / f"ecu-0x{backup.module_id:03X}-{stamp}"
        base.with_suffix(".bin").write_bytes(backup.data)
        base.with_suffix(".json").write_text(
            json.dumps(backup.metadata(), indent=2, ensure_ascii=False))

    # -- la barrera ----------------------------------------------------------

    def has_verified_backup(self, module_id: int) -> bool:
        bak = self._backups.get(module_id)
        return bak is not None and bak.verify()

    def require_backup(self, module_id: int) -> EcuBackup:
        """
        Exige un backup verificado del modulo. Lanza si no lo hay.

        Esta es la linea que separa una herramienta profesional de una que
        ladrilla carros: nada se escribe sin red.
        """
        bak = self._backups.get(module_id)
        if bak is None:
            raise NoBackupError(
                f"No hay backup del modulo 0x{module_id:03X}. Crear uno con "
                f"create_backup() antes de cualquier escritura."
            )
        if not bak.verify():
            raise NoBackupError(
                f"El backup del modulo 0x{module_id:03X} no pasa verificacion "
                f"de integridad (hash no coincide). No sirve de red; recrear."
            )
        return bak

    # -- restauracion --------------------------------------------------------

    async def restore(
        self, module_id: int, *, confirmation: str = "", block: int = 0xFE
    ) -> bool:
        """
        Devuelve el modulo a su estado respaldado por UDS 0x3D
        (WriteMemoryByAddress).

        Escribe al modulo, asi que: backup verificado, voltaje minimo,
        confirmacion humana exacta. Si el hash del backup no coincide, no se
        escribe nada.
        """
        if confirmation != "RESTAURAR ECU CONFIRMADO":
            raise BackupError(
                "Restaurar exige confirmacion humana exacta: "
                "'RESTAURAR ECU CONFIRMADO'."
            )
        bak = self.require_backup(module_id)
        await self._assert_voltage()
        await self.transport.set_ids(module_id)

        addr = bak.start_address
        data = bak.data
        for off in range(0, len(data), block):
            chunk = data[off:off + block]
            req = bytes([0x3D, 0x24,
                         (addr >> 24) & 0xFF, (addr >> 16) & 0xFF,
                         (addr >> 8) & 0xFF, addr & 0xFF,
                         (len(chunk) >> 8) & 0xFF, len(chunk) & 0xFF]) + chunk
            await self.transport.send(req)
            resp = await self.transport.recv(2.0)
            if not resp or resp[0] != 0x7D:
                raise BackupError(
                    f"Restauracion fallida en 0x{addr:X}: "
                    f"{resp.hex(' ').upper() if resp else 'sin respuesta'}. "
                    f"El modulo quedo a medias: NO apagar, reintentar."
                )
            addr += len(chunk)
        logger.info("Modulo 0x%03X restaurado desde backup %s",
                    module_id, bak.sha256[:12])
        return True

    async def _assert_voltage(self) -> float:
        v = await self.transport.read_voltage()
        if v is None or v < MIN_SAFE_VOLTAGE:
            raise BackupError(
                f"Voltaje {v} V por debajo del minimo {MIN_SAFE_VOLTAGE} V. "
                f"Leer o escribir memoria con el voltaje caido corrompe datos."
            )
        return v

    def list_backups(self) -> list[dict]:
        return [b.metadata() for b in self._backups.values()]
