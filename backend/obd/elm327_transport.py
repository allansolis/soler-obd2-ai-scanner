"""
SOLER OBD2 AI Scanner - Transporte ELM327 para los drivers UDS / KWP2000

Por que existe este archivo
---------------------------
El repo ya trae el stack completo de diagnostico: `UDSDriver` (660 lineas),
`KWP2000Driver` (602), `J2534Driver` (753), `ProtocolDetector` y los
algoritmos seed/key.  Todos reciben un objeto `transport` y hablan contra
el... pero no habia ninguna implementacion concreta de transporte en el
repositorio.  El propio `backend/ecu_drivers/__init__.py` lo deja a medias:

    driver = UDSDriver(transport=...)

Esto es ese `...`.  Con este archivo, los drivers que ya estaban escritos
pasan a poder hablar con un carro real usando un ELM327 de 15 dolares.

Que NO hace falta inventar
--------------------------
UDS (ISO 14229) y KWP2000 son los protocolos que usan los modulos de
Mercedes.  Ya estan implementados en `backend/ecu_drivers/`.  Lo unico
propietario de Mercedes son los DATOS: que direccion CAN tiene cada modulo
y que identificador tiene cada dato.  Eso no se descarga: se descubre
sondeando el vehiculo propio con `discover_modules()` y se anota en
`backend/obd/mb_modules.py`.

Limite de hardware, dicho claro
-------------------------------
Un ELM327 clon suele fallar en multiframe y control de flujo.  Si el
sondeo devuelve puro timeout pero OBD-II generico si responde, el limite
es el adaptador, no el codigo.
"""

from __future__ import annotations

import asyncio
import logging
import re
import time
from typing import Optional

import serial

logger = logging.getLogger(__name__)


#: Voltaje minimo para abrir una sesion de diagnostico.
#: Por debajo de esto los modulos se reinician: las respuestas son ruido.
MIN_SAFE_VOLTAGE = 11.5


class UnsafeOperation(RuntimeError):
    """Operacion abortada por la barrera de seguridad."""


_ERROR_TOKENS = (
    "NO DATA", "CAN ERROR", "BUS ERROR", "BUS INIT", "UNABLE TO CONNECT",
    "STOPPED", "ERROR", "?", "BUFFER FULL", "FB ERROR", "DATA ERROR",
)


# ---------------------------------------------------------------------------
# Transporte
# ---------------------------------------------------------------------------

