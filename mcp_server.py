#!/usr/bin/env python3
"""
SOLER OBD2 AI Scanner - Servidor MCP

Expone el vehiculo como herramientas para Claude.  La diferencia con el
endpoint /api/ai/chat del backend es la direccion del control: aqui Claude
consulta el carro directamente en vez de que el backend le pregunte a Claude.

Arranque (stdio):
    python mcp_server.py

Registro en Claude Code:
    claude mcp add soler-obd -- python /ruta/a/mcp_server.py

Politica de seguridad implementada aqui
---------------------------------------
* Todo es de SOLO LECTURA salvo `clear_dtcs`, que exige confirmacion
  humana explicita y un voltaje minimo.
* Ninguna herramienta escribe adaptaciones, codificaciones ni mapas.
* Las herramientas Mercedes (UDS) abortan si el voltaje esta por debajo
  del minimo seguro: con la alimentacion inestable los modulos se
  reinician y las respuestas son ruido.
"""

from __future__ import annotations

import asyncio
import logging
import sys
import time
from typing import Any, Optional

from mcp.server.fastmcp import FastMCP

from backend.config import settings
from backend.ecu_drivers.uds_driver import UDSConfig, UDSDriver
from backend.obd.connection import OBDConnectionManager
from backend.obd.dtc import CLEAR_CONFIRMATION, MIN_VOLTAGE_TO_CLEAR, DTCReader
from backend.obd.discovery import MercedesModuleScanner
from backend.obd.elm327_transport import ELM327Transport, UnsafeOperation
from backend.obd.sensors import SensorPriority, SensorReader

logging.basicConfig(level=logging.INFO, stream=sys.stderr)
logger = logging.getLogger("soler-obd-mcp")

mcp = FastMCP("soler-obd")

# La frase de confirmacion y el voltaje minimo viven en backend/obd/dtc.py:
# la barrera esta en la capa que escribe, no solo en la que expone.


# ---------------------------------------------------------------------------
# Estado compartido
# ---------------------------------------------------------------------------

class _VehicleState:
    """
    El adaptador es un recurso exclusivo: python-OBD y el cliente UDS no
    pueden tener el puerto serie abierto a la vez.  Esta clase arbitra.
    """

    def __init__(self) -> None:
        self.manager = OBDConnectionManager()
        self.dtc = DTCReader(self.manager)
        self.sensors = SensorReader(self.manager)
        self.transport: Optional[ELM327Transport] = None
        self._lock = asyncio.Lock()

    async def ensure_generic(self, port: Optional[str] = None) -> dict:
        """Modo OBD-II generico (python-OBD)."""
        async with self._lock:
            if self.transport is not None:
                await self.transport.close()
                self.transport = None
            if not self.manager.is_connected:
                status = await self.manager.connect(port)
                return _status_dict(status)
            return _status_dict(self.manager.status)

    async def ensure_transport(self, port: Optional[str] = None) -> ELM327Transport:
        """
        Modo UDS: el adaptador pasa a manos del transporte crudo.

        El ELM327 es exclusivo, asi que primero se suelta python-OBD.
        """
        async with self._lock:
            if self.manager.is_connected:
                await self.manager.disconnect()
            if self.transport is None:
                target = port or settings.obd.port
                if not target:
                    raise RuntimeError(
                        "No hay puerto configurado. Pasar `port` o definir "
                        "OBD_PORT en el entorno."
                    )
                transport = ELM327Transport(
                    port=target,
                    baudrate=settings.obd.baudrate,
                    timeout=settings.obd.timeout,
                )
                await transport.open()
                await transport.assert_safe_voltage()
                self.transport = transport
            return self.transport

    async def driver_for(self, request_id: int, port: Optional[str] = None) -> UDSDriver:
        """UDSDriver del repo apuntado a un modulo concreto."""
        transport = await self.ensure_transport(port)
        await transport.set_ids(request_id)
        return UDSDriver(
            transport, UDSConfig(tx_id=request_id, rx_id=request_id + 8)
        )


