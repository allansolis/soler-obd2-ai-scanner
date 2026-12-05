"""
SOLER OBD2 AI Scanner - Motor de estimaciones y probabilidades

Idea
----
Antes de aplicar una optimizacion o de afirmar un diagnostico, dar una
DISTRIBUCION de resultados + riesgo + conviccion -- y negarse a inventar
conviccion donde no la hay. Es el principio del MiroFish financiero honesto
del reporte del usuario, traido al dominio automotriz: la herramienta no es
un oraculo, es un estimador que dice cuanto sabe y cuanto no.

Metodos
-------
  * Monte Carlo sobre la incertidumbre de los parametros -> distribucion de
    la metrica (par, EGT, consumo).
  * VaR/CVaR de cola: el peor caso razonable, no solo el promedio. En un
    motor el riesgo esta en la cola (detonacion, EGT alto), no en la media.
  * Conviccion por entropia: cuando los escenarios se dispersan, la
    conviccion colapsa y la herramienta dice "no hay senal, no actuar".

Honestidad
----------
La conviccion se MIDE (1 - entropia normalizada), no se declara. Si la
distribucion de resultados es ancha, la conviccion es baja y el veredicto es
"baja conviccion: no actuar por este resultado". Esa negativa es la virtud,
no un defecto.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Optional

import numpy as np

# Un modelo de resultado: toma un vector de parametros, devuelve la metrica.
MetricFn = Callable[[np.ndarray], float]


@dataclass
class Estimate:
    """El resultado de una estimacion, con su incertidumbre explicita."""
    metric: str
    mean: float
    std: float
    p05: float
    p50: float
    p95: float
    var5: float          # Value at Risk al 5% (peor caso razonable)
    cvar5: float         # Expected Shortfall: media de la cola mala
    conviction: float    # 0..1, medida por entropia
    verdict: str
    samples: int

    def to_dict(self) -> dict:
        return {
            "metric": self.metric,
            "mean": round(self.mean, 4),
            "std": round(self.std, 4),
            "p05": round(self.p05, 4),
            "p50": round(self.p50, 4),
            "p95": round(self.p95, 4),
            "var5": round(self.var5, 4),
            "cvar5": round(self.cvar5, 4),
            "conviction": round(self.conviction, 3),
            "verdict": self.verdict,
            "samples": self.samples,
        }

    def __str__(self) -> str:
        return (f"{self.metric}: {self.mean:.3f} +/- {self.std:.3f} "
                f"(p05 {self.p05:.3f}, p95 {self.p95:.3f}) | "
                f"conviccion {self.conviction:.2f} -> {self.verdict}")


def _conviction_from_samples(samples: np.ndarray) -> float:
    """
    Conviccion por dispersion relativa de la distribucion de resultados.

    Para un estimado continuo, la conviccion no es la entropia del histograma
    (una gaussiana bien determinada igual llena los bins): es cuan ANGOSTA es
    la distribucion respecto a su escala. Se usa el rango intercuantil p05-p95
    relativo a |mediana|: angosto -> conviccion alta; ancho -> hacia 0.

    (La entropia si es la medida correcta para prediccion DIRECCIONAL -- P(sube)
    vs P(baja) --, que vive en compare(); aqui el objeto es un valor, no un
    signo.)
    """
    if len(samples) < 2 or np.allclose(samples, samples[0]):
        return 1.0
    p05, p50, p95 = np.percentile(samples, [5, 50, 95])
    scale = max(abs(p50), np.std(samples), 1e-9)
    rel_spread = (p95 - p05) / scale
    # rel_spread ~0 -> conviccion 1; ~1 (banda tan ancha como la escala) -> baja
    return float(1.0 / (1.0 + 2.5 * rel_spread))


class EstimationEngine:
    """
    Estima el resultado de aplicar unos parametros, con incertidumbre.

    Uso::

        eng = EstimationEngine(seed=0)
        est = eng.estimate(
            "par_motor", metric=modelo_par,
            params=np.array([30, 0.85, 1.8]),
            uncertainty=np.array([2, 0.03, 0.1]))   # +/- de cada parametro
        print(est)   # par: 102.3 +/- 4.1 | conviccion 0.71 -> aplicar con margen
    """

    def __init__(self, seed: int = 0, n_samples: int = 4000) -> None:
        self.rng = np.random.default_rng(seed)
        self.n_samples = n_samples

    def estimate(
        self,
        metric: str,
        model: MetricFn,
        params: np.ndarray,
        uncertainty: np.ndarray,
        *,
        higher_is_better: bool = True,
        conviction_floor: float = 0.3,
    ) -> Estimate:
        """
        Monte Carlo: perturba los parametros segun su incertidumbre, evalua
        el modelo en cada escenario, y resume la distribucion de resultados.
        """
        params = np.asarray(params, dtype=float)
        uncertainty = np.asarray(uncertainty, dtype=float)

        draws = self.rng.normal(
            params, np.maximum(uncertainty, 1e-9),
            size=(self.n_samples, len(params)))
        results = np.array([model(row) for row in draws])

        mean = float(results.mean())
        std = float(results.std())
        p05, p50, p95 = (float(np.percentile(results, q)) for q in (5, 50, 95))

        # cola mala: si mas es mejor, el riesgo esta abajo; si menos es mejor
        # (EGT, consumo), arriba
        tail = results <= np.percentile(results, 5) if higher_is_better \
            else results >= np.percentile(results, 95)
        var5 = p05 if higher_is_better else p95
        cvar5 = float(results[tail].mean()) if tail.any() else var5

        conviction = _conviction_from_samples(results)
        verdict = self._verdict(conviction, conviction_floor)

        return Estimate(metric, mean, std, p05, p50, p95, var5, cvar5,
                        conviction, verdict, self.n_samples)

    def compare(
        self,
        metric: str,
        model: MetricFn,
        baseline: np.ndarray,
        candidate: np.ndarray,
        uncertainty: np.ndarray,
        *,
        higher_is_better: bool = True,
    ) -> dict:
        """
        Probabilidad de que el candidato sea mejor que el baseline, medida
        sobre los mismos escenarios. Honesta: si la mejora no se separa del
        ruido, la probabilidad queda cerca de 0.5 y lo dice.
        """
        unc = np.asarray(uncertainty, dtype=float)
        n = self.n_samples
        sigma = np.maximum(unc, 1e-9)
        # ruido INDEPENDIENTE para cada uno: asi una diferencia menor al ruido
        # se lava y la probabilidad queda en ~0.5, que es la respuesta honesta.
        # Con ruido compartido, un delta minimo siempre "ganaria".
        noise_b = self.rng.normal(0, sigma, size=(n, len(unc)))
        noise_c = self.rng.normal(0, sigma, size=(n, len(unc)))
        base = np.array([model(baseline + z) for z in noise_b])
        cand = np.array([model(candidate + z) for z in noise_c])
        better = (cand > base) if higher_is_better else (cand < base)
        p = float(better.mean())
        delta = float((cand - base).mean())
        return {
            "metric": metric,
            "p_candidate_better": round(p, 3),
            "mean_delta": round(delta, 4),
            "verdict": (
                "mejora clara" if p > 0.8 else
                "mejora probable" if p > 0.6 else
                "sin diferencia significativa (no vale el cambio)" if p > 0.4 else
                "el candidato es peor"
            ),
        }

    @staticmethod
    def _verdict(conviction: float, floor: float) -> str:
        if conviction < floor:
            return "baja conviccion (~aleatorio): no actuar por este resultado"
        if conviction < 0.6:
            return "conviccion moderada: aplicar con margen y verificar"
        return "conviccion alta: resultado consistente"
