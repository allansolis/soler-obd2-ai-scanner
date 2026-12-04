#!/usr/bin/env python3
"""
SOLER OBD2 AI Scanner - Lanzador minimo para probar en el carro

Sirve la INTERFAZ y la API de conexion juntas en un solo puerto, sin el stack
pesado del backend completo. Es lo que usas con el adaptador pegado al carro:

    # 1. construir la interfaz una vez
    cd frontend && npm install && npm run build && cd ..
    # 2. dependencias minimas del escaner
    pip install fastapi uvicorn obd pyserial
    # 3. levantar
    python scan_server.py
    # 4. abrir http://localhost:8000  ->  menu "Conectar"

Desde el telefono (camino A): abrir http://IP-DE-LA-PC:8000 en el navegador
del celular (misma red WiFi), o configurar esa IP en Ajustes -> Servidor de
la app.

Solo expone la conexion al vehiculo (buscar/emparejar/escanear/borrar). Para
el backend completo (IA, mapas, Drive, etc.) usar `python -m backend.main`.
"""
from __future__ import annotations

import importlib.util
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

# Cargar routes_connect aislado para no arrastrar el server completo
# (sqlalchemy, etc.) via backend/api/__init__.py.
_spec = importlib.util.spec_from_file_location(
    "soler_routes_connect", ROOT / "backend" / "api" / "routes_connect.py")
_mod = importlib.util.module_from_spec(_spec)
sys.modules["soler_routes_connect"] = _mod
_spec.loader.exec_module(_mod)

app = FastAPI(title="SOLER OBD2 - Escaner")
app.add_middleware(
    CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])
app.include_router(_mod.router)

# Servir la interfaz construida (frontend/dist), si existe.
_dist = ROOT / "frontend" / "dist"
if _dist.is_dir():
    app.mount("/", StaticFiles(directory=str(_dist), html=True), name="ui")
else:
    @app.get("/")
    def _no_ui() -> dict:
        return {
            "error": "La interfaz no esta construida.",
            "fix": "cd frontend && npm install && npm run build",
            "api": "La API de conexion igual funciona en /api/connect/*",
        }


def main() -> None:
    import uvicorn
    host = os.environ.get("SOLER_HOST", "0.0.0.0")   # 0.0.0.0 => accesible desde el telefono
    port = int(os.environ.get("SOLER_PORT", "8000"))
    print(f"SOLER OBD2 escaner en http://{host}:{port}  (menu 'Conectar')")
    uvicorn.run(app, host=host, port=port, log_level="info")


if __name__ == "__main__":
    main()