state = _VehicleState()


def _status_dict(status: Any) -> dict:
    return {
        "state": getattr(status.state, "value", str(status.state)),
        "port": status.port,
        "protocol": status.protocol,
        "voltage": status.voltage,
        "adapter": getattr(status, "adapter_type", None),
    }


# ---------------------------------------------------------------------------
# Conexion y salud electrica
# ---------------------------------------------------------------------------

@mcp.tool()
async def obd_connect(port: Optional[str] = None) -> dict:
    """
    Conecta al adaptador OBD-II en modo generico.

    Args:
        port: Puerto serie o BT. Si se omite, autodetecta.
    """
    return await state.ensure_generic(port)


@mcp.tool()
async def obd_status() -> dict:
    """Estado de la conexion: puerto, protocolo, voltaje, adaptador."""
    return _status_dict(state.manager.status)


@mcp.tool()
async def obd_disconnect() -> dict:
    """Cierra la conexion y libera el adaptador."""
    if state.uds is not None:
        await state.uds.close()
        state.uds = None
    await state.manager.disconnect()
    return {"disconnected": True}


@mcp.tool()
async def voltage_watch(seconds: int = 20, interval: float = 0.5) -> dict:
    """
    Muestrea el voltaje del vehiculo durante unos segundos.

    Util para diagnosticar reinicios de modulos: si el voltaje oscila o cae
    por debajo de 11 V al ritmo de un rele que castanetea, el problema es
    de alimentacion (bateria, alternador, borne o tierra), no del modulo
    que muestra el sintoma.

    Args:
        seconds: Duracion del muestreo (maximo 120).
        interval: Segundos entre lecturas.
    """
    seconds = max(1, min(seconds, 120))
    await state.ensure_generic()

    samples: list[dict] = []
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        voltage = await state.manager._read_voltage()
        samples.append({"t": round(time.monotonic() % 1000, 2), "v": voltage})
        await asyncio.sleep(interval)

    values = [s["v"] for s in samples if s["v"] is not None]
    if not values:
        return {"error": "No se pudo leer voltaje (ATRV)", "samples": samples}

    minimum, maximum = min(values), max(values)
    verdict = (
        "Caida por debajo de 11 V: problema de alimentacion."
        if minimum < 11.0
        else "Oscilacion mayor a 1 V: revisar bornes, tierra y alternador."
        if (maximum - minimum) > 1.0
        else "Voltaje estable."
    )
    return {
        "samples": len(samples),
        "min": round(minimum, 2),
        "max": round(maximum, 2),
        "avg": round(sum(values) / len(values), 2),
        "verdict": verdict,
        "series": samples,
    }


# ---------------------------------------------------------------------------
# OBD-II generico
# ---------------------------------------------------------------------------

@mcp.tool()
async def read_vin() -> dict:
    """Lee el VIN del vehiculo (modo 09)."""
    await state.ensure_generic()
    return {"vin": await state.manager.read_vin()}


@mcp.tool()
async def scan_dtcs() -> dict:
    """
    Escaneo completo de codigos: almacenados (modo 03), pendientes (07)
    y permanentes (0A), con estado de la luz de motor.

    Solo alcanza modulos de emisiones. Los modulos propios de Mercedes
    (EIS, SAM, transmision) requieren las herramientas `mb_*`.
    """
    await state.ensure_generic()
    result = await state.dtc.full_scan()
    return DTCReader.scan_result_to_dict(result)


@mcp.tool()
async def read_freeze_frame(dtc_code: str) -> dict:
    """
    Datos congelados del momento en que se registro un codigo (modo 02).

    Args:
        dtc_code: Codigo, por ejemplo "P0300".
    """
    await state.ensure_generic()
    return {"dtc": dtc_code, "freeze_frame": await state.dtc.read_freeze_frame(dtc_code)}


