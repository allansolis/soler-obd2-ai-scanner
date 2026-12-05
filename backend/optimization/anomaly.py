"""
SOLER OBD2 AI Scanner - Deteccion de anomalias sobre telemetria

El segundo puente real con el trabajo del toolkit de fisica: aplicar
diagnosticos de series temporales a los sensores del carro para marcar
comportamiento raro. Es procesamiento de senal, no cuantica, y es util
para un scanner: una senal que se sale de su patron suele preceder una
falla.

Metodos (del toolkit Navier-Stokes -> mercado, aqui -> sensores):
  * Hurst: ¿la senal tiene memoria o es ruido? Una tendencia sostenida
    donde deberia haber ruido es sospechosa.
  * Espectro (PSD): ¿aparecio una frecuencia que no estaba? Un golpeteo
    mecanico o una oscilacion de control se ven aqui.
  * PCA entre sensores: ¿un sensor se desacoplo del resto? Cuando todos
    se mueven juntos y uno no, ese uno es el raro.
  * Z-score robusto: desviacion puntual contra la mediana movil.

Todo numpy. Sin dependencias pesadas. Son DIAGNOSTICOS descriptivos, no
veredictos: marcan donde mirar, no deciden la reparacion.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

import numpy as np


@dataclass
class AnomalyFlag:
    signal: str
    method: str
    score: float
    detail: str

    def __str__(self) -> str:
        return f"[{self.method}] {self.signal}: {self.detail} (score {self.score:.2f})"


@dataclass
class TelemetryReport:
    samples: int
    flags: list[AnomalyFlag] = field(default_factory=list)

    @property
    def clean(self) -> bool:
        return not self.flags

    def to_dict(self) -> dict:
        return {
            "samples": self.samples,
            "anomalies": [
                {"signal": f.signal, "method": f.method,
                 "score": round(f.score, 3), "detail": f.detail}
                for f in self.flags
            ],
        }


def hurst_exponent(series: np.ndarray) -> float:
    """
    Exponente de Hurst generalizado (funcion de estructura).

    Pendiente de log(desviacion de las diferencias rezagadas) vs log(rezago).
    Calibrado y medido: random walk ~= 0.5, ruido blanco estacionario ~= 0,
    senal fuertemente persistente -> hacia 1. Mide memoria, no deriva lineal
    (para eso esta trend_strength).
    """
    series = np.asarray(series, dtype=float)
    n = len(series)
    if n < 20:
        return float("nan")
    lags = np.arange(2, min(n // 2, 40))
    tau = np.array([np.std(series[l:] - series[:-l]) for l in lags])
    mask = tau > 0
    if mask.sum() < 2:
        return float("nan")
    return float(np.polyfit(np.log(lags[mask]), np.log(tau[mask]), 1)[0])


def trend_strength(series: np.ndarray) -> float:
    """
    Fuerza de una deriva lineal: |pendiente| en desviaciones estandar por
    el largo de la serie, dividida por el ruido. >3 es una deriva clara.

    Esto es lo que detecta "la temperatura sube y no para", que es la
    anomalia tipica de un sensor o un sistema yendose de rango.
    """
    series = np.asarray(series, dtype=float)
    n = len(series)
    if n < 8:
        return 0.0
    x = np.arange(n)
    slope = np.polyfit(x, series, 1)[0]
    residual = series - (slope * x + series.mean() - slope * x.mean())
    # piso de ruido relativo a la escala de la senal: evita numeros absurdos
    # cuando la serie sintetica no tiene ruido
    scale = np.std(series) or 1.0
    noise = max(np.std(residual), scale * 1e-3, 1e-9)
    return float(abs(slope) * n / noise)


def robust_zscores(series: np.ndarray, window: int = 25) -> np.ndarray:
    """Z-score contra mediana y MAD moviles. Robusto a outliers aislados."""
    series = np.asarray(series, dtype=float)
    n = len(series)
    if n < window:
        window = max(3, n // 2)
    scores = np.zeros(n)
    for i in range(n):
        lo = max(0, i - window)
        seg = series[lo:i + 1]
        med = np.median(seg)
        mad = np.median(np.abs(seg - med)) or 1e-9
        scores[i] = 0.6745 * (series[i] - med) / mad
    return scores


def dominant_frequency(series: np.ndarray, sample_rate: float = 1.0) -> tuple[float, float]:
    """Frecuencia de mayor energia y su fraccion del total (0..1)."""
    series = np.asarray(series, dtype=float)
    series = series - series.mean()
    if len(series) < 8 or np.allclose(series, 0):
        return 0.0, 0.0
    spectrum = np.abs(np.fft.rfft(series)) ** 2
    freqs = np.fft.rfftfreq(len(series), d=1.0 / sample_rate)
    if spectrum[1:].sum() <= 0:
        return 0.0, 0.0
    k = int(np.argmax(spectrum[1:])) + 1
    return float(freqs[k]), float(spectrum[k] / spectrum[1:].sum())


def cross_sensor_outlier(matrix: np.ndarray) -> Optional[int]:
    """
    PCA entre sensores: devuelve el indice del sensor mas desacoplado.

    matrix: (muestras, n_sensores). Si uno no carga en la componente
    principal como los demas, es el raro. None si todos van juntos.
    """
    matrix = np.asarray(matrix, dtype=float)
    if matrix.ndim != 2 or matrix.shape[1] < 3:
        return None
    normed = (matrix - matrix.mean(0)) / (matrix.std(0) + 1e-9)
    # componente principal via SVD
    _, _, vt = np.linalg.svd(normed, full_matrices=False)
    loadings = np.abs(vt[0])
    med = np.median(loadings)
    mad = np.median(np.abs(loadings - med)) or 1e-9
    z = 0.6745 * (loadings - med) / mad
    worst = int(np.argmin(z))
    return worst if z[worst] < -3.5 else None


class TelemetryAnalyzer:
    """
    Pasa senales de sensores por los diagnosticos y junta las banderas.

    Uso::

        an = TelemetryAnalyzer()
        an.add("rpm", rpm_series)
        an.add("coolant", coolant_series)
        report = an.analyze()
    """

    def __init__(self, sample_rate: float = 1.0) -> None:
        self.sample_rate = sample_rate
        self._signals: dict[str, np.ndarray] = {}

    def add(self, name: str, series: np.ndarray) -> None:
        self._signals[name] = np.asarray(series, dtype=float)

    def analyze(
        self, *, trend_hi: float = 3.0, z_hi: float = 5.0, spike_frac: float = 0.4
    ) -> TelemetryReport:
        flags: list[AnomalyFlag] = []
        n = max((len(s) for s in self._signals.values()), default=0)

        for name, series in self._signals.items():
            if len(series) < 8:
                continue

            ts = trend_strength(series)
            if ts > trend_hi:
                flags.append(AnomalyFlag(
                    name, "deriva", ts,
                    f"deriva lineal sostenida (fuerza {ts:.1f})"))

            z = robust_zscores(series)
            zmax = float(np.max(np.abs(z))) if len(z) else 0.0
            if zmax > z_hi:
                idx = int(np.argmax(np.abs(z)))
                flags.append(AnomalyFlag(
                    name, "zscore", zmax,
                    f"salto puntual en la muestra {idx}"))

            freq, frac = dominant_frequency(series, self.sample_rate)
            if frac > spike_frac and freq > 0:
                flags.append(AnomalyFlag(
                    name, "espectro", frac,
                    f"oscilacion dominante a {freq:.2f} Hz ({frac*100:.0f}% de energia)"))

        # PCA entre sensores alineados
        aligned = [s[:n] for s in self._signals.values() if len(s) >= n and n >= 8]
        names = [k for k, s in self._signals.items() if len(s) >= n and n >= 8]
        if len(aligned) >= 3:
            matrix = np.column_stack(aligned)
            worst = cross_sensor_outlier(matrix)
            if worst is not None:
                flags.append(AnomalyFlag(
                    names[worst], "pca", -4.0,
                    "sensor desacoplado del resto (posible falla de sensor)"))

        return TelemetryReport(samples=n, flags=flags)
