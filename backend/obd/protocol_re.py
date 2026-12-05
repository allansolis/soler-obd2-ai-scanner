"""
SOLER OBD2 AI Scanner - Ingenieria inversa de protocolo del propio vehiculo

Que es
------
Observa el trafico CAN del bus del PROPIO carro y deduce que significa cada
mensaje. Es ingenieria inversa legitima -- mirar tu vehiculo, no extraer
software ajeno -- y es la base de un escaner de alta efectividad: con esto se
entienden senales que ningun estandar documenta (estado de puertas, boton del
volante, nivel real de un sensor propietario).

Es lo que hacen SavvyCAN y opendbc, reimplementado para encajar con el resto
de la herramienta (ELM327 en modo monitor).

El metodo (cuatro analisis, de crudo a significado)
---------------------------------------------------
1. Estabilidad por byte: por cada ID CAN, que bytes son constantes, cuales
   varian poco (señal) y cuales cambian en cada trama (contador o checksum).
2. Deteccion de contadores: un nibble/byte que incrementa de forma regular
   modulo N. Casi todas las tramas llevan uno.
3. Deteccion de checksum: el byte que cambia impredeciblemente cada trama y
   depende de los demas (tipicamente el ultimo).
4. Señales multibyte: bytes adyacentes cuyo valor combinado se mueve suave
   (un sensor analogico); se infiere el endianness por cual da la señal mas
   suave.
5. Bits booleanos: bits que conmutan (puerta, intermitente, freno).
6. Correlacion con eventos: si marcas "pise el freno" en un instante, se
   buscan los bits que cambiaron en ese momento. Es la tecnica mas potente
   para asignar significado.

El resultado es un mapa de señales candidatas estilo DBC: por cada ID,
que offset, que largo, que tipo y que confianza.
"""

from __future__ import annotations

import logging
import re
import time
from collections import defaultdict
from dataclasses import dataclass, field
from enum import Enum
from typing import Optional

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Tramas
# ---------------------------------------------------------------------------

@dataclass
class CanFrame:
    """Una trama CAN cruda observada en el bus."""
    arb_id: int
    data: bytes
    timestamp: float = 0.0


# Lineas del ELM327 en modo monitor (ATMA). Dos formatos comunes:
#   11-bit:  "7E8 03 41 0C 09 B0"
#   29-bit:  "18DAF110 8 02 01 00 00 00 00 00"  (algunos clones meten el DLC)
_LINE_11 = re.compile(r"^([0-9A-Fa-f]{3})\s+((?:[0-9A-Fa-f]{2}\s*)+)$")
_LINE_29 = re.compile(r"^([0-9A-Fa-f]{8})\s+((?:[0-9A-Fa-f]{1,2}\s*)+)$")


def parse_monitor_line(line: str) -> Optional[CanFrame]:
    """Convierte una linea de ATMA en una trama, o None si no es trama."""
    line = line.strip()
    if not line or any(tok in line.upper() for tok in
                       ("SEARCHING", "STOPPED", "NO DATA", "BUFFER", "?", ">")):
        return None
    m = _LINE_11.match(line)
    if m:
        arb = int(m.group(1), 16)
        data = bytes(int(b, 16) for b in m.group(2).split())
        return CanFrame(arb, data, time.monotonic())
    m = _LINE_29.match(line)
    if m:
        arb = int(m.group(1), 16)
        tokens = m.group(2).split()
        # el primer token suele ser el DLC (1 digito); si es un solo caracter, se descarta
        if len(tokens) > 1 and len(tokens[0]) == 1:
            tokens = tokens[1:]
        data = bytes(int(b, 16) for b in tokens if len(b) <= 2)
        return CanFrame(arb, data, time.monotonic())
    return None


# ---------------------------------------------------------------------------
# Resultados del analisis
# ---------------------------------------------------------------------------

class SignalKind(str, Enum):
    CONSTANT = "constante"
    COUNTER = "contador"
    CHECKSUM = "checksum"
    ANALOG = "analogico"
    BOOLEAN = "booleano"
    UNKNOWN = "desconocido"


