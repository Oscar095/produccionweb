/** Desglose de una máquina por día, semana o mes (OEE, Disponibilidad, Eficiencia, Calidad). */
import { useState, type ReactNode } from 'react'
import { useQuery } from '@tanstack/react-query'
import type { KpiKey } from '../../api/indicadores'
import {
  fetchDesgloseMaquina, type FiltroAnalitica, type FilaDesglose, type GranularidadDesglose,
} from '../../api/analitica'
import { EstadoVacio, Th } from '../analitica/ChartCard'
import { fmtNum } from '../analitica/viz'
import { Cargando, Segmentado, ValorKpi } from './piezas'

type Col = { label: string; render: (f: FilaDesglose) => ReactNode }

const num = (v: number, dec = 0) => fmtNum(v, dec)

function columnas(kpi: KpiKey, meta: number | null): Col[] {
  const v = (x: number | null) => <ValorKpi valor={x} meta={meta} negrita={false} />
  if (kpi === 'disponibilidad') return [
    { label: 'Días', render: f => f.dias },
    { label: 'Horas base', render: f => num(f.horas_operativas, 1) },
    { label: 'Horas parada', render: f => num(f.horas_parada, 1) },
    { label: 'Disponibilidad', render: f => v(f.disponibilidad) },
  ]
  if (kpi === 'eficiencia') return [
    { label: 'Horas', render: f => num(f.horas_operativas, 1) },
    { label: 'Prod. real', render: f => num(f.produccion_real) },
    { label: 'Prod. teórica', render: f => num(f.produccion_teorica) },
    { label: 'Eficiencia', render: f => v(f.eficiencia) },
  ]
  if (kpi === 'calidad') return [
    { label: 'Buenas', render: f => num(f.buena) },
    { label: 'Clase B', render: f => num(f.clase_b) },
    { label: 'Desecho', render: f => num(f.desecho) },
    { label: 'Calidad', render: f => v(f.calidad) },
  ]
  // OEE: los componentes tienen su propia meta, así que van sin semáforo.
  const plano = (x: number | null) => (x == null ? '—' : `${x.toFixed(1)}%`)
  return [
    { label: 'Disponibilidad', render: f => plano(f.disponibilidad) },
    { label: 'Eficiencia', render: f => plano(f.eficiencia) },
    { label: 'Calidad', render: f => plano(f.calidad) },
    { label: 'Buenas', render: f => num(f.buena) },
    { label: 'OEE', render: f => v(f.oee) },
  ]
}

export default function DesgloseMaquina({ kpi, maquinaId, filtro, meta }: {
  kpi: KpiKey
  maquinaId: number
  filtro: FiltroAnalitica
  meta: number | null
}) {
  const opciones: { key: GranularidadDesglose; label: string }[] = filtro.ytd
    ? [{ key: 'mes', label: 'Mes' }, { key: 'semana', label: 'Semana' }]
    : [{ key: 'semana', label: 'Semana' }, { key: 'dia', label: 'Día' }]
  const [gran, setGran] = useState<GranularidadDesglose>(opciones[0].key)
  const g = opciones.some(o => o.key === gran) ? gran : opciones[0].key

  const q = useQuery({
    queryKey: ['indicadores', 'desglose', maquinaId, g, filtro.mes, filtro.ytd],
    queryFn: () => fetchDesgloseMaquina(filtro, maquinaId, g),
    staleTime: 300_000,
  })
  const cols = columnas(kpi, meta)

  return (
    <div className="bg-slate-50/70 border border-slate-100 rounded-xl p-3 my-1">
      <div className="flex items-center gap-2 mb-2">
        <span className="text-xs font-semibold text-slate-500 uppercase tracking-wide">Desglose</span>
        <Segmentado valor={g} opciones={opciones} onChange={setGran} tamano="xs" />
      </div>
      {q.isLoading ? <Cargando label="Calculando desglose…" />
        : q.isError ? <EstadoVacio mensaje="No se pudo calcular el desglose." />
        : !q.data || q.data.filas.length === 0 ? <EstadoVacio mensaje="Sin producción en el período." />
        : (
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b border-slate-200">
                  <Th>{g === 'dia' ? 'Día' : g === 'semana' ? 'Semana' : 'Mes'}</Th>
                  {cols.map(c => <Th key={c.label} align="right">{c.label}</Th>)}
                </tr>
              </thead>
              <tbody>
                {q.data.filas.map(f => (
                  <tr key={f.clave} className="border-b border-slate-100 last:border-0">
                    <td className="py-1.5 px-3 text-slate-600 whitespace-nowrap">{f.label}</td>
                    {cols.map(c => (
                      <td key={c.label} className="py-1.5 px-3 text-right tabular-nums text-slate-600 whitespace-nowrap">
                        {c.render(f)}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
    </div>
  )
}
