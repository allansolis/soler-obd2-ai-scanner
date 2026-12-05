"""
SOLER OBD2 AI Scanner - Gestor de Bluetooth

Que hace
--------
Desde el software: busca adaptadores Bluetooth, identifica el ELM327, lo
empareja y lo deja como un puerto serie (/dev/rfcommN) listo para que el
resto de la herramienta lo use igual que un USB. Es el "la PC lo busca y
conecta sola" que pidio el usuario.

Realidad del hardware
---------------------
El descubrimiento Bluetooth necesita una radio Bluetooth y permisos del
sistema. En Linux usa las herramientas de BlueZ (bluetoothctl, rfcomm). Por
eso hay DOS modos:

  * real       -> habla con BlueZ de verdad. Solo corre donde hay radio BT.
  * simulacion -> no toca hardware: devuelve un adaptador de prueba y bindea
                  un pseudo-terminal (pty) que hace de ELM327. Permite
                  probar TODA la cadena (interfaz -> API -> adaptador) sin
                  carro ni Bluetooth.

El modo se elige explicito: nada de "a veces toca hardware". La interfaz
decide, y en simulacion se dice que es simulacion.

Otros sistemas
--------------
En Windows el emparejado se hace desde Configuracion y aparece un COM; en
Mac los ELM327 Bluetooth clasicos a menudo no exponen puerto serie. Este
gestor automatiza el caso Linux (BlueZ) y, en los demas, reporta el puerto
que el usuario ya tenga, sin pretender emparejar por su cuenta.
"""

from __future__ import annotations

import asyncio
import logging
import os
import platform
import re
import shutil
from dataclasses import dataclass, field
from enum import Enum
from typing import Optional

logger = logging.getLogger(__name__)


class BtMode(str, Enum):
    REAL = "real"
    SIMULATION = "simulacion"


class BluetoothError(RuntimeError):
    pass


@dataclass
class BtDevice:
    """Un dispositivo Bluetooth visto en el escaneo."""
    address: str                 # MAC, p.ej. "00:1D:A5:68:98:8B"
    name: str = ""
    is_elm327: bool = False
    rssi: Optional[int] = None

    def to_dict(self) -> dict:
        return {"address": self.address, "name": self.name,
                "is_elm327": self.is_elm327, "rssi": self.rssi}


# Nombres tipicos con que se anuncia un ELM327 Bluetooth
_ELM_NAMES = ("OBDII", "OBD II", "OBD2", "V-LINK", "VEEPEAK", "ELM327",
              "VIECAR", "KONNWEI", "CARISTA")


def _looks_like_elm327(name: str) -> bool:
    up = (name or "").upper()
    return any(tag in up for tag in _ELM_NAMES)


