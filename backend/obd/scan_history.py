"""
SOLER OBD2 AI Scanner - Historial de escaneos

Guarda cada escaneo (fecha, voltaje, VIN, codigos, # sensores) en un archivo
JSON append-only, para ver la evolucion en el tiempo. El caso util: ver si el
VOLTAJE del W204 empeora semana a semana (la falla del usuario).

No usa base de datos: un JSON simple, facil de respaldar y leer. Si el archivo
no se puede escribir, no rompe el escaneo (degrada en silencio).
"""

from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass, asdict
from typing import Optional

_DEFAULT_PATH = os.path.join(os.path.dirname(__file__), "..", "..",
                             "data", "scan_history.json")


@dataclass
class ScanRecord:
    timestamp: float
    vin: Optional[str]
    voltage: Optional[float]
    dtc_count: int
    dtc_codes: list
    sensor_count: int
    note: str = ""

    @property
    def iso(self) -> str:
        return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(self.timestamp))


class ScanHistory:
    def __init__(self, path: Optional[str] = None) -> None:
        self.path = path or _DEFAULT_PATH

    def _load(self) -> list[dict]:
        try:
            with open(self.path, encoding="utf-8") as f:
                return json.load(f)
        except (FileNotFoundError, json.JSONDecodeError):
            return []

    def record(self, *, vin, voltage, dtc_codes, sensor_count, note="") -> ScanRecord:
        rec = ScanRecord(
            timestamp=time.time(), vin=vin, voltage=voltage,
            dtc_count=len(dtc_codes or []), dtc_codes=list(dtc_codes or []),
            sensor_count=sensor_count, note=note)
        try:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            data = self._load()
            data.append(asdict(rec))
            with open(self.path, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
        except OSError:
            pass  # degrada en silencio: el escaneo no debe fallar por el log
        return rec

    def all(self) -> list[ScanRecord]:
        return [ScanRecord(**d) for d in self._load()]

    def voltage_trend(self) -> list[tuple]:
        """(iso, voltaje) de cada escaneo con voltaje, en orden cronologico."""
        return [(r.iso, r.voltage) for r in self.all() if r.voltage is not None]

    def voltage_worsening(self) -> Optional[bool]:
        """True si el voltaje viene bajando entre el primer y el ultimo registro."""
        vs = [v for _, v in self.voltage_trend()]
        if len(vs) < 2:
            return None
        return vs[-1] < vs[0] - 0.2   # margen para ruido de lectura
