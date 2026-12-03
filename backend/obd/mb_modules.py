"""
SOLER OBD2 AI Scanner - Registro de modulos Mercedes (W204)

ADVERTENCIA SOBRE LA PROCEDENCIA DE ESTOS DATOS
-----------------------------------------------
Mercedes-Benz no publica el mapa de direcciones CAN de sus modulos ni los
identificadores de dato.  Esa informacion vive dentro de Xentry/DAS y es
propietaria.  Este archivo NO la contiene y no debe rellenarse copiandola
de software pirateado.

Lo que si contiene:

1. El rango estandar ISO 15765-4 (0x7E0..0x7E7), que es publico y es donde
   responden motor y transmision en practicamente cualquier vehiculo.
2. Un rango de sondeo para descubrir el resto EN TU PROPIO VEHICULO con
   `MercedesUDSClient.discover_modules()`.
3. Un diccionario CONFIRMED_MODULES vacio, para que lo vayas llenando con
   lo que tu W204 realmente conteste.  Eso es ingenieria legitima sobre un
   carro propio, y el resultado es tuyo.

Flujo recomendado:
    1. Resolver primero cualquier falla electrica (voltaje estable).
    2. Motor apagado, llave en posicion 2, bateria sana o cargador puesto.
    3. Correr discover_modules().
    4. Anotar aqui cada direccion que conteste, con la etiqueta que
       confirmes contrastando con un escaner Mercedes o con la reaccion
       del vehiculo.
"""

from __future__ import annotations

from typing import Optional

# ---------------------------------------------------------------------------
# Direcciones estandar (publicas, ISO 15765-4)
# ---------------------------------------------------------------------------

#: Rango OBD-II legislado.  La respuesta es la peticion + 8.
STANDARD_OBD_IDS: list[int] = list(range(0x7E0, 0x7E8))

STANDARD_LABELS: dict[int, str] = {
    0x7E0: "ECU motor (ME 9.7 en M272) - estandar OBD-II",
    0x7E1: "Transmision / segundo modulo powertrain - estandar OBD-II",
}

# ---------------------------------------------------------------------------
# Rango de descubrimiento
# ---------------------------------------------------------------------------
#
# En 11 bits el trafico de diagnostico vive en 0x700-0x7FF.  Sondear todo
# el rango es lento (~256 peticiones) pero es una sola vez por vehiculo.
# Empezar por STANDARD_OBD_IDS, que es rapido y confirma que el transporte
# funciona antes de barrer.

DISCOVERY_RANGE: list[int] = list(range(0x700, 0x800))

#: Lo que usa discover_modules() si no se le pasa otra cosa.
#: Por defecto, solo el rango estandar: seguro, rapido y suficiente para
#: validar que el adaptador sirve para UDS antes de barrer de verdad.
CANDIDATE_REQUEST_IDS: list[int] = STANDARD_OBD_IDS

# ---------------------------------------------------------------------------
# Modulos confirmados en ESTE vehiculo
# ---------------------------------------------------------------------------
#
# Rellenar a mano tras cada sesion de descubrimiento.  Formato:
#
#   0x7E0: ModuleInfo(name="ME 9.7", notes="responde 0x19 02, 0x22 F1 90 da VIN")
#
# No copiar tablas de software de diagnostico propietario.

class ModuleInfo:
    __slots__ = ("name", "notes", "verified_on")

    def __init__(self, name: str, notes: str = "", verified_on: str = "") -> None:
        self.name = name
        self.notes = notes
        self.verified_on = verified_on

    def __repr__(self) -> str:
        return f"ModuleInfo({self.name!r})"


CONFIRMED_MODULES: dict[int, ModuleInfo] = {
    # Vacio a proposito.  Se llena con lo que conteste tu W204.
}


# ---------------------------------------------------------------------------
# DID estandar (publicos, ISO 14229 anexo C)
# ---------------------------------------------------------------------------

STANDARD_DIDS: dict[int, str] = {
    0xF186: "Sesion de diagnostico activa",
    0xF187: "Numero de parte del fabricante",
    0xF188: "Version de software del modulo",
    0xF189: "Version de software (sistema)",
    0xF18A: "Identificador del fabricante",
    0xF18C: "Numero de serie del modulo",
    0xF190: "VIN",
    0xF191: "Numero de hardware del modulo",
    0xF195: "Version de software (suplemento)",
    0xF197: "Nombre del sistema",
}


def describe_module(request_id: int) -> Optional[str]:
    """Etiqueta conocida para una direccion, si existe."""
    confirmed = CONFIRMED_MODULES.get(request_id)
    if confirmed:
        return confirmed.name
    return STANDARD_LABELS.get(request_id)
