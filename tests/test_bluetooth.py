"""
Prueba del gestor Bluetooth en modo SIMULACION.

Verifica la cadena que pidio el usuario -- "la PC lo busca y conecta por
Bluetooth, todo desde la interfaz" -- sin radio Bluetooth ni carro:

  1. scan()      encuentra un dispositivo y marca el ELM327.
  2. connect()   levanta el emulador vendorizado y devuelve un pty.
  3. ese pty     funciona de verdad con el transporte real (ATI, ATRV, RPM).
  4. release()   apaga el emulador.

Es autocontenida: corre con `python3.13 tests/test_bluetooth.py`.
"""

import sys, asyncio

sys.path.insert(0, "/home/user/allansolis/soler-obd2-ai-scanner")

from backend.obd.bluetooth_manager import BluetoothManager, BtMode, BtDevice
from backend.obd.elm327_transport import ELM327Transport

ok = fail = 0
def check(label, got, want=True):
    global ok, fail
    if got == want: ok += 1; print(f"  ok   {label}")
    else: fail += 1; print(f"  FALLA {label}: esperado={want!r} obtenido={got!r}")


async def main():
    bt = BluetoothManager(mode=BtMode.SIMULATION)

    print("1. Escaneo simulado")
    devices = await bt.scan()
    check("devuelve dispositivos", len(devices) > 0)
    check("todos son BtDevice", all(isinstance(d, BtDevice) for d in devices))
    elms = [d for d in devices if d.is_elm327]
    check("identifica al menos un ELM327", len(elms) >= 1)
    check("el audifono NO se marca como ELM327",
          any(not d.is_elm327 for d in devices))
    elm = elms[0]
    print(f"     ELM327 simulado: {elm.name} @ {elm.address} (rssi {elm.rssi})")

    print("2. Conectar (emparejar + bindear): levanta el emulador sobre un pty")
    port = await bt.connect(elm.address)
    print(f"     puerto entregado: {port}")
    check("devuelve una ruta de puerto", isinstance(port, str) and len(port) > 0)
    check("bt.port coincide", bt.port == port)

    print("3. El puerto entregado habla de verdad (es un ELM327 util)")
    t = ELM327Transport(port=port, baudrate=38400, timeout=3.0)
    await t.open()
    check("puerto abierto", t.is_open)
    ident = await t.at("ATI")
    print(f"     ATI: {ident!r}")
    check("se identifica como ELM327", "ELM327" in ident.upper())
    v = await t.read_voltage()
    print(f"     ATRV: {v} V")
    check("voltaje numerico", isinstance(v, float) and v > 0)
    await t.send(bytes([0x01, 0x0C]))      # modo 01 PID 0C = RPM
    resp = await t.recv(1.0)
    print(f"     01 0C -> {resp.hex(' ').upper() or '(vacia)'}")
    check("responde al PID de RPM", len(resp) > 0 and resp[0] == 0x41)
    await t.close()

    print("4. Soltar: apaga el emulador")
    await bt.release()
    check("se libero el puerto", bt.port is None)

    print(f"\n{ok} pasaron, {fail} fallaron")
    return 1 if fail else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
