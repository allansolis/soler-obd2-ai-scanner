"""
SOLER OBD2 AI Scanner - Capa de decodificacion ODX

Que es
------
Une el transporte (ELM327Transport) con odxtools para convertir el dialogo
crudo con una ECU en datos con nombre y unidad.  En vez de "mande 22 01 63 y
volvio 62 01 63 00 5A", dice "temperatura de aire de admision = 90 C".

Es nuestra capa: odxtools se usa como libreria (import, no copia), y aqui
vive la logica que la conecta al adaptador, maneja la ausencia de base ODX,
y expone una API simple para el resto del scanner.

Dos modos
---------
1. CON base ODX (.pdx): decodifica cualquier servicio del fabricante con
   nombres y unidades reales. Es lo que da el salto de calidad.
2. SIN base ODX: cae a OBD-II generico, suficiente para motor y emisiones.
   Asi la herramienta sirve aunque todavia no se tenga el .pdx del vehiculo.

Seguridad
---------
Hereda las barreras del transporte: no abre nada que escriba sin pasar por
las guardas de security_access y dtc. Esta capa solo codifica, envia y
decodifica; no decide escribir.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

from backend.obd.elm327_transport import ELM327Transport

logger = logging.getLogger(__name__)

try:
    import odxtools
    _ODX_AVAILABLE = True
except ImportError:  # la herramienta funciona sin odxtools, en modo generico
    odxtools = None
    _ODX_AVAILABLE = False


@dataclass
class DecodedSignal:
    """Un valor leido, ya traducido."""
    name: str
    value: Any
    unit: str = ""
    raw_hex: str = ""

    def __str__(self) -> str:
        unit = f" {self.unit}" if self.unit else ""
        return f"{self.name} = {self.value}{unit}"


@dataclass
class DecodedResponse:
    """La respuesta completa de un servicio, decodificada."""
    service: str
    signals: list[DecodedSignal] = field(default_factory=list)
    raw_hex: str = ""
    is_negative: bool = False
    nrc_text: Optional[str] = None

    def to_dict(self) -> dict:
        return {
            "service": self.service,
            "signals": [
                {"name": s.name, "value": s.value, "unit": s.unit}
                for s in self.signals
            ],
            "raw": self.raw_hex,
            "negative": self.is_negative,
            "nrc": self.nrc_text,
        }


class OdxDecoder:
    """
    Decodificador de alto nivel sobre una ECU.

    Uso tipico::

        dec = OdxDecoder(transport)
        dec.load_database("w204.pdx")       # opcional
        dec.select_ecu("ME97")              # opcional
        resp = await dec.request_service("ECU_Ident")
        for s in resp.signals:
            print(s)                        # VIN = WDD...
    """

    def __init__(self, transport: ELM327Transport) -> None:
        self.transport = transport
        self._db = None
        self._ecu = None
        self._services: dict[str, Any] = {}

    # -- base de diagnostico -------------------------------------------------

    def load_database(self, pdx_path: str | Path) -> int:
        """
        Carga un archivo ODX (.pdx). Devuelve cuantas ECU trae.

        Sin esto, el decodificador funciona en modo OBD-II generico.
        """
        if not _ODX_AVAILABLE:
            raise RuntimeError(
                "odxtools no esta instalado: 'pip install odxtools'. "
                "La herramienta funciona en modo generico sin el, pero "
                "load_database necesita odxtools."
            )
        path = Path(pdx_path)
        if not path.is_file():
            raise FileNotFoundError(f"No existe el PDX: {path}")

        self._db = odxtools.load_pdx_file(str(path))
        ecus = list(self._db.ecus)
        logger.info("ODX cargado: %d ECU (%s)",
                    len(ecus), ", ".join(e.short_name for e in ecus))
        if ecus:
            self.select_ecu(ecus[0].short_name)
        return len(ecus)

    def select_ecu(self, short_name: str) -> None:
        """Elige con que ECU de la base se dialoga."""
        if self._db is None:
            raise RuntimeError("Cargar una base ODX primero con load_database()")
        self._ecu = next(
            (e for e in self._db.ecus if e.short_name == short_name), None
        )
        if self._ecu is None:
            disponibles = [e.short_name for e in self._db.ecus]
            raise ValueError(
                f"ECU '{short_name}' no esta en la base. Disponibles: {disponibles}"
            )
        self._services = {s.short_name: s for s in self._ecu.services}
        logger.info("ECU activa: %s (%d servicios)",
                    short_name, len(self._services))

    @property
    def has_database(self) -> bool:
        return self._ecu is not None

    def list_services(self) -> list[str]:
        """Nombres de los servicios que la base define para esta ECU."""
        return sorted(self._services)

    # -- dialogo decodificado ------------------------------------------------

    async def request_service(
        self, service_name: str, **params: Any
    ) -> DecodedResponse:
        """
        Codifica un servicio por nombre, lo envia y decodifica la respuesta.

        Args:
            service_name: Nombre del servicio en la base ODX.
            params: Valores de los parametros de la peticion, si los pide.

        Solo con base ODX cargada. Para OBD-II crudo, usar `read_obd_pid`.
        """
        if not self.has_database:
            raise RuntimeError(
                "request_service necesita una base ODX. Sin ella, usar "
                "read_obd_pid para OBD-II generico."
            )
        svc = self._services.get(service_name)
        if svc is None:
            raise ValueError(f"Servicio '{service_name}' no definido en la base")

        request = bytes(svc.encode_request(**params))
        await self.transport.send(request)
        raw = await self.transport.recv(2.0)

        return self._decode(raw, request, fallback_service=service_name)

    def _decode(
        self, raw: bytes, request: bytes, fallback_service: str
    ) -> DecodedResponse:
        """Convierte bytes crudos en senales con nombre, via odxtools."""
        if not raw:
            return DecodedResponse(service=fallback_service, raw_hex="",
                                   is_negative=True,
                                   nrc_text="Sin respuesta (timeout o NO DATA)")

        raw_hex = raw.hex(" ").upper()

        if len(raw) >= 3 and raw[0] == 0x7F:
            return DecodedResponse(
                service=fallback_service, raw_hex=raw_hex, is_negative=True,
                nrc_text=_nrc_text(raw[2]),
            )

        try:
            decoded = self._ecu.decode_response(raw, request)
            item = decoded[0] if isinstance(decoded, list) else decoded
        except Exception as exc:
            logger.debug("odxtools no pudo decodificar %s: %s", raw_hex, exc)
            return DecodedResponse(service=fallback_service, raw_hex=raw_hex,
                                   signals=[DecodedSignal("raw", raw_hex)])

        service = getattr(getattr(item, "coding_object", None),
                          "short_name", fallback_service)
        signals: list[DecodedSignal] = []
        for name, value in item.param_dict.items():
            if name == "sid":  # el id de servicio no es un dato util
                continue
            signals.append(DecodedSignal(
                name=name, value=_plain(value), unit=_unit_of(value)
            ))
        return DecodedResponse(service=service, raw_hex=raw_hex, signals=signals)

    # -- OBD-II generico (sin base ODX) --------------------------------------

    async def read_obd_pid(self, mode: int, pid: int) -> DecodedResponse:
        """
        Lectura OBD-II cruda, para cuando no hay base ODX.

        No traduce a unidad (eso lo hace el diccionario de PID), pero entrega
        los bytes de dato limpios y el servicio reconocido.
        """
        request = bytes([mode, pid])
        await self.transport.send(request)
        raw = await self.transport.recv(1.0)
        raw_hex = raw.hex(" ").upper()

        if not raw:
            return DecodedResponse(service=f"mode{mode:02X}", is_negative=True,
                                   nrc_text="Sin respuesta")
        if raw[0] == 0x7F:
            return DecodedResponse(service=f"mode{mode:02X}", raw_hex=raw_hex,
                                   is_negative=True, nrc_text=_nrc_text(raw[2]))

        data = raw[2:] if len(raw) > 2 else b""
        return DecodedResponse(
            service=f"mode{mode:02X}_pid{pid:02X}", raw_hex=raw_hex,
            signals=[DecodedSignal(f"PID {pid:02X}", data.hex(" ").upper())],
        )


# ---------------------------------------------------------------------------
# Auxiliares
# ---------------------------------------------------------------------------

_NRC = {
    0x11: "Servicio no soportado", 0x12: "Subfuncion no soportada",
    0x13: "Longitud incorrecta", 0x22: "Condiciones no correctas",
    0x31: "Peticion fuera de rango", 0x33: "Acceso de seguridad denegado",
    0x35: "Llave invalida", 0x78: "Respuesta pendiente",
}


def _nrc_text(code: int) -> str:
    return _NRC.get(code, f"NRC 0x{code:02X}")


def _plain(value: Any) -> Any:
    """Saca el valor fisico de los envoltorios de odxtools."""
    if hasattr(value, "magnitude"):
        return value.magnitude
    for attr in ("value", "physical_value"):
        if hasattr(value, attr):
            return getattr(value, attr)
    return value


def _unit_of(value: Any) -> str:
    unit = getattr(value, "unit", None)
    return str(unit) if unit else ""
