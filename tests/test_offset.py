import sys, asyncio
sys.path.insert(0, "/home/user/allansolis/soler-obd2-ai-scanner")

class FakeSerial:
    """ELM327 falso con un modulo al estilo Mercedes: 0x762 contesta en 0x7C2."""
    def __init__(self, *a, **k):
        self.is_open = True; self._out = bytearray(); self.header = None; self.mask = "7FF"
    def write(self, data):
        cmd = data.decode().strip().upper()
        if cmd.startswith("ATSH"): self.header = cmd[4:]; body = "OK"
        elif cmd.startswith("ATCM"): self.mask = cmd[4:]; body = "OK"
        elif cmd.startswith("ATCRA"): body = "OK"
        elif cmd.startswith("AT"): body = "13.8V" if cmd == "ATRV" else "OK"
        elif self.header == "762" and cmd == "3E 00":
            # El SAM delantero contesta en 0x7C2, NO en 0x76A
            body = "7C2 02 7E 00" if self.mask == "000" else ""   # filtrado si no es promiscuo
        else: body = "NO DATA"
        self._out += ((body or "NO DATA") + "\r\r>").encode()
    def read(self, n=1):
        if not self._out: return b""
        c, self._out = bytes(self._out[:n]), self._out[n:]; return c
    def close(self): self.is_open = False

import serial; serial.Serial = FakeSerial
from backend.obd.elm327_transport import ELM327Transport
from backend.obd.discovery import MercedesModuleScanner
from backend.obd.mb_modules import SMART_CANDIDATES, CCLASS_DIDS, describe_module

ok = fail = 0
def check(l, got, want=True):
    global ok, fail
    if got == want: ok += 1; print(f"  ok   {l}")
    else: fail += 1; print(f"  FALLA {l}: esperado={want!r} obtenido={got!r}")

async def main():
    t = ELM327Transport("/dev/fake"); await t.open()

    print("1. El bug anterior: con filtro estandar el modulo es invisible")
    await t.set_ids(0x762)            # filtra 0x76A
    await t.send(bytes([0x3E, 0x00]))
    check("sin promiscuo no se oye nada", await t.recv(1.0), b"")

    print("2. Con el filtro abierto, aparece")
    await t.set_receive_all(True)
    await t.set_ids(0x762)
    await t.send(bytes([0x3E, 0x00]))
    r = await t.recv(1.0)
    check("ahora si responde", r.hex(" ").upper(), "7E 00")
    check("aprendio la direccion real 0x7C2", t.last_response_id, 0x7C2)

    print("3. El escaner lo perfila con el desplazamiento correcto")
    await t.set_receive_all(False)
    sc = MercedesModuleScanner(t, probe_delay=0.0, identify=False)
    found = await sc.scan([0x762])
    check("encontro 1 modulo", len(found), 1)
    p = found[0]
    check("respuesta 0x7C2", p.response_id, 0x7C2)
    check("desplazamiento 0x60", p.response_offset, 0x60)
    check("etiqueta del mapa publico", "SAM delantero" in (p.label_guess or ""))

    print("4. Mapa y DIDs integrados")
    check("candidatas incluyen el EZS 0x760", 0x760 in SMART_CANDIDATES)
    check("candidatas incluyen el tablero 0x774", 0x774 in SMART_CANDIDATES)
    check("DIDs del C-Class cargados", len(CCLASS_DIDS) >= 20)
    check("odometro por 0x60A", any(h == 0x60A for h, _, _, _ in CCLASS_DIDS))
    check("nivel de tanque presente", any("tank" in n.lower() for _, _, n, _ in CCLASS_DIDS))

    await t.close()
    print(f"\n{ok} pasaron, {fail} fallaron")
    return 1 if fail else 0

sys.exit(asyncio.run(main()))
