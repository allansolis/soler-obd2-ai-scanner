import sys, asyncio, tempfile; sys.path.insert(0,"/home/user/allansolis/soler-obd2-ai-scanner")

# ELM327 falso con una "memoria" de modulo que responde 0x23 y 0x3D
class FakeSerial:
    def __init__(self,*a,**k):
        self.is_open=True; self._o=bytearray(); self.mem=bytearray(range(256))*4  # 1KB
        self.header=None
    def write(self,data):
        cmd=data.decode().strip().upper().replace(" ","")
        if cmd.startswith("ATSH"): self.header=cmd[4:]; body="OK"
        elif cmd.startswith("AT"): body=("13.8V" if cmd=="ATRV" else "OK")
        elif cmd.startswith("23"):  # ReadMemoryByAddress: 23 24 AAAAAAAA LLLL
            b=bytes.fromhex(cmd); addr=int.from_bytes(b[2:6],"big"); ln=int.from_bytes(b[6:8],"big")
            payload=bytes(self.mem[addr:addr+ln])
            body="63 "+payload.hex(" ").upper()
        elif cmd.startswith("3D"):  # WriteMemoryByAddress
            b=bytes.fromhex(cmd); addr=int.from_bytes(b[2:6],"big"); ln=int.from_bytes(b[6:8],"big")
            self.mem[addr:addr+ln]=b[8:8+ln]; body="7D 24"
        else: body="NO DATA"
        self._o+=((body)+"\r\r>").encode()
    def read(self,n=1):
        if not self._o: return b""
        c,self._o=bytes(self._o[:n]),self._o[n:]; return c
    def close(self): self.is_open=False
import serial; serial.Serial=FakeSerial

from backend.obd.elm327_transport import ELM327Transport
from backend.obd.ecu_backup import EcuBackupManager, NoBackupError, BackupError

ok=fail=0
def check(l,g,w=True):
    global ok,fail
    if g==w: ok+=1; print(f"  ok   {l}")
    else: fail+=1; print(f"  FALLA {l}: {g!r} != {w!r}")

async def main():
    t=ELM327Transport("/dev/fake"); await t.open()
    d=tempfile.mkdtemp()
    mgr=EcuBackupManager(t, backup_dir=d)

    print("1. La barrera: sin backup, require_backup lanza")
    try:
        mgr.require_backup(0x7E0); check("deberia lanzar","no","si")
    except NoBackupError:
        check("sin backup: bloquea escritura", True)

    print("2. Crear backup lee la memoria y guarda con hash")
    bak=await mgr.create_backup(0x7E0, start=0x0000, length=512, note="test")
    check("tamano correcto", bak.size, 512)
    check("hash verifica", bak.verify(), True)
    check("archivos .bin y .json en disco", len(list(__import__('pathlib').Path(d).glob('*')))>=2, True)

    print("3. require_backup ahora pasa")
    check("hay backup verificado", mgr.has_verified_backup(0x7E0), True)

    print("4. Restauracion exige confirmacion exacta")
    try:
        await mgr.restore(0x7E0, confirmation="si dale"); check("deberia exigir frase","no","si")
    except BackupError:
        check("sin frase exacta: rechaza", True)

    print("5. Round-trip: modificar memoria y restaurar la devuelve")
    original=bytes(t._serial.mem[0:512])
    t._serial.mem[0:4]=b'\xDE\xAD\xBE\xEF'          # 'dano' simulado
    check("memoria cambiada", bytes(t._serial.mem[0:4])==b'\xDE\xAD\xBE\xEF', True)
    await mgr.restore(0x7E0, confirmation="RESTAURAR ECU CONFIRMADO")
    check("memoria restaurada al original", bytes(t._serial.mem[0:512])==original, True)

    print("6. Un backup corrupto no se acepta como red")
    bak.data=bak.data[:-1]+bytes([bak.data[-1]^0xFF])   # corromper 1 byte
    check("hash ya no coincide", bak.verify(), False)
    try:
        mgr.require_backup(0x7E0); check("backup corrupto rechazado","no","si")
    except NoBackupError:
        check("backup corrupto: rechazado", True)

    await t.close()
    print(f"\n{ok} pasaron, {fail} fallaron")
    return 1 if fail else 0
sys.exit(asyncio.run(main()))
