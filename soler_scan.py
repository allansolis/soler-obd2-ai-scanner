#!/usr/bin/env python3
"""
SOLER OBD2 AI Scanner - Herramienta de linea de comandos

El punto de entrada que ata todo: con el conector ELM327 pegado al carro,
desde la computadora, lee y diagnostica. Un solo comando.

    python soler_scan.py                      # autodetecta el adaptador y escanea
    python soler_scan.py --port /dev/rfcomm0  # puerto explicito (Bluetooth)
    python soler_scan.py --clear              # ademas, ofrece borrar los codigos
    python soler_scan.py --modules            # sondea los modulos Mercedes (W204)
    python soler_scan.py --json               # salida JSON para la app/el agente

Que hace, en orden:
  1. Conecta al adaptador (USB / Bluetooth / WiFi, autodeteccion).
  2. Lee el voltaje. Si esta bajo, avisa: un diagnostico con el voltaje
     caido no es fiable (es justo la falla del W204 del usuario).
  3. Lee el VIN.
  4. Escanea los codigos: almacenados, pendientes y permanentes, con
     descripcion en espanol y datos congelados.
  5. Toma una instantanea de sensores en vivo.
  6. Con --clear, ofrece borrar los codigos (pide confirmacion; no borra
     solo).
  7. Con --modules, sondea las direcciones Mercedes y mapea los modulos.

Todo es de solo lectura salvo --clear, que pide confirmacion explicita.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys

from backend.obd.connection import OBDConnectionManager
from backend.obd.dtc import DTCReader, CLEAR_CONFIRMATION
from backend.obd.sensors import SensorPriority, SensorReader


# Colores ANSI (se desactivan con --json o si no hay terminal)
class C:
    RESET = "\033[0m"; BOLD = "\033[1m"; DIM = "\033[2m"
    RED = "\033[31m"; GREEN = "\033[32m"; YELLOW = "\033[33m"; CYAN = "\033[36m"


def _c(text: str, color: str, enabled: bool) -> str:
    return f"{color}{text}{C.RESET}" if enabled else text


async def run(args: argparse.Namespace) -> int:
    color = sys.stdout.isatty() and not args.json
    report: dict = {}

    def say(text: str = "") -> None:
        if not args.json:
            print(text)

    # 1. Conexion ------------------------------------------------------------
    say(_c("SOLER OBD2 AI Scanner", C.BOLD + C.CYAN, color))
    say(_c("Conectando al adaptador...", C.DIM, color))
    mgr = OBDConnectionManager()
    status = await mgr.connect(args.port)

    if not mgr.is_connected:
        msg = ("No se pudo conectar al adaptador. Revisar que este pegado al "
               "puerto OBD, que el Bluetooth este emparejado, y que el carro "
               "tenga contacto (llave en posicion 2).")
        if args.json:
            print(json.dumps({"connected": False, "error": msg}))
        else:
            say(_c("  FALLO: " + msg, C.RED, color))
        return 2

    port_used = (status.adapter.port if status.adapter else None) or args.port or "?"
    report["connected"] = True
    report["port"] = port_used
    report["protocol"] = status.protocol
    say(_c(f"  Conectado en {port_used} ({status.protocol or 'auto'})", C.GREEN, color))

    # 2. Voltaje -------------------------------------------------------------
    voltage = await mgr._read_voltage()
    report["voltage"] = voltage
    if voltage is not None:
        if voltage < 11.5:
            say(_c(f"  Voltaje {voltage:.1f} V - BAJO. El diagnostico puede no "
                   f"ser fiable; los modulos se reinician con el voltaje caido.",
                   C.RED, color))
        elif voltage < 12.2:
            say(_c(f"  Voltaje {voltage:.1f} V - justo. Vigilar la bateria.",
                   C.YELLOW, color))
        else:
            say(_c(f"  Voltaje {voltage:.1f} V - OK", C.GREEN, color))

    # 3. VIN -----------------------------------------------------------------
    vin = await mgr.read_vin()
    report["vin"] = vin
    say(_c(f"  VIN: {vin or 'no disponible'}", C.CYAN, color))

    # 4. Codigos -------------------------------------------------------------
    say()
    say(_c("Escaneando codigos de falla...", C.BOLD, color))
    dtc_reader = DTCReader(mgr)
    scan = await dtc_reader.full_scan()
    report["dtcs"] = DTCReader.scan_result_to_dict(scan)

    all_dtcs = list(scan.stored) + list(scan.pending) + list(scan.permanent)
    if not all_dtcs:
        say(_c("  Sin codigos de falla. La computadora no reporta errores.",
               C.GREEN, color))
    else:
        say(_c(f"  {len(all_dtcs)} codigo(s) encontrado(s):", C.YELLOW, color))
        for rec in all_dtcs:
            sev_color = {"critical": C.RED, "high": C.RED,
                         "medium": C.YELLOW}.get(
                getattr(rec.severity, "value", ""), C.RESET)
            say(f"    {_c(rec.code, C.BOLD + sev_color, color)}  "
                f"{rec.description_es or rec.description_en}")
            if rec.freeze_frame:
                datos = ", ".join(f"{k}={v}" for k, v in
                                  list(rec.freeze_frame.items())[:4])
                say(_c(f"        datos del momento: {datos}", C.DIM, color))

    # 5. Sensores en vivo ----------------------------------------------------
    say()
    say(_c("Leyendo sensores en vivo...", C.BOLD, color))
    sensors = SensorReader(mgr)
    snap = await sensors.read_group(SensorPriority.CRITICAL)
    report["sensors"] = SensorReader.snapshot_to_dict(snap)
    for reading in snap.readings[:8]:
        val = getattr(reading, "value", None)
        unit = getattr(reading, "unit", "") or ""
        say(f"    {reading.name:24} {val} {unit}")

    # 6. Borrado opcional ----------------------------------------------------
    if args.clear and all_dtcs:
        say()
        if args.json:
            # en modo JSON no se pide confirmacion interactiva: hay que pasarla
            confirmed = args.confirm == CLEAR_CONFIRMATION
        else:
            say(_c("Borrar los codigos reinicia los monitores de emisiones "
                   "(reprueba la RTV hasta completar ciclos) y pierde la "
                   "evidencia. No arregla la causa.", C.YELLOW, color))
            resp = input(f"  Para borrar, escriba exactamente "
                         f"'{CLEAR_CONFIRMATION}': ")
            confirmed = resp.strip() == CLEAR_CONFIRMATION
        cleared = await dtc_reader.clear_dtcs(
            confirmation=CLEAR_CONFIRMATION if confirmed else "")
        report["cleared"] = cleared
        say(_c("  Codigos borrados." if cleared else
               "  No se borraron (sin confirmacion o voltaje bajo).",
               C.GREEN if cleared else C.YELLOW, color))

    # 7. Modulos Mercedes ----------------------------------------------------
    if args.modules:
        say()
        say(_c("Sondeando modulos Mercedes (puede tardar)...", C.BOLD, color))
        await mgr.disconnect()
        from backend.obd.elm327_transport import ELM327Transport, UnsafeOperation
        from backend.obd.discovery import MercedesModuleScanner
        transport = ELM327Transport(port=port_used)
        try:
            await transport.open()
            scanner = MercedesModuleScanner(transport)
            profiles = await scanner.scan()
            report["modules"] = [p.to_dict() for p in profiles]
            for p in profiles:
                say(f"    {_c(f'0x{p.request_id:03X}', C.CYAN, color)}  {p.best_name}")
        except UnsafeOperation as exc:
            say(_c(f"  Sondeo abortado: {exc}", C.YELLOW, color))
            report["modules_error"] = str(exc)
        finally:
            await transport.close()
    else:
        await mgr.disconnect()

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2, default=str))
    else:
        say()
        say(_c("Listo.", C.GREEN + C.BOLD, color))
    return 0


def main() -> int:
    p = argparse.ArgumentParser(
        description="Lee y diagnostica el carro con el conector ELM327.")
    p.add_argument("--port", help="Puerto del adaptador (autodetecta si se omite)")
    p.add_argument("--clear", action="store_true",
                   help="Ofrecer borrar los codigos (pide confirmacion)")
    p.add_argument("--confirm", default="",
                   help=f"En modo --json, la frase '{CLEAR_CONFIRMATION}' para borrar")
    p.add_argument("--modules", action="store_true",
                   help="Sondear los modulos Mercedes (W204)")
    p.add_argument("--json", action="store_true", help="Salida JSON")
    args = p.parse_args()
    try:
        return asyncio.run(run(args))
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