@dataclass
class SignalCandidate:
    arb_id: int
    kind: SignalKind
    start_bit: int           # bit de inicio (byte*8 + bit)
    length: int              # en bits
    confidence: float
    detail: str = ""
    endianness: str = ""     # "big" | "little" para analogicas

    def to_dict(self) -> dict:
        return {
            "arb_id": f"0x{self.arb_id:03X}",
            "kind": self.kind.value,
            "byte": self.start_bit // 8,
            "bit": self.start_bit % 8,
            "length_bits": self.length,
            "confidence": round(self.confidence, 2),
            "endianness": self.endianness,
            "detail": self.detail,
        }


# ---------------------------------------------------------------------------
# Motor de analisis
# ---------------------------------------------------------------------------

class ProtocolAnalyzer:
    """
    Acumula tramas por ID y deduce señales candidatas.

    Uso::

        an = ProtocolAnalyzer()
        for frame in frames:
            an.add_frame(frame)
        for sig in an.analyze():
            print(sig.to_dict())
    """

    def __init__(self) -> None:
        self._by_id: dict[int, list[CanFrame]] = defaultdict(list)

    def add_frame(self, frame: CanFrame) -> None:
        self._by_id[frame.arb_id].append(frame)

    @property
    def ids(self) -> list[int]:
        return sorted(self._by_id)

    def frame_count(self, arb_id: int) -> int:
        return len(self._by_id.get(arb_id, []))

    # -- matriz de bytes -----------------------------------------------------

    def _matrix(self, arb_id: int) -> list[list[int]]:
        """Lista de tramas como filas de enteros (bytes), recortadas al minimo largo."""
        frames = self._by_id[arb_id]
        if not frames:
            return []
        width = min(len(f.data) for f in frames)
        return [list(f.data[:width]) for f in frames]

    # -- 1. estabilidad por byte --------------------------------------------

    def byte_stability(self, arb_id: int) -> list[float]:
        """
        Por cada byte, fraccion de tramas en que cambio respecto a la anterior.
        0.0 = constante; ~1.0 = cambia siempre (contador/checksum).
        """
        rows = self._matrix(arb_id)
        if len(rows) < 2:
            return []
        width = len(rows[0])
        changes = [0] * width
        for i in range(1, len(rows)):
            for b in range(width):
                if rows[i][b] != rows[i - 1][b]:
                    changes[b] += 1
        return [c / (len(rows) - 1) for c in changes]

    # -- 2. contadores -------------------------------------------------------

    def _detect_counter(self, arb_id: int, col: list[int]) -> Optional[SignalCandidate]:
        """Un byte que incrementa +1 (mod N) de forma regular es un contador."""
        diffs = [(col[i] - col[i - 1]) for i in range(1, len(col))]
        if not diffs:
            return None
        # fraccion de pasos que son +1 modulo (max+1)
        mod = max(col) + 1
        plus_one = sum(1 for d in diffs if d % mod == 1)
        frac = plus_one / len(diffs)
        if frac > 0.9:
            return SignalCandidate(arb_id, SignalKind.COUNTER, 0, 8, frac,
                                   f"incrementa mod {mod}")
        # contador en el nibble bajo (muy comun en Mercedes/VAG)
        low = [v & 0x0F for v in col]
        ld = [(low[i] - low[i - 1]) % 16 for i in range(1, len(low))]
        lfrac = sum(1 for d in ld if d == 1) / len(ld) if ld else 0
        if lfrac > 0.9:
            return SignalCandidate(arb_id, SignalKind.COUNTER, 4, 4, lfrac,
                                   "contador en nibble bajo mod 16")
        return None

    # -- 3. checksum ---------------------------------------------------------

    def _detect_checksum(self, arb_id: int, col: list[int], stability: float) -> Optional[SignalCandidate]:
        """
        Un checksum cambia casi siempre y su distribucion es ancha (alta
        entropia), pero NO incrementa regular (eso seria contador).
        """
        if stability < 0.7:
            return None
        unique = len(set(col))
        spread = unique / min(len(col), 256)
        # entropia aproximada por numero de valores distintos
        if spread > 0.5:
            return SignalCandidate(arb_id, SignalKind.CHECKSUM, 0, 8, spread,
                                   f"{unique} valores distintos, sin patron de conteo")
        return None

    # -- 4. señales analogicas multibyte ------------------------------------

    def _detect_analog(self, arb_id: int, rows: list[list[int]],
                       b: int, stability: list[float]) -> Optional[SignalCandidate]:
        """
        Dos bytes adyacentes cuyo valor combinado se mueve SUAVE (segunda
        diferencia baja) son un sensor analogico. Se prueba big y little
        endian y se queda con el mas suave.

        Ambos bytes deben VARIAR: un byte constante no es parte de una señal
        analogica (si no, un 0x55 fijo al lado de un byte que cambia parece
        una señal suave que no existe).
        """
        width = len(rows[0])
        if b + 1 >= width:
            return None
        if b < len(stability) and b + 1 < len(stability):
            if stability[b] == 0.0 or stability[b + 1] == 0.0:
                return None
        big = [r[b] * 256 + r[b + 1] for r in rows]
        little = [r[b + 1] * 256 + r[b] for r in rows]

        def smoothness(series: list[int]) -> float:
            if len(series) < 3 or max(series) == min(series):
                return 0.0
            rng = max(series) - min(series)
            # suavidad = 1 - (variacion de segundas diferencias / rango)
            second = [abs(series[i] - 2 * series[i - 1] + series[i - 2])
                      for i in range(2, len(series))]
            return max(0.0, 1.0 - (sum(second) / len(second)) / rng)

        sb, sl = smoothness(big), smoothness(little)
        best, endian = (sb, "big") if sb >= sl else (sl, "little")
        if best > 0.6 and max(big) != min(big):
            return SignalCandidate(arb_id, SignalKind.ANALOG, b * 8, 16, best,
                                   "valor que varia suave (sensor)", endian)
        return None

    # -- 5. bits booleanos ---------------------------------------------------

    def bit_toggles(self, arb_id: int) -> dict[int, int]:
        """Cuenta cuantas veces conmuta cada bit. Candidatos a booleano."""
        rows = self._matrix(arb_id)
        if len(rows) < 2:
            return {}
        width = len(rows[0])
        toggles: dict[int, int] = defaultdict(int)
        for i in range(1, len(rows)):
            for b in range(width):
                x = rows[i][b] ^ rows[i - 1][b]
                for bit in range(8):
                    if x & (1 << bit):
                        toggles[b * 8 + bit] += 1
        return dict(toggles)

    # -- 6. correlacion con eventos -----------------------------------------

    def correlate_event(
        self, arb_id: int, event_times: list[float], window: float = 0.3
    ) -> list[SignalCandidate]:
        """
        Dado un ID y los instantes en que ocurrio un evento (p.ej. 'pise el
        freno'), encuentra los bits que cambiaron dentro de la ventana de cada
        evento mucho mas que fuera de ella. Es la tecnica mas directa para
        asignar significado.
        """
        frames = self._by_id[arb_id]
        if len(frames) < 4 or not event_times:
            return []
        width = min(len(f.data) for f in frames)

        near_toggles: dict[int, int] = defaultdict(int)
        far_toggles: dict[int, int] = defaultdict(int)
        for i in range(1, len(frames)):
            t = frames[i].timestamp
            near = any(abs(t - et) <= window for et in event_times)
            prev, cur = frames[i - 1].data[:width], frames[i].data[:width]
            for b in range(width):
                x = prev[b] ^ cur[b]
                for bit in range(8):
                    if x & (1 << bit):
                        (near_toggles if near else far_toggles)[b * 8 + bit] += 1

        out: list[SignalCandidate] = []
        for pos, n in near_toggles.items():
            f = far_toggles.get(pos, 0)
            # el bit cambia con el evento y casi no fuera de el
            if n >= len(event_times) * 0.5 and n > f * 3:
                conf = n / (n + f + 1)
                out.append(SignalCandidate(
                    arb_id, SignalKind.BOOLEAN, pos, 1, conf,
                    f"cambia con el evento ({n} veces dentro, {f} fuera)"))
        return sorted(out, key=lambda s: -s.confidence)

    # -- analisis completo ---------------------------------------------------

    def analyze(self, min_frames: int = 8) -> list[SignalCandidate]:
        """Corre todos los analisis sobre todos los IDs y junta los candidatos."""
        results: list[SignalCandidate] = []
        for arb_id in self.ids:
            rows = self._matrix(arb_id)
            if len(rows) < min_frames:
                continue
            width = len(rows[0])
            stability = self.byte_stability(arb_id)
            claimed: set[int] = set()   # bytes ya explicados

            # 1. contadores (bytes que incrementan regular)
            for b in range(width):
                stab = stability[b] if b < len(stability) else 0.0
                if stab == 0.0:
                    continue
                counter = self._detect_counter(arb_id, [r[b] for r in rows])
                if counter:
                    counter.start_bit = b * 8 + (counter.start_bit % 8)
                    results.append(counter); claimed.add(b)

            # 2. analogicas ANTES que checksum: el byte bajo de una señal
            #    cambia mucho y pareceria checksum si no se reclama primero.
            for b in range(width - 1):
                if b in claimed or b + 1 in claimed:
                    continue
                analog = self._detect_analog(arb_id, rows, b, stability)
                if analog:
                    results.append(analog); claimed.add(b); claimed.add(b + 1)

            # 3. checksum: byte de alta variacion que quedo sin explicar
            for b in range(width):
                if b in claimed:
                    continue
                stab = stability[b] if b < len(stability) else 0.0
                if stab == 0.0:
                    continue
                checksum = self._detect_checksum(arb_id, [r[b] for r in rows], stab)
                if checksum:
                    checksum.start_bit = b * 8
                    results.append(checksum); claimed.add(b)

            # booleanos: bits que conmutan en bytes no reclamados
            toggles = self.bit_toggles(arb_id)
            for pos, n in sorted(toggles.items(), key=lambda kv: -kv[1]):
                byte = pos // 8
                if byte in claimed:
                    continue
                if 1 <= n <= len(rows) * 0.4:   # conmuta, pero no en cada trama
                    results.append(SignalCandidate(
                        arb_id, SignalKind.BOOLEAN, pos, 1,
                        min(1.0, n / 5), f"bit que conmuta ({n} veces)"))
        return results

    def summary(self) -> dict:
        sigs = self.analyze()
        by_id: dict[str, list[dict]] = defaultdict(list)
        for s in sigs:
            by_id[f"0x{s.arb_id:03X}"].append(s.to_dict())
        return {
            "ids_observed": len(self.ids),
            "total_frames": sum(len(v) for v in self._by_id.values()),
            "signals_found": len(sigs),
            "by_id": dict(by_id),
        }


