import { useState } from 'react'
import {
  Activity,
  Cpu,
  Gauge,
  ShieldCheck,
  Sparkles,
  TrendingUp,
  AlertTriangle,
} from 'lucide-react'

const BASE_URL = 'http://localhost:8000'

type AnomalyFlag = { signal: string; method: string; score: number; detail: string }
type Estimate = {
  metric: string
  mean: number
  p05: number
  p95: number
  cvar5: number
  conviction: number
  verdict: string
}

/**
 * Laboratorio de optimizacion: superficie grafica de los modulos nuevos
 * (deteccion de anomalias, estimaciones con conviccion, estado de backups).
 * Las operaciones de escritura NO viven aqui: esta vista lee y estima; para
 * escribir a un modulo esta el flujo con BackupConfirmModal.
 */
export default function OptimizationLab() {
  const [anomalies, setAnomalies] = useState<AnomalyFlag[] | null>(null)
  const [estimate, setEstimate] = useState<Estimate | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  async function runAnomalyScan() {
    setBusy(true); setError(null)
    try {
      // En produccion estas series vienen del stream de sensores en vivo.
      const res = await fetch(`${BASE_URL}/api/optimization/anomalies`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ sample_rate: 10 }),
      })
      if (!res.ok) throw new Error(await res.text())
      const data = await res.json()
      setAnomalies(data.anomalies ?? [])
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Error de conexion con el backend')
    } finally {
      setBusy(false)
    }
  }

  async function runEstimate() {
    setBusy(true); setError(null)
    try {
      const res = await fetch(`${BASE_URL}/api/optimization/estimate`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          metric: 'par_motor',
          params: [30, 0.85, 1.8],
          uncertainty: [2, 0.03, 0.1],
        }),
      })
      if (!res.ok) throw new Error(await res.text())
      setEstimate(await res.json())
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Error de conexion con el backend')
    } finally {
      setBusy(false)
    }
  }

  const convictionColor = (c: number) =>
    c >= 0.6 ? 'text-emerald-400' : c >= 0.3 ? 'text-amber-400' : 'text-red-400'

  return (
    <div className="p-6 space-y-6 max-w-5xl mx-auto">
      <header className="flex items-center gap-3">
        <Cpu className="w-7 h-7 text-cyan-400" />
        <div>
          <h1 className="text-2xl font-semibold text-slate-100">Laboratorio de optimizacion</h1>
          <p className="text-sm text-slate-400">
            Analisis de telemetria, estimaciones con conviccion medida y diseno inverso.
          </p>
        </div>
      </header>

      {error && (
        <div className="flex items-center gap-2 rounded-lg border border-red-500/40 bg-red-500/10 p-3 text-sm text-red-300">
          <AlertTriangle className="w-4 h-4 shrink-0" />
          {error}
        </div>
      )}

      {/* Deteccion de anomalias */}
      <section className="rounded-xl border border-slate-700 bg-slate-800/50 p-5">
        <div className="mb-4 flex items-center justify-between">
          <div className="flex items-center gap-2">
            <Activity className="w-5 h-5 text-cyan-400" />
            <h2 className="font-medium text-slate-100">Deteccion de anomalias</h2>
          </div>
          <button
            onClick={runAnomalyScan}
            disabled={busy}
            className="rounded-lg bg-cyan-600 px-3 py-1.5 text-sm font-medium text-white hover:bg-cyan-500 disabled:opacity-50"
          >
            Analizar telemetria
          </button>
        </div>
        {anomalies === null ? (
          <p className="text-sm text-slate-500">
            Busca deriva sostenida, saltos, oscilaciones y sensores desacoplados.
          </p>
        ) : anomalies.length === 0 ? (
          <div className="flex items-center gap-2 text-sm text-emerald-400">
            <ShieldCheck className="w-4 h-4" /> Sin anomalias: la telemetria se ve limpia.
          </div>
        ) : (
          <ul className="space-y-2">
            {anomalies.map((a, i) => (
              <li
                key={i}
                className="flex items-start gap-3 rounded-lg border border-amber-500/30 bg-amber-500/5 p-3"
              >
                <AlertTriangle className="mt-0.5 w-4 h-4 shrink-0 text-amber-400" />
                <div>
                  <div className="text-sm font-medium text-slate-100">
                    {a.signal} <span className="text-slate-500">· {a.method}</span>
                  </div>
                  <div className="text-sm text-slate-400">{a.detail}</div>
                </div>
              </li>
            ))}
          </ul>
        )}
      </section>

      {/* Estimacion con conviccion */}
      <section className="rounded-xl border border-slate-700 bg-slate-800/50 p-5">
        <div className="mb-4 flex items-center justify-between">
          <div className="flex items-center gap-2">
            <TrendingUp className="w-5 h-5 text-cyan-400" />
            <h2 className="font-medium text-slate-100">Estimacion de resultado</h2>
          </div>
          <button
            onClick={runEstimate}
            disabled={busy}
            className="rounded-lg bg-cyan-600 px-3 py-1.5 text-sm font-medium text-white hover:bg-cyan-500 disabled:opacity-50"
          >
            Estimar
          </button>
        </div>
        {estimate === null ? (
          <p className="text-sm text-slate-500">
            Distribucion + riesgo de cola (CVaR) + conviccion. Se niega a inventar
            conviccion donde no la hay.
          </p>
        ) : (
          <div className="grid grid-cols-2 gap-4 sm:grid-cols-4">
            <Stat label="Media" value={estimate.mean.toFixed(2)} icon={<Gauge className="w-4 h-4" />} />
            <Stat label="p05 – p95" value={`${estimate.p05.toFixed(1)} – ${estimate.p95.toFixed(1)}`} />
            <Stat label="CVaR 5%" value={estimate.cvar5.toFixed(2)} />
            <div className="rounded-lg bg-slate-900/60 p-3">
              <div className="flex items-center gap-1 text-xs text-slate-500">
                <Sparkles className="w-3 h-3" /> Conviccion
              </div>
              <div className={`text-lg font-semibold ${convictionColor(estimate.conviction)}`}>
                {(estimate.conviction * 100).toFixed(0)}%
              </div>
            </div>
            <div className="col-span-2 sm:col-span-4 text-sm text-slate-300">
              {estimate.verdict}
            </div>
          </div>
        )}
      </section>

      <p className="text-xs text-slate-600">
        Las operaciones que escriben a un modulo (reset, flasheo) no viven en esta
        vista: pasan por backup previo verificado y confirmacion humana.
      </p>
    </div>
  )
}

function Stat({ label, value, icon }: { label: string; value: string; icon?: React.ReactNode }) {
  return (
    <div className="rounded-lg bg-slate-900/60 p-3">
      <div className="flex items-center gap-1 text-xs text-slate-500">
        {icon} {label}
      </div>
      <div className="text-lg font-semibold text-slate-100 tabular-nums">{value}</div>
    </div>
  )
}
