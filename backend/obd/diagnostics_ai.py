"""
SOLER OBD2 AI Scanner - Inteligencia de diagnostico

Tres cosas sobre los codigos de falla, apoyadas en la base de conocimiento
(expert_knowledge.json, 240+ DTCs):

  * explain_dtc(code)        -> explicacion: descripcion, gravedad, sintomas,
                                causas probables, arbol de diagnostico, costo.
  * rank_dtcs(codes)         -> ordena por gravedad (lo critico primero).
  * root_cause_analysis(...) -> relaciona codigos entre si y con el voltaje para
                                separar la CAUSA de los EFECTOS. Ej. el caso del
                                W204: U-codes + voltaje bajo => la causa es
                                electrica; los U-codes son secundarios.

No inventa datos: si un codigo no esta en la base, lo dice.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Optional

_KB_PATH = os.path.join(os.path.dirname(__file__), "..", "knowledge_hub",
                        "expert_knowledge.json")

# gravedad -> peso (mayor = mas urgente)
_SEVERITY_RANK = {"critical": 4, "high": 3, "medium": 2, "low": 1, "": 0}


@lru_cache(maxsize=1)
def _kb() -> dict:
    try:
        with open(_KB_PATH, encoding="utf-8") as f:
            return json.load(f).get("dtc_knowledge", {})
    except Exception:
        return {}


def explain_dtc(code: str) -> dict:
    """Explicacion completa de un codigo, o un fallback honesto si no esta."""
    code = (code or "").upper().strip()
    entry = _kb().get(code)
    if not entry:
        return {
            "code": code,
            "known": False,
            "description_es": None,
            "note": "codigo no esta en la base; se reporta el crudo sin interpretar",
        }
    return {
        "code": code,
        "known": True,
        "description_es": entry.get("description_es"),
        "severity": entry.get("severity", ""),
        "symptoms": entry.get("symptoms", []),
        "probable_causes": entry.get("probable_causes", []),
        "diagnostic_tree": entry.get("diagnostic_tree", []),
        "related_components": entry.get("related_components", []),
        "cost_range_usd": entry.get("cost_range_usd"),
        "time_hours": entry.get("time_hours"),
    }


def severity_of(code: str) -> str:
    return _kb().get((code or "").upper().strip(), {}).get("severity", "")


def rank_dtcs(codes: list[str]) -> list[dict]:
    """Ordena los codigos por gravedad (critico primero), sin duplicados.

    Un mismo codigo puede venir en stored y pending a la vez; se muestra una sola
    vez.
    """
    items = []
    seen = set()
    for c in codes:
        c = c.upper().strip()
        if not c or c in seen:
            continue
        seen.add(c)
        sev = severity_of(c)
        items.append({
            "code": c,
            "severity": sev,
            "rank": _SEVERITY_RANK.get(sev, 0),
            "description_es": _kb().get(c, {}).get("description_es"),
        })
    items.sort(key=lambda x: x["rank"], reverse=True)
    return items


# --- causa raiz -------------------------------------------------------------

# codigos que significan "voltaje/alimentacion"
_VOLTAGE_DTCS = {"P0562", "P0563", "P0620", "P0621", "P0622", "P2502", "P2503"}


def _is_comm(code: str) -> bool:
    return code.upper().startswith("U")


def _is_voltage(code: str) -> bool:
    return code.upper() in _VOLTAGE_DTCS


@dataclass
class RootCause:
    primary: str                       # la causa raiz, en texto
    secondary_codes: list = field(default_factory=list)  # efectos probables
    confidence: str = "media"          # alta / media / baja
    advice: str = ""


def root_cause_analysis(codes: list[str], voltage: Optional[float] = None) -> Optional[RootCause]:
    """
    Busca patrones de causa->efecto. Hoy cubre el patron electrico (el del W204):
    voltaje caido (o codigo de voltaje) + perdidas de comunicacion U-codes =>
    la causa es la alimentacion; los U-codes son secundarios (los modulos se
    reinician/caen del bus con el voltaje bajo).
    """
    # dedup preservando orden (un codigo puede venir en stored y pending)
    codes = list(dict.fromkeys(c.upper().strip() for c in codes if c and c.strip()))
    comm = [c for c in codes if _is_comm(c)]
    volt = [c for c in codes if _is_voltage(c)]
    low_v = voltage is not None and voltage < 11.5

    if (low_v or volt) and comm:
        why = []
        if low_v:
            why.append(f"voltaje {voltage:.1f} V (bajo)")
        if volt:
            why.append("codigo(s) de voltaje: " + ", ".join(volt))
        conf = "alta" if (low_v and volt) else "media"
        return RootCause(
            primary="Problema de alimentacion/voltaje (bateria, alternador o "
                    "conexiones): " + "; ".join(why),
            secondary_codes=comm,
            confidence=conf,
            advice="Resolver el voltaje PRIMERO (test de bateria y alternador). "
                   "Los codigos U de comunicacion suelen desaparecer al "
                   "estabilizar la alimentacion; borrarlos antes no sirve.",
        )
    return None


def summarize(codes: list[str], voltage: Optional[float] = None) -> dict:
    """Resumen accionable: causa raiz (si la hay) + codigos priorizados."""
    ranked = rank_dtcs(codes)
    rc = root_cause_analysis(codes, voltage)
    return {
        "voltage": voltage,
        "root_cause": None if rc is None else {
            "primary": rc.primary,
            "secondary_codes": rc.secondary_codes,
            "confidence": rc.confidence,
            "advice": rc.advice,
        },
        "ranked_dtcs": ranked,
        "count": len(ranked),
    }
