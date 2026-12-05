import sys, asyncio
sys.path.insert(0, "/home/user/allansolis/soler-obd2-ai-scanner")

class FakeSerial:
    """ELM327 simulado: responde AT y peticiones UDS con ISO-TP visible."""
    def __init__(self, *a, **k):
        self.is_open = True
        self._out = bytearray()
        self.sent = []
        self.responses = {
            "10 03":        "7E8 06 50 03 00 32 01 F4",
            "22 F1 90":     "7E8 10 14 62 F1 90 57 44 44\n7E8 21 47 46 35 4A 39 31 42\n7E8 22 31 32 33 34 35 36 37",
            "19 02 FF":     "7E8 10 0A 59 02 FF 01 23 45\n7E8 21 08 06 71 22 2F 00 00",
            "3E 00":        "7E8 02 7E 00",
            "22 F1 88":     "7EA 03 7F 22 31",
        }
    def write(self, data):
        cmd = data.decode().strip()
        self.sent.append(cmd)
        body = self.responses.get(cmd, "OK" if cmd.upper().startswith("AT") else "NO DATA")
        self._out += (body + "\r\r>").encode()
    def read(self, n=1):
        if not self._out: return b""
        chunk, self._out = bytes(self._out[:n]), self._out[n:]
        return chunk
    def close(self): self.is_open = False

import serial
serial.Serial = FakeSerial

from backend.obd.elm327_transport import ELM327Transport, discover_modules
from backend.ecu_drivers.uds_driver import UDSDriver, UDSConfig

ok = fail = 0
def check(label, got, want):
    global ok, fail
    if got == want: ok += 1; print(f"  ok   {label}")
    else: fail += 1; print(f"  FALLA {label}: esperado={want!r} obtenido={got!r}")

async def main():
    t = ELM327Transport("/dev/fake")
    await t.open()
    print("1. Inicializacion del adaptador")
    check("mando ATSP6", "ATSP6" in t._serial.sent, True)
    check("mando ATCAF1", "ATCAF1" in t._serial.sent, True)
    check("header 7E0", "ATSH7E0" in t._serial.sent, True)
    check("filtro 7E8", "ATCRA7E8" in t._serial.sent, True)

    print("2. UDSDriver del repo sobre este transporte")
    d = UDSDriver(t, UDSConfig(tx_id=0x7E0, rx_id=0x7E8))

    vin = await d.read_data_by_identifier(0xF190)
    check("VIN por DID F190", vin.decode("ascii"), "WDDGF5J91B1234567")

    dtcs = await d.read_dtc_information(status_mask=0xFF)
    check("servicio 0x19 responde", dtcs[:2].hex().upper(), "02FF")

    print("3. Respuesta negativa propagada como excepcion del repo")
    from backend.ecu_drivers.base_driver import NegativeResponseError
    try:
        await d.read_data_by_identifier(0xF188)
        check("0x7F lanza NegativeResponseError", "no lanzo", "lanzo")
    except NegativeResponseError as e:
        check("0x7F lanza NegativeResponseError", True, True)
        check("nrc 0x31 preservado", e.nrc, 0x31)
    except Exception as e:
        check("0x7F lanza NegativeResponseError", f"{type(e).__name__}", "NegativeResponseError")

    print("4. Descubrimiento de modulos")
    found = await discover_modules(t, candidates=[0x7E0, 0x7E1])
    check("encontro 0x7E0", any(m["request_id"] == "0x7E0" for m in found), True)
    check("etiqueta conocida", found[0]["guess"].startswith("ECU motor"), True)

    print("5. Barrera de voltaje")
    from backend.obd.elm327_transport import UnsafeOperation
    t._serial.responses["ATRV"] = "10.4V"
    try:
        await t.assert_safe_voltage()
        check("aborta con 10.4 V", "no abortó", "abortó")
    except UnsafeOperation as e:
        check("aborta con 10.4 V", "11.5" in str(e), True)
    t._serial.responses["ATRV"] = "12.6V"
    check("acepta 12.6 V", await t.assert_safe_voltage(), 12.6)

    await t.close()
    print(f"\n{ok} pasaron, {fail} fallaron")
    return 1 if fail else 0

sys.exit(asyncio.run(main()))
