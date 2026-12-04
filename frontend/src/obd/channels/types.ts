/**
 * Transporte agnóstico para el cliente OBD del teléfono. Un `ObdChannel` es
 * un caño de texto bidireccional hacia el ELM327: se escribe un comando y
 * llegan trozos de respuesta. Cada tecnología (BLE, WiFi/TCP, Bluetooth
 * clásico) implementa esta misma interfaz.
 */
export interface ObdChannel {
  /** Escribe texto crudo al adaptador (el cliente agrega el \r). */
  write(data: string): Promise<void>
  /** Registra el callback que recibe cada trozo de texto entrante. */
  onData(cb: (chunk: string) => void): void
  /** Cierra el canal. */
  close(): Promise<void>
}

/** Una tecnología de conexión disponible en el teléfono. */
export type ChannelKind = 'ble' | 'wifi' | 'classic'

export interface ChannelInfo {
  kind: ChannelKind
  /** Dónde funciona cada una (para avisar en la interfaz). */
  androidOk: boolean
  iosOk: boolean
  label: string
  note: string
}

export const CHANNELS: ChannelInfo[] = [
  {
    kind: 'wifi', androidOk: true, iosOk: true,
    label: 'WiFi (ELM327 WiFi)',
    note: 'El adaptador crea su red; el teléfono se conecta por TCP. Sirve en Android y iPhone.',
  },
  {
    kind: 'ble', androidOk: true, iosOk: true,
    label: 'Bluetooth LE (ELM327 BLE)',
    note: 'Adaptador BLE (no el azul clásico). Sirve en Android y iPhone.',
  },
  {
    kind: 'classic', androidOk: true, iosOk: false,
    label: 'Bluetooth clásico (ELM327 azul)',
    note: 'El adaptador azul barato. Sirve en Android; el iPhone NO lo permite.',
  },
]
