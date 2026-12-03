import sys, asyncio
sys.path.insert(0, "/home/user/allansolis/soler-obd2-ai-scanner")
PDX = "/home/user/thirdparty/odxtools/examples/somersault.pdx"

# ELM327 falso que responde como la ECU somersault
class FakeSerial:
    RESP = {
        "10 00 00": "50 00 00",        # session_start -> session positiva
        "3E 00":    "7E 00",           # tester_present
        "22 00":    "62 00 2A 64 A7 00",  # report_status (lo decodifica, no lo afirmamos)
        "BA 12 03": "7F BA 22",        # do_forward_flips -> condiciones no correctas
    }
    def __init__(self,*a,**k): self.is_open=True; self._o=bytearray()
    def write(self,data):
        cmd=data.decode().strip().upper()
        body = ("13.9V" if cmd=="ATRV" else "OK") if cmd.startswith("AT") else self.RESP.get(cmd,"NO DATA")
        self._o+=((body)+"\r\r>").encode()
    def read(self,n=1):
        if not self._o: return b""
        c,self._o=bytes(self._o[:n]),self._o[n:]; return c
    def close(self): self.is_open=False
import serial; serial.Serial=FakeSerial

from backend.obd.elm327_transport import ELM327Transport
from backend.obd.odx_decoder import OdxDecoder

ok=fail=0
def check(l,g,w=True):
    global ok,fail
    if g==w: ok+=1; print(f"  ok   {l}")
    else: fail+=1; print(f"  FALLA {l}: esperado={w!r} obtenido={g!r}")

async def main():
    t=ELM327Transport("/dev/fake"); await t.open()
    dec=OdxDecoder(t)

    print("1. Carga de base ODX real")
    n=dec.load_database(PDX)
    check("cargo 2 ECU", n, 2)
    check("tiene base", dec.has_database, True)
    check("lista 6 servicios", len(dec.list_services()), 6)
    check("session_start en la lista", "session_start" in dec.list_services(), True)

    print("2. Servicio simple: tester_present (ciclo completo real)")
    r=await dec.request_service("tester_present")
    check("no es negativa", r.is_negative, False)

    print("3. Servicio con dato decodificado a valor fisico: session_start")
    r=await dec.request_service("session_start")
    check("no negativa", r.is_negative, False)
    check("extrajo al menos una senal", len(r.signals)>=1, True)
    vals={s.name:s.value for s in r.signals}
    print("     ->", vals)
    check("decodifico can_do_backward_flips (VALUE real del ODX)",
          "can_do_backward_flips" in vals, True)

    print("4. Respuesta negativa se reconoce")
    r=await dec.request_service("do_forward_flips", forward_soberness_check=0x12, num_flips=3)
    check("marcada negativa", r.is_negative, True)
    check("NRC traducido", "Condiciones" in (r.nrc_text or ""), True)
    print("     ->", r.nrc_text)

    print("5. Modo generico OBD-II sin base")
    dec2=OdxDecoder(t)
    check("sin base no tiene db", dec2.has_database, False)

    await t.close()
    print(f"\n{ok} pasaron, {fail} fallaron")
    return 1 if fail else 0

sys.exit(asyncio.run(main()))
