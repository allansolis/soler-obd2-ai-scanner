"""
Simulacion multi-auto del CICLO COMPLETO: diagnosticar -> respaldar -> corregir
-> verificar, contra varios perfiles de vehiculo distintos.

Prueba que la maquina del ciclo (ProtocolRunner.diagnose_backup_fix) se comporta
correctamente segun el estado de CADA auto:

  1. Auto sano                -> no hay nada que corregir.
  2. Auto con falla reparable -> respalda, corrige y verifica OK.
  3. Auto sin backup posible  -> la correccion NO corre (red de seguridad).
  4. Auto con falla persistente-> corre, pero verify sigue fallando (se reporta).

Es el "conectar a distintos autos y hacerles el ciclo completo" a nivel de la
logica de correccion, con la barrera de backup funcionando. (El camino real por
el adaptador esta cubierto por test_api_connect / test_protocols / test_wifi.)
"""
import sys, asyncio
from dataclasses import dataclass, field

sys.path.insert(0, "/home/user/allansolis/soler-obd2-ai-scanner")

from backend.obd.protocols import (
    Outcome, Step, Protocol, ProtocolContext, ProtocolRunner)

ok = fail = 0
def check(label, cond, got=None):
    global ok, fail
    if cond: ok += 1; print(f"  ok   {label}")
    else: fail += 1; print(f"  FALLA {label}" + (f" (obtenido={got!r})" if got is not None else ""))


# --- perfiles de auto -------------------------------------------------------

@dataclass
class CarProfile:
    name: str
    vin: str
    voltage: float
    dtcs: list = field(default_factory=list)
    fixable: bool = True       # la correccion resuelve la falla
    backup_ok: bool = True     # se puede respaldar el modulo


PROFILES = [
    CarProfile("Mercedes W204 sano", "WDD2040541A100001", 12.6, dtcs=[]),
    CarProfile("Mercedes W204 voltaje bajo (U-codes)", "WDD2040541A100002",
               10.8, dtcs=["U0155", "U0101", "P0562"], fixable=True),
    CarProfile("Generico P0420 sin backup", "1HGCM82633A100003",
               12.4, dtcs=["P0420"], fixable=True, backup_ok=False),
    CarProfile("Diesel falla persistente", "WDB9066331S100004",
               12.1, dtcs=["P0401", "P2458"], fixable=False),
]


# --- respaldo simulado (puede fallar segun el perfil) -----------------------

class _Bak:
    def __init__(self, sha): self.sha256 = sha
    def verify(self): return True

class SimBackups:
    def __init__(self, ok=True):
        self._ok = ok
        self._done = set()
    def has_verified_backup(self, module): return module in self._done
    async def create_backup(self, module, start, length, note):
        if not self._ok:
            raise RuntimeError("modulo no permite lectura para backup")
        self._done.add(module)
        return _Bak(f"{module:06x}aa1122334455")


# --- protocolos dependientes del perfil -------------------------------------

def make_diagnose(profile: CarProfile) -> Protocol:
    async def check_dtcs(ctx):
        # si ya se "corrigio", no hay fallas; si no, hay las del perfil
        active = [] if ctx.shared.get("fixed") else profile.dtcs
        if active:
            return (Outcome.FAIL, f"{len(active)} codigo(s): {', '.join(active)}",
                    {"dtcs": active})
        return (Outcome.PASS, "sin codigos")
    return Protocol(f"diagnostico {profile.name}", "leer codigos",
                    [Step("leer DTCs", check_dtcs)])

def make_fix(profile: CarProfile) -> Protocol:
    async def apply_fix(ctx):
        if profile.fixable:
            ctx.shared["fixed"] = True
            return (Outcome.PASS, "correccion aplicada")
        return (Outcome.WARN, "correccion aplicada pero la causa persiste")
    return Protocol(f"correccion {profile.name}", "corregir",
                    [Step("aplicar correccion", apply_fix, writes=True)])


async def run_cycle(profile: CarProfile) -> dict:
    ctx = ProtocolContext(backups=SimBackups(ok=profile.backup_ok))
    runner = ProtocolRunner(ctx)
    return await runner.diagnose_backup_fix(
        diagnose=make_diagnose(profile),
        fix=make_fix(profile),
        modules_to_backup=[0x7E0])


async def main():
    print("Simulacion del ciclo completo contra", len(PROFILES), "autos distintos\n")
    for p in PROFILES:
        print(f"== {p.name}  (VIN {p.vin}, {p.voltage} V, {len(p.dtcs)} DTC) ==")
        rep = await run_cycle(p)
        concl = rep.get("conclusion", "")
        print(f"   conclusion: {concl}")

        if not p.dtcs:
            check(f"[{p.name}] sin fallas: nada que corregir",
                  "sin fallas" in concl, concl)
        elif not p.backup_ok:
            check(f"[{p.name}] sin backup -> correccion NO corre",
                  "backup fallo" in concl and "fix" not in rep, concl)
        elif p.fixable:
            check(f"[{p.name}] respalda, corrige y verifica",
                  "corregido y verificado" in concl, concl)
            check(f"[{p.name}] hubo backup verificado antes de escribir",
                  rep.get("backup", {}).get("ok") is True)
        else:
            check(f"[{p.name}] falla persistente se reporta",
                  "no resolvio todo" in concl, concl)
        print()

    print(f"{ok} pasaron, {fail} fallaron")
    return 1 if fail else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
