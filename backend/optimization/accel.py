"""
SOLER OBD2 AI Scanner - Backend de aceleracion para optimizacion de mapas

Por que existe
--------------
Optimizar un mapa de ECU grande (ignicion, lambda, boost) con muchas
iteraciones es lo unico en toda la herramienta que de verdad es algebra
lineal pesada. Ahi, y solo ahi, una aceleracion low-rank sobre TPU/JAX
puede dar un speedup real. El resto del scanner es I/O y parseo: no se
acelera con esto.

Que hace este modulo
--------------------
Define la costura de integracion, no la magia:

  1. AccelerationBackend: interfaz que evalua UN LOTE de mapas candidatos
     de una vez (que es donde el hardware paralelo gana).
  2. NumpyBackend: implementacion base, vectorizada, que funciona hoy y
     sirve de referencia de correctitud (el "golden").
  3. LowRankBackend: ranura enchufable para los kernels low-rank/JAX que
     el usuario aporta (el "miniquant"). No se inventan aqui; se cargan.
  4. benchmark(): mide base vs acelerado sobre el MISMO problema. El
     speedup se reporta medido, nunca proyectado.

Disciplina (de tu propio reporte)
---------------------------------
"La ventaja demostrada es CAPACIDAD, no un speedup medido." Hasta que
benchmark() mida el speedup en hardware real, el backend acelerado se
reporta como 'disponible, sin medir'. Nada se declara rapido sin medirlo.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from typing import Callable, Optional, Protocol

import numpy as np

logger = logging.getLogger(__name__)


# Una funcion de aptitud toma un mapa aplanado y devuelve un escalar.
FitnessFn = Callable[[np.ndarray], float]


class AccelerationBackend(Protocol):
    """
    Evalua la aptitud de muchos mapas candidatos a la vez.

    El optimizador genera un lote (poblacion) de candidatos; el backend los
    puntua. En numpy eso es un bucle vectorizado; en TPU es una sola
    operacion paralela sobre todo el lote.
    """

    name: str

    def evaluate_batch(
        self, candidates: np.ndarray, fitness: FitnessFn
    ) -> np.ndarray: ...


# ---------------------------------------------------------------------------
# Base: numpy (funciona hoy, es el golden de correctitud)
# ---------------------------------------------------------------------------

@dataclass
class NumpyBackend:
    """Evaluacion vectorizada en CPU. Siempre disponible; es la referencia."""

    name: str = "numpy"

    def evaluate_batch(
        self, candidates: np.ndarray, fitness: FitnessFn
    ) -> np.ndarray:
        # candidates: (batch, n_celdas). Un escalar por fila.
        return np.array([fitness(row) for row in candidates], dtype=float)


# ---------------------------------------------------------------------------
# Ranura enchufable: low-rank / JAX / TPU (el miniquant)
# ---------------------------------------------------------------------------

class LowRankKernel(Protocol):
    """
    Lo que debe cumplir el kernel que el usuario aporte.

    Un kernel low-rank aproxima la evaluacion del lote factorizando la
    matriz de candidatos (SVD/MPS truncada a rango r) y operando en el
    espacio comprimido. Debe devolver el MISMO resultado que numpy dentro
    de una tolerancia, o no sirve.
    """

    def __call__(
        self, candidates: np.ndarray, fitness: FitnessFn, rank: int
    ) -> np.ndarray: ...


@dataclass
class LowRankBackend:
    """
    Backend acelerado. NO trae el kernel: lo recibe.

    Aqui es donde entra el miniquant. Mientras no se cargue un kernel y no
    pase la verificacion contra numpy, este backend se niega a usarse: una
    herramienta seria no corre un atajo que no dio el mismo resultado que
    la via exacta.
    """

    kernel: Optional[LowRankKernel] = None
    rank: int = 6
    name: str = "low-rank"
    _verified: bool = False

    def load_kernel(self, kernel: LowRankKernel) -> None:
        """Enchufa el kernel low-rank/JAX del usuario."""
        self.kernel = kernel
        self._verified = False
        logger.info("Kernel low-rank cargado; pendiente de verificacion.")

    def verify_against(
        self,
        reference: AccelerationBackend,
        candidates: np.ndarray,
        fitness: FitnessFn,
        tol: float = 1e-6,
    ) -> bool:
        """
        Confirma que el atajo da el mismo resultado que la via exacta.

        Es la regla de Freivalds del proyecto: el speedup no vale nada si el
        resultado difiere. Sin pasar esto, evaluate_batch se niega a correr.
        """
        if self.kernel is None:
            raise RuntimeError("No hay kernel cargado: load_kernel() primero.")
        golden = reference.evaluate_batch(candidates, fitness)
        fast = self.kernel(candidates, fitness, self.rank)
        max_err = float(np.max(np.abs(golden - fast))) if len(golden) else 0.0
        self._verified = max_err <= tol
        logger.info("Verificacion low-rank: error max %.2e (tol %.0e) -> %s",
                    max_err, tol, "OK" if self._verified else "RECHAZADO")
        return self._verified

    def evaluate_batch(
        self, candidates: np.ndarray, fitness: FitnessFn
    ) -> np.ndarray:
        if self.kernel is None or not self._verified:
            raise RuntimeError(
                "Backend low-rank sin verificar. Cargar kernel y pasar "
                "verify_against() antes de usarlo. No se corre un atajo que "
                "no demostro dar el mismo resultado que numpy."
            )
        return self.kernel(candidates, fitness, self.rank)


# ---------------------------------------------------------------------------
# Banco de medicion: el speedup se mide, no se proyecta
# ---------------------------------------------------------------------------

@dataclass
class BenchmarkResult:
    backend: str
    batch: int
    cells: int
    seconds: float
    per_candidate_ms: float
    speedup_vs_numpy: Optional[float] = None
    correct: Optional[bool] = None

    def __str__(self) -> str:
        parts = [f"{self.backend:10} lote={self.batch} celdas={self.cells}",
                 f"{self.seconds*1e3:7.1f} ms",
                 f"{self.per_candidate_ms:.3f} ms/cand"]
        if self.speedup_vs_numpy is not None:
            parts.append(f"speedup x{self.speedup_vs_numpy:.1f}")
        if self.correct is not None:
            parts.append("correcto" if self.correct else "RESULTADO DISTINTO")
        return "  ".join(parts)


def benchmark(
    backends: list[AccelerationBackend],
    candidates: np.ndarray,
    fitness: FitnessFn,
    reps: int = 3,
) -> list[BenchmarkResult]:
    """
    Corre cada backend sobre el mismo lote y mide. Compara contra numpy.

    Devuelve resultados con speedup MEDIDO y un check de que el resultado
    coincide con numpy. Esto es lo que convierte "proyeccion" en "medicion".
    """
    batch, cells = candidates.shape
    golden: Optional[np.ndarray] = None
    results: list[BenchmarkResult] = []
    numpy_time: Optional[float] = None

    for backend in backends:
        best = float("inf")
        out = None
        for _ in range(reps):
            t0 = time.perf_counter()
            out = backend.evaluate_batch(candidates, fitness)
            best = min(best, time.perf_counter() - t0)

        if backend.name == "numpy":
            golden = out
            numpy_time = best

        correct = None
        if golden is not None and out is not None and backend.name != "numpy":
            correct = bool(np.allclose(out, golden, atol=1e-6))

        results.append(BenchmarkResult(
            backend=backend.name, batch=batch, cells=cells, seconds=best,
            per_candidate_ms=best / batch * 1e3,
            speedup_vs_numpy=(numpy_time / best if numpy_time and best else None),
            correct=correct,
        ))
    return results


def default_backend() -> AccelerationBackend:
    """El backend que siempre funciona. Se cambia por low-rank si se verifica."""
    return NumpyBackend()
