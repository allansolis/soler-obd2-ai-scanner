/**
 * Orquestador del "modo directo" (camino B): el teléfono habla con el
 * adaptador sin PC. Elige el canal según la tecnología y arma el cliente OBD.
 * Expone una API parecida a la del backend (conectar + escanear) para que la
 * interfaz la use igual que el modo "pantalla remota".
 *
 * Qué corre dónde:
 *   - BLE:     listo para el teléfono con @capacitor-community/bluetooth-le.
 *   - WiFi:    necesita una fábrica de socket TCP (plugin nativo); se inyecta.
 *   - Clásico: necesita un plugin serie Bluetooth en Android; se inyecta.
 * El núcleo OBD (Elm327Client) está probado contra el emulador real por TCP.
 */
import { Elm327Client, type ObdDtc, type SensorReading } from './elm327Client'
import type { ChannelKind, ObdChannel } from './channels/types'
import { BleChannel, type BleOptions } from './channels/bleChannel'
import { WifiChannel, type RawSocketFactory } from './channels/wifiChannel'

export interface StandaloneScan {
  id: string
  protocol: string
  voltage: number | null
  vin: string | null
  dtcs: ObdDtc[]
  sensors: SensorReading[]
}

export interface StandaloneOptions {
  ble?: BleOptions
  wifi?: { factory: RawSocketFactory; host?: string; port?: number }
}

/** Construye el canal correcto. Lanza si falta lo que ese canal necesita. */
function buildChannel(kind: ChannelKind, opts: StandaloneOptions): ObdChannel & { open(): Promise<void> } {
  if (kind === 'ble') {
    return new BleChannel(opts.ble)
  }
  if (kind === 'wifi') {
    if (!opts.wifi?.factory) {
      throw new Error('WiFi necesita una fábrica de socket TCP (plugin nativo).')
    }
    return new WifiChannel(opts.wifi.factory, opts.wifi.host, opts.wifi.port)
  }
  throw new Error(
    'El canal Bluetooth clásico necesita un plugin serie en Android; no está cableado aún.')
}

/**
 * Conecta por el canal elegido, inicializa el ELM327 y hace un escaneo
 * completo. Devuelve el cliente abierto (para seguir usándolo) y el escaneo.
 */
export async function connectAndScan(
  kind: ChannelKind,
  opts: StandaloneOptions = {},
): Promise<{ client: Elm327Client; scan: StandaloneScan }> {
  const channel = buildChannel(kind, opts)
  await channel.open()
  const client = new Elm327Client(channel)

  const { id, protocol } = await client.init()
  const voltage = await client.voltage()
  const vin = await client.vin()
  const dtcs = await client.dtcs()
  const sensors = await client.sensors()

  return { client, scan: { id, protocol, voltage, vin, dtcs, sensors } }
}
