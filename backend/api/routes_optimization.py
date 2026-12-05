"""
SOLER OBD2 AI Scanner - Rutas de la parte de optimizacion

Expone por HTTP los modulos de la parte de optimizacion: deteccion de
anomalias, estimaciones con conviccion y diseno inverso. Son de SOLO
LECTURA/CALCULO: analizan y estiman, no escriben al carro. Lo que escribe
(reset, flasheo) vive detras de las barreras de backup y confirmacion, no
aqui.
"""

from __future__ import annotations

import numpy as np
from fastapi import APIRouter
from pydantic import BaseModel

from backend.optimization.anomaly import TelemetryAnalyzer
from backend.optimization.estimation import EstimationEngine
from backend.optimization.inverse_design import (
    DesignProblem, CoordinateDescent, RandomSearch, best_of,
)

router = APIRouter(prefix="/api/optimization", tags=["optimization"])


class AnomalyRequest(BaseModel):
    signals: dict[str, list[float]] | None = None
    sample_rate: float = 1.0


@router.post("/anomalies")
def detect_anomalies(req: AnomalyRequest) -> dict:
    """Analiza series de sensores y devuelve las anomalias encontradas."""
    an = TelemetryAnalyzer(sample_rate=req.sample_rate)
    signals = req.signals or _demo_signals()
    for name, series in signals.items():
        an.add(name, np.asarray(series, dtype=float))
    return an.analyze().to_dict()


class EstimateRequest(BaseModel):
    metric: str = "par_motor"
    params: list[float]
    uncertainty: list[float]
    higher_is_better: bool = True


@router.post("/estimate")
def estimate(req: EstimateRequest) -> dict:
    """Estima el resultado de unos parametros con su incertidumbre."""
    p = np.asarray(req.params, dtype=float)

    def model(x):  # modelo lineal de ejemplo; el real lo inyecta el tuner
        return float(np.sum(x))

    eng = EstimationEngine()
    est = eng.estimate(req.metric, model, p,
                       np.asarray(req.uncertainty, dtype=float),
                       higher_is_better=req.higher_is_better)
    return est.to_dict()


class DesignRequest(BaseModel):
    names: list[str]
    lower: list[float]
    upper: list[float]
    target: list[float]
    budget: int = 400


@router.post("/inverse-design")
def inverse_design(req: DesignRequest) -> dict:
    """
    Busca el diseno que mas se acerca a un objetivo, con los baselines
    clasicos. La herramienta cuantica del usuario se enchufa aparte y solo
    si gana al baseline.
    """
    target = np.asarray(req.target, dtype=float)

    def objective(x):
        return -float(np.sum((x - target) ** 2))

    problem = DesignProblem(
        names=req.names, lower=req.lower, upper=req.upper, objective=objective)
    result = best_of(
        [RandomSearch(seed=1), CoordinateDescent(seed=1)], problem, req.budget)
    return result.to_dict(problem)


def _demo_signals() -> dict[str, list[float]]:
    """Senales de demostracion para cuando no se envian reales."""
    rng = np.random.default_rng(0)
    return {
        "rpm": (800 + rng.normal(0, 5, 500)).tolist(),
        "coolant": (90 + 0.05 * np.arange(500) + rng.normal(0, 1, 500)).tolist(),
        "map_sensor": (100 + rng.normal(0, 2, 500)).tolist(),
    }
