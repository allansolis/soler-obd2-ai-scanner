"""
SOLER OBD2 AI Scanner - Diseno inverso (busqueda de geometrias y parametros)

Que es el diseno inverso
------------------------
En vez de simular un diseno dado y ver que rinde, se fija el rendimiento
deseado y se BUSCA el diseno que lo logra. Es lo que el usuario llama
"geometrias" y "rediseño": dado un objetivo (mas par, menos EGT, una pieza
mas eficiente), explorar el espacio de disenos y proponer variantes.

Que es este modulo
------------------
La costura de integracion, con un baseline que funciona hoy:

  1. DesignProblem: define el espacio de busqueda (parametros, limites) y la
     funcion objetivo (que tan bueno es un diseno).
  2. DesignSearchBackend: interfaz de un buscador.
  3. RandomSearch / CoordinateDescent: baselines clasicos, funcionan ya y
     son el golden de correctitud.
  4. PluggableBackend: ranura para la herramienta cuantica de diseno inverso
     del usuario (el miniquant de investigacion). No se inventa aqui; se
     carga y DEBE ganarle al baseline en un benchmark antes de confiar en
     ella.

Disciplina
----------
Una herramienta de diseno vale si encuentra disenos mejores, medidos. Un
buscador nuevo (cuantico o no) no se adopta por como suena: se mide contra
el baseline sobre el mismo problema. Si no gana, no entra. Igual que el
backend de aceleracion con su verificacion.

Seguridad
---------
Esto propone disenos; no los aplica. Un diseno de mapa de ECU que salga de
aqui pasa despues por SafetyGuard y por las barreras de escritura. Proponer
no es escribir.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from typing import Callable, Optional, Protocol

import numpy as np

logger = logging.getLogger(__name__)

# Objetivo: toma un vector de parametros de diseno, devuelve un escalar a
# MAXIMIZAR (mejor diseno = mayor valor).
ObjectiveFn = Callable[[np.ndarray], float]


@dataclass
class DesignProblem:
    """El problema de diseno: que se busca y dentro de que limites."""
    names: list[str]
    lower: np.ndarray
    upper: np.ndarray
    objective: ObjectiveFn

    def __post_init__(self) -> None:
        self.lower = np.asarray(self.lower, dtype=float)
        self.upper = np.asarray(self.upper, dtype=float)
        if self.lower.shape != self.upper.shape:
            raise ValueError("lower y upper deben tener la misma forma")
        if len(self.names) != len(self.lower):
            raise ValueError("names no coincide con la dimension")

    @property
    def dim(self) -> int:
        return len(self.lower)

    def clip(self, x: np.ndarray) -> np.ndarray:
        return np.clip(x, self.lower, self.upper)

    def random_point(self, rng: np.random.Generator) -> np.ndarray:
        return rng.uniform(self.lower, self.upper)


@dataclass
class DesignResult:
    """El mejor diseno hallado y su trazabilidad."""
    backend: str
    best_x: np.ndarray
    best_score: float
    evaluations: int
    seconds: float
    history: list[float] = field(default_factory=list)

    def to_dict(self, problem: Optional[DesignProblem] = None) -> dict:
        design = (
            {n: round(float(v), 4) for n, v in zip(problem.names, self.best_x)}
            if problem else self.best_x.tolist()
        )
        return {
            "backend": self.backend,
            "design": design,
            "score": round(self.best_score, 6),
            "evaluations": self.evaluations,
            "seconds": round(self.seconds, 3),
        }


class DesignSearchBackend(Protocol):
    name: str
    def search(self, problem: DesignProblem, budget: int) -> DesignResult: ...


# ---------------------------------------------------------------------------
# Baselines clasicos (funcionan hoy, son el golden)
# ---------------------------------------------------------------------------

@dataclass
class RandomSearch:
    """Muestreo uniforme. Tonto pero honesto: la vara minima a superar."""
    name: str = "random"
    seed: int = 0

    def search(self, problem: DesignProblem, budget: int) -> DesignResult:
        rng = np.random.default_rng(self.seed)
        t0 = time.perf_counter()
        best_x = problem.random_point(rng)
        best = problem.objective(best_x)
        history = [best]
        for _ in range(budget - 1):
            x = problem.random_point(rng)
            s = problem.objective(x)
            if s > best:
                best, best_x = s, x
            history.append(best)
        return DesignResult("random", best_x, best, budget,
                            time.perf_counter() - t0, history)


@dataclass
class CoordinateDescent:
    """
    Arranca aleatorio y mejora un parametro a la vez. Baseline razonable
    para objetivos suaves; es la vara real que un buscador nuevo debe batir.
    """
    name: str = "coordinate"
    seed: int = 0
    step_frac: float = 0.15

    def search(self, problem: DesignProblem, budget: int) -> DesignResult:
        rng = np.random.default_rng(self.seed)
        t0 = time.perf_counter()
        x = problem.random_point(rng)
        best = problem.objective(x)
        history = [best]
        span = problem.upper - problem.lower
        evals = 1
        while evals < budget:
            improved = False
            for d in range(problem.dim):
                for direction in (1, -1):
                    if evals >= budget:
                        break
                    step = direction * self.step_frac * span[d]
                    cand = problem.clip(x.copy())
                    cand[d] = np.clip(x[d] + step, problem.lower[d], problem.upper[d])
                    s = problem.objective(cand)
                    evals += 1
                    history.append(best)
                    if s > best:
                        best, x, improved = s, cand, True
            if not improved:
                self.step_frac *= 0.5           # afinar el paso
                if self.step_frac < 1e-3:
                    break
        return DesignResult("coordinate", x, best, evals,
                            time.perf_counter() - t0, history)


# ---------------------------------------------------------------------------
# Ranura enchufable: la herramienta de diseno inverso del usuario
# ---------------------------------------------------------------------------

class DesignKernel(Protocol):
    """
    Lo que debe cumplir el buscador que el usuario aporte (el miniquant de
    diseno inverso / geometrias). Recibe el problema y un presupuesto de
    evaluaciones, devuelve el mejor diseno hallado.
    """
    def __call__(self, problem: DesignProblem, budget: int) -> DesignResult: ...


@dataclass
class PluggableBackend:
    """
    Backend de diseno enchufable. No trae el buscador: lo recibe, y solo se
    confia en el si GANA al baseline en un benchmark medido.
    """
    kernel: Optional[DesignKernel] = None
    name: str = "pluggable"
    _beat_baseline: bool = False

    def load_kernel(self, kernel: DesignKernel) -> None:
        self.kernel = kernel
        self._beat_baseline = False
        logger.info("Buscador de diseno cargado; pendiente de benchmark.")

    def prove_against(
        self, baseline: DesignSearchBackend, problem: DesignProblem,
        budget: int, margin: float = 0.0,
    ) -> bool:
        """
        Corre el kernel y el baseline sobre el MISMO problema y presupuesto.
        El kernel se adopta solo si su mejor score supera al baseline.
        """
        if self.kernel is None:
            raise RuntimeError("No hay buscador cargado: load_kernel() primero.")
        base = baseline.search(problem, budget)
        mine = self.kernel(problem, budget)
        self._beat_baseline = mine.best_score > base.best_score + margin
        logger.info("Diseno: baseline %.4f vs kernel %.4f -> %s",
                    base.best_score, mine.best_score,
                    "GANA" if self._beat_baseline else "no gana")
        return self._beat_baseline

    def search(self, problem: DesignProblem, budget: int) -> DesignResult:
        if self.kernel is None or not self._beat_baseline:
            raise RuntimeError(
                "Buscador sin probar. Debe ganarle al baseline con "
                "prove_against() antes de usarse. No se adopta un buscador "
                "nuevo por como suena, sino porque midio mejores disenos."
            )
        return self.kernel(problem, budget)


def best_of(
    backends: list[DesignSearchBackend], problem: DesignProblem, budget: int
) -> DesignResult:
    """Corre varios buscadores y devuelve el mejor diseno de todos."""
    results = [b.search(problem, budget) for b in backends]
    best = max(results, key=lambda r: r.best_score)
    logger.info("Mejor diseno: %s (score %.4f)", best.backend, best.best_score)
    return best
