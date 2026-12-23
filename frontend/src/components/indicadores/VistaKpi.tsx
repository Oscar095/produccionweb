/**
 * Vista de un indicador (OEE, Disponibilidad, Eficiencia, Calidad u OTIF):
 * valor del período contra la meta, tendencia mensual y tabla por máquina en la
 * que cada máquina se despliega (por día/semana/mes, o por OPK en el OTIF).
 */
import { Fragment, useMemo, useState, type ElementType, type ReactNode } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Factory, TrendingUp } from 'lucide-react'
import { fetchIndicador, type KpiKey, type MaquinaValor } from '../../api/indicadores'
import { fetchTendencia, type FiltroAnalitica } from '../../api/analitica'
import ChartCard, { EstadoVacio, Th } from '../analitica/ChartCard'
import TendenciaChart, { TablaTendencia } from '../analitica/TendenciaChart'
import { fmtNum } from '../analitica/viz'
import DesgloseMaquina from './DesgloseMaquina'
import OpsMaquinaOtif from './OpsMaquinaOtif'
import { INFO_KPI } from './kpis'
import { Cargando, EncabezadoKpi, Flecha, Segmentado, ValorKpi } from './piezas'

type Col = { label: string; render: (m: MaquinaValor) => ReactNode }

const n = (v: number | null | undefined, dec = 0) => (v == null ? '—' : fmtNum(v, dec))

function columnas(kpi: KpiKey): Col[] {
  // Los componentes del OEE tienen su propia meta: aquí van sin semáforo.
  const pct = (v: number | null | undefined) => (v == null ? '—' : `${v.toFixed(1)}%`)
  if (kpi === 'oee') return [
    { label: 'Disponibilidad', render: m => pct(m.disponibilidad_pct) },
    { label: 'Eficiencia', render: m => pct(m.rendimiento_pct) },
    { label: 'Calidad', render: m => pct(m.calidad_pct) },
  ]
  if (kpi === 'disponibilidad') return [
    { label: 'Días', render: m => n(m.dias_trabajados) },
    { label: 'Horas base', render: m => n(m.horas_disponibles, 1) },
    { label: 'Horas parada', render: m => n(m.horas_parada, 1) },
  ]
  if (kpi === 'eficiencia') return [
    { label: 'Días', render: m => n(m.dias_trabajados) },
    { label: 'Cap/hora', render: m => n(m.capacidad_hora) },
    { label: 'Horas', render: m => n(m.horas_operativas, 1) },
    { label: 'Prod. real', render: m => n(m.produccion_real) },
    { label: 'Prod. teórica', render: m => n(m.produccion_teorica) },
  ]
  if (kpi === 'calidad') return [
    { label: 'Buenas', render: m => n(m.produccion_buena) },
    { label: 'Clase B', render: m => n(m.clase_b) },
    { label: 'Desecho', render: m => n(m.desecho) },
    { label: 'Total', render: m => n(m.produccion_total) },
  ]
  return [   // OTIF
    { label: 'OPs evaluadas', render: m => n(m.total_ops) },
    { label: 'A tiempo', render: m => n((m.total_ops ?? 0) - (m.ops_atrasadas ?? 0)) },
    { label: 'No cumplen', render: m => n(m.ops_atrasadas) },
  ]
}

type Orden = 'peor' | 'mejor' | 'nombre'

