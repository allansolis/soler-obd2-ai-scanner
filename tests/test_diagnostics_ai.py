"""
Prueba de la inteligencia de diagnostico: explicar, priorizar y causa raiz.
"""
import sys
sys.path.insert(0, "/home/user/allansolis/soler-obd2-ai-scanner")

from backend.obd.diagnostics_ai import (
    explain_dtc, rank_dtcs, root_cause_analysis, summarize)

ok = fail = 0
def check(label, cond, got=None):
    global ok, fail
    if cond: ok += 1; print(f"  ok   {label}")
    else: fail += 1; print(f"  FALLA {label}" + (f" (obtenido={got!r})" if got is not None else ""))


print("1. explain_dtc de un codigo conocido (P0420)")
e = explain_dtc("P0420")
check("conocido", e["known"] is True)
check("trae descripcion en espanol", bool(e["description_es"]))
check("trae causas probables", len(e["probable_causes"]) > 0)
check("trae arbol de diagnostico", len(e["diagnostic_tree"]) > 0)

print("2. explain_dtc de un codigo inventado -> honesto")
e2 = explain_dtc("P9999")
check("marcado como no conocido", e2["known"] is False)
check("no inventa descripcion", e2["description_es"] is None)

print("3. rank_dtcs ordena por gravedad")
ranked = rank_dtcs(["P0420", "U0155", "P0300"])
check("devuelve todos", len(ranked) == 3)
check("ordenado de mayor a menor gravedad",
      all(ranked[i]["rank"] >= ranked[i+1]["rank"] for i in range(len(ranked)-1)),
      [(r["code"], r["rank"]) for r in ranked])

print("4. CAUSA RAIZ: el caso del W204 (U-codes + voltaje bajo)")
rc = root_cause_analysis(["U0155", "U0101", "P0562"], voltage=10.8)
check("detecta causa raiz", rc is not None)
check("la causa es el voltaje/alimentacion", rc and "voltaje" in rc.primary.lower(), rc and rc.primary)
check("marca los U-codes como secundarios",
      rc and set(rc.secondary_codes) == {"U0155", "U0101"}, rc and rc.secondary_codes)
check("confianza alta (voltaje bajo + codigo de voltaje)", rc and rc.confidence == "alta", rc and rc.confidence)

print("5. Sin patron de causa raiz -> no inventa")
rc2 = root_cause_analysis(["P0420"], voltage=12.6)
check("no fuerza causa raiz donde no la hay", rc2 is None)

print("5b. dedup: un codigo repetido (stored+pending) aparece una sola vez")
check("rank sin duplicados", len(rank_dtcs(["P0420", "P0420", "U0155"])) == 2,
      len(rank_dtcs(["P0420", "P0420", "U0155"])))
rcd = root_cause_analysis(["U0155", "U0155", "P0562"], voltage=10.8)
check("secundarios sin duplicados", rcd and rcd.secondary_codes == ["U0155"],
      rcd and rcd.secondary_codes)

print("6. summarize combina todo")
s = summarize(["U0155", "U0101", "P0562"], voltage=10.8)
check("resumen con causa raiz", s["root_cause"] is not None)
check("resumen con codigos priorizados", s["count"] == 3)

print(f"\n{ok} pasaron, {fail} fallaron")
sys.exit(1 if fail else 0)
