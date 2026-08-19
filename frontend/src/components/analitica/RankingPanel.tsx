import { useState } from 'react'
import { Line, LineChart, ResponsiveContainer } from 'recharts'
import {
  AlertTriangle, ChevronDown, ChevronRight, Info, Trophy, TrendingDown, TrendingUp,
} from 'lucide-react'
import type { ItemRanking, RankingData } from '../../api/analitica'
import type { KpiKey } from '../../api/indicadores'
import ChartCard, { Th, EstadoVacio } from './ChartCard'
import { SERIE_1, colorPorValor, etiquetaPorValor, fmtNum, fmtPct } from './viz'

/** En Tasa de Servicio el impacto son OPs, no unidades producidas. */
const unidadImpacto = (kpi: KpiKey) => (kpi === 'tasa_servicio' ? 'OPs' : 'und')

function Sparkline({ valores }: { valores: (number | null)[] }) {
  const serie = valores.map((v, i) => ({ i, v })).filter(p => p.v != null)
  if (serie.length < 2) return <span className="text-slate-300 text-xs">—</span>
  return (
    <div className="w-20 h-7 inline-block align-middle">
      <ResponsiveContainer width="100%" height="100%">
        <LineChart data={serie}>
          <Line
            type="monotone" dataKey="v" stroke={SERIE_1} strokeWidth={2}
            dot={false} isAnimationActive={false}
          />
        </LineChart>
      </ResponsiveContainer>
    </div>
  )
}

function Tendencia({ pts }: { pts: number | null }) {
  if (pts == null) return <span className="text-slate-300">—</span>
  const plano = Math.abs(pts) < 0.05
  if (plano) return <span className="text-slate-400 tabular-nums">0.0</span>
  const sube = pts > 0
  const Icono = sube ? TrendingUp : TrendingDown
  return (
    <span className={`inline-flex items-center gap-1 tabular-nums font-medium ${
      sube ? 'text-emerald-600' : 'text-rose-600'
    }`}>
      <Icono size={12} />{sube ? '+' : ''}{pts.toFixed(1)}
    </span>
  )
}

// ── Top N mejores ───────────────────────────────────────────

