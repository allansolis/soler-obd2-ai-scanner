/**
 * Canal WiFi para ELM327 WiFi (el adaptador crea su propia red y escucha en
 * un socket TCP, típico 192.168.0.10:35000). Es el más cross-platform: sirve
 * en Android y iPhone.
 *
 * El WebView no abre TCP crudo por sí solo, así que el socket lo provee un
 * plugin nativo. Para no atarnos a un plugin concreto (y para poder testear),
 * el canal recibe una fábrica de `RawSocket`: en Node se inyecta uno sobre
 * `net.Socket`; en el teléfono, uno sobre el plugin TCP de Capacitor. La
 * lógica de texto es la misma y es la que se prueba.
 */
import type { ObdChannel } from './types'

export interface RawSocket {
  connect(host: string, port: number): Promise<void>
  send(bytes: Uint8Array): Promise<void>
  onData(cb: (bytes: Uint8Array) => void): void
  close(): Promise<void>
}

export type RawSocketFactory = () => RawSocket

export class WifiChannel implements ObdChannel {
  private sock: RawSocket
  private cb: ((chunk: string) => void) | null = null

  constructor(
    factory: RawSocketFactory,
    private host = '192.168.0.10',
    private port = 35000,
  ) {
    this.sock = factory()
    this.sock.onData((bytes) => {
      if (this.cb) this.cb(new TextDecoder().decode(bytes))
    })
  }

  async open(): Promise<void> {
    await this.sock.connect(this.host, this.port)
  }

  async write(data: string): Promise<void> {
    await this.sock.send(new TextEncoder().encode(data))
  }

  onData(cb: (chunk: string) => void): void {
    this.cb = cb
  }

  async close(): Promise<void> {
    await this.sock.close()
  }
}
