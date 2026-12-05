"""
SOLER OBD2 AI Scanner - API de conexion real (Bluetooth + stack OBD)

Que resuelve
------------
El router viejo (routes.py) habla con un emulador interno y nunca toca el
stack real ni el Bluetooth. Esto expone, para la interfaz, la cadena que
pidio el usuario -- "la PC lo busca y conecta por Bluetooth, todo desde la
interfaz" -- usando el MISMO stack que soler_scan.py:

    GET  /api/connect/bluetooth/scan?mode=simulacion   -> lista dispositivos
    POST /api/connect/bluetooth/pair    {address,mode}  -> empareja + abre OBD
    POST /api/connect/scan                              -> DTCs + sensores
    POST /api/connect/disconnect                        -> cierra y suelta
    GET  /api/connect/state                             -> estado actual

Modo
----
  * simulacion -> BluetoothManager levanta el emulador ELM327 vendorizado
                  sobre un pty; toda la cadena corre sin radio ni carro.
  * real       -> BlueZ de verdad (solo Linux con radio). La interfaz elige.

El estado vive en un unico objeto de sesion: un gestor Bluetooth y un
OBDConnectionManager. Es de una conexion a la vez (un carro, un usuario),
que es el caso real de esta herramienta.
"""

from __future__ import annotations

import logging
from typing import Optional

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel

from backend.obd.bluetooth_manager import BluetoothManager, BtMode, BluetoothError
from backend.obd.connection import OBDConnectionManager
from backend.obd.dtc import DTCReader, CLEAR_CONFIRMATION
from backend.obd.sensors import SensorPriority, SensorReader

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/connect")


# ---------------------------------------------------------------------------
# Estado de sesion (una conexion a la vez)
# ---------------------------------------------------------------------------

class _Session:
    def __init__(self) -> None:
        self.bt: Optional[BluetoothManager] = None
        self.mgr: Optional[OBDConnectionManager] = None
        self.port: Optional[str] = None
        self.mode: Optional[str] = None

    @property
    def connected(self) -> bool:
        return self.mgr is not None and self.mgr.is_connected

    async def tear_down(self) -> None:
        if self.mgr is not None:
            try:
                await self.mgr.disconnect()
            except Exception:
                pass
        if self.bt is not None:
            try:
                await self.bt.release()
            except Exception:
                pass
        self.mgr = None
        self.bt = None
        self.port = None
        self.mode = None


_session = _Session()


# ---------------------------------------------------------------------------
# Modelos
# ---------------------------------------------------------------------------

class BtDeviceModel(BaseModel):
    address: str
    name: str = ""
    is_elm327: bool = False
    rssi: Optional[int] = None


class ScanDevicesResponse(BaseModel):
    mode: str
    devices: list[BtDeviceModel]
    count: int


class PairRequest(BaseModel):
    address: str
    mode: str = "simulacion"     # "simulacion" | "real"
    pin: str = "1234"


class OpenPortRequest(BaseModel):
    """Conectar a un puerto ya existente (adaptador emparejado por el sistema)."""
    port: str                    # p.ej. "COM5", "/dev/rfcomm0", "/dev/ttyUSB0"
    mode: str = "real"           # "real" | "simulacion"


class WifiConnectRequest(BaseModel):
    """Conectar a un adaptador ELM327 WiFi (crea su propia red; se habla por TCP)."""
    host: str = "192.168.0.10"   # IP tipica del ELM327 WiFi
    port: int = 35000            # puerto TCP tipico


class ConnectState(BaseModel):
    connected: bool
    mode: Optional[str] = None
    port: Optional[str] = None
    protocol: Optional[str] = None
    voltage: Optional[float] = None
    vin: Optional[str] = None
    note: Optional[str] = None


class ClearRequest(BaseModel):
    confirmation: str = ""
    force: bool = False   # permite borrar si el voltaje NO se pudo leer (no si esta bajo)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _mode(value: str) -> BtMode:
    try:
        return BtMode(value)
    except ValueError:
        raise HTTPException(status_code=422,
                            detail=f"modo invalido: {value!r} (usa 'real' o 'simulacion')")


def _require_connected() -> OBDConnectionManager:
    if not _session.connected or _session.mgr is None:
        raise HTTPException(status_code=409,
                            detail="no hay conexion; primero /api/connect/bluetooth/pair")
    return _session.mgr


async def _current_state(note: Optional[str] = None) -> ConnectState:
    if not _session.connected or _session.mgr is None:
        return ConnectState(connected=False, mode=_session.mode, note=note)
    mgr = _session.mgr
    voltage = None
    vin = None
    try:
        voltage = await mgr._read_voltage()
    except Exception:
        pass
    try:
        vin = await mgr.read_vin()
    except Exception:
        pass
    status = mgr.status if hasattr(mgr, "status") else None
    protocol = getattr(status, "protocol", None)
    return ConnectState(
        connected=True, mode=_session.mode, port=_session.port,
        protocol=protocol, voltage=voltage, vin=vin, note=note)


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------