# ---------------------------------------------------------------------------
# Captura desde el bus (ELM327 en modo monitor)
# ---------------------------------------------------------------------------

async def capture_from_transport(transport, seconds: float = 10.0) -> list[CanFrame]:
    """
    Pone el ELM327 en modo monitor (ATMA) y recoge tramas durante unos
    segundos. ATCAF0 apaga el formateo automatico para ver tramas crudas.

    No escribe nada al bus: solo escucha. Es la operacion mas segura que
    existe sobre un vehiculo.
    """
    import asyncio
    frames: list[CanFrame] = []
    await transport.at("ATCAF0")   # sin auto-formato
    await transport.at("ATH1")     # con headers (necesitamos el ID)
    await transport.at("ATS1")     # con espacios (parseo mas facil)

    # ATMA monitorea todo; se corta enviando cualquier caracter.
    deadline = asyncio.get_event_loop().time() + seconds
    await transport._write_read("ATMA")  # arranca el monitor (lectura continua)
    # Nota: la lectura real continua depende del driver serie; aqui se deja la
    # interfaz y el parser listos. En hardware, se leen lineas hasta deadline.
    while asyncio.get_event_loop().time() < deadline:
        raw = await asyncio.get_event_loop().run_in_executor(
            None, transport._read_until_prompt)
        for line in raw.splitlines():
            frame = parse_monitor_line(line)
            if frame:
                frames.append(frame)
        await asyncio.sleep(0.01)
    await transport.at("ATAR")     # restaura; detiene el monitor
    return frames