class ELM327Transport:
    """
    Implementa el protocolo `UDSTransport` / `KWP2000Transport` del repo
    (``open`` / ``close`` / ``send`` / ``recv``) sobre un ELM327.

    Uso con el driver que ya existe::

        from backend.ecu_drivers import UDSDriver
        from backend.ecu_drivers.uds_driver import UDSConfig
        from backend.obd.elm327_transport import ELM327Transport

        transport = ELM327Transport("/dev/rfcomm0")
        await transport.open()
        await transport.assert_safe_voltage()

        driver = UDSDriver(transport, UDSConfig(tx_id=0x7E0, rx_id=0x7E8))
        await driver.connect()
        vin = await driver.read_vin()

    Ojo: el adaptador es un recurso exclusivo.  python-OBD y este transporte
    no pueden tener el puerto serie abierto a la vez.

    El ELM327 es peticion/respuesta, no una interfaz CAN de flujo libre: la
    respuesta se captura en ``send()`` y ``recv()`` la entrega.  Por eso
    siempre hay que llamarlos en pares, que es justo lo que hacen los
    drivers del repo.
    """

    PROMPT = b">"

    def __init__(
        self,
        port: str,
        baudrate: int = 38400,
        timeout: float = 5.0,
        tx_id: int = 0x7E0,
        rx_id: Optional[int] = None,
        protocol: str = "6",  # 6 = ISO 15765-4 CAN 11 bit / 500 kbps (W204)
    ) -> None:
        self.port = port
        self.baudrate = baudrate
        self.timeout = timeout
        self.protocol = protocol
        self.tx_id = tx_id
        self.rx_id = rx_id if rx_id is not None else tx_id + 8
        self._serial: Optional[serial.Serial] = None
        self._configured_tx: Optional[int] = None
        self._pending: Optional[bytes] = None
        self._lock = asyncio.Lock()

        #: ID que realmente contesto la ultima peticion.  En Mercedes no
        #: siempre es peticion + 8: en el bus de carroceria la convencion es
        #: peticion + 0x60 (EZS 0x760 -> 0x7C0).  Por eso se mide en vez de
        #: suponerse.
        self.last_response_id: Optional[int] = None
        self._promiscuous = False

    # -- interfaz que esperan los drivers ------------------------------------

    async def open(self) -> None:
        loop = asyncio.get_event_loop()
        self._serial = await loop.run_in_executor(
            None,
            lambda: serial.Serial(self.port, self.baudrate, timeout=self.timeout),
        )
        await self._init_adapter()
        await self.set_ids(self.tx_id, self.rx_id)

    async def close(self) -> None:
        if self._serial and self._serial.is_open:
            try:
                await self.at("ATPC")
            except Exception:
                pass
            await asyncio.get_event_loop().run_in_executor(None, self._serial.close)
        self._serial = None
        self._configured_tx = None
        self._pending = None

    async def send(self, data: bytes) -> None:
        """Envia una peticion y guarda la respuesta para ``recv``."""
        if not self.is_open:
            raise RuntimeError("Transporte ELM327 cerrado")
        raw = await self._write_read(data.hex(" ").upper())
        self._pending, self.last_response_id = self._parse_with_id(raw)

    async def recv(self, timeout: float) -> bytes:
        """Entrega la respuesta capturada por el ultimo ``send``."""
        if self._pending is None:
            await asyncio.sleep(min(timeout, 0.05))
            return b""
        payload, self._pending = self._pending, None
        return payload

    @property
    def is_open(self) -> bool:
        return bool(self._serial and self._serial.is_open)

    # -- control del adaptador -----------------------------------------------

    async def set_receive_all(self, enabled: bool = True) -> None:
        """
        Acepta respuestas de cualquier direccion, no solo la esperada.

        Imprescindible para sondear: si se filtra por peticion + 8 y el
        modulo contesta en peticion + 0x60, como hacen los modulos de
        carroceria de Mercedes, el sondeo no oye nada y reporta que no hay
        nadie.  Con la mascara en cero pasa todo y se aprende la direccion
        real de la respuesta.
        """
        await self.at("ATCM000" if enabled else "ATCM7FF")
        self._promiscuous = enabled
        self._configured_tx = None  # forzar reconfiguracion al volver

    async def set_ids(self, tx_id: int, rx_id: Optional[int] = None) -> None:
        """Apunta el transporte a otro modulo."""
        rx_id = rx_id if rx_id is not None else tx_id + 8
        if self._configured_tx == tx_id:
            return
        await self.at(f"ATSH{tx_id:03X}")
        if not self._promiscuous:
            await self.at(f"ATCRA{rx_id:03X}")
        # Cabecera de control de flujo: necesaria para multiframe de salida
        await self.at(f"ATFCSH{tx_id:03X}")
        await self.at("ATFCSD300000")
        await self.at("ATFCSM1")
        self.tx_id, self.rx_id = tx_id, rx_id
        self._configured_tx = tx_id

    async def at(self, command: str) -> str:
        return await self._write_read(command)

    async def read_voltage(self) -> Optional[float]:
        """ATRV: voltaje medido en el pin 16 del conector OBD."""
        match = re.search(r"(\d+\.?\d*)", await self.at("ATRV"))
        return float(match.group(1)) if match else None

    async def assert_safe_voltage(self, minimum: float = MIN_SAFE_VOLTAGE) -> float:
        """
        Aborta si el voltaje esta por debajo del minimo.

        Con la alimentacion caida los modulos se reinician: lo que conteste
        el bus no sirve para diagnosticar y cualquier escritura es peligrosa.
        """
        voltage = await self.read_voltage()
        if voltage is None:
            raise UnsafeOperation("No se pudo leer el voltaje (ATRV); se aborta.")
        if voltage < minimum:
            raise UnsafeOperation(
                f"Voltaje {voltage:.1f} V por debajo del minimo {minimum} V. "
                f"Resolver la alimentacion antes de diagnosticar."
            )
        return voltage

    async def _init_adapter(self) -> None:
        for cmd, pause in [
            ("ATZ", 1.2),     # reset
            ("ATE0", 0.2),    # echo off
            ("ATL0", 0.2),    # linefeeds off
            ("ATS1", 0.2),    # espacios ON: facilita el parseo
            ("ATH1", 0.2),    # headers ON: hay que saber quien responde
            ("ATCAF1", 0.2),  # ISO-TP automatico
            (f"ATSP{self.protocol}", 0.3),
            ("ATST64", 0.2),  # ~400 ms de timeout por peticion
            ("ATAT1", 0.2),   # timing adaptativo
        ]:
            await self.at(cmd)
            await asyncio.sleep(pause)
        logger.info("ELM327 listo en %s (protocolo %s)", self.port, self.protocol)

    # -- serie ----------------------------------------------------------------

    async def _write_read(self, payload: str) -> str:
        async with self._lock:
            loop = asyncio.get_event_loop()
            await loop.run_in_executor(
                None, self._serial.write, (payload + "\r").encode("ascii")
            )
            return await loop.run_in_executor(None, self._read_until_prompt)

    def _read_until_prompt(self) -> str:
        buffer = bytearray()
        deadline = time.monotonic() + self.timeout
        while time.monotonic() < deadline:
            chunk = self._serial.read(1)
            if not chunk:
                continue
            buffer += chunk
            if chunk == self.PROMPT:
                break
        return buffer.decode("ascii", errors="ignore").replace(">", "").strip()

    # -- parseo ---------------------------------------------------------------

    @classmethod
    def _parse(cls, raw: str) -> bytes:
        """Texto crudo del ELM327 -> payload UDS limpio."""
        return cls._parse_with_id(raw)[0]

    @staticmethod
    def _parse_with_id(raw: str) -> tuple[bytes, Optional[int]]:
        """
        Igual que ``_parse`` pero devuelve tambien quien contesto.

        Saber la direccion real de la respuesta es lo que permite descubrir
        la convencion del vehiculo en vez de asumirla.
        """
        lines = [ln.strip() for ln in raw.splitlines() if ln.strip()]
        meaningful = [ln for ln in lines if not ln.upper().startswith("SEARCHING")]

        for line in meaningful:
            upper = line.upper()
            if any(upper == tok or upper.startswith(tok) for tok in _ERROR_TOKENS):
                return b"", None

        response_id: Optional[int] = None
        frames: list[bytes] = []
        for line in meaningful:
            tokens = line.split()
            if tokens and re.fullmatch(r"[0-9A-Fa-f]{3}", tokens[0]):
                response_id = int(tokens[0], 16)  # con ATH1 el ID va primero
                tokens = tokens[1:]
            frame = bytes(
                int(t, 16) for t in tokens if re.fullmatch(r"[0-9A-Fa-f]{2}", t)
            )
            if frame:
                frames.append(frame)
        return strip_isotp(frames), response_id


