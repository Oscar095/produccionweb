/** Piezas pequeñas compartidas por las vistas de Indicadores. */
import type { ElementType, ReactNode } from 'react'
import { ChevronDown, ChevronRight, Loader2, TrendingUp } from 'lucide-react'
import { colorPorValor, etiquetaPorValor } from '../analitica/viz'

export function Segmentado<T extends string>({
  valor, opciones, onChange, tamano = 'sm',
}: {
  valor: T
  opciones: { key: T; label: string }[]
  onChange: (k: T) => void
  tamano?: 'sm' | 'xs'
}) {
  const pad = tamano === 'sm' ? 'px-3 py-1.5 text-xs' : 'px-2 py-1 text-[11px]'
  return (
    <div className="inline-flex rounded-lg border border-slate-200 overflow-hidden bg-white">
      {opciones.map(o => (
        <button
          key={o.key}
          type="button"
          onClick={() => onChange(o.key)}
          aria-pressed={valor === o.key}
          className={`${pad} font-medium transition-colors ${
            valor === o.key ? 'bg-slate-700 text-white' : 'text-slate-500 hover:bg-slate-50'
          }`}
        >
          {o.label}
        </button>
      ))}
    </div>
  )
}

export function Cargando({ label }: { label: string }) {
  return (
    <div className="flex items-center justify-center gap-2 py-10 text-slate-400 text-sm">
      <Loader2 size={16} className="animate-spin" /> {label}
    </div>
  )
}

/** Valor de un KPI con su semáforo: el color nunca va solo, siempre con el número. */
export function ValorKpi({ valor, meta, negrita = true }: {
  valor: number | null | undefined
  meta: number | null | undefined
  negrita?: boolean
}) {
  if (valor == null) return <span className="text-slate-300">—</span>
  return (
    <span
      className={`inline-flex items-center gap-1.5 tabular-nums ${negrita ? 'font-semibold text-slate-800' : 'text-slate-600'}`}
      title={etiquetaPorValor(valor, meta)}
    >
      <span className="w-2 h-2 rounded-full flex-shrink-0" style={{ backgroundColor: colorPorValor(valor, meta) }} />
      {valor.toFixed(1)}%
    </span>
  )
}

/** Flecha de fila desplegable. */
export function Flecha({ abierta }: { abierta: boolean }) {
  return abierta
    ? <ChevronDown size={15} className="text-slate-500" />
    : <ChevronRight size={15} className="text-slate-400" />
}

/** Tarjeta principal de un indicador: valor del período contra la meta. */
export function EncabezadoKpi({
  label, periodo, valor, meta, descripcion, detalle, cargando, Icon, accent,
}: {
  label: string
  periodo?: string
  valor?: number | null
  meta?: number | null
  descripcion: string
  detalle?: ReactNode
  cargando?: boolean
  Icon: ElementType
  accent: string
}) {
  const delta = valor != null && meta != null ? Number((valor - meta).toFixed(1)) : null
  return (
    <div className="rounded-2xl shadow-sm p-6 bg-white border border-slate-100">
      <div className="flex items-center gap-4 flex-wrap">
        <div className={`flex-shrink-0 w-14 h-14 rounded-2xl flex items-center justify-center ${accent}`}>
          <Icon size={28} />
        </div>
        <div className="flex-1 min-w-[14rem]">
          <p className="text-xs font-semibold uppercase tracking-widest text-slate-400">
            {label} · {periodo ?? '—'}
          </p>
          {cargando ? (
            <div className="h-11 w-32 bg-slate-200 animate-pulse rounded-lg mt-1" />
          ) : (
            <p className="text-4xl font-bold text-slate-800 leading-tight mt-1 tabular-nums">
              {valor != null ? `${valor}%` : '—'}
            </p>
          )}
          <p className="text-xs text-slate-500 mt-1 max-w-3xl">{descripcion}</p>
          {detalle && <div className="text-xs text-slate-500 mt-1">{detalle}</div>}
        </div>
        {!cargando && meta != null && (
          <div className="text-right">
            <p className="text-xs font-semibold uppercase tracking-wide text-slate-400">Meta</p>
            <p className="text-2xl font-bold text-slate-700 tabular-nums">{meta.toFixed(1)}%</p>
            {delta != null && (
              <p className={`text-xs mt-1 font-semibold flex items-center justify-end gap-1 ${
                delta >= 0 ? 'text-emerald-600' : 'text-rose-600'
              }`}>
                <TrendingUp size={12} className={delta < 0 ? 'rotate-180' : ''} />
                {delta >= 0 ? '+' : ''}{delta} pts vs meta
              </p>
            )}
          </div>
        )}
      </div>
    </div>
  )
}
