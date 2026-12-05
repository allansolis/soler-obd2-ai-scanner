import sys; sys.path.insert(0,"/home/user/allansolis/soler-obd2-ai-scanner")
import numpy as np
from backend.optimization.inverse_design import (
    DesignProblem, RandomSearch, CoordinateDescent, PluggableBackend, best_of)

ok=fail=0
def check(l,g,w=True):
    global ok,fail
    if g==w: ok+=1; print(f"  ok   {l}")
    else: fail+=1; print(f"  FALLA {l}: {g!r} != {w!r}")

# problema de diseno de juguete con optimo conocido: maximizar -(x-objetivo)^2
objetivo = np.array([30.0, 0.85, 1.8])   # p.ej. avance, lambda, boost deseados
def score(x): return -float(np.sum((x - objetivo)**2))
prob = DesignProblem(
    names=["avance","lambda","boost"],
    lower=[10,0.7,1.0], upper=[40,1.1,2.5], objective=score)

print("1. Baselines encuentran algo razonable")
r_rand = RandomSearch(seed=1).search(prob, 400)
r_coord = CoordinateDescent(seed=1).search(prob, 400)
check("random mejora sobre azar", r_rand.best_score > -10, True)
check("coordinate le gana a random", r_coord.best_score >= r_rand.best_score, True)
print(f"     random={r_rand.best_score:.3f}  coordinate={r_coord.best_score:.3f}")

print("2. best_of devuelve el mejor de varios")
best = best_of([RandomSearch(seed=2), CoordinateDescent(seed=2)], prob, 300)
check("elige el mejor", best.best_score >= r_rand.best_score, True)

print("3. La ranura enchufable se niega sin probar")
pb = PluggableBackend()
# kernel que de verdad resuelve (encuentra el optimo): debe GANAR
def kernel_bueno(problem, budget):
    from backend.optimization.inverse_design import DesignResult
    x = objetivo.copy()
    return DesignResult("kernel", x, problem.objective(x), 1, 0.0, [0.0])
try:
    pb.search(prob, 100); check("sin probar: rechaza", "no rechazo", "rechazo")
except RuntimeError:
    check("sin probar: rechaza correr", True)

print("4. Un buscador que gana se adopta; uno que no, se rechaza")
pb.load_kernel(kernel_bueno)
check("kernel bueno le gana al baseline", pb.prove_against(CoordinateDescent(seed=3), prob, 400), True)
check("ya probado, corre y da el optimo", abs(pb.search(prob, 100).best_score) < 1e-9, True)

pb2 = PluggableBackend()
def kernel_malo(problem, budget):
    from backend.optimization.inverse_design import DesignResult
    x = problem.lower.copy()   # pesimo
    return DesignResult("malo", x, problem.objective(x), 1, 0.0, [0.0])
pb2.load_kernel(kernel_malo)
check("kernel malo NO se adopta", pb2.prove_against(CoordinateDescent(seed=4), prob, 400), False)

print("5. Respeta los limites del problema")
check("diseno dentro de limites",
      bool(np.all(r_coord.best_x >= prob.lower) and np.all(r_coord.best_x <= prob.upper)), True)

print(f"\n{ok} pasaron, {fail} fallaron")
sys.exit(1 if fail else 0)
