"""
SOLER OBD2 AI Scanner - Protocolos concretos

Protocolos de diagnostico estructurados sobre el framework de protocols.py.
Cada uno es una secuencia de pasos con criterio de pase/fallo. Los de lectura
son seguros; los que escriben llevan el flag writes y pasan por las barreras.

Incluidos:
  * electrical_health   - voltaje y comunicacion (lo primero, siempre)
  * sensor_test         - lee los sensores clave y verifica rango plausible
  * module_test         - sondea los modulos y confirma que respondan
  * ignition_check      - estado de encendido / terminales (KL15)
  * abs_test            - lee el modulo de ABS/ESP
  * transmission_test   - lee el modulo de transmision (7G-Tronic)
  * clear_faults        - corrige: borra codigos (escribe; exige backup)
"""

from __future__ import annotations

from backend.obd.protocols import Protocol, Step, Outcome, ProtocolContext


# ---------------------------------------------------------------------------
# Pasos reutilizables
# ---------------------------------------------------------------------------

async def _check_voltage(ctx: ProtocolContext) -> tuple:
    v = ctx.shared.get("voltage")
    if v is None and ctx.manager is not None:
        v = await ctx.manager._read_voltage()
        ctx.shared["voltage"] = v
    if v is None:
        return (Outcome.WARN, "no se pudo leer el voltaje", {})
    if v < 11.5:
        return (Outcome.FAIL, f"voltaje {v:.1f} V muy bajo: los modulos se "
                "reinician, el diagnostico no es fiable", {"voltage": v})
    if v < 12.2:
        return (Outcome.WARN, f"voltaje {v:.1f} V justo", {"voltage": v})
    return (Outcome.PASS, f"voltaje {v:.1f} V OK", {"voltage": v})


async def _check_comms(ctx: ProtocolContext) -> tuple:
    if ctx.manager is not None and ctx.manager.is_connected:
        return (Outcome.PASS, "comunicacion con la ECU establecida", {})
    return (Outcome.FAIL, "sin comunicacion con la ECU", {})


def _sensor_step(name: str, pid: str, lo: float, hi: float) -> Step:
    async def action(ctx: ProtocolContext) -> tuple:
        if ctx.manager is None:
            return (Outcome.SKIP, "sin manager", {})
        from backend.obd.sensors import SensorReader
        reading = await SensorReader(ctx.manager).read_pid(pid)
        if reading is None:
            return (Outcome.WARN, f"{name}: sin respuesta (PID no soportado?)", {})
        val = getattr(reading, "value", None)
        try:
            num = float(val)
        except (TypeError, ValueError):
            return (Outcome.WARN, f"{name}: valor no numerico ({val})", {})
        if lo <= num <= hi:
            return (Outcome.PASS, f"{name}: {num} en rango", {name: num})
        return (Outcome.FAIL, f"{name}: {num} fuera de rango [{lo}, {hi}]",
                {name: num})
    return Step(f"Sensor: {name}", action)


# ---------------------------------------------------------------------------
# Protocolos
# ---------------------------------------------------------------------------

def electrical_health() -> Protocol:
    """Lo primero siempre: sin energia estable, nada de lo demas es fiable."""
    return Protocol(
        "Salud electrica", "Confirmar voltaje y comunicacion antes de todo",
        [
            Step("Voltaje de bateria", _check_voltage, critical=True),
            Step("Comunicacion ECU", _check_comms, critical=True),
        ])


def sensor_test() -> Protocol:
    """Lee los sensores clave y verifica que esten en rango plausible."""
    return Protocol(
        "Prueba de sensores", "Leer sensores clave y verificar rango",
        [
            _sensor_step("RPM", "RPM", 0, 7000),
            _sensor_step("Temp refrigerante", "COOLANT_TEMP", -40, 130),
            _sensor_step("Carga motor", "ENGINE_LOAD", 0, 100),
            _sensor_step("Posicion acelerador", "THROTTLE_POS", 0, 100),
            _sensor_step("Presion admision", "INTAKE_PRESSURE", 0, 255),
        ])


