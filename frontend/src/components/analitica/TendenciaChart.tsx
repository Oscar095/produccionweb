import {
  Bar, CartesianGrid, ComposedChart, Line, ReferenceArea, ReferenceLine,
  ResponsiveContainer, Tooltip, XAxis, YAxis,
} from 'recharts'
import type { TendenciaData } from '../../api/analitica'
import { Th, EstadoVacio } from './ChartCard'
import {
  EJE_TICK, REJILLA, SERIE_1, SERIE_2, TINTA_TENUE, TOOLTIP_STYLE, fmtNum, fmtPct,
} from './viz'

interface Props {
  data: TendenciaData
  /** Banda media ± 1σ: separa variación normal de anomalía real. */
  mostrarBanda?: boolean
  /** En modo acumulado la media móvil no significa nada y se retira. */
  ocultarMediaMovil?: boolean
  altura?: number
}

const NOMBRES: Record<string, string> = {
  valor: 'Valor del período',
  media_movil: 'Media móvil 3',
  valor_acumulado: 'Acumulado',
}

export default function TendenciaChart({
  data, mostrarBanda = true, ocultarMediaMovil = false, altura = 300,
}: Props) {
  const puntos = data.puntos
  if (!puntos.length || puntos.every(p => p.valor == null)) {
    return <EstadoVacio mensaje="Sin histórico suficiente para este KPI." />
  }

  const { media, desv_std } = data.descriptiva
  const banda = mostrarBanda && desv_std > 0
  const primero = puntos[0]?.label
  const ultimo = puntos[puntos.length - 1]?.label

  return (
    <>
      <ResponsiveContainer width="100%" height={altura}>
        <ComposedChart data={puntos} margin={{ left: 0, right: 12, top: 8, bottom: 0 }}>
          <CartesianGrid stroke={REJILLA} vertical={false} />
          {banda && (
            <ReferenceArea
              y1={Math.max(0, media - desv_std)}
              y2={Math.min(100, media + desv_std)}
              fill={TINTA_TENUE}
              fillOpacity={0.07}
              ifOverflow="extendDomain"
            />
          )}
          <XAxis dataKey="label" tick={EJE_TICK} tickLine={false} axisLine={{ stroke: REJILLA }} />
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
            formatter={(val: unknown, key: unknown) => [
              val == null ? 'Sin datos' : `${(val as number).toFixed(1)}%`,
              NOMBRES[key as string] ?? String(key),
            ]}
            labelFormatter={(l: unknown) => `Período ${l}`}
          />
          {data.meta != null && (
            <ReferenceLine
              y={data.meta}
              stroke={TINTA_TENUE}
              strokeDasharray="4 4"
              label={{
                value: `Meta ${data.meta}%`, position: 'right',
                fontSize: 10, fill: TINTA_TENUE,
              }}
            />
          )}
          <Bar dataKey="valor" fill={SERIE_1} radius={[4, 4, 0, 0]} maxBarSize={38} />
          {!ocultarMediaMovil && (
            <Line
              type="monotone"
              dataKey="media_movil"
              stroke={SERIE_2}
              strokeWidth={2}
              dot={{ r: 3, fill: SERIE_2, stroke: '#fff', strokeWidth: 2 }}
              activeDot={{ r: 5 }}
              connectNulls
            />
          )}
        </ComposedChart>
      </ResponsiveContainer>

      {/* Leyenda: obligatoria con 2+ series, para que la identidad no dependa del color */}
      <div className="flex items-center gap-4 mt-3 pt-3 border-t border-slate-100 text-xs text-slate-500 flex-wrap">
        <span className="flex items-center gap-1.5">
          <span className="w-3 h-3 rounded-sm" style={{ backgroundColor: SERIE_1 }} />
          {ocultarMediaMovil ? 'Acumulado' : 'Valor del período'}
        </span>
        {!ocultarMediaMovil && (
          <span className="flex items-center gap-1.5">
            <span className="w-4 h-0.5 rounded" style={{ backgroundColor: SERIE_2 }} />
            Media móvil 3
          </span>
        )}
        {data.meta != null && (
          <span className="flex items-center gap-1.5">
            <span className="w-4 border-t-2 border-dashed" style={{ borderColor: TINTA_TENUE }} />
            Meta
          </span>
        )}
        {banda && (
          <span className="flex items-center gap-1.5">
            <span className="w-3 h-3 rounded-sm bg-slate-200" />
            Media ± 1σ ({media.toFixed(1)}% ± {desv_std.toFixed(1)})
          </span>
        )}
        <span className="ml-auto flex items-center gap-1.5">
          {primero} → {ultimo} ·{' '}
          <strong className={data.pendiente >= 0 ? 'text-emerald-600' : 'text-rose-600'}>
            {data.pendiente >= 0 ? '+' : ''}{data.pendiente} pts/período
          </strong>
        </span>
      </div>
    </>
  )
}

export function TablaTendencia({ data }: { data: TendenciaData }) {
  return (
    <table className="w-full text-sm">
      <thead>
        <tr className="border-b border-slate-100">
          <Th>Período</Th>
          <Th align="right">Valor</Th>
          <Th align="right">Media móvil 3</Th>
          <Th align="right">Acumulado</Th>
          <Th align="right">Año anterior</Th>
          <Th align="right">Base</Th>
        </tr>
      </thead>
      <tbody>
        {data.puntos.map((p, i) => (
          <tr
            key={p.bucket}
            className={`border-b border-slate-50 ${i % 2 === 0 ? 'bg-white' : 'bg-slate-50/30'}`}
          >
            <td className="py-2 px-3 text-slate-700 font-medium">{p.label}</td>
            <td className="py-2 px-3 text-right tabular-nums text-slate-700">{fmtPct(p.valor)}</td>
            <td className="py-2 px-3 text-right tabular-nums text-slate-500">{fmtPct(p.media_movil)}</td>
            <td className="py-2 px-3 text-right tabular-nums text-slate-500">{fmtPct(p.valor_acumulado)}</td>
            <td className="py-2 px-3 text-right tabular-nums text-slate-500">{fmtPct(p.valor_anio_anterior)}</td>
            <td className="py-2 px-3 text-right tabular-nums text-slate-400">{fmtNum(p.base, 1)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}
