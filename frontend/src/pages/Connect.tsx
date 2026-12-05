import { useState } from 'react'
import { Bluetooth, Loader2, Plug, Search, Zap, AlertTriangle, CheckCircle2, XCircle, Wifi } from 'lucide-react'
import { apiFetch } from '../hooks/useApi'

// --- tipos que devuelve el backend (routes_connect.py) ---------------------
type Mode = 'simulacion' | 'real'

interface BtDevice {
  address: string
  name: string
  is_elm327: boolean
  rssi: number | null
}
interface ScanDevicesResponse { mode: string; devices: BtDevice[]; count: number }
interface ConnectState {
  connected: boolean
  mode: string | null
  port: string | null
  protocol: string | null
  voltage: number | null
  vin: string | null
  note: string | null
}
interface Dtc {
  code: string
  description_es?: string
  description_en?: string
  severity?: string
}
interface RootCause {
  primary: string
  secondary_codes: string[]
  confidence: string
  advice: string
}
interface Intelligence {
  root_cause: RootCause | null
  ranked_dtcs?: { code: string; severity: string; description_es?: string | null }[]
}
interface FullScan {
  voltage: number | null
  vin: string | null
  dtcs: { stored?: Dtc[]; pending?: Dtc[]; permanent?: Dtc[] }
  sensors: { readings?: { name: string; value: unknown; unit?: string }[] }
  intelligence?: Intelligence
}

type Phase = 'idle' | 'scanning' | 'found' | 'pairing' | 'connected' | 'diagnosing' | 'done'

function voltageTone(v: number | null) {
  if (v == null) return { label: 'sin dato', cls: 'text-slate-400' }
  if (v < 11.5) return { label: 'BAJO — diagnóstico no fiable', cls: 'text-red-400' }
  if (v < 12.2) return { label: 'justo — vigilar batería', cls: 'text-amber-400' }
  return { label: 'OK', cls: 'text-emerald-400' }
}

