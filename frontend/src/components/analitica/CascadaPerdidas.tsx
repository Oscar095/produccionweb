import {
  Bar, BarChart, Cell, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis,
} from 'recharts'
import type { PerdidasData } from '../../api/analitica'
import { Th, EstadoVacio } from './ChartCard'
import { EJE_TICK, OK, PERDIDA, REJILLA, SERIE_1, TOOLTIP_STYLE, fmtNum } from './viz'

/**
 * Cascada (waterfall) de las pérdidas del OEE, en unidades.
 *
 * Se dibuja con dos barras apiladas: una base transparente que posiciona la
 * barra a la altura correcta y encima la magnitud visible.
 *
 * Una pérdida puede ser negativa (Rendimiento > 100 %: la máquina produjo más
 * que su estándar en el tiempo que figuraba en marcha). `base` es siempre el
 * nivel DESPUÉS de la etapa, así que la barra va de min(antes, después) con
 * altura |valor|, en verde.
 */
export default function CascadaPerdidas({ data, altura = 300 }: { data: PerdidasData; altura?: number }) {
  if (!data.produccion_teorica) {
    return <EstadoVacio mensaje="Sin capacidad teórica en el período — no hay pérdidas que descomponer." />
  }

  const datos = data.etapas.map(e => {
    const ganancia = e.tipo === 'perdida' && e.valor < 0
    return {
      ...e,
      corta: e.label.replace('Pérdida por ', ''),
      ganancia,
      // Recharts apila los negativos desde cero: se dibuja siempre en positivo.
      base: ganancia ? e.base + e.valor : e.base,
      alto: Math.abs(e.valor),
    }
  })

  return (
    <>
      <ResponsiveContainer width="100%" height={altura}>
        <BarChart data={datos} margin={{ left: 0, right: 12, top: 8, bottom: 28 }}>
          <CartesianGrid stroke={REJILLA} vertical={false} />
          <XAxis
            dataKey="corta"
            tick={EJE_TICK}
            tickLine={false}
            axisLine={{ stroke: REJILLA }}
            interval={0}
            angle={-20}
            textAnchor="end"
            height={44}
          />
          <YAxis
            tick={EJE_TICK}
            tickLine={false}
            axisLine={false}
            width={64}
            tickFormatter={v => fmtNum(v as number)}
          />
          <Tooltip
            cursor={{ fill: 'rgba(0,0,0,0.03)' }}
            contentStyle={TOOLTIP_STYLE}
            formatter={(val: unknown, key: unknown, item: unknown) => {
              if (key === 'base') return [null, null]
              const ganancia = (item as { payload?: { ganancia?: boolean } })?.payload?.ganancia
              return [`${ganancia ? '+' : ''}${fmtNum(val as number, 1)} und`, ganancia ? 'Sobre el estándar' : 'Unidades']
            }}
            labelFormatter={(_l: unknown, payload: readonly unknown[]) => {
              const p = (payload?.[0] as { payload?: { label: string; pct: number } })?.payload
              return p ? `${p.label} · ${p.pct}% de la teórica` : ''
            }}
          />
          {/* Base invisible: sólo eleva la barra visible hasta su punto de partida */}
          <Bar dataKey="base" stackId="c" fill="transparent" isAnimationActive={false} />
          <Bar dataKey="alto" stackId="c" radius={[4, 4, 0, 0]} maxBarSize={64}>
            {datos.map(e => (
              <Cell key={e.clave} fill={e.ganancia ? OK : e.tipo === 'perdida' ? PERDIDA : SERIE_1} />
            ))}
          </Bar>
        </BarChart>
      </ResponsiveContainer>

      <div className="flex items-center gap-4 mt-3 pt-3 border-t border-slate-100 text-xs text-slate-500 flex-wrap">
        <span className="flex items-center gap-1.5">
          <span className="w-3 h-3 rounded-sm" style={{ backgroundColor: SERIE_1 }} />
          Capacidad y resultado
        </span>
        <span className="flex items-center gap-1.5">
          <span className="w-3 h-3 rounded-sm" style={{ backgroundColor: PERDIDA }} />
          Pérdida
        </span>
        <span className="ml-auto">
          OEE <strong className="text-slate-700">{data.oee_pct}%</strong> ={' '}
          {data.disponibilidad_pct}% × {data.rendimiento_pct}% × {data.calidad_pct}%
        </span>
      </div>
    </>
  )
}

export function TablaCascada({ data }: { data: PerdidasData }) {
  return (
    <table className="w-full text-sm">
      <thead>
        <tr className="border-b border-slate-100">
          <Th>Etapa</Th>
          <Th align="right">Unidades</Th>
          <Th align="right">% de la teórica</Th>
        </tr>
      </thead>
      <tbody>
        {data.etapas.map((e, i) => (
          <tr
            key={e.clave}
            className={`border-b border-slate-50 ${i % 2 === 0 ? 'bg-white' : 'bg-slate-50/30'}`}
          >
            <td className="py-2 px-3 text-slate-700 font-medium">
              {e.tipo === 'perdida' ? (e.valor < 0 ? '+ ' : '− ') : ''}{e.label}
              {e.tipo === 'perdida' && e.valor < 0 && (
                <span className="text-xs text-slate-400 font-normal"> (sobre el estándar)</span>
              )}
            </td>
            <td className={`py-2 px-3 text-right tabular-nums ${
              e.tipo !== 'perdida' ? 'text-slate-700' : e.valor < 0 ? 'text-emerald-600' : 'text-rose-600'
            }`}>
              {fmtNum(Math.abs(e.valor), 1)}
            </td>
            <td className="py-2 px-3 text-right tabular-nums text-slate-500">{e.pct}%</td>
          </tr>
        ))}
        <tr className="border-t-2 border-slate-200 bg-slate-50/60">
          <td className="py-2 px-3 text-slate-500 text-xs" colSpan={3}>
            Observado en el reporte de producción: {fmtNum(data.observado.produccion_buena)} buenas ·{' '}
            {fmtNum(data.observado.clase_b)} clase B · {fmtNum(data.observado.desecho_raw)} desecho
          </td>
        </tr>
      </tbody>
    </table>
  )
}
