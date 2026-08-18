import { Line, LineChart, ResponsiveContainer } from 'recharts'
import { ArrowDownRight, ArrowRight, ArrowUpRight, type LucideIcon } from 'lucide-react'
import type { KpiResumen } from '../../api/analitica'
import { SERIE_1, colorPorValor, etiquetaPorValor, fmtDelta } from './viz'

interface Props {
  kpi: KpiResumen
  Icon: LucideIcon
  accent: string
  activo?: boolean
  onClick?: () => void
}

/** Delta con flecha + texto: el color nunca carga el significado solo. */
function Delta({ valor, etiqueta }: { valor: number | null; etiqueta: string }) {
  if (valor == null) {
    return (
      <span className="inline-flex items-center gap-1 text-slate-300">
        <ArrowRight size={11} /> {etiqueta} —
      </span>
    )
  }
  const sube = valor > 0
  const plano = Math.abs(valor) < 0.05
  const Icono = plano ? ArrowRight : sube ? ArrowUpRight : ArrowDownRight
  const clase = plano ? 'text-slate-400' : sube ? 'text-emerald-600' : 'text-rose-600'
  return (
    <span className={`inline-flex items-center gap-1 font-medium ${clase}`}>
      <Icono size={11} /> {etiqueta} {fmtDelta(valor)}
    </span>
  )
}

export default function KpiCardDelta({ kpi, Icon, accent, activo, onClick }: Props) {
  const serie = kpi.sparkline
    .map((v, i) => ({ i, v }))
    .filter(p => p.v != null)
  const color = colorPorValor(kpi.valor, kpi.meta)
  const totalMaq = kpi.maquinas_verde + kpi.maquinas_amarillo + kpi.maquinas_rojo

  return (
    <button
      type="button"
      onClick={onClick}
      aria-pressed={activo}
      className={`text-left rounded-2xl bg-white border shadow-sm p-4 transition-all w-full ${
        activo ? 'border-blue-400 ring-2 ring-blue-100' : 'border-slate-100 hover:border-slate-300'
      }`}
    >
      <div className="flex items-start gap-3">
        <div className={`flex-shrink-0 w-9 h-9 rounded-xl flex items-center justify-center ${accent}`}>
          <Icon size={17} />
        </div>
        <div className="min-w-0 flex-1">
          <p className="text-xs font-semibold uppercase tracking-wide text-slate-400 truncate">
            {kpi.label}
          </p>
          <p className="text-2xl font-bold text-slate-800 leading-tight">
            {kpi.valor.toFixed(1)}%
          </p>
        </div>
        {serie.length > 1 && (
          <div className="w-16 h-8 flex-shrink-0 opacity-70">
            <ResponsiveContainer width="100%" height="100%">
              <LineChart data={serie}>
                <Line
                  type="monotone" dataKey="v" stroke={SERIE_1} strokeWidth={2}
                  dot={false} isAnimationActive={false}
                />
              </LineChart>
            </ResponsiveContainer>
          </div>
        )}
      </div>

      <div className="mt-3 flex flex-col gap-1 text-xs">
        <div className="flex items-center justify-between gap-2">
          <span className="text-slate-400">
            Meta {kpi.meta != null ? `${kpi.meta}%` : '—'}
          </span>
          {/* Estado con etiqueta de texto, no sólo color */}
          <span
            className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full font-medium"
            style={{ backgroundColor: `${color}1f`, color }}
          >
            <span className="w-1.5 h-1.5 rounded-full" style={{ backgroundColor: color }} />
            {etiquetaPorValor(kpi.valor, kpi.meta)}
          </span>
        </div>
        <div className="flex items-center gap-3 flex-wrap">
          <Delta valor={kpi.delta_periodo_anterior} etiqueta="vs ant." />
          <Delta valor={kpi.delta_anio_anterior} etiqueta="vs año" />
        </div>
        {totalMaq > 0 && (
          <div className="text-slate-400 pt-1 border-t border-slate-50 mt-1">
            {kpi.maquinas_verde} en meta · {kpi.maquinas_amarillo} cerca · {kpi.maquinas_rojo} bajo
          </div>
        )}
      </div>
    </button>
  )
}
