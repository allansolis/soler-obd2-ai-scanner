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
    if request_id in STANDARD_LABELS:
        return STANDARD_LABELS[request_id]
    return known_module_label(request_id)


# ---------------------------------------------------------------------------
# Mapa de direcciones de generaciones anteriores (fuente publica, MIT)
# ---------------------------------------------------------------------------
#
# Direcciones de diagnostico Mercedes extraidas de bases CAN publicas.
#
# Fuente: rnd-ash/W203-canbus (licencia MIT), carpeta DAT_TRANSLATOR/DECODED,
# obtenidas a su vez de archivos .dat de XS Monitor para W203/W209, W211/W219
# y Sprinter 906.
#
# IMPORTANTE: estas direcciones son de las generaciones ANTERIORES al W204.
# Mercedes mantiene la convencion entre generaciones, por lo que sirven como
# candidatas de alta probabilidad, pero CADA UNA debe confirmarse sondeando
# el vehiculo propio antes de darla por buena.
#
# Patron observado en CAN-B: respuesta = peticion + 0x60.

#: (chasis, modulo, id_peticion, id_respuesta, bus)
KNOWN_DIAGNOSTIC_IDS: list[tuple[str, str, int | None, int | None, str]] = [
    ("W203/W209", "MS", 0x529, 0x720, "CAN-C"),
    ("W203/W209", "ICANI", None, 0x5BB, "CAN-B"),
    ("W203/W209", "WSS", 0x706, None, "CAN-B"),
    ("W203/W209", "BS", None, 0x722, "CAN-C"),
    ("W203/W209", "GS", None, 0x723, "CAN-C"),
    ("W203/W209", "EWM", None, 0x724, "CAN-C"),
    ("W203/W209", "EZS", 0x760, None, "CAN-B"),
    ("W203/W209", "SAM_V", 0x762, None, "CAN-B"),
    ("W203/W209", "SAM_H", 0x763, None, "CAN-B"),
    ("W203/W209", "OBF", 0x765, None, "CAN-B"),
    ("W203/W209", "MSS", 0x766, None, "CAN-B"),
    ("W203/W209", "DBE", 0x767, None, "CAN-B"),
    ("W203/W209", "TVL", 0x768, None, "CAN-B"),
    ("W203/W209", "THL", 0x769, None, "CAN-B"),
    ("W203/W209", "TVR", 0x76A, None, "CAN-B"),
    ("W203/W209", "THR", 0x76B, None, "CAN-B"),
    ("W203/W209", "SF", 0x76C, 0x7CC, "CAN-B"),
    ("W203/W209", "SB", 0x76D, 0x7CD, "CAN-B"),
    ("W203/W209", "AAG", 0x770, 0x7D0, "CAN-B"),
    ("W203/W209", "KLA", 0x771, None, "CAN-B"),
    ("W203/W209", "PTS", 0x773, None, "CAN-B"),
    ("W203/W209", "KOMBI", 0x774, None, "CAN-B"),
    ("W203/W209", "MRM", 0x775, 0x7D5, "CAN-B"),
    ("W203/W209", "AGW", 0x776, 0x7D6, "CAN-B"),
    ("W203/W209", "HFS", 0x777, 0x7D7, "CAN-B"),
    ("W203/W209", "TPM", 0x778, None, "CAN-B"),
    ("W203/W209", "STH", 0x779, None, "CAN-B"),
    ("W203/W209", "ARMADA", 0x77C, None, "CAN-B"),
    ("W203/W209", "UBF", 0x77D, None, "CAN-B"),
    ("W211/W219", "DTR", 0x520, 0x5A0, "CAN-C"),
    ("W211/W219", "MS", 0x529, 0x720, "CAN-C"),
    ("W211/W219", "SD", 0x538, None, "CAN-B"),
    ("W211/W219", "RDU", 0x61D, None, "CAN-C"),
    ("W211/W219", "RWT", 0x700, 0x7E0, "CAN-B"),
    ("W211/W219", "ALB", 0x701, 0x7E1, "CAN-B"),
    ("W211/W219", "WSS", 0x706, 0x7E6, "CAN-B"),
    ("W211/W219", "BS", None, 0x722, "CAN-C"),
    ("W211/W219", "GS", None, 0x723, "CAN-C"),
    ("W211/W219", "EWM", None, 0x724, "CAN-C"),
    ("W211/W219", "ART", None, 0x727, "CAN-C"),
    ("W211/W219", "CAS", None, 0x72B, "CAN-C"),
    ("W211/W219", "LWR", None, 0x730, "CAN-C"),
    ("W211/W219", "EHB", None, 0x733, "CAN-C"),
    ("W211/W219", "EZS", 0x760, 0x7C0, "CAN-B"),
    ("W211/W219", "SAM_B", 0x761, 0x7C1, "CAN-B"),
    ("W211/W219", "SAM_V", 0x762, 0x7C2, "CAN-B"),
    ("W211/W219", "SAM_H", 0x763, 0x7C3, "CAN-B"),
    ("W211/W219", "ZGW", 0x764, None, "CAN-B"),
    ("W211/W219", "OBF", 0x765, 0x7C5, "CAN-B"),
    ("W211/W219", "MSS", 0x766, 0x7C6, "CAN-B"),
    ("W211/W219", "DBE", 0x767, 0x7C7, "CAN-B"),
    ("W211/W219", "TVL", 0x768, 0x7C8, "CAN-B"),
    ("W211/W219", "THL", 0x769, 0x7C9, "CAN-B"),
    ("W211/W219", "TVR", 0x76A, 0x7CA, "CAN-B"),
    ("W211/W219", "THR", 0x76B, 0x7CB, "CAN-B"),
    ("W211/W219", "SF", 0x76C, 0x7CC, "CAN-B"),
    ("W211/W219", "SB", 0x76D, 0x7CD, "CAN-B"),
    ("W211/W219", "PFDS", 0x76E, 0x7CE, "CAN-B"),
    ("W211/W219", "LRK", 0x76F, 0x7CF, "CAN-B"),
    ("W211/W219", "AAG", 0x770, 0x7D0, "CAN-B"),
    ("W211/W219", "KLA", 0x771, 0x7D1, "CAN-B"),
    ("W211/W219", "BSG", 0x772, 0x7D2, "CAN-B"),
    ("W211/W219", "PTS", 0x773, 0x7D3, "CAN-B"),
    ("W211/W219", "KOMBI", 0x774, 0x7D4, "CAN-B"),
    ("W211/W219", "MRM", 0x775, 0x729, "CAN-C"),
    ("W211/W219", "AGW", 0x776, 0x7D6, "CAN-B"),
    ("W211/W219", "HFS", 0x777, 0x7D7, "CAN-B"),
    ("W211/W219", "RDK", 0x778, 0x7D8, "CAN-B"),
    ("W211/W219", "STH", 0x779, 0x7D9, "CAN-B"),
    ("W211/W219", "SHZ", 0x77B, 0x7DB, "CAN-B"),
    ("W211/W219", "ARMADA", 0x77C, 0x7DC, "CAN-B"),
    ("W211/W219", "UBF", 0x77D, 0x7DD, "CAN-B"),
    ("W211/W219", "FDSVL", 0x77E, 0x7DE, "CAN-B"),
    ("W211/W219", "FDSVR", 0x77F, 0x7DF, "CAN-B"),
]