def strip_isotp(frames: list[bytes]) -> bytes:
    """
    Quita la capa ISO-TP si el adaptador la dejo visible.

    Con ATCAF1 el ELM327 deberia entregar el payload limpio, pero no todos
    los clones lo hacen igual.  Se aceptan las dos formas.

    Sin esto el primer byte seria la longitud y no el servicio, y toda
    respuesta negativa (0x7F) pasaria desapercibida.
    """
    if not frames:
        return b""

    first = frames[0]

    # Primer frame de multiframe: 0x1L LL (longitud en 12 bits)
    if len(first) >= 2 and (first[0] & 0xF0) == 0x10:
        total = ((first[0] & 0x0F) << 8) | first[1]
        data = bytearray(first[2:])
        for frame in frames[1:]:
            # Frames consecutivos 0x2N: se descarta el numero de secuencia
            data += frame[1:] if (frame and (frame[0] & 0xF0) == 0x20) else frame
        return bytes(data[:total])

    # Frame unico: 0x0L (longitud en 4 bits)
    if first and (first[0] & 0xF0) == 0x00:
        length = first[0] & 0x0F
        if 0 < length <= len(first) - 1:
            return first[1:1 + length]

    return b"".join(frames)


# ---------------------------------------------------------------------------
# Descubrimiento de modulos
# ---------------------------------------------------------------------------

async def discover_modules(
    transport: ELM327Transport,
    candidates: Optional[list[int]] = None,
    per_request_delay: float = 0.08,
) -> list[dict]:
    """
    Sonda direcciones CAN y reporta cuales contestan.

    Esta es la alternativa legitima a la base de datos propietaria de
    Mercedes: el mapa de modulos se construye desde el vehiculo propio.
    Lo que conteste se anota a mano en `backend/obd/mb_modules.py`.

    Se usa TesterPresent (0x3E), que es la peticion mas benigna que existe:
    no cambia nada en el modulo.

    No ejecutar con el vehiculo electricamente inestable.
    """
    from backend.obd.mb_modules import CANDIDATE_REQUEST_IDS, describe_module

    candidates = candidates or CANDIDATE_REQUEST_IDS
    alive: list[dict] = []

    for request_id in candidates:
        try:
            await transport.set_ids(request_id)
            started = time.monotonic()
            await transport.send(bytes([0x3E, 0x00]))
            response = await transport.recv(1.0)
            elapsed = (time.monotonic() - started) * 1000
        except Exception as exc:
            logger.debug("0x%03X error: %s", request_id, exc)
            continue

        if response:
            negative = len(response) >= 3 and response[0] == 0x7F
            alive.append({
                "request_id": f"0x{request_id:03X}",
                "response_hex": response.hex(" ").upper(),
                "negative_response": negative,
                "guess": describe_module(request_id),
                "elapsed_ms": round(elapsed, 1),
            })
            logger.info("Modulo vivo en 0x%03X", request_id)

        await asyncio.sleep(per_request_delay)

    return alive