def module_test(candidates=None) -> Protocol:
    """Sondea los modulos y confirma que respondan."""
    async def probe(ctx: ProtocolContext) -> tuple:
        if ctx.transport is None:
            return (Outcome.SKIP, "sin transporte UDS", {})
        from backend.obd.discovery import MercedesModuleScanner
        scanner = MercedesModuleScanner(ctx.transport)
        profiles = await scanner.scan(candidates)
        found = [p.best_name for p in profiles]
        ctx.shared["modules"] = [p.to_dict() for p in profiles]
        if not profiles:
            return (Outcome.WARN, "ningun modulo respondio al sondeo", {})
        return (Outcome.PASS, f"{len(profiles)} modulo(s): {', '.join(found[:5])}",
                {"count": len(profiles)})
    return Protocol("Prueba de modulos", "Confirmar que los modulos responden",
                    [Step("Sondeo de modulos", probe)])


def ignition_check() -> Protocol:
    """Estado de encendido: lee si el motor gira y el voltaje se sostiene."""
    async def check_running(ctx: ProtocolContext) -> tuple:
        if ctx.manager is None:
            return (Outcome.SKIP, "sin manager", {})
        from backend.obd.sensors import SensorReader
        rpm = await SensorReader(ctx.manager).read_pid("RPM")
        val = getattr(rpm, "value", None) if rpm else None
        try:
            num = float(val)
        except (TypeError, ValueError):
            num = 0.0
        if num > 400:
            return (Outcome.PASS, f"motor en marcha ({num:.0f} rpm)", {"rpm": num})
        return (Outcome.WARN, f"motor no gira o ralenti bajo ({num:.0f} rpm)",
                {"rpm": num})
    return Protocol("Verificacion de ignicion", "Estado de encendido del motor",
                    [Step("Voltaje", _check_voltage, critical=True),
                     Step("Motor en marcha", check_running)])


def _module_read_protocol(name: str, module_id: int, label: str) -> Protocol:
    """Patron para probar un modulo propietario por UDS (ABS, transmision...)."""
    async def read_module(ctx: ProtocolContext) -> tuple:
        if ctx.transport is None:
            return (Outcome.SKIP, "sin transporte UDS", {})
        await ctx.transport.set_ids(module_id)
        await ctx.transport.send(bytes([0x3E, 0x00]))   # TesterPresent, benigno
        resp = await ctx.transport.recv(1.0)
        if resp:
            return (Outcome.PASS, f"{label} (0x{module_id:03X}) responde", {})
        return (Outcome.WARN, f"{label} (0x{module_id:03X}) no respondio", {})
    return Protocol(name, f"Leer el modulo {label}",
                    [Step(f"Comunicacion {label}", read_module)])


def abs_test() -> Protocol:
    """Modulo de frenos/ESP del W204 (direccion observada 0x722 en CAN-C)."""
    return _module_read_protocol("Prueba de ABS/ESP", 0x722, "Frenos/ESP")


def transmission_test() -> Protocol:
    """Modulo de transmision 7G-Tronic (direccion observada 0x724)."""
    return _module_read_protocol("Prueba de transmision", 0x724, "Transmision")


def clear_faults() -> Protocol:
    """
    CORRIGE: borra los codigos. Escribe al carro, asi que el paso lleva
    writes=True; el runner lo omite si no hay backup verificado del modulo.
    """
    async def do_clear(ctx: ProtocolContext) -> tuple:
        if ctx.manager is None:
            return (Outcome.SKIP, "sin manager", {})
        from backend.obd.dtc import DTCReader, CLEAR_CONFIRMATION
        confirmation = ctx.confirmation_for("clear_dtcs")
        cleared = await DTCReader(ctx.manager).clear_dtcs(confirmation=confirmation)
        if cleared:
            return (Outcome.PASS, "codigos borrados; monitores reiniciados", {})
        return (Outcome.WARN,
                "no se borraron (falta confirmacion exacta o voltaje bajo)", {})
    return Protocol("Correccion: borrar codigos", "Limpiar DTCs tras reparar",
                    [Step("Borrar codigos", do_clear, writes=True)])


# Catalogo para la UI / el agente
CATALOG = {
    "electrical_health": electrical_health,
    "sensor_test": sensor_test,
    "module_test": module_test,
    "ignition_check": ignition_check,
    "abs_test": abs_test,
    "transmission_test": transmission_test,
    "clear_faults": clear_faults,
}