#: Nombre legible por codigo de modulo.
MODULE_NAMES: dict[str, str] = {
    "AAG": "Enganche de remolque",
    "AGW": "Pasarela de audio",
    "ALB": "Regulacion de luces",
    "ARMADA": "Modulo ARMADA",
    "ART": "Control de crucero por radar",
    "BS": "Frenos / ESP",
    "BSG": "Modulo de carroceria",
    "DBE": "Mando de techo",
    "EWM": "Selector de marchas",
    "EZS": "Cerradura de encendido electronica (EIS/EZS)",
    "FDSVL": "Sensor dinamico izq",
    "FDSVR": "Sensor dinamico der",
    "GS": "Transmision",
    "GW": "Pasarela central",
    "HFS": "Manos libres",
    "ICANI": "Interfaz CAN",
    "KLA": "Climatizacion",
    "KOMBI": "Cuadro de instrumentos",
    "LRK": "Control de suspension",
    "MRM": "Modulo de techo",
    "MS": "ECU de motor",
    "MSS": "Asiento con memoria",
    "OBF": "Panel superior de mandos",
    "PFDS": "Sensor dinamico",
    "PTS": "Sensores de parqueo",
    "RDK": "Presion de llantas",
    "RWT": "Sensor de lluvia",
    "SAM_B": "SAM (variante B)",
    "SAM_H": "SAM trasero",
    "SAM_V": "SAM delantero",
    "SB": "Asiento trasero",
    "SF": "Asiento delantero",
    "SHZ": "Calefaccion de asientos",
    "STH": "Calefaccion estacionaria",
    "THL": "Puerta trasera izquierda",
    "THR": "Puerta trasera derecha",
    "TPM": "Presion de llantas",
    "TVL": "Puerta delantera izquierda",
    "TVR": "Puerta delantera derecha",
    "UBF": "Panel inferior",
}