@router.get("/state", response_model=ConnectState)
async def state() -> ConnectState:
    """Estado actual de la conexion."""
    return await _current_state()


@router.get("/bluetooth/scan", response_model=ScanDevicesResponse)
async def bluetooth_scan(
    mode: str = Query("simulacion", description="'real' o 'simulacion'"),
    seconds: int = Query(8, ge=1, le=30),
) -> ScanDevicesResponse:
    """La PC busca adaptadores Bluetooth y marca cual parece ELM327."""
    bt = BluetoothManager(mode=_mode(mode))
    try:
        devices = await bt.scan(seconds=seconds)
    except BluetoothError as exc:
        raise HTTPException(status_code=503, detail=str(exc))
    return ScanDevicesResponse(
        mode=mode,
        devices=[BtDeviceModel(**d.to_dict()) for d in devices],
        count=len(devices),
    )


@router.post("/bluetooth/pair", response_model=ConnectState)
async def bluetooth_pair(req: PairRequest) -> ConnectState:
    """
    Empareja/bindea el adaptador y abre la conexion OBD real sobre ese puerto.
    Deja la sesion lista para /api/connect/scan.
    """
    if _session.connected:
        raise HTTPException(status_code=409,
                            detail="ya hay una conexion activa; /disconnect primero")

    bt = BluetoothManager(mode=_mode(req.mode))
    try:
        port = await bt.connect(req.address, pin=req.pin)
    except BluetoothError as exc:
        await bt.release()
        raise HTTPException(status_code=502, detail=str(exc))

    mgr = OBDConnectionManager()
    try:
        await mgr.connect(port)
    except Exception as exc:
        await bt.release()
        raise HTTPException(status_code=502,
                            detail=f"adaptador bindeado en {port} pero OBD no conecto: {exc}")

    if not mgr.is_connected:
        await bt.release()
        raise HTTPException(status_code=502,
                            detail=f"adaptador en {port} sin respuesta OBD (carro sin contacto?)")

    _session.bt = bt
    _session.mgr = mgr
    _session.port = port
    _session.mode = req.mode
    logger.info("Conexion lista: %s en %s (modo %s)", req.address, port, req.mode)
    return await _current_state(note=f"emparejado {req.address}")


@router.post("/open-port", response_model=ConnectState)
async def open_port(req: OpenPortRequest) -> ConnectState:
    """
    Conecta a un adaptador ya emparejado, por su puerto. Es el camino para
    Windows/Mac (se empareja desde el sistema y aparece un COM / puerto serie)
    o cuando ya sabes el puerto (p.ej. /dev/rfcomm0, /dev/ttyUSB0). No usa
    BlueZ, asi que funciona en cualquier sistema.
    """
    if _session.connected:
        raise HTTPException(status_code=409,
                            detail="ya hay una conexion activa; /disconnect primero")

    # en simulacion, el "puerto" lo provee el emulador vendorizado
    bt = None
    port = req.port
    if _mode(req.mode) is BtMode.SIMULATION:
        bt = BluetoothManager(mode=BtMode.SIMULATION)
        port = await bt.connect("sim")

    mgr = OBDConnectionManager()
    try:
        await mgr.connect(port)
    except Exception as exc:
        if bt is not None:
            await bt.release()
        raise HTTPException(status_code=502,
                            detail=f"no se pudo abrir OBD en {port}: {exc}")
    if not mgr.is_connected:
        if bt is not None:
            await bt.release()
        raise HTTPException(status_code=502,
                            detail=f"{port} sin respuesta OBD (adaptador/puerto correcto? carro en contacto?)")

    _session.bt = bt
    _session.mgr = mgr
    _session.port = port
    _session.mode = req.mode
    logger.info("Conexion por puerto: %s (modo %s)", port, req.mode)
    return await _current_state(note=f"abierto {port}")


@router.post("/wifi", response_model=ConnectState)
async def open_wifi(req: WifiConnectRequest) -> ConnectState:
    """
    Conecta a un adaptador ELM327 WiFi. El adaptador crea su propia red; la
    PC se une a esa red y aqui se abre la conexion por TCP (socket://host:port,
    que python-OBD soporta nativo via pyserial). No necesita emparejar nada.
    """
    if _session.connected:
        raise HTTPException(status_code=409,
                            detail="ya hay una conexion activa; /disconnect primero")

    url = f"socket://{req.host}:{req.port}"
    mgr = OBDConnectionManager()
    try:
        await mgr.connect(url)
    except Exception as exc:
        raise HTTPException(status_code=502,
                            detail=f"no se pudo abrir OBD en {url}: {exc}. "
                                   f"La PC debe estar unida a la red WiFi del adaptador.")
    if not mgr.is_connected:
        raise HTTPException(status_code=502,
                            detail=f"{url} sin respuesta OBD. Revisa: PC unida a la red del "
                                   f"adaptador, IP/puerto correctos, carro en contacto.")

    _session.bt = None
    _session.mgr = mgr
    _session.port = url
    _session.mode = "real"
    logger.info("Conexion WiFi: %s", url)
    return await _current_state(note=f"WiFi {req.host}:{req.port}")