@mcp.tool()
async def live_snapshot(priority: str = "critical") -> dict:
    """
    Instantanea de sensores en vivo.

    Args:
        priority: "critical" (10 Hz) o "secondary" (2 Hz).
    """
    await state.ensure_generic()
    group = SensorPriority.CRITICAL if priority == "critical" else SensorPriority.SECONDARY
    snapshot = await state.sensors.read_group(group)
    return SensorReader.snapshot_to_dict(snapshot)


@mcp.tool()
async def read_pid(pid_name: str) -> dict:
    """
    Lee un PID puntual, por ejemplo "RPM" o "COOLANT_TEMP".

    Args:
        pid_name: Nombre del PID.
    """
    await state.ensure_generic()
    reading = await state.sensors.read_pid(pid_name)
    if reading is None:
        return {"pid": pid_name, "error": "Sin respuesta o PID no soportado"}
    return SensorReader.reading_to_dict(reading)


@mcp.tool()
async def list_supported_pids() -> dict:
    """PID que este vehiculo soporta de verdad."""
    await state.ensure_generic()
    return {"pids": await state.manager.scan_supported_pids()}


# ---------------------------------------------------------------------------
# Mercedes UDS
# ---------------------------------------------------------------------------

@mcp.tool()
async def mb_discover_modules(scan_full_range: bool = False, port: Optional[str] = None) -> dict:
    """
    Sondea direcciones CAN y reporta que modulos responden.

    Asi se construye el mapa de modulos del vehiculo, que es la alternativa
    legitima a la base de datos propietaria de Mercedes. Lo que conteste se
    anota a mano en backend/obd/mb_modules.py.

    No ejecutar con el vehiculo electricamente inestable: las respuestas no
    sirven y se agrava la descarga de la bateria.

    Args:
        scan_full_range: False sondea solo el rango estandar 0x7E0-0x7E7
            (rapido). True barre 0x700-0x7FF (lento, una vez por vehiculo).
        port: Puerto del adaptador si no esta configurado.
    """
    try:
        transport = await state.ensure_transport(port)
    except UnsafeOperation as exc:
        return {"aborted": True, "reason": str(exc)}

    candidates = None
    if scan_full_range:
        from backend.obd.mb_modules import DISCOVERY_RANGE
        candidates = DISCOVERY_RANGE

    scanner = MercedesModuleScanner(transport)
    profiles = await scanner.scan(candidates)
    return {
        "modules_found": len(profiles),
        "modules": [p.to_dict() for p in profiles],
        "registry_snippet": MercedesModuleScanner.to_python_registry(profiles),
        "note": (
            "Una respuesta negativa tambien cuenta como modulo vivo: algo "
            "contesto en esa direccion. Revisar el snippet antes de pegarlo "
            "en mb_modules.py: que un modulo conteste dice que existe, no "
            "cual es."
        ),
    }


@mcp.tool()
async def mb_read_module_dtcs(request_id: str, port: Optional[str] = None) -> dict:
    """
    Lee los codigos de un modulo especifico por UDS (servicio 0x19).

    Args:
        request_id: Direccion CAN en hex, por ejemplo "0x7E0".
        port: Puerto del adaptador si no esta configurado.
    """
    try:
        driver = await state.driver_for(int(request_id, 16), port)
    except UnsafeOperation as exc:
        return {"aborted": True, "reason": str(exc)}

    raw = await driver.read_dtc_information(status_mask=0xFF)
    return {
        "request_id": request_id,
        "raw_hex": raw.hex(" ").upper(),
        "dtcs": _decode_dtc_block(raw),
        "note": (
            "La traduccion a texto de los codigos propios de Mercedes no "
            "esta incluida: se anota en mb_modules.py al confirmarlos."
        ),
    }