#: Candidatas ordenadas por probabilidad para sondear un W204:
#: primero el rango OBD-II legislado, luego las direcciones de peticion
#: conocidas de W203/W209 y W211/W219.
SMART_CANDIDATES: list[int] = STANDARD_OBD_IDS + sorted(
    {rq for _, _, rq, _, _ in KNOWN_DIAGNOSTIC_IDS if rq is not None}
    | {rs - 0x60 for _, _, rq, rs, _ in KNOWN_DIAGNOSTIC_IDS
        if rs is not None and rq is None and 0x7C0 <= rs <= 0x7DF}
)


def known_module_label(request_id: int) -> str | None:
    """Nombre del modulo que uso esa direccion en generaciones anteriores."""
    for chassis, mod, rq, rs, bus in KNOWN_DIAGNOSTIC_IDS:
        if rq == request_id:
            name = MODULE_NAMES.get(mod, mod)
            return f"{name} [{mod}, {bus}, visto en {chassis}]"
    return None
#: DID especificos del C-Class leidos por servicio UDS 0x22.
#:
#: Fuente: OBDb/Mercedes-Benz-C-Class, licencia CC BY-SA 4.0.
#: Su generations.yaml cubre el W204 2008-2014 (C300/C350, M272, 7G-Tronic).
#: Atribucion obligatoria y obras derivadas bajo la misma licencia.
#:
#: Formato: (cabecera, did, nombre, unidad)
CCLASS_DIDS: list[tuple[int, int, str, str]] = [
    (0x60A, 0x0001, "Odometer", "kilometers"),
    (0x7E0, 0x0163, "Boost air temperature", "celsius"),
    (0x7E0, 0x0163, "Boost pressure", "unknown"),
    (0x7E0, 0x0168, "Exhaust back pressure", "unknown"),
    (0x7E0, 0x0168, "Diesel particulate filter differential pressure", "unknown"),
    (0x7E0, 0x016B, "Odometer", "kilometers"),
    (0x7E0, 0x016F, "Fuel temperature", "celsius"),
    (0x7E0, 0x2017, "Radiator temperature", "fahrenheit"),
    (0x7E0, 0x2030, "Fuel tank level", "liters"),
    (0x7E0, 0x2071, "Fuel rail pressure", "kilopascal"),
    (0x7E0, 0x2095, "Engine oil temperature", "fahrenheit"),
    (0x7E1, 0x0030, "Torque converter slip", "rpm"),
    (0x7E1, 0x0030, "Current gear", "scalar"),
    (0x7E1, 0x0030, "Transmission fluid temperature, variant 1", "fahrenheit"),
    (0x7E1, 0x0034, "Transmission fluid temperature, variant 3", "celsius"),
    (0x7E1, 0x0230, "Transmission fluid temperature, variant 2", "fahrenheit"),
    (0x7E1, 0x0234, "Transmission fluid temperature, variant 4", "celsius"),
    (0x7E2, 0x2001, "Front left wheel speed", "kilometersPerHour"),
    (0x7E2, 0x2001, "Front right wheel speed", "kilometersPerHour"),
    (0x7E2, 0x2001, "Rear left wheel speed", "kilometersPerHour"),
    (0x7E2, 0x2001, "Rear right wheel speed", "kilometersPerHour"),
    (0x7E2, 0x2002, "Longitudinal acceleration", "gravity"),
    (0x7E2, 0x2002, "Lateral acceleration", "gravity"),
    (0x7E2, 0x2002, "Yaw rate", "radians"),
    (0x7E2, 0x2002, "Steering wheel angle", "degrees"),
    (0x7E2, 0x2002, "Master brake cylinder pressure", "bars"),
    (0x7E2, 0x2002, "Brake booster vacuum pressure", "bars"),
]
