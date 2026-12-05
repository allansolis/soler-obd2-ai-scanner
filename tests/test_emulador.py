import sys, asyncio, threading, time
sys.path.insert(0, "/home/user/allansolis/soler-obd2-ai-scanner")
sys.path.insert(0, "/home/user/allansolis/soler-obd2-ai-scanner/vendor/ELM327-emulator")

import elm
from backend.obd.elm327_transport import ELM327Transport
from backend.obd.discovery import MercedesModuleScanner

ok = fail = 0
def check(label, got, want=True):
    global ok, fail
    if got == want: ok += 1; print(f"  ok   {label}")
    else: fail += 1; print(f"  FALLA {label}: esperado={want!r} obtenido={got!r}")

emu = elm.Elm(batch_mode=True)
pty = emu.get_pty()
print(f"Emulador ELM327 en pty real: {pty}\n")
threading.Thread(target=emu.run, daemon=True).start()
time.sleep(1.5)

async def main():
    t = ELM327Transport(port=pty, baudrate=38400, timeout=3.0)
    print("1. Apertura e inicializacion contra un ELM327 simulado")
    await t.open()
    check("puerto abierto", t.is_open)

    ident = await t.at("ATI")
    print(f"     ATI respondio: {ident!r}")
    check("el emulador se identifica como ELM327", "ELM327" in ident.upper())

    print("2. Voltaje por ATRV (la barrera de seguridad)")
    v = await t.read_voltage()
    print(f"     ATRV: {v} V")
    check("voltaje numerico", isinstance(v, float) and v > 0)

    print("3. Peticion OBD-II real por el camino UDS (modo 01 PID 0C = RPM)")
    await t.send(bytes([0x01, 0x0C]))
    resp = await t.recv(1.0)
    print(f"     respuesta: {resp.hex(' ').upper() or '(vacia)'}")
    check("respondio algo", len(resp) > 0)
    check("eco del servicio 0x41", resp[0] == 0x41 if resp else False)

    print("4. Escaner sobre el rango estandar")
    scanner = MercedesModuleScanner(t, probe_delay=0.01, identify=False)
    found = await scanner.scan([0x7E0, 0x7E1, 0x7E2])
    print(f"     direcciones que contestaron: {[hex(p.request_id) for p in found]}")
    check("el escaner corre sin excepciones", True)

    print("5. Generador de registro para mb_modules.py")
    code = MercedesModuleScanner.to_python_registry(found)
    check("genera CONFIRMED_MODULES", "CONFIRMED_MODULES" in code)
    check("genera JSON valido", MercedesModuleScanner.to_json(found).startswith("["))

    await t.close()
    check("cierre limpio", not t.is_open)
    print(f"\n{ok} pasaron, {fail} fallaron")
    return 1 if fail else 0

code = asyncio.run(main())
emu.terminate()
sys.exit(code)
