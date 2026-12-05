import sys; sys.path.insert(0,"/home/user/allansolis/soler-obd2-ai-scanner")
import numpy as np
from backend.optimization.accel import (NumpyBackend, LowRankBackend, benchmark)
from backend.optimization.anomaly import TelemetryAnalyzer, hurst_exponent, trend_strength

ok=fail=0
def check(l,g,w=True):
    global ok,fail
    if g==w: ok+=1; print(f"  ok   {l}")
    else: fail+=1; print(f"  FALLA {l}: esperado={w!r} obtenido={g!r}")

rng=np.random.default_rng(0)

print("1. Backend numpy evalua un lote de mapas candidatos")
# fitness de ejemplo: maximizar avance medio penalizando varianza (como map_optimizer)
def fitness(flat): return float(flat.mean() - 0.1*flat.std())
cands = rng.uniform(20,35,size=(64, 256))   # 64 candidatos, mapa 16x16
np_b = NumpyBackend()
out = np_b.evaluate_batch(cands, fitness)
check("un escalar por candidato", out.shape, (64,))

print("2. La ranura low-rank se niega a correr sin verificar")
lr = LowRankBackend(rank=6)
try:
    lr.evaluate_batch(cands, fitness); check("deberia rechazar", "no rechazo", "rechazo")
except RuntimeError:
    check("sin kernel: rechaza correr", True)

print("3. Kernel low-rank de prueba + verificacion tipo Freivalds")
# kernel 'bueno': da el mismo resultado (aqui no comprime, solo demuestra la costura)
def kernel_bueno(c, fit, rank): return np.array([fit(r) for r in c])
lr.load_kernel(kernel_bueno)
check("verifica contra numpy", lr.verify_against(np_b, cands, fitness), True)
check("ya verificado, corre", lr.evaluate_batch(cands, fitness).shape, (64,))

print("4. Un kernel que da distinto es RECHAZADO (la regla que protege)")
lr2=LowRankBackend()
def kernel_malo(c, fit, rank): return np.zeros(len(c))  # resultado incorrecto
lr2.load_kernel(kernel_malo)
check("rechaza kernel incorrecto", lr2.verify_against(np_b, cands, fitness), False)

print("5. Banco de medicion mide speedup y correctitud")
res = benchmark([np_b, lr], cands, fitness, reps=2)
print("    ", res[0]); print("    ", res[1])
check("mide numpy", res[0].backend, "numpy")
check("low-rank marcado correcto", res[1].correct, True)

print("6. Deteccion de anomalias en telemetria")
an=TelemetryAnalyzer(sample_rate=10.0)
t=np.linspace(0,10,500)
an.add("rpm", 800+rng.normal(0,5,500))                 # normal
an.add("coolant", 90+0.02*np.arange(500))              # deriva sostenida -> Hurst alto
an.add("map_sensor", 100+rng.normal(0,2,500))          # normal
knock = 50+rng.normal(0,1,500); knock[300]+=40         # salto puntual
an.add("knock", knock)
rep=an.analyze()
print("    banderas:", [str(f) for f in rep.flags])
check("marco al menos una anomalia", len(rep.flags)>=1, True)
check("detecto el salto en knock",
      any(f.signal=="knock" and f.method=="zscore" for f in rep.flags), True)
check("detecto la deriva en coolant",
      any(f.signal=="coolant" and f.method=="deriva" for f in rep.flags), True)

print("7. Hurst calibrado y deteccion de deriva")
walk=np.cumsum(rng.normal(0,1,2000))
check("random walk Hurst ~0.5", abs(hurst_exponent(walk)-0.5)<0.15, True)
check("ruido blanco Hurst ~0", abs(hurst_exponent(rng.normal(0,1,2000)))<0.15, True)
ramp=90+0.05*np.arange(500)+rng.normal(0,1,500)
check("deriva por trend_strength", trend_strength(ramp)>3.0, True)

print(f"\n{ok} pasaron, {fail} fallaron")
sys.exit(1 if fail else 0)