@router.post("/scan")
async def full_scan() -> dict:
    """
    Escaneo completo sobre la conexion abierta: voltaje, VIN, codigos de falla
    (con descripcion y datos congelados) y una instantanea de sensores.
    Mismo contenido que `soler_scan.py --json`.
    """
    mgr = _require_connected()
    report: dict = {"connected": True, "port": _session.port, "mode": _session.mode}

    try:
        report["voltage"] = await mgr._read_voltage()
    except Exception:
        report["voltage"] = None
    try:
        report["vin"] = await mgr.read_vin()
    except Exception:
        report["vin"] = None

    dtc_reader = DTCReader(mgr)
    scan = await dtc_reader.full_scan()
    report["dtcs"] = DTCReader.scan_result_to_dict(scan)

    sensors = SensorReader(mgr)
    snap = await sensors.read_group(SensorPriority.CRITICAL)
    report["sensors"] = SensorReader.snapshot_to_dict(snap)

    # inteligencia de diagnostico: priorizar + causa raiz (ej. voltaje->U-codes)
    all_codes = [r.code for r in
                 (list(scan.stored) + list(scan.pending) + list(scan.permanent))]
    try:
        from backend.obd.diagnostics_ai import summarize
        report["intelligence"] = summarize(all_codes, report.get("voltage"))
    except Exception as exc:
        report["intelligence"] = {"error": str(exc)}

    # historial: registrar el escaneo para ver la evolucion (p.ej. el voltaje)
    try:
        from backend.obd.scan_history import ScanHistory
        ScanHistory().record(
            vin=report.get("vin"), voltage=report.get("voltage"),
            dtc_codes=all_codes,
            sensor_count=len(getattr(snap, "readings", []) or []),
            note=_session.mode or "")
    except Exception:
        pass
    return report


@router.get("/history")
async def history() -> dict:
    """Historial de escaneos y tendencia de voltaje (ver si empeora)."""
    from backend.obd.scan_history import ScanHistory
    h = ScanHistory()
    return {
        "scans": [{"fecha": r.iso, "voltaje": r.voltage, "vin": r.vin,
                   "dtcs": r.dtc_count} for r in h.all()],
        "voltage_trend": h.voltage_trend(),
        "voltage_worsening": h.voltage_worsening(),
    }


@router.post("/clear")
async def clear_codes(req: ClearRequest) -> dict:
    """
    Borra los codigos. Exige la frase exacta; sin ella no borra. (El borrado
    no arregla la causa: solo apaga el testigo si la falla ya no esta.)

    Da la razon EXACTA si no borra: distingue "falta confirmacion" de "voltaje
    bajo" de "no se pudo leer el voltaje" (adaptador clon). Con `force=true` se
    puede borrar cuando el voltaje NO se pudo leer, pero NUNCA cuando esta
    realmente bajo (eso es peligroso y se bloquea siempre).
    """
    mgr = _require_connected()

    if req.confirmation != CLEAR_CONFIRMATION:
        return {"cleared": False, "reason": "sin_confirmacion",
                "needed_confirmation": CLEAR_CONFIRMATION,
                "note": "no se borro: falta la frase exacta de confirmacion"}

    # leer voltaje para dar un motivo claro
    try:
        voltage = await mgr._read_voltage()
    except Exception:
        voltage = None
    if voltage is not None and voltage < 11.5:
        return {"cleared": False, "reason": "voltaje_bajo", "voltage": voltage,
                "note": f"no se borro: voltaje {voltage:.1f} V (bajo). Resolve la "
                        f"bateria/alternador antes de escribir a los modulos."}
    if voltage is None and not req.force:
        return {"cleared": False, "reason": "voltaje_no_legible",
                "note": "no se pudo leer el voltaje con este adaptador. Por "
                        "seguridad no se borro. Si estas seguro de que la bateria "
                        "esta bien, reintenta con force=true."}

    dtc_reader = DTCReader(mgr)
    ok = await dtc_reader.clear_dtcs(
        confirmation=req.confirmation, allow_unknown_voltage=req.force)
    return {
        "cleared": ok, "voltage": voltage,
        "note": "codigos borrados" if ok else
                "no se borro (el adaptador no confirmo el comando de borrado)",
    }


@router.post("/disconnect", response_model=ConnectState)
async def disconnect() -> ConnectState:
    """Cierra la conexion OBD y suelta el adaptador Bluetooth."""
    await _session.tear_down()
    return ConnectState(connected=False, note="desconectado")
