import type { HeatmapData } from '../../api/analitica'
import { EstadoVacio } from './ChartCard'
import { colorDivergente, tintaSobre, fmtPct } from './viz'

/**
 * Matriz máquina × período.
 *
 * El color es divergente respecto a la meta: rojo por debajo, gris en meta, azul
 * por encima. NO es rojo↔verde a propósito — ese es justo el par que un lector
 * con deuteranopía no puede separar. Además el número va impreso en cada celda,
 * así que el color refuerza la lectura pero nunca es el único canal.
 */
export default function HeatmapMaquinas({ data }: { data: HeatmapData }) {
  if (!data.filas.length || !data.buckets.length) return <EstadoVacio />

  return (
    <div className="overflow-x-auto">
      <table className="text-sm border-separate" style={{ borderSpacing: '2px' }}>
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
            <th className="py-2 px-3 text-xs font-semibold text-slate-500 uppercase tracking-wide text-right">
              Período
            </th>
          </tr>
        </thead>
        <tbody>
          {data.filas.map(f => (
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
            </tr>
          ))}
        </tbody>
      </table>

      <div className="flex items-center gap-3 mt-4 pt-3 border-t border-slate-100 text-xs text-slate-500 flex-wrap">
        <span>Bajo meta</span>
        {[-0.6, -0.35, -0.15, 0, 0.12, 0.25, 0.4].map(d => {
          const ref = data.meta ?? 80
          const v = ref * (1 + d)
          return (
            <span
              key={d}
              className="w-7 h-4 rounded-sm"
              style={{ backgroundColor: colorDivergente(v, data.meta) }}
            />
          )
        })}
        <span>Sobre meta</span>
        <span className="ml-auto">
          Cada celda es el KPI del período · «·» = la máquina no trabajó
          {data.meta != null && <> · meta {data.meta}%</>}
        </span>
      </div>
    </div>
  )
}