@mcp.tool()
async def mb_read_data_by_id(
    request_id: str, did: str, port: Optional[str] = None
) -> dict:
    """
    Lee un identificador de dato de un modulo (UDS 0x22).

    Los DID estandar estan en backend/obd/mb_modules.STANDARD_DIDS
    (0xF190 = VIN, 0xF188 = version de software, etc.).

    Args:
        request_id: Direccion CAN en hex, por ejemplo "0x7E0".
        did: Identificador en hex, por ejemplo "0xF190".
        port: Puerto del adaptador si no esta configurado.
    """
    try:
        driver = await state.driver_for(int(request_id, 16), port)
    except UnsafeOperation as exc:
        return {"aborted": True, "reason": str(exc)}

    value = await driver.read_data_by_identifier(int(did, 16))
    ascii_guess = "".join(chr(b) if 32 <= b < 127 else "." for b in value)
    return {
        "request_id": request_id,
        "did": did,
        "value_hex": value.hex(" ").upper(),
        "value_ascii": ascii_guess,
    }


def _decode_dtc_block(raw: bytes) -> list[dict]:
    """
    Respuesta de 0x19 02: mascara de disponibilidad y luego grupos de
    3 bytes de codigo + 1 byte de estado.
    """
    if len(raw) < 2:
        return []
    body = raw[1:]  # el primer byte es la mascara de disponibilidad
    out: list[dict] = []
    for i in range(0, len(body) - 3, 4):
        code, status = body[i:i + 3], body[i + 3]
        letter = "PCBU"[(code[0] & 0xC0) >> 6]
        out.append({
            "code": f"{letter}{(code[0] & 0x3F) >> 4:X}{code[0] & 0x0F:X}"
                    f"{code[1] >> 4:X}{code[1] & 0x0F:X}",
            "raw": code.hex().upper(),
            "status_byte": f"0x{status:02X}",
            "confirmed": bool(status & 0x08),
            "pending": bool(status & 0x04),
            "test_failed_now": bool(status & 0x01),
        })
    return out


# ---------------------------------------------------------------------------
# Unica operacion de escritura, con barrera
# ---------------------------------------------------------------------------

@mcp.tool()
async def clear_dtcs(confirmation: str = "") -> dict:
    """
    Borra los codigos almacenados y apaga la luz de motor (modo 04).

    ESTA ES LA UNICA HERRAMIENTA QUE ESCRIBE AL VEHICULO.

    Consecuencias que hay que entender antes de usarla:
      * Se pierden los codigos y los datos congelados, que son la evidencia
        del diagnostico.
      * Se reinician los monitores de readiness: el vehiculo reprueba la
        revision tecnica hasta completar los ciclos de manejo.
      * No arregla nada: si la falla sigue, el codigo vuelve.

    Requiere que el humano escriba la confirmacion exacta. Claude no debe
    inventarla ni rellenarla por su cuenta: hay que pedirsela al usuario.

    Args:
        confirmation: Debe ser exactamente "BORRAR CODIGOS".
    """
    if confirmation != CLEAR_CONFIRMATION:
        return {
            "cleared": False,
            "reason": (
                f"Falta confirmacion humana. El usuario debe escribir "
                f"exactamente: {CLEAR_CONFIRMATION}"
            ),
        }

    await state.ensure_generic()
    voltage = await state.manager._read_voltage()

    # La barrera real vive en DTCReader.clear_dtcs: aqui solo se reporta.
    cleared = await state.dtc.clear_dtcs(confirmation=confirmation)
    if not cleared:
        return {
            "cleared": False,
            "voltage": voltage,
            "reason": (
                f"Bloqueado por la barrera de backend/obd/dtc.py. Causa "
                f"probable: voltaje {voltage} V por debajo del minimo "
                f"{MIN_VOLTAGE_TO_CLEAR} V. Escribir a un modulo con el "
                f"voltaje caido puede corromperlo."
            ),
        }

    return {
        "cleared": True,
        "voltage": voltage,
        "warning": "Monitores de readiness reiniciados.",
    }


# ---------------------------------------------------------------------------
# Herramientas de la parte de optimizacion y mantenimiento
# ---------------------------------------------------------------------------

