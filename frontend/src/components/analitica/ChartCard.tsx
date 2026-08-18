import React, { useState } from 'react'
import { BarChart3, Table2, type LucideIcon } from 'lucide-react'

interface ChartCardProps {
  titulo: string
  Icon?: LucideIcon
  /** Nota al pie: contexto, unidades, salvedades del cálculo. */
  nota?: React.ReactNode
  /** Controles del propio panel (selectores de dimensión, granularidad…). */
  controles?: React.ReactNode
  /** Contador o resumen alineado a la derecha del título. */
  meta?: React.ReactNode
  /**
   * Vista de tabla equivalente. Todo gráfico debe tener su gemelo tabular: es
   * la salida accesible cuando el color no es legible (daltonismo, impresión)
   * y la forma de leer un valor exacto sin depender del tooltip.
   */
  tabla?: React.ReactNode
  /** Atenúa el contenido mientras se refresca, en vez de saltar a un skeleton. */
  refrescando?: boolean
  children: React.ReactNode
}

export default function ChartCard({
  titulo, Icon, nota, controles, meta, tabla, refrescando, children,
}: ChartCardProps) {
  const [verTabla, setVerTabla] = useState(false)

  return (
    <div className="bg-white rounded-2xl border border-slate-100 shadow-sm p-5">
      <div className="flex items-center gap-2 mb-4 flex-wrap">
        {Icon && <Icon size={15} className="text-slate-400" />}
        <span className="text-sm font-semibold text-slate-600 uppercase tracking-wide">
          {titulo}
        </span>
        {meta && <span className="text-xs text-slate-400">{meta}</span>}
        <div className="ml-auto flex items-center gap-2 flex-wrap">
          {controles}
          {tabla && (
            <div className="inline-flex rounded-lg border border-slate-200 overflow-hidden">
              <button
                onClick={() => setVerTabla(false)}
                aria-pressed={!verTabla}
                title="Ver gráfico"
                className={`px-2 py-1.5 transition-colors ${
                  !verTabla ? 'bg-slate-700 text-white' : 'text-slate-400 hover:bg-slate-50'
                }`}
              >
                <BarChart3 size={13} />
              </button>
              <button
                onClick={() => setVerTabla(true)}
                aria-pressed={verTabla}
                title="Ver tabla de datos"
                className={`px-2 py-1.5 transition-colors ${
                  verTabla ? 'bg-slate-700 text-white' : 'text-slate-400 hover:bg-slate-50'
                }`}
              >
                <Table2 size={13} />
              </button>
            </div>
          )}
        </div>
      </div>

      <div className={refrescando ? 'opacity-50 transition-opacity' : 'transition-opacity'}>
        {verTabla && tabla ? <div className="overflow-x-auto">{tabla}</div> : children}
      </div>

      {nota && <p className="text-xs text-slate-400 mt-3 leading-relaxed">{nota}</p>}
    </div>
  )
}

/** Encabezado de tabla con el estilo que ya usan las tablas de la app. */
export function Th({
  children, align = 'left',
}: { children: React.ReactNode; align?: 'left' | 'right' | 'center' }) {
  return (
    <th
      className={`py-2 px-3 text-xs font-semibold text-slate-500 uppercase tracking-wide ${
        align === 'right' ? 'text-right' : align === 'center' ? 'text-center' : 'text-left'
      }`}
    >
      {children}
    </th>
  )
}

export function EstadoVacio({ mensaje = 'Sin datos para este período.' }: { mensaje?: string }) {
  return <div className="py-12 text-center text-slate-400 text-sm">{mensaje}</div>
}
