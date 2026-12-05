#!/usr/bin/env python3
"""
SOLER OBD2 AI Scanner - Banco de pruebas consolidado

Corre todas las pruebas de los modulos nuevos con un solo comando y reporta
un resumen. Cada prueba es autocontenida (usa un ELM327 simulado o el
emulador vendorizado), asi que esto no necesita un carro.

    python tests/run_all.py

Salida: una linea por modulo (OK/FALLA) y un veredicto final. Codigo de
salida 0 si todo pasa, 1 si algo falla -- apto para CI.
"""

from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path

TESTS = [
    ("UDSDriver sobre ELM327", "test_integracion.py"),
    ("Emulador ELM327 real", "test_emulador.py"),
    ("Decodificador ODX", "test_odx.py"),
    ("Offset Mercedes +0x60", "test_offset.py"),
    ("Backup / restore de ECU", "test_ecu_backup.py"),
    ("Reinicio y reset adaptaciones", "test_reset.py"),
    ("Aceleracion + anomalias", "test_optimization.py"),
    ("Diseno inverso", "test_inverse_design.py"),
    ("Estimaciones y probabilidad", "test_estimation.py"),
    ("RE de protocolo del bus", "test_protocol_re.py"),
    ("Framework de protocolos", "test_protocols.py"),
    ("Gestor Bluetooth (simulacion)", "test_bluetooth.py"),
    ("API conexion end-to-end", "test_api_connect.py"),
    ("Conexion WiFi (socket TCP)", "test_wifi.py"),
    ("Simulacion multi-auto (ciclo)", "test_multicar.py"),
    ("Inteligencia de diagnostico", "test_diagnostics_ai.py"),
    ("Historial de escaneos", "test_scan_history.py"),
]


def main() -> int:
    here = Path(__file__).parent
    python = sys.executable
    results = []
    print("=" * 60)
    print("BANCO DE PRUEBAS - SOLER OBD2 AI Scanner")
    print("=" * 60)

    for label, filename in TESTS:
        path = here / filename
        if not path.is_file():
            results.append((label, "FALTA", 0.0))
            print(f"  ?   {label:38} (no existe {filename})")
            continue
        t0 = time.perf_counter()
        proc = subprocess.run([python, str(path)], capture_output=True, text=True)
        dt = time.perf_counter() - t0
        # ultima linea con "pasaron" trae el conteo
        summary = next((l for l in reversed(proc.stdout.splitlines())
                        if "pasaron" in l), "")
        status = "OK" if proc.returncode == 0 else "FALLA"
        results.append((label, status, dt))
        mark = " OK " if status == "OK" else "FALL"
        print(f"  {mark} {label:38} {summary.strip():18} {dt:.1f}s")
        if status == "FALLA":
            # mostrar las lineas de falla para diagnostico
            for line in proc.stdout.splitlines():
                if "FALLA" in line:
                    print(f"         {line.strip()}")

    print("=" * 60)
    passed = sum(1 for _, s, _ in results if s == "OK")
    total = len(results)
    print(f"RESULTADO: {passed}/{total} modulos en verde")
    print("=" * 60)
    return 0 if passed == total else 1


if __name__ == "__main__":
    raise SystemExit(main())
