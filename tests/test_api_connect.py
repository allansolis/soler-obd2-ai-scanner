"""
Prueba end-to-end: interfaz -> API -> emulador.

Maneja el router de conexion por HTTP real (TestClient), en modo SIMULACION,
siguiendo exactamente el flujo que hara la interfaz grafica:

    1. GET  /api/connect/bluetooth/scan      -> la PC "encuentra" el ELM327
    2. POST /api/connect/bluetooth/pair      -> empareja + abre OBD real
    3. GET  /api/connect/state               -> conectado, con voltaje/VIN
    4. POST /api/connect/scan                -> codigos + sensores
    5. POST /api/connect/clear (sin frase)   -> NO borra (barrera)
    6. POST /api/connect/disconnect          -> suelta todo

Monta una app minima con solo el router de conexion (sin DB ni routers
ajenos). Corre con `python3.13 tests/test_api_connect.py`.
"""

import sys
import importlib.util
from pathlib import Path

ROOT = "/home/user/allansolis/soler-obd2-ai-scanner"
sys.path.insert(0, ROOT)

from fastapi import FastAPI
from fastapi.testclient import TestClient

# Cargar routes_connect.py aislado: importarlo como backend.api.routes_connect
# dispararia backend/api/__init__.py, que trae todo el server (sqlalchemy,
# etc.). Sus imports son absolutos (backend.obd.*), asi que cargado con un
# nombre propio no arrastra el paquete api.
_spec = importlib.util.spec_from_file_location(
    "soler_routes_connect", Path(ROOT) / "backend" / "api" / "routes_connect.py")
_mod = importlib.util.module_from_spec(_spec)
sys.modules["soler_routes_connect"] = _mod   # para que pydantic resuelva anotaciones
_spec.loader.exec_module(_mod)
connect_router = _mod.router

ok = fail = 0
def check(label, got, want=True):
    global ok, fail
    if got == want: ok += 1; print(f"  ok   {label}")
    else: fail += 1; print(f"  FALLA {label}: esperado={want!r} obtenido={got!r}")


app = FastAPI()
app.include_router(connect_router)


def main() -> int:
    with TestClient(app) as client:
        print("1. La PC busca por Bluetooth (simulacion)")
        r = client.get("/api/connect/bluetooth/scan", params={"mode": "simulacion"})
        check("scan responde 200", r.status_code == 200)
        body = r.json()
        check("devuelve dispositivos", body["count"] >= 1)
        elms = [d for d in body["devices"] if d["is_elm327"]]
        check("encuentra el ELM327", len(elms) >= 1)
        addr = elms[0]["address"]
        print(f"     ELM327: {elms[0]['name']} @ {addr}")

        print("2. Emparejar y abrir OBD")
        r = client.post("/api/connect/bluetooth/pair",
                        json={"address": addr, "mode": "simulacion"})
        check("pair responde 200", r.status_code == 200)
        st = r.json()
        check("quedo conectado", st["connected"] is True)
        print(f"     voltaje={st.get('voltage')} VIN={st.get('vin')}")

        print("3. Estado")
        r = client.get("/api/connect/state")
        check("state conectado", r.json()["connected"] is True)

        print("4. Escaneo completo (codigos + sensores)")
        r = client.post("/api/connect/scan")
        check("scan responde 200", r.status_code == 200)
        rep = r.json()
        check("trae bloque de codigos", "dtcs" in rep)
        check("trae bloque de sensores", "sensors" in rep)
        nsens = len(rep.get("sensors", {}).get("readings", []) or
                    rep.get("sensors", {}).get("sensors", []) or [])
        print(f"     voltaje={rep.get('voltage')} sensores={nsens}")

        print("5. Borrar: razones distinguidas (bug de voltaje None)")
        r = client.post("/api/connect/clear", json={"confirmation": "porfa"})
        check("clear responde 200", r.status_code == 200)
        check("NO borro sin confirmacion", r.json()["cleared"], False)
        check("razon: sin_confirmacion", r.json().get("reason"), "sin_confirmacion")
        # con la frase correcta pero voltaje no legible (emulador) -> no borra, razon clara
        r = client.post("/api/connect/clear", json={"confirmation": "BORRAR CODIGOS"})
        check("con frase pero voltaje no legible: NO borra", r.json()["cleared"], False)
        check("razon: voltaje_no_legible", r.json().get("reason"), "voltaje_no_legible")
        # con force: SI borra cuando el voltaje no se pudo leer
        r = client.post("/api/connect/clear",
                        json={"confirmation": "BORRAR CODIGOS", "force": True})
        check("con force (voltaje no legible): SI borra", r.json()["cleared"], True)

        print("6. Desconectar")
        r = client.post("/api/connect/disconnect")
        check("disconnect responde 200", r.status_code == 200)
        check("quedo desconectado", r.json()["connected"] is False)

        print("7. Escanear sin conexion -> 409")
        r = client.post("/api/connect/scan")
        check("rechaza scan sin conexion", r.status_code == 409)

    print(f"\n{ok} pasaron, {fail} fallaron")
    return 1 if fail else 0


if __name__ == "__main__":
    sys.exit(main())
