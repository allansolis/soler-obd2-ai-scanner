"""
Prueba del camino WiFi (socket://host:port) contra el emulador real.

Un ELM327 WiFi expone un socket TCP; python-OBD lo soporta nativo via
pyserial (serial_for_url "socket://..."), asi que la conexion WiFi no toca el
core: solo se pasa la URL. Aqui se levanta el puente emulador<->TCP y se
conecta el stack real por socket://, verificando protocolo, sensores y DTCs.

    python3.13 tests/test_wifi.py
"""
import sys, os, asyncio, subprocess, time, socket
from pathlib import Path

ROOT = "/home/user/allansolis/soler-obd2-ai-scanner"
sys.path.insert(0, ROOT)

from backend.obd.connection import OBDConnectionManager
from backend.obd.dtc import DTCReader
from backend.obd.sensors import SensorReader, SensorPriority

ok = fail = 0
def check(label, cond, got=None):
    global ok, fail
    if cond: ok += 1; print(f"  ok   {label}")
    else: fail += 1; print(f"  FALLA {label}" + (f" (obtenido={got!r})" if got is not None else ""))


def _free_port() -> int:
    s = socket.socket(); s.bind(("127.0.0.1", 0)); p = s.getsockname()[1]; s.close()
    return p


async def main():
    port = _free_port()
    bridge = subprocess.Popen(
        [sys.executable, str(Path(ROOT) / "tests" / "elm_tcp_bridge.py"), str(port)],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    # esperar BRIDGE_READY
    ready = False
    for _ in range(50):
        line = bridge.stdout.readline()
        if "BRIDGE_READY" in line:
            ready = True; break
        if bridge.poll() is not None:
            break
    check("puente emulador<->TCP listo", ready)
    if not ready:
        bridge.terminate(); print(f"\n{ok} pasaron, {fail} fallaron"); return 1

    try:
        url = f"socket://127.0.0.1:{port}"
        print(f"1. Conexion WiFi simulada: {url}")
        mgr = OBDConnectionManager()
        await mgr.connect(url)
        check("conecta por socket://", mgr.is_connected)
        check("detecta protocolo CAN", "CAN" in (mgr.status.protocol or ""), mgr.status.protocol)

        print("2. Sensores en vivo")
        snap = await SensorReader(mgr).read_group(SensorPriority.CRITICAL)
        rpm = next((r for r in snap.readings if "RPM" in r.name.upper()), None)
        check("lee RPM", rpm is not None and isinstance(rpm.value, (int, float)), rpm)

        print("3. Escaneo de codigos")
        scan = await DTCReader(mgr).full_scan()
        check("full_scan corre sin excepcion", scan is not None)

        await mgr.disconnect()
        check("cierre limpio", not mgr.is_connected)
    finally:
        bridge.terminate()
        try: bridge.wait(timeout=3)
        except Exception: pass
        try: os.remove(os.path.join(ROOT, "elm.log"))
        except Exception: pass

    print(f"\n{ok} pasaron, {fail} fallaron")
    return 1 if fail else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
