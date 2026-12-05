"""Prueba del historial de escaneos (registro, tendencia de voltaje)."""
import sys, tempfile, os
sys.path.insert(0, "/home/user/allansolis/soler-obd2-ai-scanner")
from backend.obd.scan_history import ScanHistory

ok = fail = 0
def check(label, cond, got=None):
    global ok, fail
    if cond: ok += 1; print(f"  ok   {label}")
    else: fail += 1; print(f"  FALLA {label}" + (f" (obtenido={got!r})" if got is not None else ""))

tmp = os.path.join(tempfile.mkdtemp(), "hist.json")
h = ScanHistory(path=tmp)

print("1. Registrar escaneos (voltaje bajando, como el W204)")
h.record(vin="WDD2040541A1", voltage=12.4, dtc_codes=[], sensor_count=5)
h.record(vin="WDD2040541A1", voltage=11.6, dtc_codes=["U0155"], sensor_count=5)
h.record(vin="WDD2040541A1", voltage=10.8, dtc_codes=["U0155", "P0562"], sensor_count=5)
recs = h.all()
check("guarda los 3 registros", len(recs) == 3, len(recs))
check("ultimo con 2 DTCs", recs[-1].dtc_count == 2)

print("2. Tendencia de voltaje")
trend = h.voltage_trend()
check("tendencia con 3 puntos", len(trend) == 3)
check("detecta que el voltaje EMPEORA", h.voltage_worsening() is True)

print("3. Persistencia (releer de disco)")
h2 = ScanHistory(path=tmp)
check("relee los 3 registros", len(h2.all()) == 3)

print("4. No rompe si no hay datos")
empty = ScanHistory(path=os.path.join(tempfile.mkdtemp(), "none.json"))
check("historial vacio sin error", empty.all() == [])
check("tendencia indefinida con <2 puntos", empty.voltage_worsening() is None)

print(f"\n{ok} pasaron, {fail} fallaron")
sys.exit(1 if fail else 0)
