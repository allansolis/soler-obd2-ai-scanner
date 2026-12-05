/**
 * Canal BLE para ELM327 Bluetooth Low Energy. Usa el plugin mantenido
 * @capacitor-community/bluetooth-le. Sirve en Android y iPhone (a diferencia
 * del adaptador clásico azul, que el iPhone no permite).
 *
 * UUIDs: la mayoría de los ELM327 BLE exponen el servicio FFF0 con una
 * característica de notificación (FFF1) y una de escritura (FFF2). Algunos
 * clones usan FFF1 para ambas. Son configurables.
 */
import { BleClient, numbersToDataView, dataViewToText } from '@capacitor-community/bluetooth-le'
import type { ObdChannel } from './types'

const SERVICE = '0000fff0-0000-1000-8000-00805f9b34fb'
const NOTIFY = '0000fff1-0000-1000-8000-00805f9b34fb'
const WRITE = '0000fff2-0000-1000-8000-00805f9b34fb'

export interface BleOptions {
  service?: string
  notifyChar?: string
  writeChar?: string
  namePrefix?: string
}

export class BleChannel implements ObdChannel {
  private deviceId = ''
  private cb: ((chunk: string) => void) | null = null
  private svc: string
  private notify: string
  private wr: string

  constructor(private opts: BleOptions = {}) {
    this.svc = opts.service ?? SERVICE
    this.notify = opts.notifyChar ?? NOTIFY
    this.wr = opts.writeChar ?? WRITE
  }

  /** Pide al usuario elegir el adaptador y se conecta. */
  async open(): Promise<void> {
    await BleClient.initialize({ androidNeverForLocation: true })
    const device = await BleClient.requestDevice({
      services: [this.svc],
      namePrefix: this.opts.namePrefix,
    })
    this.deviceId = device.deviceId
    await BleClient.connect(this.deviceId, () => { this.deviceId = '' })
    await BleClient.startNotifications(this.deviceId, this.svc, this.notify, (v) => {
      if (this.cb) this.cb(dataViewToText(v))
    })
  }

  async write(data: string): Promise<void> {
    const bytes = Array.from(data).map((c) => c.charCodeAt(0))
    await BleClient.writeWithoutResponse(
      this.deviceId, this.svc, this.wr, numbersToDataView(bytes))
  }

  onData(cb: (chunk: string) => void): void {
    this.cb = cb
  }

  async close(): Promise<void> {
    if (this.deviceId) {
      try { await BleClient.stopNotifications(this.deviceId, this.svc, this.notify) } catch { /* noop */ }
      try { await BleClient.disconnect(this.deviceId) } catch { /* noop */ }
    }
    this.deviceId = ''
  }
}
