"""
SOLER OBD2 AI Scanner - SecurityAccess (UDS 0x27) para modulos Mercedes

Que hace
--------
Construye sobre el handshake 0x27 que ya implementa UDSDriver.security_access.
Aporta tres cosas que ese handshake generico no tiene:

  1. Un CATALOGO de algoritmos seed-key conocidos (procedencia, procesador,
     niveles, versiones de firmware) para que la herramienta sepa que
     existe y que hace falta para cada modulo.
  2. Un PROVEEDOR de tablas enchufable: el algoritmo se calcula con datos
     que aporta el usuario, no con tablas embebidas aqui.
  3. La GUARDA DE ODOMETRO: desbloquear un cluster es legitimo (reemplazo de
     pieza), bajar el kilometraje es fraude. La herramienta puede escribir
     el cluster pero rechaza una escritura de odometro que disminuya la
     lectura.

Lo que este modulo NO incluye
-----------------------------
Las tablas de salt / claves de ningun algoritmo propietario.  El algoritmo
del IC204, por ejemplo, fue reverse-ingeniado por terceros y publicado en un
repositorio SIN LICENCIA; copiarlo aqui seria ilegal.  En su lugar se
cataloga como capacidad conocida y se deja un punto de enchufe para que,
en un caso legitimo y con una fuente que el usuario pueda usar, la tabla se
cargue desde afuera.

Trazabilidad
------------
Toda apertura de seguridad y toda escritura a un cluster quedan registradas
con marca de tiempo, nivel, modulo y, para el odometro, el valor antes y
despues.  Una herramienta profesional deja rastro; una de fraude, no.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from enum import IntEnum
from typing import Callable, Optional, Protocol

logger = logging.getLogger(__name__)

# Registro de auditoria en memoria. El backend lo persiste donde corresponda.
AUDIT_LOG: list[dict] = []


class SecurityAccessError(RuntimeError):
    pass


class OdometerFraudBlocked(SecurityAccessError):
    """Se intento escribir un odometro con un valor menor al actual."""


class SecurityLevel(IntEnum):
    """Niveles UDS de request-seed (impares)."""
    LEVEL_01 = 0x01
    LEVEL_03 = 0x03
    LEVEL_09 = 0x09
    LEVEL_0D = 0x0D


# ---------------------------------------------------------------------------
# Catalogo de algoritmos conocidos (metadatos, NO implementaciones)
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class SeedKeyAlgorithmInfo:
    """
    Ficha de un algoritmo seed-key conocido.

    Describe que hace falta para abrir un modulo, sin contener el secreto.
    """
    key: str
    ecu: str
    processor: str
    levels: tuple[int, ...]
    firmware_versions: int
    legitimate_use: str
    source: str
    license: str
    tables_bundled: bool  # ¿estan las tablas aqui? Siempre False por diseno.
    notes: str = ""

    def to_dict(self) -> dict:
        data = {k: getattr(self, k) for k in self.__dataclass_fields__}
        data["levels"] = [f"0x{l:02X}" for l in self.levels]
        return data


#: Lo que la herramienta SABE que existe. Mapeado, como pediste.
#: Que este catalogado no significa que las tablas esten aqui.
KNOWN_SEED_KEY_ALGORITHMS: dict[str, SeedKeyAlgorithmInfo] = {
    "ic204": SeedKeyAlgorithmInfo(
        key="ic204",
        ecu="Cuadro de instrumentos W204 (IC204)",
        processor="NEC V850E1",
        levels=(0x01, 0x03, 0x09, 0x0D),
        firmware_versions=31,
        legitimate_use=(
            "Reemplazo de cluster: al instalar un tablero usado hay que "
            "programarlo contra el EZS. Operacion de banco, puntual, con "
            "registro del cambio de pieza."
        ),
        source="https://github.com/Mattwmaster58/ic204 (reverse de firmware con Ghidra)",
        license="SIN LICENCIA - no se puede vendorizar el codigo",
        tables_bundled=False,
        notes=(
            "Algoritmo LFSR, bit-identico entre firmwares; solo cambian 7 "
            "tablas de salt de 8 bytes por nivel. Para usarlo en un caso "
            "legitimo, el usuario carga la tabla de su version de SW con "
            "load_key_provider(). La herramienta nunca baja el odometro."
        ),
    ),
}


# ---------------------------------------------------------------------------
# Proveedor de claves enchufable
# ---------------------------------------------------------------------------

class KeyProvider(Protocol):
    """Calcula la key a partir del seed. Lo implementa quien tenga las tablas."""

    algorithm: str

    def compute_key(self, level: int, seed: bytes) -> bytes: ...


@dataclass
class ManualKeyProvider:
    """
    Proveedor trivial: el usuario ya calculo la key por fuera y la pega.

    Util para el caso de banco donde se tiene la herramienta dedicada al
    lado y solo se quiere ejecutar el handshake desde aqui.
    """
    algorithm: str
    _keys: dict[tuple[int, bytes], bytes] = field(default_factory=dict)

    def register(self, level: int, seed: bytes, key: bytes) -> None:
        self._keys[(level, bytes(seed))] = bytes(key)

    def compute_key(self, level: int, seed: bytes) -> bytes:
        try:
            return self._keys[(level, bytes(seed))]
        except KeyError:
            raise SecurityAccessError(
                f"No hay key registrada para nivel 0x{level:02X} y ese seed. "
                f"Calculala con tu herramienta/tabla y registrala primero."
            )


_PROVIDERS: dict[str, KeyProvider] = {}


def load_key_provider(provider: KeyProvider) -> None:
    """
    Enchufa un proveedor de claves para un algoritmo catalogado.

    Aqui es donde entra, en un caso legitimo, la tabla que el usuario tenga
    derecho a usar. El codigo de este repo no la trae.
    """
    if provider.algorithm not in KNOWN_SEED_KEY_ALGORITHMS:
        logger.warning(
            "Proveedor para algoritmo no catalogado: %s", provider.algorithm
        )
    _PROVIDERS[provider.algorithm] = provider
    logger.info("Proveedor de claves cargado para %s", provider.algorithm)


def get_key_provider(algorithm: str) -> Optional[KeyProvider]:
    return _PROVIDERS.get(algorithm)


# ---------------------------------------------------------------------------
# Apertura de seguridad (envuelve UDSDriver.security_access)
# ---------------------------------------------------------------------------

async def unlock_module(
    driver,
    algorithm: str,
    level: int = 0x01,
    *,
    reason: str = "",
    allow_writes: bool = False,
) -> bool:
    """
    Abre el acceso de seguridad de un modulo usando el proveedor cargado.

    Args:
        driver: UDSDriver ya conectado al modulo.
        algorithm: Clave del catalogo, p.ej. "ic204".
        level: Nivel UDS impar de request-seed.
        reason: Por que se abre. Queda en el registro de auditoria.
        allow_writes: Debe ser True para proceder. Abrir seguridad es el
            paso previo a escribir; exigirlo explicito evita que un flujo
            automatico lo haga sin intencion.

    La apertura NO escribe nada por si misma, pero habilita escrituras, por
    eso queda auditada.
    """
    if not allow_writes:
        raise SecurityAccessError(
            "unlock_module requiere allow_writes=True. Abrir seguridad "
            "habilita escritura a un modulo: debe ser una decision explicita."
        )

    provider = get_key_provider(algorithm)
    if provider is None:
        info = KNOWN_SEED_KEY_ALGORITHMS.get(algorithm)
        hint = (
            f" Esta catalogado ({info.ecu}) pero sus tablas no vienen con la "
            f"herramienta: cargalas con load_key_provider()."
            if info else ""
        )
        raise SecurityAccessError(
            f"No hay proveedor de claves para '{algorithm}'.{hint}"
        )

    entry = {
        "ts": time.strftime("%Y-%m-%d %H:%M:%S"),
        "event": "security_unlock",
        "algorithm": algorithm,
        "level": f"0x{level:02X}",
        "reason": reason or "(no indicado)",
    }

    try:
        ok = await driver.security_access(
            level, lambda seed: provider.compute_key(level, seed)
        )
        entry["result"] = "ok" if ok else "rechazado"
        return ok
    except Exception as exc:
        entry["result"] = f"error: {exc}"
        raise
    finally:
        AUDIT_LOG.append(entry)
        logger.info("AUDIT %s", entry)


# ---------------------------------------------------------------------------
# Guarda de odometro
# ---------------------------------------------------------------------------

#: DID donde vive el kilometraje en el cluster (segun la base de OBDb).
ODOMETER_DIDS = (0x0001, 0x016B)


def assert_odometer_write_allowed(
    current_km: Optional[int],
    new_km: int,
    *,
    confirmation: str = "",
) -> None:
    """
    Barrera dura antes de escribir un odometro.

    Permite escribir (reemplazo de cluster: hay que fijar el km real del
    vehiculo en el tablero nuevo), pero rechaza bajarlo, que es el acto de
    fraude. Exige ademas confirmacion humana y registra el antes/despues.

    Raises:
        OdometerFraudBlocked: si el valor nuevo es menor al actual.
        SecurityAccessError: si falta la confirmacion.
    """
    if confirmation != "REEMPLAZO DE CLUSTER CONFIRMADO":
        raise SecurityAccessError(
            "Escribir el odometro exige confirmacion humana exacta: "
            "'REEMPLAZO DE CLUSTER CONFIRMADO'. Es una operacion de banco, "
            "no un paso automatico."
        )

    if current_km is not None and new_km < current_km:
        AUDIT_LOG.append({
            "ts": time.strftime("%Y-%m-%d %H:%M:%S"),
            "event": "odometer_write_BLOCKED",
            "current_km": current_km,
            "attempted_km": new_km,
            "reason": "disminuye el kilometraje (fraude)",
        })
        raise OdometerFraudBlocked(
            f"Rechazado: {new_km} km es menor que el actual {current_km} km. "
            f"Bajar el odometro es fraude. Esta herramienta no lo hace."
        )

    AUDIT_LOG.append({
        "ts": time.strftime("%Y-%m-%d %H:%M:%S"),
        "event": "odometer_write_allowed",
        "current_km": current_km,
        "new_km": new_km,
        "reason": "reemplazo de cluster",
    })


def catalog() -> list[dict]:
    """Lo que la herramienta sabe sobre seed-key. Para exponer en la UI/MCP."""
    return [info.to_dict() for info in KNOWN_SEED_KEY_ALGORITHMS.values()]
