/**
 * Cliente ELM327 / OBD-II en TypeScript — para el "camino B": el teléfono
 * habla DIRECTO con el adaptador, sin PC.
 *
 * Es la misma lógica que el stack Python (inicializar el ELM327 con comandos
 * AT, mandar PIDs, parsear la respuesta hex), pero portada al teléfono. Es
 * agnóstica del transporte: recibe un `ObdChannel` (BLE, WiFi/TCP o Bluetooth
 * clásico) y no sabe cuál es. Así se testea en Node contra un emulador y en
 * el teléfono corre igual.
 */

import type { ObdChannel } from './channels/types'

const CR = '\r'
const PROMPT = '>'

export interface ObdDtc {
  code: string          // p.ej. "P0562"
  raw: string           // los 2 bytes crudos, hex
}

export interface SensorReading {
  pid: string
  name: string
  value: number | null
  unit: string
}

export class Elm327Client {
  private buf = ''
  private waiters: ((text: string) => void)[] = []

  constructor(private ch: ObdChannel, private timeoutMs = 4000) {
    this.ch.onData((chunk) => this.feed(chunk))
  }

  // -- flujo de bytes: acumula hasta el prompt '>' y despacha --------------

  private feed(chunk: string): void {
    this.buf += chunk
    const idx = this.buf.indexOf(PROMPT)
    if (idx >= 0) {
      const frame = this.buf.slice(0, idx)
      this.buf = this.buf.slice(idx + 1)
      const w = this.waiters.shift()
      if (w) w(frame)
    }
  }

  /** Manda un comando y espera la respuesta hasta el prompt. */
  async command(cmd: string): Promise<string> {
    await this.ch.write(cmd + CR)
    return new Promise<string>((resolve, reject) => {
      const t = setTimeout(() => {
        const i = this.waiters.indexOf(resolve as never)
        if (i >= 0) this.waiters.splice(i, 1)
        reject(new Error(`timeout esperando respuesta a "${cmd}"`))
      }, this.timeoutMs)
      this.waiters.push((text) => { clearTimeout(t); resolve(text) })
    })
  }

  // -- inicialización igual que el ELM327 real -----------------------------

  async init(): Promise<{ id: string; protocol: string }> {
    await this.command('ATZ')          // reset
    await this.command('ATE0')         // echo off
    await this.command('ATL0')         // linefeeds off
    await this.command('ATS0')         // spaces off (respuestas compactas)
    await this.command('ATH0')         // headers off (parseo OBD limpio)
    await this.command('ATSP0')        // auto-detectar protocolo
    const id = clean(await this.command('ATI'))
    // forzar deteccion mandando un PID y leer el protocolo
    await this.command('0100')
    const proto = clean(await this.command('ATDPN'))
    return { id, protocol: proto }
  }

  /** Voltaje de batería por ATRV (la barrera clave del W204). */
  async voltage(): Promise<number | null> {
    const r = clean(await this.command('ATRV'))
    const m = r.match(/([0-9]+\.[0-9]+)\s*V?/i)
    return m ? parseFloat(m[1]) : null
  }

  /** VIN por modo 09 PID 02 (multiframe ISO-TP; el ELM327 lo re-ensambla). */
  async vin(): Promise<string | null> {
    const r = await this.command('0902')
    const bytes = hexBytes(r)
    // quitar cabeceras y el eco 49 02 ...; quedarse con ASCII imprimible
    const ascii = bytes
      .map((b) => (b >= 0x20 && b <= 0x7e ? String.fromCharCode(b) : ''))
      .join('')
    const m = ascii.match(/[A-HJ-NPR-Z0-9]{17}/)   // VIN: 17, sin I/O/Q
    return m ? m[0] : null
  }

  /** Códigos almacenados por modo 03. */
  async dtcs(): Promise<ObdDtc[]> {
    const r = await this.command('03')
    return parseDtcs(hexBytes(r))
  }

  /**
   * Borra los códigos por modo 04. Exige confirmación explícita (la misma
   * disciplina del stack Python: no se borra sin la frase).
   */
  async clearDtcs(confirmation: string): Promise<boolean> {
    if (confirmation !== CLEAR_CONFIRMATION) return false
    const r = clean(await this.command('04'))
    return /44|OK/i.test(r)
  }

