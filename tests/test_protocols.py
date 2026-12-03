import sys, asyncio; sys.path.insert(0,"/home/user/allansolis/soler-obd2-ai-scanner")
from backend.obd.protocols import (
    Protocol, Step, Outcome, ProtocolContext, ProtocolRunner)

ok=fail=0
def check(l,g,w=True):
    global ok,fail
    if g==w: ok+=1; print(f"  ok   {l}")
    else: fail+=1; print(f"  FALLA {l}: {g!r} != {w!r}")

# -- dobles de prueba -------------------------------------------------------
class FakeManager:
    def __init__(self, voltage=13.0, connected=True, rpm=650):
        self._v=voltage; self.is_connected=connected; self._rpm=rpm
    async def _read_voltage(self): return self._v

class FakeBackups:
    def __init__(self): self.store={}
    def has_verified_backup(self, m): return m in self.store
    async def create_backup(self, module, start, length, note=""):
        class B: sha256="a"*64
        def verify(self): return True
        b=B(); b.verify=lambda: True; self.store[module]=b; return b

async def main():
    print("1. Protocolo de salud electrica")
    ctx=ProtocolContext(manager=FakeManager(voltage=13.0))
    runner=ProtocolRunner(ctx)
    from backend.obd.protocol_library import electrical_health
    res=await runner.run(electrical_health())
    check("pasa con 13 V y conectado", res.passed, True)

    print("2. Voltaje bajo corta el protocolo (paso critico)")
    ctx2=ProtocolContext(manager=FakeManager(voltage=10.5))
    res2=await ProtocolRunner(ctx2).run(electrical_health())
    check("aborta con voltaje bajo", res2.aborted, True)
    check("razon es el paso critico", "critico" in res2.abort_reason, True)

    print("3. Pasos: pase, fallo y critico")
    async def passo(c): return (Outcome.PASS, "ok", {})
    async def fallo(c): return (Outcome.FAIL, "mal", {})
    p=Protocol("demo","x",[Step("a",passo), Step("b",fallo,critical=True), Step("c",passo)])
    r=await ProtocolRunner(ProtocolContext()).run(p)
    check("corto en el critico (no corre c)", len(r.results), 2)
    check("no paso", r.passed, False)

    print("4. Barrera: un paso que escribe sin backup se OMITE")
    async def escribe(c): return (Outcome.PASS, "escribio", {})
    pw=Protocol("w","x",[Step("escribir",escribe,writes=True)])
    ctxw=ProtocolContext(backups=FakeBackups())
    ctxw.shared["write_target_module"]=0x7E0
    rw=await ProtocolRunner(ctxw).run(pw)
    check("omitido sin backup", rw.results[0].outcome, Outcome.SKIP)

    print("5. Ciclo completo: diagnostico -> backup -> fix -> verify")
    # diagnostico que falla la primera vez y pasa la segunda (simula correccion)
    state={"fixed":False}
    async def diag_step(c):
        return (Outcome.PASS,"ok",{}) if state["fixed"] else (Outcome.FAIL,"hay falla",{})
    async def fix_step(c):
        state["fixed"]=True; return (Outcome.PASS,"corregido",{})
    diagnose=Protocol("diag","x",[Step("revisar",diag_step)])
    fix=Protocol("fix","x",[Step("corregir",fix_step,writes=True)])
    ctxc=ProtocolContext(backups=FakeBackups())
    ctxc.shared["write_target_module"]=0x7E0
    report=await ProtocolRunner(ctxc).diagnose_backup_fix(diagnose, fix, [0x7E0])
    check("diagnostico inicial fallo", report["diagnose"]["passed"], False)
    check("backup se creo antes de corregir", report["backup"]["ok"], True)
    check("verificacion final pasa", report["verify"]["passed"], True)
    check("conclusion = corregido", "corregido" in report["conclusion"], True)

    print("6. Si el diagnostico pasa, no se corrige nada")
    state["fixed"]=True
    rep2=await ProtocolRunner(ProtocolContext(backups=FakeBackups())).diagnose_backup_fix(
        Protocol("d","x",[Step("r",diag_step)]), fix, [0x7E0])
    check("sin fallas: nada que corregir", "nada que corregir" in rep2["conclusion"], True)
    check("no hay seccion fix", "fix" not in rep2, True)

    print("7. El catalogo expone los protocolos pedidos")
    from backend.obd.protocol_library import CATALOG
    for p in ("sensor_test","module_test","ignition_check","abs_test","transmission_test","clear_faults"):
        check(f"catalogo tiene {p}", p in CATALOG, True)

    print(f"\n{ok} pasaron, {fail} fallaron")
    return 1 if fail else 0
sys.exit(asyncio.run(main()))
