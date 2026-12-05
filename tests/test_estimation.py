import sys; sys.path.insert(0,"/home/user/allansolis/soler-obd2-ai-scanner")
import numpy as np
from backend.optimization.estimation import EstimationEngine

ok=fail=0
def check(l,g,w=True):
    global ok,fail
    if g==w: ok+=1; print(f"  ok   {l}")
    else: fail+=1; print(f"  FALLA {l}: {g!r} != {w!r}")

eng=EstimationEngine(seed=0)

print("1. Modelo estable -> conviccion alta")
def par(x): return 100 + (x[0]-25)*2        # casi lineal, poco ruido propio
est=eng.estimate("par", par, params=np.array([30.0]), uncertainty=np.array([0.5]))
print("    ", est)
check("media razonable", 108<est.mean<112, True)
check("conviccion alta con baja incertidumbre", est.conviction>0.6, True)

print("2. Mucha incertidumbre -> conviccion colapsa, se niega a actuar")
est2=eng.estimate("par", par, params=np.array([30.0]), uncertainty=np.array([8.0]))
print("    ", est2)
check("std sube con incertidumbre", est2.std>est.std, True)
check("veredicto de no-actuar o moderado", "conviccion" in est2.verdict, True)

print("3. Riesgo de cola: EGT donde MENOS es mejor")
def egt(x): return 700 + (x[0]-25)*6 + np.random.default_rng(int(abs(x[0]*1000))%99).normal(0,5)
e=eng.estimate("egt", egt, params=np.array([30.0]), uncertainty=np.array([3.0]),
               higher_is_better=False)
check("CVaR peor que la media (cola alta)", e.cvar5 >= e.mean, True)
check("p95 > p05", e.p95>e.p05, True)

print("4. Comparar baseline vs candidato: mejora clara")
cmp=eng.compare("par", par, baseline=np.array([25.0]), candidate=np.array([32.0]),
                uncertainty=np.array([0.5]))
print("    ", cmp)
check("candidato mejor con prob alta", cmp["p_candidate_better"]>0.8, True)

print("5. Comparar sin diferencia real -> honesto")
cmp2=eng.compare("par", par, baseline=np.array([30.0]), candidate=np.array([30.05]),
                 uncertainty=np.array([3.0]))
print("    ", cmp2)
check("prob cerca de 0.5", abs(cmp2["p_candidate_better"]-0.5)<0.2, True)
check("veredicto reconoce no-diferencia", "sin diferencia" in cmp2["verdict"] or "probable" in cmp2["verdict"], True)

print(f"\n{ok} pasaron, {fail} fallaron")
sys.exit(1 if fail else 0)