  /** Lee un PID del modo 01 y lo devuelve crudo (bytes). */
  async pid01(pid: number): Promise<number[]> {
    const cmd = '01' + pid.toString(16).padStart(2, '0').toUpperCase()
    return hexBytes(await this.command(cmd))
  }

  /** Instantánea de sensores críticos. */
  async sensors(): Promise<SensorReading[]> {
    const out: SensorReading[] = []
    const rpm = await this.pid01(0x0c)
    out.push({ pid: '0C', name: 'RPM', unit: 'rpm', value: decode(rpm, 0x0c) })
    const spd = await this.pid01(0x0d)
    out.push({ pid: '0D', name: 'Velocidad', unit: 'km/h', value: decode(spd, 0x0d) })
    const thr = await this.pid01(0x11)
    out.push({ pid: '11', name: 'Acelerador', unit: '%', value: decode(thr, 0x11) })
    const load = await this.pid01(0x04)
    out.push({ pid: '04', name: 'Carga motor', unit: '%', value: decode(load, 0x04) })
    const temp = await this.pid01(0x05)
    out.push({ pid: '05', name: 'Temp. refrigerante', unit: '°C', value: decode(temp, 0x05) })
    return out
  }

  async close(): Promise<void> {
    await this.ch.close()
  }
}

export const CLEAR_CONFIRMATION = 'BORRAR CODIGOS'

// --- helpers de parseo ------------------------------------------------------

function clean(s: string): string {
  return s.replace(/[\r\n>]/g, ' ').replace(/\s+/g, ' ').trim()
}

/** Extrae los bytes hex de una respuesta, ignorando 'SEARCHING', 'OK', etc. */
function hexBytes(resp: string): number[] {
  const bytes: number[] = []
  for (const line of resp.split(/[\r\n]+/)) {
    const t = line.trim()
    if (!t || /SEARCHING|UNABLE|STOPPED|NO DATA|ERROR|OK/i.test(t)) continue
    // tokens de 2 hex, o una ristra continua de hex
    const compact = t.replace(/\s+/g, '')
    if (/^[0-9A-Fa-f]+$/.test(compact) && compact.length % 2 === 0) {
      for (let i = 0; i < compact.length; i += 2) {
        bytes.push(parseInt(compact.slice(i, i + 2), 16))
      }
    }
  }
  return bytes
}

/** Modo 03: respuesta 43 nn (pares de bytes -> DTC). */
function parseDtcs(bytes: number[]): ObdDtc[] {
  const i = bytes.indexOf(0x43)
  if (i < 0) return []
  const out: ObdDtc[] = []
  for (let k = i + 1; k + 1 < bytes.length; k += 2) {
    const a = bytes[k], b = bytes[k + 1]
    if (a === 0 && b === 0) continue
    out.push({ code: dtcCode(a, b), raw: hex2(a) + hex2(b) })
  }
  return out
}

/** Dos bytes -> código tipo P0562 (SAE J2012). */
function dtcCode(a: number, b: number): string {
  const sys = ['P', 'C', 'B', 'U'][(a >> 6) & 0x3]
  const d1 = (a >> 4) & 0x3
  const d2 = a & 0xf
  const d3 = (b >> 4) & 0xf
  const d4 = b & 0xf
  return `${sys}${d1}${d2.toString(16)}${d3.toString(16)}${d4.toString(16)}`.toUpperCase()
}

/** Decodifica los PIDs comunes del modo 01 (bytes = 41 PID A B ...). */
function decode(bytes: number[], pid: number): number | null {
  const i = bytes.indexOf(0x41)
  if (i < 0 || bytes[i + 1] !== pid) return null
  const A = bytes[i + 2] ?? 0
  const B = bytes[i + 3] ?? 0
  switch (pid) {
    case 0x0c: return (A * 256 + B) / 4          // RPM
    case 0x0d: return A                          // km/h
    case 0x11: return (A * 100) / 255            // acelerador %
    case 0x04: return (A * 100) / 255            // carga %
    case 0x05: return A - 40                     // temp °C
    default: return A
  }
}

const hex2 = (n: number) => n.toString(16).padStart(2, '0')
