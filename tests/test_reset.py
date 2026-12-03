import sys, asyncio, tempfile; sys.path.insert(0,"/home/user/allansolis/soler-obd2-ai-scanner")
class FakeSerial:
    def __init__(self,*a,**k):
        self.is_open=True; self._o=bytearray(); self.mem=bytearray(range(256)); self.header=None
        self.did_reset=False; self.did_routine=False
    def write(self,data):
        cmd=data.decode().strip().upper().replace(" ","")
        if cmd.startswith("ATSH"): self.header=cmd[4:]; body="OK"
        elif cmd.startswith("AT"): body=("13.8V" if cmd=="ATRV" else "OK")
        elif cmd.startswith("23"):
            b=bytes.fromhex(cmd); a=int.from_bytes(b[2:6],"big"); ln=int.from_bytes(b[6:8],"big")
            body="63 "+bytes(self.mem[a:a+ln]).hex(" ").upper()
        elif cmd.startswith("11"): self.did_reset=True; body="51 "+cmd[2:4]   # ECUReset+
        elif cmd.startswith("3101"): self.did_routine=True; body="71 01 "+cmd[4:8]  # RoutineControl+
        else: body="NO DATA"
        self._o+=((body)+"\r\r>").encode()
    def read(self,n=1):
        if not self._o: return b""
        c,self._o=bytes(self._o[:n]),self._o[n:]; return c
    def close(self): self.is_open=False
import serial; serial.Serial=FakeSerial
from backend.obd.elm327_transport import ELM327Transport
from backend.obd.ecu_backup import EcuBackupManager
from backend.obd.reset_manager import ResetManager, ResetError, ResetType

ok=fail=0
def check(l,g,w=True):
    global ok,fail
    if g==w: ok+=1; print(f"  ok   {l}")
    else: fail+=1; print(f"  FALLA {l}: {g!r} != {w!r}")

async def main():
    t=ELM327Transport("/dev/fake"); await t.open()
    mgr=EcuBackupManager(t, backup_dir=tempfile.mkdtemp())
    rm=ResetManager(t, mgr)

    print("1. Sin backup previo, el reinicio se bloquea")
    try:
        await rm.ecu_reset(0x7E0, confirmation="REINICIAR MODULO CONFIRMADO")
        check("deberia exigir backup","no","si")
    except Exception as e:
        check("sin backup: bloqueado", "backup" in str(e).lower(), True)

    print("2. Con backup, pero sin la frase exacta -> rechaza")
    await mgr.create_backup(0x7E0, 0x0000, 128)
    try:
        await rm.ecu_reset(0x7E0, confirmation="dale"); check("deberia exigir frase","no","si")
    except ResetError:
        check("frase incorrecta: rechazada", True)

    print("3. Con backup + frase exacta -> ejecuta el reinicio")
    r=await rm.ecu_reset(0x7E0, reset_type=ResetType.SOFT, confirmation="REINICIAR MODULO CONFIRMADO")
    check("ecu_reset ejecutado", r and t._serial.did_reset, True)

    print("4. Reset de adaptaciones con todas las barreras")
    r=await rm.reset_adaptations(0x7E0, routine_id=0x0100, confirmation="RESET ADAPTACIONES CONFIRMADO")
    check("reset_adaptations ejecutado", r and t._serial.did_routine, True)

    print("5. La frase de una op no sirve para la otra")
    try:
        await rm.reset_adaptations(0x7E0, 0x0100, confirmation="REINICIAR MODULO CONFIRMADO")
        check("frases no son intercambiables","no","si")
    except ResetError:
        check("frase de otra op: rechazada", True)

    print("6. Voltaje bajo bloquea aunque haya backup y frase")
    t._serial.write(b"placeholder")  # reset buffer state harmlessly
    # forzar voltaje bajo
    orig=t.read_voltage
    async def low(): return 10.5
    t.read_voltage=low
    try:
        await rm.ecu_reset(0x7E0, confirmation="REINICIAR MODULO CONFIRMADO")
        check("voltaje bajo deberia bloquear","no","si")
    except ResetError as e:
        check("voltaje bajo: bloqueado", "oltaje" in str(e), True)
    t.read_voltage=orig

    from backend.obd.reset_manager import AUDIT_LOG
    check("todo quedo auditado", len(AUDIT_LOG)>=2, True)

    await t.close()
    print(f"\n{ok} pasaron, {fail} fallaron")
    return 1 if fail else 0
sys.exit(asyncio.run(main()))
