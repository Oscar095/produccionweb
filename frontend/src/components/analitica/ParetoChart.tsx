import {
  Bar, CartesianGrid, ComposedChart, Line, ReferenceLine,
  ResponsiveContainer, Tooltip, XAxis, YAxis,
} from 'recharts'
import { Th, EstadoVacio } from './ChartCard'
import { EJE_TICK, REJILLA, SERIE_1, SERIE_2, TINTA_TENUE, TOOLTIP_STYLE, fmtNum } from './viz'

export interface ItemPareto {
  clave: string
  etiqueta: string
  valor: number
  pct: number
  pct_acumulado: number
}

interface Props {
  items: ItemPareto[]
  unidad: string
  altura?: number
  /** Etiqueta de la columna de valor absoluto en la tabla y el tooltip. */
  nombreValor?: string
}

const corta = (s: string, n = 14) => (s.length > n ? `${s.slice(0, n - 1)}…` : s)

/**
 * Pareto en UN SOLO eje.
 *
 * La versión clásica pone el valor absoluto en el eje izquierdo y el acumulado
 * en un eje derecho, pero un gráfico de doble eje deja la alineación entre las
 * dos escalas al azar y sugiere correlaciones que no están en los datos. Aquí
 * ambas series son porcentaje sobre el mismo total, así que comparten eje 0-100
 * y la lectura es honesta. El valor absoluto vive en el tooltip y en la tabla.
 */
export default function ParetoChart({ items, unidad, altura = 320, nombreValor = 'Valor' }: Props) {
  if (!items.length) return <EstadoVacio />

  const idx80 = items.findIndex(i => i.pct_acumulado >= 80)
  const datos = items.map(i => ({ ...i, corta: corta(i.etiqueta) }))

  return (
    <>
      <ResponsiveContainer width="100%" height={altura}>
        <ComposedChart data={datos} margin={{ left: 0, right: 12, top: 8, bottom: 48 }}>
          <CartesianGrid stroke={REJILLA} vertical={false} />
          <XAxis
            dataKey="corta"
            tick={EJE_TICK}
            tickLine={false}
            axisLine={{ stroke: REJILLA }}
            interval={0}
            angle={-35}
            textAnchor="end"
            height={56}
          />
          <YAxis
            domain={[0, 100]}
            tickFormatter={v => `${v}%`}
            tick={EJE_TICK}
            tickLine={false}
            axisLine={false}
            width={44}
          />
          <Tooltip
            contentStyle={TOOLTIP_STYLE}
            formatter={(val: unknown, key: unknown, entry: unknown) => {
              const p = (entry as { payload?: ItemPareto })?.payload
              if (key === 'pct') {
                return [`${(val as number).toFixed(1)}%  (${fmtNum(p?.valor, 1)} ${unidad})`, 'Participación']
              }
              return [`${(val as number).toFixed(1)}%`, 'Acumulado']
            }}
            labelFormatter={(_l: unknown, payload: readonly unknown[]) => {
              const p = (payload?.[0] as { payload?: ItemPareto })?.payload
              return p?.etiqueta ?? ''
            }}
          />
          <ReferenceLine
            y={80}
            stroke={TINTA_TENUE}
            strokeDasharray="4 4"
            label={{ value: '80%', position: 'right', fontSize: 10, fill: TINTA_TENUE }}
          />
          <Bar dataKey="pct" fill={SERIE_1} radius={[4, 4, 0, 0]} maxBarSize={44} />
          <Line
            type="monotone"
            dataKey="pct_acumulado"
            stroke={SERIE_2}
            strokeWidth={2}
            dot={{ r: 3, fill: SERIE_2, stroke: '#fff', strokeWidth: 2 }}
            activeDot={{ r: 5 }}
          />
        </ComposedChart>
      </ResponsiveContainer>

      <div className="flex items-center gap-4 mt-3 pt-3 border-t border-slate-100 text-xs text-slate-500 flex-wrap">
        <span className="flex items-center gap-1.5">
          <span className="w-3 h-3 rounded-sm" style={{ backgroundColor: SERIE_1 }} />
          Participación
        </span>
        <span className="flex items-center gap-1.5">
          <span className="w-4 h-0.5 rounded" style={{ backgroundColor: SERIE_2 }} />
          % acumulado
        </span>
        {idx80 >= 0 && (
          <span className="ml-auto">
            <strong className="text-slate-700">{idx80 + 1}</strong> de {items.length} categorías
            concentran el 80% — {nombreValor.toLowerCase()} total {fmtNum(
              items.reduce((a, i) => a + i.valor, 0), 1,
            )} {unidad}
          </span>
        )}
      </div>
    </>
  )
}

export function TablaPareto({
  items, unidad, nombreValor = 'Valor',
}: { items: ItemPareto[]; unidad: string; nombreValor?: string }) {
  return (
    <table className="w-full text-sm">
      <thead>
        <tr className="border-b border-slate-100">
          <Th>#</Th>
          <Th>Categoría</Th>
          <Th align="right">{nombreValor} ({unidad})</Th>
          <Th align="right">%</Th>
          <Th align="right">% acumulado</Th>
        </tr>
      </thead>
      <tbody>
        {items.map((i, n) => (
          <tr
            key={i.clave}
            className={`border-b border-slate-50 ${n % 2 === 0 ? 'bg-white' : 'bg-slate-50/30'}`}
          >
            <td className="py-2 px-3 text-slate-400 tabular-nums">{n + 1}</td>
            <td className="py-2 px-3 text-slate-700 font-medium">{i.etiqueta}</td>
            <td className="py-2 px-3 text-right tabular-nums text-slate-700">{fmtNum(i.valor, 1)}</td>
            <td className="py-2 px-3 text-right tabular-nums text-slate-600">{i.pct.toFixed(1)}%</td>
            <td className="py-2 px-3 text-right tabular-nums text-slate-400">{i.pct_acumulado.toFixed(1)}%</td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}