class BluetoothManager:
    """
    Busca -> empareja -> bindea, con modo real o simulacion.

    Uso::

        bt = BluetoothManager(mode=BtMode.SIMULATION)
        devices = await bt.scan()
        elm = next(d for d in devices if d.is_elm327)
        port = await bt.connect(elm.address)   # /dev/rfcomm0 o el pty simulado
        # ... usar `port` con OBDConnectionManager / soler_scan ...
        await bt.release()
    """

    def __init__(self, mode: BtMode = BtMode.REAL, rfcomm_index: int = 0) -> None:
        self.mode = mode
        self.rfcomm_index = rfcomm_index
        self._bound_port: Optional[str] = None
        self._sim_emulator = None     # proceso/hilo del emulador en simulacion

    # -- 1. escanear ---------------------------------------------------------

    async def scan(self, seconds: int = 8) -> list[BtDevice]:
        """Busca dispositivos Bluetooth. Marca cuales parecen ELM327."""
        if self.mode is BtMode.SIMULATION:
            return self._sim_scan()
        return await self._real_scan(seconds)

    def _sim_scan(self) -> list[BtDevice]:
        logger.info("[sim] escaneo Bluetooth simulado")
        return [
            BtDevice("00:1D:A5:68:98:8B", "OBDII", is_elm327=True, rssi=-52),
            BtDevice("AC:3F:A4:11:22:33", "Mi Audifono", rssi=-70),
        ]

    async def _real_scan(self, seconds: int) -> list[BtDevice]:
        if platform.system() != "Linux":
            raise BluetoothError(
                "El escaneo automatico solo esta implementado en Linux (BlueZ). "
                "En Windows/Mac empareja desde el sistema y usa el puerto que "
                "aparezca.")
        if not shutil.which("bluetoothctl"):
            raise BluetoothError(
                "No se encontro 'bluetoothctl'. Instalar BlueZ: "
                "sudo apt install bluez.")
        # enciende el controlador y escanea
        await self._bctl("power on")
        await self._bctl("scan on")
        await asyncio.sleep(seconds)
        await self._bctl("scan off")
        out = await self._bctl("devices")
        devices: list[BtDevice] = []
        for line in out.splitlines():
            m = re.match(r"Device\s+([0-9A-F:]{17})\s+(.*)", line.strip())
            if m:
                addr, name = m.group(1), m.group(2)
                devices.append(BtDevice(addr, name, _looks_like_elm327(name)))
        logger.info("Escaneo BT: %d dispositivos", len(devices))
        return devices

    # -- 2. emparejar + bindear ---------------------------------------------

    async def connect(self, address: str, pin: str = "1234") -> str:
        """
        Empareja con el dispositivo y lo deja como puerto serie. Devuelve la
        ruta del puerto (/dev/rfcommN o el pty simulado).
        """
        if self.mode is BtMode.SIMULATION:
            return self._sim_connect(address)
        return await self._real_connect(address, pin)

    def _sim_connect(self, address: str) -> str:
        """
        En simulacion levanta el emulador ELM327 vendorizado sobre un pty y
        devuelve ese pty: toda la cadena de arriba funciona igual que con un
        adaptador real, pero sin hardware.
        """
        import sys, threading, time
        vendor = os.path.join(os.path.dirname(__file__), "..", "..",
                              "vendor", "ELM327-emulator")
        sys.path.insert(0, os.path.abspath(vendor))
        try:
            import elm
        except ImportError as exc:
            raise BluetoothError(
                "No se pudo cargar el emulador ELM327 para la simulacion. "
                "Esta en vendor/ELM327-emulator.") from exc
        emu = elm.Elm(batch_mode=True)
        try:
            emu.scenario = "car"
        except Exception:
            pass
        pty = emu.get_pty()
        threading.Thread(target=emu.run, daemon=True).start()
        time.sleep(1.0)
        self._sim_emulator = emu
        self._bound_port = pty
        logger.info("[sim] emparejado %s -> %s (emulador)", address, pty)
        return pty

    async def _real_connect(self, address: str, pin: str) -> str:
        await self._bctl(f"pair {address}")
        await self._bctl(f"trust {address}")
        port = f"/dev/rfcomm{self.rfcomm_index}"
        # rfcomm bind necesita privilegios; se intenta y se reporta claro si no
        proc = await asyncio.create_subprocess_exec(
            "rfcomm", "bind", str(self.rfcomm_index), address, "1",
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        _, err = await proc.communicate()
        if proc.returncode != 0 and b"already" not in err.lower():
            raise BluetoothError(
                f"No se pudo bindear {address} a {port}: "
                f"{err.decode(errors='ignore').strip()}. "
                f"Puede requerir sudo (rfcomm bind) o el dispositivo rechazo "
                f"el PIN {pin}.")
        self._bound_port = port
        logger.info("Emparejado %s -> %s", address, port)
        return port

    # -- 3. soltar -----------------------------------------------------------

    async def release(self) -> None:
        """Deshace el bind y, en simulacion, apaga el emulador."""
        if self.mode is BtMode.SIMULATION:
            if self._sim_emulator is not None:
                try:
                    self._sim_emulator.terminate()
                except Exception:
                    pass
                self._sim_emulator = None
        elif self._bound_port:
            try:
                proc = await asyncio.create_subprocess_exec(
                    "rfcomm", "release", str(self.rfcomm_index),
                    stdout=asyncio.subprocess.DEVNULL,
                    stderr=asyncio.subprocess.DEVNULL)
                await proc.communicate()
            except Exception:
                pass
        self._bound_port = None

    @property
    def port(self) -> Optional[str]:
        return self._bound_port

    # -- util ----------------------------------------------------------------

    async def _bctl(self, command: str) -> str:
        """Corre un comando de bluetoothctl y devuelve su salida."""
        proc = await asyncio.create_subprocess_exec(
            "bluetoothctl", *command.split(),
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        out, _ = await proc.communicate()
        return out.decode(errors="ignore")