export function TopMejores({ data }: { data: RankingData }) {
  const [verExcluidas, setVerExcluidas] = useState(false)

  return (
    <ChartCard
      titulo={`Top ${data.mejores.length} mejores máquinas`}
      Icon={Trophy}
      meta={`de ${data.n_evaluadas} evaluadas`}
      nota={
        <>
          Ordenado por el valor del KPI en el período. Sólo entran máquinas con al menos{' '}
          <strong>{data.min_horas}</strong> {data.kpi === 'tasa_servicio' ? 'OPs comprometidas' : 'horas operativas'}:
          sin ese umbral, una máquina que trabajó tres horas con 100% encabezaría la lista.
        </>
      }
    >
      {!data.mejores.length ? (
        <EstadoVacio mensaje="Ninguna máquina alcanza la base mínima en este período." />
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b border-slate-100">
                <Th>#</Th>
                <Th>Máquina</Th>
                <Th align="right">Valor</Th>
                <Th align="center">Estado</Th>
                <Th align="right">vs meta</Th>
                <Th align="right">vs período ant.</Th>
                <Th align="right">Base</Th>
                <Th align="center">6 períodos</Th>
              </tr>
            </thead>
            <tbody>
              {data.mejores.map((m, i) => {
                const color = colorPorValor(m.valor, data.meta)
                return (
                  <tr
                    key={m.maquina_id}
                    className={`border-b border-slate-50 hover:bg-slate-50 transition-colors ${
                      i % 2 === 0 ? 'bg-white' : 'bg-slate-50/30'
                    }`}
                  >
                    <td className="py-2 px-3 text-slate-400 tabular-nums">{i + 1}</td>
                    <td className="py-2 px-3 font-medium text-slate-700">
                      {m.maquina_nombre ?? `#${m.maquina_id}`}
                    </td>
                    <td className="py-2 px-3 text-right font-semibold tabular-nums" style={{ color }}>
                      {m.valor.toFixed(1)}%
                    </td>
                    <td className="py-2 px-3 text-center">
                      <span
                        className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-xs font-medium"
                        style={{ backgroundColor: `${color}1f`, color }}
                      >
                        {etiquetaPorValor(m.valor, data.meta)}
                      </span>
                    </td>
                    <td className="py-2 px-3 text-right tabular-nums text-slate-500">
                      {m.gap_pts == null ? '—' : `${m.gap_pts >= 0 ? '+' : ''}${m.gap_pts.toFixed(1)}`}
                    </td>
                    <td className="py-2 px-3 text-right"><Tendencia pts={m.tendencia_pts} /></td>
                    <td className="py-2 px-3 text-right tabular-nums text-slate-400">
                      {data.kpi === 'tasa_servicio'
                        ? `${fmtNum(m.base_unidades)} OPs`
                        : `${fmtNum(m.base_horas, 1)} h`}
                    </td>
                    <td className="py-2 px-3 text-center"><Sparkline valores={m.sparkline} /></td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      )}

      {data.excluidas.length > 0 && (
        <div className="mt-3 pt-3 border-t border-slate-100">
          <button
            onClick={() => setVerExcluidas(v => !v)}
            className="inline-flex items-center gap-1.5 text-xs text-slate-500 hover:text-slate-700"
          >
            {verExcluidas ? <ChevronDown size={13} /> : <ChevronRight size={13} />}
            <Info size={12} />
            {data.excluidas.length} máquina(s) fuera del ranking por base insuficiente
          </button>
          {verExcluidas && (
            <ul className="mt-2 space-y-1 pl-6">
              {data.excluidas.map(e => (
                <li key={e.maquina_id} className="text-xs text-slate-500">
                  <span className="font-medium text-slate-600">
                    {e.maquina_nombre ?? `#${e.maquina_id}`}
                  </span>{' '}
                  — {e.motivo}
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </ChartCard>
  )
}

// ── Top N de mayor cuidado ──────────────────────────────────

function TarjetaCritica({ m, data, puesto }: { m: ItemRanking; data: RankingData; puesto: number }) {
  const color = colorPorValor(m.valor, data.meta)
  return (
    <div className="rounded-2xl border border-slate-100 bg-white shadow-sm p-4 flex flex-col gap-3">
      <div className="flex items-start gap-3">
        <div className="w-8 h-8 rounded-xl bg-rose-100 text-rose-600 flex items-center justify-center flex-shrink-0 text-sm font-bold">
          {puesto}
        </div>
        <div className="min-w-0 flex-1">
          <p className="font-semibold text-slate-800 leading-tight truncate">
            {m.maquina_nombre ?? `#${m.maquina_id}`}
          </p>
          <p className="text-xs text-slate-400">
            {data.kpi === 'tasa_servicio'
              ? `${fmtNum(m.base_unidades)} OPs comprometidas`
              : `${fmtNum(m.base_horas, 1)} h operativas`}
          </p>
        </div>
        <div className="text-right">
          <p className="text-xl font-bold tabular-nums" style={{ color }}>
            {m.valor.toFixed(1)}%
          </p>
          {m.gap_pts != null && (
            <p className={`text-xs font-medium tabular-nums ${
              m.gap_pts < 0 ? 'text-rose-600' : 'text-emerald-600'
            }`}>
              {m.gap_pts >= 0 ? '+' : ''}{m.gap_pts.toFixed(1)} pts vs meta
            </p>
          )}
        </div>
      </div>

      {/* El dato que convierte el ranking en una lista de acciones */}
      <div className="rounded-xl bg-rose-50 border border-rose-100 px-3 py-2">
        <p className="text-xs text-rose-700">
          <strong className="text-base font-bold tabular-nums">
            {fmtNum(m.impacto_unidades)}
          </strong>{' '}
          {unidadImpacto(data.kpi)} que cuesta la brecha en este período
        </p>
      </div>

      <dl className="text-xs space-y-1">
        {data.kpi === 'oee' && m.pilar_debil && (
          <div className="flex justify-between gap-2">
            <dt className="text-slate-400">Pilar más débil</dt>
            <dd className="font-medium text-slate-700">
              {m.pilar_debil} ({fmtPct(
                m.pilar_debil === 'Disponibilidad' ? m.disponibilidad_pct
                  : m.pilar_debil === 'Rendimiento' ? m.rendimiento_pct
                    : m.calidad_pct,
              )})
            </dd>
          </div>
        )}
        {m.motivo_top && (
          <div className="flex justify-between gap-2">
            <dt className="text-slate-400">Parada dominante</dt>
            <dd className="font-medium text-slate-700 text-right truncate max-w-[60%]">
              {m.motivo_top} ({m.motivo_top_horas} h)
            </dd>
          </div>
        )}
        <div className="flex justify-between gap-2">
          <dt className="text-slate-400">Tendencia vs período ant.</dt>
          <dd><Tendencia pts={m.tendencia_pts} /></dd>
        </div>
      </dl>
    </div>
  )
}

export function TopCriticas({ data }: { data: RankingData }) {
  return (
    <ChartCard
      titulo={`Top ${data.criticas.length} de mayor cuidado`}
      Icon={AlertTriangle}
      nota={
        <>
          <strong>No están ordenadas por el porcentaje más bajo</strong>, sino por las unidades que
          cuesta su brecha contra la meta. Una máquina 10 puntos por debajo sobre un volumen grande
          pesa más que otra 40 puntos abajo sobre volumen marginal — por eso esta lista es donde
          conviene actuar primero.
        </>
      }
    >
      {!data.criticas.length ? (
        <EstadoVacio
          mensaje={
            data.meta != null
              ? `Ninguna máquina por debajo de la meta (${data.meta}%) en este período.`
              : 'Sin máquinas evaluables en este período.'
          }
        />
      ) : (
        <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3 2xl:grid-cols-4">
          {data.criticas.map((m, i) => (
            <TarjetaCritica key={m.maquina_id} m={m} data={data} puesto={i + 1} />
          ))}
        </div>
      )}
    </ChartCard>
  )
}
