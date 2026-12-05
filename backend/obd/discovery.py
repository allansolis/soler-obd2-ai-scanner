"""
SOLER OBD2 AI Scanner - Sondeo y mapeo de modulos

Que resuelve
------------
Las direcciones CAN de los modulos de Mercedes (EIS, SAM, EGS, ESP...) no
son publicas: viven dentro de Xentry.  Pero un modulo que existe contesta
cuando se le habla, asi que el mapa se puede construir desde el vehiculo
propio: se sondea cada direccion, se anota cual responde, y a las que
responden se les pregunta quienes son por los DID estandar de ISO 14229.

El resultado es tuyo y es legitimo: sale de tu carro, no de software
pirateado.

Seguridad
---------
Todo aqui es de SOLO LECTURA.  Los unicos servicios que se envian son
TesterPresent (0x3E), DiagnosticSessionControl a sesion por defecto
(0x10 01) y ReadDataByIdentifier (0x22).  Ninguno modifica el vehiculo.

El sondeo se aborta si:
  * el voltaje esta por debajo del minimo seguro,
  * el adaptador deja de responder varias veces seguidas,
  * se excede el tiempo maximo.

Uso desde la linea de comandos
------------------------------
    # rapido: solo el rango estandar, confirma que el adaptador sirve
    python -m backend.obd.discovery --port /dev/rfcomm0

    # completo: barre 0x700-0x7FF, una sola vez por vehiculo
    python -m backend.obd.discovery --port /dev/rfcomm0 --full --out mapa.json
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import time
from dataclasses import dataclass, field, asdict
from typing import Optional

from backend.obd.elm327_transport import (
    ELM327Transport,
    UnsafeOperation,
)
from backend.obd.mb_modules import (
    DISCOVERY_RANGE,
    SMART_CANDIDATES,
    STANDARD_DIDS,
    describe_module,
)

logger = logging.getLogger(__name__)


# Servicios permitidos aqui.  Cualquier otro es un error de programacion.
_TESTER_PRESENT = bytes([0x3E, 0x00])
_DEFAULT_SESSION = bytes([0x10, 0x01])

#: DID estandar que se preguntan a cada modulo vivo para identificarlo.
_IDENTITY_DIDS = (
    0xF190,  # VIN
    0xF187,  # numero de parte del fabricante
    0xF188,  # version de software
    0xF18C,  # numero de serie
    0xF191,  # numero de hardware
    0xF197,  # nombre del sistema
)


@dataclass
class ModuleProfile:
    """Lo que se averiguo de una direccion que contesto."""

    request_id: int
    response_id: Optional[int] = None
    answered_tester_present: bool = False
    answered_session: bool = False
    negative_responses: int = 0
    identity: dict[str, str] = field(default_factory=dict)
    label_guess: Optional[str] = None
    first_response_hex: str = ""
    elapsed_ms: float = 0.0

    @property
    def response_offset(self) -> Optional[int]:
        """Diferencia entre respuesta y peticion: 0x08 estandar, 0x60 Mercedes."""
        if self.response_id is None:
            return None
        return self.response_id - self.request_id

    def to_dict(self) -> dict:
        data = asdict(self)
        offset = self.response_offset
        data["response_offset"] = f"0x{offset:02X}" if offset is not None else None
        data["request_id"] = f"0x{self.request_id:03X}"
        data["response_id"] = (
            f"0x{self.response_id:03X}" if self.response_id is not None else None
        )
        return data

    @property
    def best_name(self) -> str:
        """Mejor nombre disponible: el que dijo el modulo, o la etiqueta."""
        for did_name in ("Nombre del sistema", "Numero de parte del fabricante"):
            if did_name in self.identity and self.identity[did_name].strip():
                return self.identity[did_name].strip()
        return self.label_guess or f"Modulo 0x{self.request_id:03X}"


class MercedesModuleScanner:
    """
    Sonda direcciones CAN y perfila las que contestan.

    No es un escaner de vulnerabilidades: habla el protocolo de diagnostico
    normal, el mismo que usa cualquier escaner de taller.
    """

    def __init__(
        self,
        transport: ELM327Transport,
        *,
        probe_delay: float = 0.08,
        identify: bool = True,
        max_seconds: float = 600.0,
        max_consecutive_errors: int = 12,
    ) -> None:
        self.transport = transport
        self.probe_delay = probe_delay
        self.identify_modules = identify
        self.max_seconds = max_seconds
        self.max_consecutive_errors = max_consecutive_errors
        self._started = 0.0

    # -- API -----------------------------------------------------------------

    async def scan(
        self,
        candidates: Optional[list[int]] = None,
        progress=None,
    ) -> list[ModuleProfile]:
        """
        Recorre las direcciones y devuelve las que respondieron.

        Args:
            candidates: Direcciones a sondear. Por defecto, el rango estandar.
            progress: Callback opcional ``(indice, total, perfil_o_None)``.
        """
        await self.transport.assert_safe_voltage()

        # Sin esto, un modulo que responde en peticion + 0x60 (la convencion
        # de carroceria de Mercedes) quedaria invisible tras el filtro.
        await self.transport.set_receive_all(True)

        candidates = candidates or SMART_CANDIDATES
        found: list[ModuleProfile] = []
        consecutive_errors = 0
        self._started = time.monotonic()

        for index, request_id in enumerate(candidates):
            if time.monotonic() - self._started > self.max_seconds:
                logger.warning(
                    "Sondeo detenido: se excedio el maximo de %.0f s", self.max_seconds
                )
                break

            try:
                profile = await self._probe(request_id)
                consecutive_errors = 0
            except Exception as exc:
                consecutive_errors += 1
                logger.debug("0x%03X error: %s", request_id, exc)
                if consecutive_errors >= self.max_consecutive_errors:
                    raise RuntimeError(
                        f"El adaptador dejo de responder tras "
                        f"{consecutive_errors} errores seguidos. Revisar "
                        f"conexion y alimentacion."
                    ) from exc
                profile = None

            if profile is not None:
                if self.identify_modules:
                    await self._identify(profile)
                found.append(profile)

            if progress:
                progress(index + 1, len(candidates), profile)

            await asyncio.sleep(self.probe_delay)

        await self.transport.set_receive_all(False)
        return found

    # -- interno -------------------------------------------------------------

    async def _probe(self, request_id: int) -> Optional[ModuleProfile]:
        """Una direccion: ¿hay alguien ahi?"""
        await self.transport.set_ids(request_id)

        started = time.monotonic()
        await self.transport.send(_TESTER_PRESENT)
        response = await self.transport.recv(1.0)
        elapsed = (time.monotonic() - started) * 1000

        profile = ModuleProfile(
            request_id=request_id,
            response_id=self.transport.last_response_id,
            label_guess=describe_module(request_id),
            elapsed_ms=round(elapsed, 1),
        )

        if response:
            profile.answered_tester_present = True
            profile.response_id = self.transport.last_response_id
            profile.first_response_hex = response.hex(" ").upper()
            if _is_negative(response):
                profile.negative_responses += 1
            return profile

        # Algunos modulos ignoran TesterPresent fuera de sesion.
        # La sesion por defecto es el estado en el que ya estan: no cambia nada.
        await self.transport.send(_DEFAULT_SESSION)
        response = await self.transport.recv(1.0)
        if response:
            profile.answered_session = True
            profile.response_id = self.transport.last_response_id
            profile.first_response_hex = response.hex(" ").upper()
            if _is_negative(response):
                profile.negative_responses += 1
            return profile

        return None

    async def _identify(self, profile: ModuleProfile) -> None:
        """Le pregunta al modulo quien es, por los DID estandar."""
        for did in _IDENTITY_DIDS:
            try:
                await self.transport.send(
                    bytes([0x22, did >> 8, did & 0xFF])
                )
                response = await self.transport.recv(1.0)
            except Exception:
                continue

            if not response or _is_negative(response):
                if response and _is_negative(response):
                    profile.negative_responses += 1
                continue

            # 62 <DID_H> <DID_L> <datos...>
            if len(response) > 3 and response[0] == 0x62:
                payload = response[3:]
                profile.identity[STANDARD_DIDS.get(did, f"DID 0x{did:04X}")] = (
                    _printable(payload)
                )

            await asyncio.sleep(0.03)

    # -- salida --------------------------------------------------------------

    @staticmethod
    def to_json(profiles: list[ModuleProfile]) -> str:
        return json.dumps(
            [p.to_dict() for p in profiles], indent=2, ensure_ascii=False
        )

    @staticmethod
    def to_python_registry(profiles: list[ModuleProfile]) -> str:
        """
        Genera el bloque listo para pegar en backend/obd/mb_modules.py.

        El mapa se revisa a mano antes de pegarlo: que un modulo conteste no
        dice cual es, solo que existe.
        """
        lines = ["CONFIRMED_MODULES: dict[int, ModuleInfo] = {"]
        for p in profiles:
            notes = []
            if p.answered_tester_present:
                notes.append("responde 3E 00")
            if p.answered_session:
                notes.append("responde 10 01")
            if p.identity:
                notes.append("; ".join(f"{k}={v}" for k, v in p.identity.items()))
            lines.append(
                f'    0x{p.request_id:03X}: ModuleInfo('
                f'name="{p.best_name}", '
                f'notes="{"; ".join(notes)}", '
                f'verified_on="{time.strftime("%Y-%m-%d")}"),'
            )
        lines.append("}")
        return "\n".join(lines)


def _is_negative(response: bytes) -> bool:
    return len(response) >= 3 and response[0] == 0x7F


def _printable(payload: bytes) -> str:
    """Texto si el contenido es ASCII legible; si no, hex."""
    text = "".join(chr(b) for b in payload if 32 <= b < 127)
    if len(text) >= max(3, len(payload) // 2):
        return text.strip()
    return payload.hex(" ").upper()


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

async def _main(args: argparse.Namespace) -> int:
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(message)s",
    )

    transport = ELM327Transport(port=args.port, baudrate=args.baudrate)
    print(f"Abriendo {args.port}...")
    await transport.open()

    try:
        voltage = await transport.assert_safe_voltage()
        print(f"Voltaje: {voltage:.1f} V")
    except UnsafeOperation as exc:
        print(f"\nABORTADO: {exc}")
        await transport.close()
        return 2

    candidates = DISCOVERY_RANGE if args.full else CANDIDATE_REQUEST_IDS
    print(
        f"Sondeando {len(candidates)} direcciones "
        f"(0x{candidates[0]:03X}-0x{candidates[-1]:03X})...\n"
    )

    def progress(done: int, total: int, profile: Optional[ModuleProfile]) -> None:
        if profile is not None:
            print(f"  [{done:3}/{total}] 0x{profile.request_id:03X}  "
                  f"{profile.best_name}")
        elif done % 25 == 0:
            print(f"  [{done:3}/{total}] ...")

    scanner = MercedesModuleScanner(transport, identify=not args.no_identify)
    try:
        profiles = await scanner.scan(candidates, progress=progress)
    finally:
        await transport.close()

    print(f"\n{len(profiles)} modulos respondieron.\n")
    for p in profiles:
        print(f"0x{p.request_id:03X}  {p.best_name}")
        for key, value in p.identity.items():
            print(f"         {key}: {value}")

    if args.out:
        with open(args.out, "w", encoding="utf-8") as handle:
            handle.write(MercedesModuleScanner.to_json(profiles))
        print(f"\nMapa guardado en {args.out}")
        print("\nPara fijarlo en el registro, revisa y pega en "
              "backend/obd/mb_modules.py:\n")
        print(MercedesModuleScanner.to_python_registry(profiles))

    return 0


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Sondea las direcciones CAN del vehiculo y mapea sus modulos.",
    )
    parser.add_argument("--port", required=True, help="Puerto del adaptador ELM327")
    parser.add_argument("--baudrate", type=int, default=38400)
    parser.add_argument("--full", action="store_true",
                        help="Barre 0x700-0x7FF en vez del rango estandar")
    parser.add_argument("--no-identify", action="store_true",
                        help="No preguntar los DID de identificacion")
    parser.add_argument("--out", help="Archivo JSON donde guardar el mapa")
    parser.add_argument("--verbose", action="store_true")
    return asyncio.run(_main(parser.parse_args()))


if __name__ == "__main__":
    raise SystemExit(main())