export default function VistaKpi({ kpi, filtro, Icon, accent }: {
  kpi: KpiKey
  filtro: FiltroAnalitica
  Icon: ElementType
  accent: string
}) {
  const info = INFO_KPI[kpi]
  const [abiertas, setAbiertas] = useState<Set<number>>(new Set())
  const [orden, setOrden] = useState<Orden>('peor')

  const ind = useQuery({
    queryKey: ['indicador', kpi, filtro.mes, filtro.maquinaId, filtro.rutaId, filtro.ytd],
    queryFn: () => fetchIndicador(kpi, filtro.mes, filtro.maquinaId, filtro.ytd, filtro.rutaId),
    staleTime: 300_000,
  })
  const tend = useQuery({
    queryKey: ['analitica', 'tendencia', kpi, 'mes', filtro.mes, filtro.maquinaId, filtro.rutaId],
    queryFn: () => fetchTendencia(filtro, kpi, 'mes', 12),
    staleTime: 300_000,
  })

  const d = ind.data
  const meta = d?.meta ?? null
  const cols = columnas(kpi)
  const esOtif = kpi === 'tasa_servicio'

  const filas = useMemo(() => {
    const lista = [...(d?.por_maquina ?? [])]
    if (filtro.maquinaId != null) {
      // Con una máquina elegida, solo esa (la tabla del backend trae todas para comparar).
      return lista.filter(m => m.maquina_id === filtro.maquinaId)
    }
    if (orden === 'nombre') return lista.sort((a, b) => (a.maquina_nombre ?? '').localeCompare(b.maquina_nombre ?? ''))
    return lista.sort((a, b) => (orden === 'peor' ? a.valor - b.valor : b.valor - a.valor))
  }, [d, orden, filtro.maquinaId])

  const toggle = (id: number) => setAbiertas(prev => {
    const s = new Set(prev)
    if (s.has(id)) s.delete(id)
    else s.add(id)
    return s
  })

  const evaluadas = esOtif ? (d?.por_maquina ?? []).reduce((acc, m) => acc + (m.total_ops ?? 0), 0) : null

  return (
    <div className="space-y-6">
      <EncabezadoKpi
        label={info.label}
        periodo={d?.periodo.mes_label}
        valor={d?.valor_periodo}
        meta={meta}
        descripcion={info.descripcion}
        detalle={esOtif && evaluadas != null ? `${fmtNum(evaluadas)} OPs evaluadas` : undefined}
        cargando={ind.isLoading}
        Icon={Icon}
        accent={accent}
      />

      <ChartCard
        titulo={`Tendencia mensual · ${info.label}`}
        Icon={TrendingUp}
        meta="últimos 12 meses"
        refrescando={tend.isFetching && !tend.isLoading}
        tabla={tend.data && <TablaTendencia data={tend.data} />}
        nota="Cada barra es el indicador del mes completo (no un promedio de semanas). La línea es la media móvil de 3 meses y la franja gris la variación normal (media ± 1 desviación)."
      >
        {tend.isLoading ? <Cargando label="Construyendo tendencia…" />
          : tend.data ? <TendenciaChart data={tend.data} /> : <EstadoVacio />}
      </ChartCard>

      <ChartCard
        titulo={`${info.label} por máquina · ${d?.periodo.mes_label ?? '—'}`}
        Icon={Factory}
        meta={d ? `${filas.length} máquinas` : undefined}
        refrescando={ind.isFetching && !ind.isLoading}
        controles={filtro.maquinaId == null && (
          <Segmentado
            valor={orden}
            opciones={[
              { key: 'peor', label: 'Peor primero' },
              { key: 'mejor', label: 'Mejor primero' },
              { key: 'nombre', label: 'Nombre' },
            ]}
            onChange={setOrden}
          />
        )}
        nota={esOtif
          ? 'Cada OP cuenta para una sola máquina de formación (la que más produjo; si no tiene producción, la de su ruta). "Sin asignar": OPs sin ninguna de las dos. Despliega una máquina para ver sus OPK.'
          : 'Despliega una máquina para ver su detalle por semana, día o mes.'}
      >
        {ind.isLoading ? <Cargando label={`Calculando ${info.label}…`} />
          : ind.isError ? <EstadoVacio mensaje={`No se pudo calcular el ${info.label}.`} />
          : filas.length === 0 ? <EstadoVacio />
          : (
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead>
                  <tr className="border-b border-slate-100">
                    <th className="w-8" />
                    <Th>Máquina</Th>
                    {cols.map(c => <Th key={c.label} align="right">{c.label}</Th>)}
                    <Th align="right">{info.label}</Th>
                  </tr>
                </thead>
                <tbody>
                  {filas.map(m => {
                    const abierta = abiertas.has(m.maquina_id)
                    return (
                      <Fragment key={m.maquina_id}>
                        <tr
                          onClick={() => toggle(m.maquina_id)}
                          className={`border-b border-slate-50 cursor-pointer transition-colors ${abierta ? 'bg-blue-50/40' : 'hover:bg-slate-50'}`}
                        >
                          <td className="py-2.5 pl-3"><Flecha abierta={abierta} /></td>
                          <td className="py-2.5 px-3 font-medium text-slate-700 whitespace-nowrap">
                            {m.maquina_nombre ?? (m.maquina_id === 0 ? 'Sin asignar' : `#${m.maquina_id}`)}
                          </td>
                          {cols.map(c => (
                            <td key={c.label} className="py-2.5 px-3 text-right tabular-nums text-slate-600 whitespace-nowrap">
                              {c.render(m)}
                            </td>
                          ))}
                          <td className="py-2.5 px-3 text-right whitespace-nowrap">
                            <ValorKpi valor={m.valor} meta={meta} />
                          </td>
                        </tr>
                        {abierta && (
                          <tr>
                            <td colSpan={cols.length + 3} className="px-3 pb-2">
                              {esOtif
                                ? <OpsMaquinaOtif maquinaId={m.maquina_id} filtro={filtro} />
                                : <DesgloseMaquina kpi={kpi} maquinaId={m.maquina_id} filtro={filtro} meta={meta} />}
                            </td>
                          </tr>
                        )}
                      </Fragment>
                    )
                  })}
                </tbody>
              </table>
            </div>
          )}
      </ChartCard>
    </div>
  )
}
