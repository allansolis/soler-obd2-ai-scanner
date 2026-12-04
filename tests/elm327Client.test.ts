/**
 * Prueba del cliente OBD del teléfono (camino B) contra el emulador real.
 *
 * Camino de datos:
 *   Elm327Client (TS) -> WifiChannel -> RawSocket (net.Socket) -> TCP
 *     -> elm_tcp_bridge.py -> pty -> emulador ELM327 vendorizado
 *
 * Es el mismo emulador que valida el stack Python; aquí probamos que la
 * lógica OBD portada a TypeScript inicializa, lee voltaje, VIN, códigos y
 * sensores correctamente.
 *
 * Se compila y corre con esbuild+node (ver tests/run_mobile.sh).
 */
import net from 'node:net'
import { Elm327Client } from '../frontend/src/obd/elm327Client'
import { WifiChannel, type RawSocket } from '../frontend/src/obd/channels/wifiChannel'

const PORT = Number(process.env.BRIDGE_PORT || 35055)

function nodeSocket(): RawSocket {
  const s = new net.Socket()
  let onData: (b: Uint8Array) => void = () => {}
  s.on('data', (d) => onData(new Uint8Array(d)))
  return {
    connect: (host, port) =>
      new Promise((res, rej) => {
        s.once('error', rej)
        s.connect(port, host, () => res())
      }),
    send: (bytes) =>
      new Promise((res, rej) => s.write(Buffer.from(bytes), (e) => (e ? rej(e) : res()))),
    onData: (cb) => { onData = cb },
    close: () => new Promise((res) => { s.end(() => res()); s.destroy() }),
  }
}

let ok = 0, fail = 0
function check(label: string, cond: boolean, got?: unknown) {
  if (cond) { ok++; console.log(`  ok   ${label}`) }
  else { fail++; console.log(`  FALLA ${label}${got !== undefined ? ` (obtenido=${JSON.stringify(got)})` : ''}`) }
}

async function main() {
  const ch = new WifiChannel(nodeSocket, '127.0.0.1', PORT)
  await ch.open()
  const client = new Elm327Client(ch)

  console.log('1. Inicializar el ELM327')
  const { id, protocol } = await client.init()
  console.log(`     id=${id} protocolo=${protocol}`)
  check('se identifica como ELM327', /ELM327/i.test(id), id)

  console.log('2. Voltaje (ATRV)')
  const v = await client.voltage()
  console.log(`     ${v} V`)
  check('voltaje numérico > 0', typeof v === 'number' && v > 0, v)

  console.log('3. Sensores (modo 01)')
  const sensors = await client.sensors()
  const rpm = sensors.find((s) => s.pid === '0C')
  console.log(`     ${sensors.map((s) => `${s.name}=${s.value}${s.unit}`).join(', ')}`)
  check('RPM presente y numérico', !!rpm && typeof rpm.value === 'number', rpm?.value)

  console.log('4. Códigos (modo 03)')
  const dtcs = await client.dtcs()
  console.log(`     ${dtcs.length} código(s): ${dtcs.map((d) => d.code).join(', ') || '(ninguno)'}`)
  check('dtcs() corre sin excepción y devuelve lista', Array.isArray(dtcs))

  console.log('5. Barrera de borrado (modo 04)')
  const noClear = await client.clearDtcs('porfa')
  check('no borra sin la frase exacta', noClear === false, noClear)

  await client.close()
  console.log(`\n${ok} pasaron, ${fail} fallaron`)
  process.exit(fail ? 1 : 0)
}

main().catch((e) => { console.error(e); process.exit(1) })