@mcp.tool()
async def analyze_telemetry(signals: dict, sample_rate: float = 1.0) -> dict:
    """
    Detecta anomalias en telemetria de sensores: deriva sostenida, saltos,
    oscilaciones y un sensor desacoplado del resto.

    Args:
        signals: {nombre: [valores...]} de cada sensor.
        sample_rate: muestras por segundo (para el analisis espectral).
    """
    from backend.optimization.anomaly import TelemetryAnalyzer
    an = TelemetryAnalyzer(sample_rate=sample_rate)
    for name, series in signals.items():
        an.add(name, series)
    return an.analyze().to_dict()


@mcp.tool()
async def seed_key_catalog() -> dict:
    """
    Algoritmos seed-key que la herramienta tiene catalogados (procedencia,
    niveles, uso legitimo). Las tablas no vienen embebidas: se cargan para
    el caso de reemplazo de cluster.
    """
    from backend.obd.security_access import catalog
    return {"algorithms": catalog()}


@mcp.tool()
async def ecu_backup_create(
    request_id: str, start: str, length: int, port: Optional[str] = None
) -> dict:
    """
    Crea un punto de restauracion del modulo ANTES de cualquier escritura:
    lee su memoria por UDS 0x23 y la guarda con su hash.

    Args:
        request_id: direccion CAN del modulo en hex, p.ej. "0x7E0".
        start: direccion de inicio en hex, p.ej. "0x0000".
        length: cuantos bytes leer.
    """
    from backend.obd.ecu_backup import EcuBackupManager, BackupError
    try:
        transport = await state.ensure_transport(port)
        mgr = _backup_manager(transport)
        bak = await mgr.create_backup(
            int(request_id, 16), int(start, 16), length)
        return {"created": True, **bak.metadata()}
    except (BackupError, UnsafeOperation) as exc:
        return {"created": False, "reason": str(exc)}


@mcp.tool()
async def ecu_reset(
    request_id: str, confirmation: str = "", port: Optional[str] = None
) -> dict:
    """
    Reinicia un modulo (UDS 0x11). No borra datos. Exige backup previo,
    voltaje minimo y la confirmacion exacta 'REINICIAR MODULO CONFIRMADO'.
    """
    from backend.obd.ecu_backup import EcuBackupManager
    from backend.obd.reset_manager import ResetManager, ResetError
    try:
        transport = await state.ensure_transport(port)
        rm = ResetManager(transport, _backup_manager(transport))
        ok = await rm.ecu_reset(int(request_id, 16), confirmation=confirmation)
        return {"reset": ok}
    except (ResetError, UnsafeOperation) as exc:
        return {"reset": False, "reason": str(exc)}


@mcp.tool()
async def estimate_outcome(
    metric: str, params: list, uncertainty: list, higher_is_better: bool = True
) -> dict:
    """
    Estima el resultado de unos parametros con incertidumbre: distribucion,
    riesgo de cola (VaR/CVaR) y conviccion medida. Se niega a inventar
    conviccion donde no la hay.

    Args:
        metric: nombre de lo que se estima (p.ej. "par", "egt").
        params: valores centrales de los parametros.
        uncertainty: +/- de cada parametro.
    """
    import numpy as np
    from backend.optimization.estimation import EstimationEngine
    # modelo lineal simple por defecto: suma ponderada. El llamador real
    # pasaria su propio modelo; aqui se expone la mecanica.
    p = np.asarray(params, dtype=float)

    def model(x):
        return float(np.sum(x))

    eng = EstimationEngine()
    est = eng.estimate(metric, model, p, np.asarray(uncertainty, dtype=float),
                       higher_is_better=higher_is_better)
    return est.to_dict()


def _backup_manager(transport):
    """Un unico EcuBackupManager por sesion, reutilizado entre herramientas."""
    if not hasattr(state, "_backups") or state._backups is None:
        from backend.obd.ecu_backup import EcuBackupManager
        state._backups = EcuBackupManager(transport)
    else:
        state._backups.transport = transport
    return state._backups


if __name__ == "__main__":
    mcp.run()