export default function Connect() {
  const [mode, setMode] = useState<Mode>('simulacion')
  const [phase, setPhase] = useState<Phase>('idle')
  const [devices, setDevices] = useState<BtDevice[]>([])
  const [state, setState] = useState<ConnectState | null>(null)
  const [scan, setScan] = useState<FullScan | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [port, setPort] = useState('COM5')
  const [wifiHost, setWifiHost] = useState('192.168.0.10')
  const [wifiPort, setWifiPort] = useState('35000')
  const busy = ['scanning', 'pairing', 'diagnosing'].includes(phase)

  async function doScan() {
    setError(null); setDevices([]); setPhase('scanning')
    try {
      const r = await apiFetch<ScanDevicesResponse>(
        `/api/connect/bluetooth/scan?mode=${mode}`)
      setDevices(r.devices)
      setPhase('found')
    } catch (e) {
      setError(msg(e)); setPhase('idle')
    }
  }

  async function doPair(d: BtDevice) {
    setError(null); setPhase('pairing')
    try {
      const st = await apiFetch<ConnectState>('/api/connect/bluetooth/pair', {
        method: 'POST',
        body: JSON.stringify({ address: d.address, mode }),
      })
      setState(st)
      setPhase('connected')
    } catch (e) {
      setError(msg(e)); setPhase('found')
    }
  }

  async function doWifi() {
    setError(null); setPhase('pairing')
    try {
      const st = await apiFetch<ConnectState>('/api/connect/wifi', {
        method: 'POST',
        body: JSON.stringify({ host: wifiHost, port: Number(wifiPort) }),
      })
      setState(st)
      setPhase('connected')
    } catch (e) {
      setError(msg(e)); setPhase('idle')
    }
  }

  async function doOpenPort() {
    setError(null); setPhase('pairing')
    try {
      const st = await apiFetch<ConnectState>('/api/connect/open-port', {
        method: 'POST',
        body: JSON.stringify({ port, mode }),
      })
      setState(st)
      setPhase('connected')
    } catch (e) {
      setError(msg(e)); setPhase('idle')
    }
  }

  async function doDiagnose() {
    setError(null); setPhase('diagnosing')
    try {
      const r = await apiFetch<FullScan>('/api/connect/scan', { method: 'POST' })
      setScan(r)
      setPhase('done')
    } catch (e) {
      setError(msg(e)); setPhase('connected')
    }
  }

  async function doDisconnect() {
    try { await apiFetch('/api/connect/disconnect', { method: 'POST' }) } catch { /* noop */ }
    setState(null); setScan(null); setDevices([]); setPhase('idle')
  }

  const allDtcs = scan
    ? [...(scan.dtcs.stored ?? []), ...(scan.dtcs.pending ?? []), ...(scan.dtcs.permanent ?? [])]
    : []

  return (
    <div className="flex flex-col h-full max-w-3xl mx-auto">
      <div className="mb-6">
        <h1 className="text-3xl font-semibold text-slate-100 mb-1 flex items-center gap-2">
          <Bluetooth className="w-7 h-7 text-obd-accent" /> Conectar al vehículo
        </h1>
        <p className="text-sm text-slate-400">
          La PC busca el adaptador ELM327 por Bluetooth, se empareja y escanea — todo desde aquí.
        </p>
      </div>

      {/* Modo */}
      <div className="flex items-center gap-3 mb-6">
        <span className="text-sm text-slate-400">Modo:</span>
        {(['simulacion', 'real'] as Mode[]).map(m => (
          <button
            key={m}
            disabled={busy || phase === 'connected' || phase === 'done'}
            onClick={() => setMode(m)}
            className={`px-4 py-1.5 rounded-lg text-sm font-medium transition-colors border ${
              mode === m
                ? 'bg-obd-accent text-white border-obd-accent'
                : 'bg-obd-surface text-slate-300 border-obd-border hover:border-obd-accent/60'
            } disabled:opacity-40`}
          >
            {m === 'simulacion' ? 'Simulación (sin carro)' : 'Real (radio Bluetooth)'}
          </button>
        ))}
      </div>

      {mode === 'real' && (
        <div className="mb-5 text-xs text-amber-300/90 bg-amber-500/10 border border-amber-500/20 rounded-lg p-3">
          Modo real: necesita una radio Bluetooth y, en Linux, BlueZ (bluetoothctl + rfcomm, puede
          pedir sudo). El adaptador debe estar pegado al OBD y el carro en contacto (llave en 2).
        </div>
      )}

      {error && (
        <div className="mb-5 text-sm text-red-300 bg-red-500/10 border border-red-500/20 rounded-lg p-3 flex items-start gap-2">
          <XCircle className="w-4 h-4 mt-0.5 shrink-0" /> <span>{error}</span>
        </div>
      )}

      {/* Paso 1: buscar */}
      {(phase === 'idle' || phase === 'scanning' || phase === 'found') && (
        <button
          onClick={doScan}
          disabled={busy}
          className="mb-5 py-3 bg-obd-accent hover:bg-obd-accent/90 disabled:opacity-50 text-white font-semibold rounded-xl transition-colors flex items-center justify-center gap-2"
        >
          {phase === 'scanning'
            ? <><Loader2 className="w-5 h-5 animate-spin" /> Buscando adaptadores…</>
            : <><Search className="w-5 h-5" /> Buscar adaptador por Bluetooth</>}
        </button>
      )}

      {/* USB o puerto COM (Windows/Mac o ya emparejado) */}
      {(phase === 'idle' || phase === 'scanning' || phase === 'found') && (
        <div className="mb-4 bg-obd-surface border border-obd-border rounded-xl p-4">
          <div className="text-xs text-slate-400 mb-2 flex items-center gap-2">
            <Plug className="w-3.5 h-3.5" /> <b>USB o puerto COM</b> — adaptador USB o Bluetooth ya emparejado:
            <span className="text-slate-500">COM5 (Windows) · /dev/ttyUSB0 (USB Linux) · /dev/rfcomm0 (BT Linux)</span>
          </div>
          <div className="flex gap-2">
            <input
              type="text"
              value={port}
              onChange={e => setPort(e.target.value)}
              placeholder="COM5"
              className="flex-1 bg-obd-bg border border-obd-border rounded-lg px-3 py-2 text-sm font-mono text-white focus:outline-none focus:border-obd-accent/50"
            />
            <button
              onClick={doOpenPort}
              disabled={busy || !port.trim()}
              className="px-4 py-2 bg-obd-surface border border-obd-accent/40 hover:border-obd-accent text-obd-accent rounded-lg text-sm font-medium disabled:opacity-40 flex items-center gap-2"
            >
              <Plug className="w-4 h-4" /> Conectar
            </button>
          </div>
        </div>
      )}

      {/* WiFi (ELM327 WiFi) */}
      {(phase === 'idle' || phase === 'scanning' || phase === 'found') && (
        <div className="mb-5 bg-obd-surface border border-obd-border rounded-xl p-4">
          <div className="text-xs text-slate-400 mb-2 flex items-center gap-2">
            <Wifi className="w-3.5 h-3.5" /> <b>WiFi</b> — adaptador ELM327 WiFi (uní la PC a la red del adaptador primero):
            <span className="text-slate-500">típico 192.168.0.10 : 35000</span>
          </div>
          <div className="flex gap-2">
            <input
              type="text"
              value={wifiHost}
              onChange={e => setWifiHost(e.target.value)}
              placeholder="192.168.0.10"
              className="flex-1 bg-obd-bg border border-obd-border rounded-lg px-3 py-2 text-sm font-mono text-white focus:outline-none focus:border-obd-accent/50"
            />
            <input
              type="text"
              value={wifiPort}
              onChange={e => setWifiPort(e.target.value)}
              placeholder="35000"
              className="w-24 bg-obd-bg border border-obd-border rounded-lg px-3 py-2 text-sm font-mono text-white focus:outline-none focus:border-obd-accent/50"
            />
            <button
              onClick={doWifi}
              disabled={busy || !wifiHost.trim() || !wifiPort.trim()}
              className="px-4 py-2 bg-obd-surface border border-obd-accent/40 hover:border-obd-accent text-obd-accent rounded-lg text-sm font-medium disabled:opacity-40 flex items-center gap-2"
            >
              <Wifi className="w-4 h-4" /> Conectar
            </button>
          </div>
        </div>
      )}

      {/* Paso 2: dispositivos encontrados */}
      {devices.length > 0 && (phase === 'found' || phase === 'pairing') && (
        <div className="space-y-2 mb-5">
          <div className="text-xs uppercase tracking-wide text-slate-500">Dispositivos encontrados</div>
          {devices.map(d => (
            <button
              key={d.address}
              disabled={busy}
              onClick={() => doPair(d)}
              className={`w-full p-4 rounded-xl border text-left flex items-center justify-between transition-all disabled:opacity-50 ${
                d.is_elm327
                  ? 'bg-obd-accent/5 border-obd-accent/40 hover:border-obd-accent'
                  : 'bg-obd-surface border-obd-border hover:border-slate-500'
              }`}
            >
              <div>
                <div className="font-medium text-slate-100 flex items-center gap-2">
                  {d.name || '(sin nombre)'}
                  {d.is_elm327 && (
                    <span className="text-[10px] px-2 py-0.5 rounded-full bg-obd-accent/20 text-obd-accent">
                      ELM327
                    </span>
                  )}
                </div>
                <div className="text-xs text-slate-500 font-mono">{d.address}{d.rssi != null && ` · ${d.rssi} dBm`}</div>
              </div>
              {phase === 'pairing'
                ? <Loader2 className="w-5 h-5 animate-spin text-obd-accent" />
                : <Plug className="w-5 h-5 text-slate-500" />}
            </button>
          ))}
        </div>
      )}

      {/* Paso 3: conectado */}
      {state?.connected && (phase === 'connected' || phase === 'diagnosing' || phase === 'done') && (
        <div className="mb-5 bg-gradient-to-br from-emerald-500/10 to-obd-accent/10 border border-emerald-500/30 rounded-2xl p-6">
          <div className="flex items-center gap-2 mb-4 text-emerald-400 font-semibold">
            <CheckCircle2 className="w-5 h-5" /> Conectado {state.mode === 'simulacion' && '(simulación)'}
          </div>
          <div className="grid grid-cols-2 gap-x-6 gap-y-2 text-sm">
            <Row k="Puerto" v={state.port ?? '—'} />
            <Row k="Protocolo" v={state.protocol ?? 'auto'} />
            <Row k="VIN" v={state.vin ?? 'no disponible'} />
            <div className="flex justify-between py-1.5 border-b border-obd-border">
              <span className="text-slate-400">Voltaje</span>
              <span className={voltageTone(state.voltage).cls}>
                {state.voltage != null ? `${state.voltage.toFixed(1)} V` : '—'} · {voltageTone(state.voltage).label}
              </span>
            </div>
          </div>

          <div className="flex gap-3 mt-5">
            <button
              onClick={doDiagnose}
              disabled={busy}
              className="flex-1 py-3 bg-obd-accent hover:bg-obd-accent/90 disabled:opacity-50 text-white font-semibold rounded-xl transition-colors flex items-center justify-center gap-2"
            >
              {phase === 'diagnosing'
                ? <><Loader2 className="w-5 h-5 animate-spin" /> Escaneando el carro…</>
                : <><Zap className="w-5 h-5" /> Escanear el carro</>}
            </button>
            <button
              onClick={doDisconnect}
              className="px-5 py-3 bg-obd-surface border border-obd-border hover:border-slate-500 text-slate-300 rounded-xl transition-colors"
            >
              Desconectar
            </button>
          </div>
        </div>
      )}

      {/* Paso 4: resultados */}
      {phase === 'done' && scan && (
        <div className="space-y-5 overflow-y-auto">
          {state?.voltage != null && state.voltage < 11.5 && (
            <div className="text-sm text-red-300 bg-red-500/10 border border-red-500/30 rounded-lg p-3 flex items-start gap-2">
              <AlertTriangle className="w-4 h-4 mt-0.5 shrink-0" />
              <span>
                Voltaje bajo ({state.voltage.toFixed(1)} V). En el W204 los módulos se reinician con
                el voltaje caído: revisa batería/alternador antes de confiar en los códigos.
              </span>
            </div>
          )}

          {scan.intelligence?.root_cause && (
            <div className="text-sm bg-obd-accent/10 border border-obd-accent/30 rounded-lg p-4">
              <div className="flex items-center gap-2 text-obd-accent font-semibold mb-1">
                <Zap className="w-4 h-4" /> Causa raíz (IA) · confianza {scan.intelligence.root_cause.confidence}
              </div>
              <div className="text-slate-200">{scan.intelligence.root_cause.primary}</div>
              {scan.intelligence.root_cause.secondary_codes.length > 0 && (
                <div className="text-xs text-slate-400 mt-1">
                  Probables efectos secundarios: {scan.intelligence.root_cause.secondary_codes.join(', ')}
                </div>
              )}
              <div className="text-xs text-slate-300 mt-2">{scan.intelligence.root_cause.advice}</div>
            </div>
          )}

          <div>
            <div className="text-xs uppercase tracking-wide text-slate-500 mb-2">
              Códigos de falla ({allDtcs.length})
            </div>
            {allDtcs.length === 0 ? (
              <div className="text-sm text-emerald-400 bg-emerald-500/5 border border-emerald-500/20 rounded-lg p-3">
                Sin códigos. La computadora no reporta errores.
              </div>
            ) : (
              <div className="space-y-2">
                {allDtcs.map((d, i) => (
                  <div key={`${d.code}-${i}`} className="p-3 bg-obd-surface border border-obd-border rounded-lg">
                    <div className="font-mono font-semibold text-slate-100">{d.code}</div>
                    <div className="text-sm text-slate-400">{d.description_es || d.description_en || ''}</div>
                  </div>
                ))}
              </div>
            )}
          </div>

          <div>
            <div className="text-xs uppercase tracking-wide text-slate-500 mb-2">Sensores en vivo</div>
            <div className="grid grid-cols-2 gap-2">
              {(scan.sensors.readings ?? []).slice(0, 8).map((s, i) => (
                <div key={i} className="p-3 bg-obd-surface border border-obd-border rounded-lg">
                  <div className="text-xs text-slate-500">{s.name}</div>
                  <div className="text-slate-100 font-medium">{String(s.value)} {s.unit ?? ''}</div>
                </div>
              ))}
            </div>
          </div>
        </div>
      )}
    </div>
  )
}

function Row({ k, v }: { k: string; v: string }) {
  return (
    <div className="flex justify-between py-1.5 border-b border-obd-border">
      <span className="text-slate-400">{k}</span>
      <span className="text-slate-100 font-medium truncate ml-3">{v}</span>
    </div>
  )
}

function msg(e: unknown): string {
  return e instanceof Error ? e.message : 'Error desconocido'
}
