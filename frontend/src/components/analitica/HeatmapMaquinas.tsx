import { useState } from 'react'
import { ArrowDownWideNarrow, ArrowUpWideNarrow } from 'lucide-react'
import type { HeatmapData } from '../../api/analitica'
import { EstadoVacio } from './ChartCard'
import { SERIE_1, colorDivergente, tintaSobre, fmtNum, fmtPct } from './viz'

type Orden = 'kpi' | 'carga' | 'impacto'

/**
 * Matriz máquina × período, con la carga de trabajo al costado derecho.
 *
 * El color es divergente respecto a la meta: rojo por debajo, gris en meta, azul
 * por encima. NO es rojo↔verde a propósito — ese es justo el par que un lector
 * con deuteranopía no puede separar. Además el número va impreso en cada celda,
 * así que el color refuerza la lectura pero nunca es el único canal.
 *
 * El panel derecho es el contrapeso: un indicador bajo en una máquina que mueve
 * el 15% de la capacidad de la planta no cuesta lo mismo que en una casi parada.
 * Ordenar por «carga» o por «impacto» reordena la matriz para leerla desde ahí.
 */
export default function HeatmapMaquinas({ data }: { data: HeatmapData }) {
  const [orden, setOrden] = useState<Orden>('kpi')

  if (!data.filas.length || !data.buckets.length) return <EstadoVacio />

  const filas = [...data.filas].sort((a, b) => {
    if (orden === 'carga') return b.carga - a.carga
    if (orden === 'impacto') return b.impacto_unidades - a.impacto_unidades
    return b.promedio - a.promedio
  })

  const cargaMax = Math.max(...filas.map(f => f.carga), 1)
  const hayImpacto = filas.some(f => f.impacto_unidades > 0)

  const BotonOrden = ({ k, label }: { k: Orden; label: string }) => (
    <button
      onClick={() => setOrden(k)}
      aria-pressed={orden === k}
      className={`inline-flex items-center gap-1 px-2 py-1 rounded-lg text-xs font-medium transition-colors ${
        orden === k ? 'bg-slate-700 text-white' : 'text-slate-500 hover:bg-slate-100'
      }`}
    >
      {orden === k ? <ArrowDownWideNarrow size={11} /> : <ArrowUpWideNarrow size={11} className="opacity-40" />}
      {label}
    </button>
  )

  return (
    <div>
      <div className="flex items-center gap-2 mb-3 flex-wrap">
        <span className="text-xs text-slate-400 uppercase tracking-wide">Ordenar por</span>
        <BotonOrden k="kpi" label="Indicador" />
        <BotonOrden k="carga" label="Carga" />
        {hayImpacto && <BotonOrden k="impacto" label="Impacto" />}
      </div>

      <div className="overflow-x-auto">
        <table className="text-sm border-separate w-full" style={{ borderSpacing: '2px' }}>
          <thead>
            <tr>
              <th className="text-left py-2 px-3 text-xs font-semibold text-slate-500 uppercase tracking-wide sticky left-0 bg-white z-10">
                Máquina
              </th>
              {data.buckets.map(b => (
                <th
                  key={b.clave}
                  className="py-2 px-2 text-xs font-semibold text-slate-500 uppercase tracking-wide text-center whitespace-nowrap"
                  title={`${b.inicio} → ${b.fin}`}
                >
                  {b.label}
                </th>
              ))}
              <th className="py-2 px-3 text-xs font-semibold text-slate-500 uppercase tracking-wide text-right whitespace-nowrap">
                Período
              </th>
              {/* Lateral derecho: la carga que contrapesa el indicador */}
              <th
                className="py-2 px-3 text-xs font-semibold text-slate-500 uppercase tracking-wide text-left whitespace-nowrap border-l-2 border-slate-200"
                style={{ minWidth: 170 }}
              >
                {data.carga_label}
              </th>
              {hayImpacto && (
                <th className="py-2 px-3 text-xs font-semibold text-slate-500 uppercase tracking-wide text-right whitespace-nowrap">
                  Impacto
                </th>
              )}
            </tr>
          </thead>
          <tbody>
            {filas.map(f => (
              <tr key={f.maquina_id}>
                <td className="py-1 px-3 font-medium text-slate-700 whitespace-nowrap sticky left-0 bg-white z-10 border-r border-slate-100">
                  {f.maquina_nombre ?? `#${f.maquina_id}`}
                </td>
                {f.valores.map((v, i) => (
                  <td
                    key={data.buckets[i]?.clave ?? i}
                    className="text-center tabular-nums rounded-md px-2 py-1.5 text-xs font-medium"
                    style={{
                      backgroundColor: colorDivergente(v, data.meta),
                      color: tintaSobre(v, data.meta),
                      minWidth: 52,
                    }}
                    title={`${f.maquina_nombre} · ${data.buckets[i]?.label}: ${fmtPct(v)}`}
                  >
                    {v == null ? '·' : v.toFixed(0)}
                  </td>
                ))}
                <td className="py-1 px-3 text-right tabular-nums font-semibold text-slate-700">
                  {fmtPct(f.promedio)}
                </td>

                <td className="py-1 px-3 border-l-2 border-slate-200">
                  {f.sin_capacidad ? (
                    <span className="text-xs text-slate-300 italic">sin capacidad configurada</span>
                  ) : (
                    <div className="flex items-center gap-2">
                      <div className="flex-1 h-2 rounded-full bg-slate-100 overflow-hidden min-w-[54px]">
                        <div
                          className="h-full rounded-full"
                          style={{
                            width: `${Math.max((f.carga / cargaMax) * 100, f.carga > 0 ? 3 : 0)}%`,
                            backgroundColor: SERIE_1,
                          }}
                        />
                      </div>
                      <span
                        className="text-xs tabular-nums text-slate-500 whitespace-nowrap"
                        title={`${fmtNum(f.carga)} ${data.carga_unidad}${
                          f.base_horas ? ` · ${fmtNum(f.base_horas, 1)} h operativas` : ''
                        }`}
                      >
                        {f.carga_pct.toFixed(1)}%
                      </span>
                    </div>
                  )}
                </td>
                {hayImpacto && (
                  <td className="py-1 px-3 text-right tabular-nums text-xs">
                    {f.impacto_unidades > 0 ? (
                      <span className="text-rose-600 font-semibold">
                        −{fmtNum(f.impacto_unidades)}
                      </span>
                    ) : (
                      <span className="text-slate-300">—</span>
                    )}
                  </td>
                )}
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <div className="flex items-center gap-3 mt-4 pt-3 border-t border-slate-100 text-xs text-slate-500 flex-wrap">
        <span>Bajo meta</span>
        {[-0.6, -0.35, -0.15, 0, 0.12, 0.25, 0.4].map(d => {
          const ref = data.meta ?? 80
          return (
            <span
              key={d}
              className="w-7 h-4 rounded-sm"
              style={{ backgroundColor: colorDivergente(ref * (1 + d), data.meta) }}
            />
          )
        })}
        <span>Sobre meta</span>
        <span className="flex items-center gap-1.5 ml-3">
          <span className="w-3 h-2 rounded-full" style={{ backgroundColor: SERIE_1 }} />
          {data.carga_label} — {fmtNum(data.carga_total)} {data.carga_unidad} en total
        </span>
        <span className="ml-auto">
          «·» = la máquina no trabajó{data.meta != null && <> · meta {data.meta}%</>}
        </span>
      </div>

      {hayImpacto && (
        <p className="text-xs text-slate-400 mt-2">
          <strong>Impacto</strong> = brecha contra la meta × la carga de la máquina. Es lo que
          convierte «esta va mal» en «esta cuesta más»: ordena por impacto para ver dónde rinde
          primero el esfuerzo.
        </p>
      )}
    </div>
  )
}
