import { useMemo, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import {
  Activity, BarChart3, Boxes, Gauge, Grid3x3, Layers, Loader2, PieChart,
  ShieldCheck, Target, TrendingDown, Wrench, Zap, type LucideIcon,
} from 'lucide-react'
import type { KpiKey } from '../../api/indicadores'
import {
  fetchHeatmap, fetchParetoParadas, fetchParticipacion, fetchPerdidas,
  fetchRanking, fetchResumen, fetchTendencia,
  type DimensionParticipacion, type FiltroAnalitica, type MetricaParticipacion,
  type TendenciaData,
} from '../../api/analitica'
import ChartCard, { EstadoVacio } from './ChartCard'
import CascadaPerdidas, { TablaCascada } from './CascadaPerdidas'
import HeatmapMaquinas from './HeatmapMaquinas'
import KpiCardDelta from './KpiCardDelta'
import ParetoChart, { TablaPareto } from './ParetoChart'
import { TopCriticas, TopMejores } from './RankingPanel'
import TendenciaChart, { TablaTendencia } from './TendenciaChart'
import { fmtHoras, fmtNum } from './viz'

const ICONOS: Record<KpiKey, { Icon: LucideIcon; accent: string }> = {
  oee: { Icon: Activity, accent: 'text-indigo-600 bg-indigo-100' },
  tasa_servicio: { Icon: Target, accent: 'text-violet-600 bg-violet-100' },
  disponibilidad: { Icon: Gauge, accent: 'text-teal-600 bg-teal-100' },
  eficiencia: { Icon: Zap, accent: 'text-orange-600 bg-orange-100' },
  calidad: { Icon: ShieldCheck, accent: 'text-cyan-600 bg-cyan-100' },
}

const DIMENSIONES: { key: DimensionParticipacion; label: string }[] = [
  { key: 'maquina', label: 'Máquina' },
  { key: 'ruta', label: 'Ruta' },
  { key: 'centro', label: 'Centro' },
  { key: 'marca', label: 'Marca' },
  { key: 'item', label: 'Ítem' },
]

const METRICAS: { key: MetricaParticipacion; label: string }[] = [
  { key: 'produccion', label: 'Producción' },
  { key: 'buena', label: 'Buenas' },
  { key: 'desecho', label: 'Desecho' },
  { key: 'horas_parada', label: 'Horas parada' },
]

function Segmentado<T extends string>({
  valor, opciones, onChange,
}: { valor: T; opciones: { key: T; label: string }[]; onChange: (k: T) => void }) {
  return (
    <div className="inline-flex rounded-lg border border-slate-200 overflow-hidden">
      {opciones.map(o => (
        <button
          key={o.key}
          onClick={() => onChange(o.key)}
          aria-pressed={valor === o.key}
          className={`px-2.5 py-1.5 text-xs font-medium transition-colors ${
            valor === o.key ? 'bg-slate-700 text-white' : 'text-slate-500 hover:bg-slate-50'
          }`}
        >
          {o.label}
        </button>
      ))}
    </div>
  )
}

function Tile({ label, valor, sub }: { label: string; valor: string; sub?: string }) {
  return (
    <div className="px-4 py-3 rounded-xl bg-slate-50 border border-slate-100 min-w-0">
      <p className="text-xs text-slate-400 uppercase tracking-wide truncate">{label}</p>
      <p className="text-lg font-bold text-slate-800 leading-tight">{valor}</p>
      {sub && <p className="text-xs text-slate-400 truncate">{sub}</p>}
    </div>
  )
}

function Cargando({ label }: { label: string }) {
  return (
    <div className="flex items-center justify-center gap-2 py-10 text-slate-400 text-sm">
      <Loader2 size={16} className="animate-spin" /> {label}
    </div>
  )
}

export default function ResumenPanel({ filtro }: { filtro: FiltroAnalitica }) {
  const [kpiFoco, setKpiFoco] = useState<KpiKey>('oee')
  const [granularidad, setGranularidad] = useState<'mes' | 'semana'>('mes')
  const [modoTendencia, setModoTendencia] = useState<'periodo' | 'acumulado'>('periodo')
  const [dimension, setDimension] = useState<DimensionParticipacion>('maquina')
  const [metrica, setMetrica] = useState<MetricaParticipacion>('produccion')
  const [dimParada, setDimParada] = useState<'motivo' | 'asunto' | 'maquina'>('motivo')

  const clave = [filtro.mes, filtro.ytd, filtro.maquinaId, filtro.rutaId] as const

  // El resumen barre 12 meses de historia contra Azure SQL y tarda unos
  // segundos en frío. Son datos históricos que no cambian minuto a minuto, así
  // que se mantienen frescos 5 minutos y volver a la pestaña es instantáneo.
  // Cada panel tiene su propia query: la página se va llenando por partes en
  // lugar de esperar a que todo esté listo.
  const STALE = 300_000

  const resumen = useQuery({
    queryKey: ['analitica', 'resumen', ...clave],
    queryFn: () => fetchResumen(filtro),
    staleTime: STALE,
  })
  const tendencia = useQuery({
    queryKey: ['analitica', 'tendencia', kpiFoco, granularidad, ...clave],
    queryFn: () => fetchTendencia(filtro, kpiFoco, granularidad, granularidad === 'mes' ? 12 : 16),
    staleTime: STALE,
  })
  const ranking = useQuery({
    queryKey: ['analitica', 'ranking', kpiFoco, ...clave],
    queryFn: () => fetchRanking(filtro, kpiFoco, 10, 10),
    staleTime: STALE,
  })
  const participacion = useQuery({
    queryKey: ['analitica', 'participacion', dimension, metrica, ...clave],
    queryFn: () => fetchParticipacion(filtro, dimension, metrica, 10),
    staleTime: STALE,
  })
  const perdidas = useQuery({
    queryKey: ['analitica', 'perdidas', ...clave],
    queryFn: () => fetchPerdidas(filtro),
    staleTime: STALE,
  })
  const paradas = useQuery({
    queryKey: ['analitica', 'paradas', dimParada, ...clave],
    queryFn: () => fetchParetoParadas(filtro, dimParada, 10),
    staleTime: STALE,
  })
  const heatmap = useQuery({
    queryKey: ['analitica', 'heatmap', kpiFoco, ...clave],
    queryFn: () => fetchHeatmap(filtro, kpiFoco, filtro.ytd ? 'mes' : 'semana'),
    staleTime: STALE,
  })

  // En modo acumulado la barra pasa a ser el KPI del rango corrido. La media
  // móvil no aplica sobre una serie acumulada, así que se retira.
  const datosTendencia: TendenciaData | undefined = useMemo(() => {
    const d = tendencia.data
    if (!d) return undefined
    if (modoTendencia === 'periodo') return d
    return {
      ...d,
      puntos: d.puntos.map(p => ({ ...p, valor: p.valor_acumulado, media_movil: null })),
    }
  }, [tendencia.data, modoTendencia])

  const vol = resumen.data?.volumenes
  const labelKpi = resumen.data?.kpis.find(k => k.kpi === kpiFoco)?.label ?? kpiFoco

  return (
    <div className="space-y-6">
      {/* 1 · Los cinco KPIs */}
      {resumen.isLoading ? (
        <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-5">
          {[0, 1, 2, 3, 4].map(i => (
            <div key={i} className="h-40 rounded-2xl bg-slate-200 animate-pulse" />
          ))}
        </div>
      ) : resumen.isError ? (
        <div className="bg-rose-50 border border-rose-200 text-rose-700 rounded-2xl p-5 text-sm">
          Error cargando el resumen: {(resumen.error as Error)?.message ?? 'desconocido'}
        </div>
      ) : (
        <>
          <div className={`grid gap-4 sm:grid-cols-2 xl:grid-cols-5 ${
            resumen.isFetching ? 'opacity-60 transition-opacity' : ''
          }`}>
            {resumen.data?.kpis.map(k => (
              <KpiCardDelta
                key={k.kpi}
                kpi={k}
                Icon={ICONOS[k.kpi].Icon}
                accent={ICONOS[k.kpi].accent}
                activo={k.kpi === kpiFoco}
                onClick={() => setKpiFoco(k.kpi)}
              />
            ))}
          </div>

          {/* 2 · Volúmenes: la magnitud detrás de los porcentajes */}
          {vol && (
            <ChartCard
              titulo="Volúmenes del período"
              Icon={Boxes}
              meta={`${vol.n_maquinas} máquinas con capacidad · ${vol.n_registros} registros · ${vol.dias_con_registro} días-máquina con producción`}
              nota="Buenas, clase B, desecho, teórica y horas son de las máquinas con capacidad configurada (el universo del OEE): Buenas ÷ Teórica = OEE. Todo en unidades: el desecho se suma tal como se reporta. Utilización = horas planificadas ÷ plantilla (L-V 3 turnos + sábado 1); TEEP = OEE × Utilización."
            >
              <div className="grid gap-3 grid-cols-2 md:grid-cols-4 xl:grid-cols-6">
                <Tile label="Buenas" valor={fmtNum(vol.produccion_buena)} sub="und" />
                <Tile label="Clase B" valor={fmtNum(vol.clase_b)} sub="und" />
                <Tile label="Desecho" valor={fmtNum(vol.desecho_raw)} sub="und" />
                <Tile label="Teórica" valor={fmtNum(vol.produccion_teorica)} sub="und capacidad" />
                <Tile
                  label="Producción planta"
                  valor={fmtNum(vol.produccion_total_planta ?? vol.produccion_total)}
                  sub={`${vol.n_maquinas_planta ?? vol.n_maquinas} máquinas, incl. sin capacidad`}
                />
                <Tile
                  label="OPs comprometidas"
                  valor={fmtNum(vol.ops_comprometidas)}
                  sub={`${fmtNum(vol.ops_atrasadas)} con atraso`}
                />
                <Tile label="Hrs planificadas" valor={fmtHoras(vol.horas_operativas)} sub="turnos" />
                <Tile label="Hrs parada" valor={fmtHoras(vol.horas_parada)} sub={vol.horas_sin_reporte ? `${fmtHoras(vol.horas_sin_reporte)} sin reporte` : undefined} />
                <Tile label="Hrs marcha" valor={fmtHoras(vol.horas_marcha ?? 0)} sub="base del Rendimiento" />
                <Tile label="Mant. planificado" valor={fmtHoras(vol.horas_mant_planificado ?? 0)} sub="fuera del OEE" />
                <Tile label="Utilización" valor={`${(vol.utilizacion_pct ?? 0).toFixed(1)}%`} sub={`de ${fmtHoras(vol.horas_plantilla ?? 0)} de plantilla`} />
                <Tile label="TEEP" valor={`${(vol.teep_pct ?? 0).toFixed(1)}%`} sub="OEE × Utilización" />
              </div>
            </ChartCard>
          )}
        </>
      )}

      {/* 3 · Tendencia y acumulado */}
      <ChartCard
        titulo={`Tendencia · ${labelKpi}`}
        Icon={BarChart3}
        meta={granularidad === 'mes' ? 'últimos 12 meses' : 'últimas 16 semanas'}
        refrescando={tendencia.isFetching && !tendencia.isLoading}
        controles={
          <>
            <Segmentado
              valor={modoTendencia}
              opciones={[
                { key: 'periodo' as const, label: 'Por período' },
                { key: 'acumulado' as const, label: 'Acumulado' },
              ]}
              onChange={setModoTendencia}
            />
            <Segmentado
              valor={granularidad}
              opciones={[
                { key: 'mes' as const, label: 'Mes' },
                { key: 'semana' as const, label: 'Semana' },
              ]}
              onChange={setGranularidad}
            />
          </>
        }
        nota={
          modoTendencia === 'acumulado'
            ? 'Cada barra es el KPI recalculado sobre todo el rango corrido hasta ese período — no es el promedio de las barras anteriores.'
            : 'Selecciona un KPI arriba para cambiar el foco. La banda gris es media ± 1σ: dentro de ella la variación es la normal del proceso.'
        }
        tabla={datosTendencia && <TablaTendencia data={datosTendencia} />}
      >
        {tendencia.isLoading ? <Cargando label="Calculando tendencia…" />
          : datosTendencia ? (
            <TendenciaChart
              data={datosTendencia}
              mostrarBanda={modoTendencia === 'periodo'}
              ocultarMediaMovil={modoTendencia === 'acumulado'}
            />
          ) : <EstadoVacio />}
      </ChartCard>

      {/* 4 · Participación */}
      <ChartCard
        titulo="Participación"
        Icon={PieChart}
        meta={participacion.data ? `${participacion.data.n_categorias} categorías` : undefined}
        refrescando={participacion.isFetching && !participacion.isLoading}
        controles={
          <>
            <Segmentado valor={dimension} opciones={DIMENSIONES} onChange={setDimension} />
            <Segmentado valor={metrica} opciones={METRICAS} onChange={setMetrica} />
          </>
        }
        nota="Ordenado de mayor a menor con el acumulado encima: donde la línea cruza el 80% están las pocas categorías que explican casi todo. Ambas series son porcentaje sobre el mismo total, por eso comparten un único eje."
        tabla={participacion.data && (
          <TablaPareto
            items={participacion.data.items}
            unidad={participacion.data.unidad}
            nombreValor="Valor"
          />
        )}
      >
        {participacion.isLoading ? <Cargando label="Calculando participación…" />
          : participacion.isError ? (
            <EstadoVacio mensaje="Esa métrica no aplica a esta dimensión." />
          ) : participacion.data ? (
            <ParetoChart
              items={participacion.data.items}
              unidad={participacion.data.unidad}
              nombreValor="Total"
            />
          ) : <EstadoVacio />}
      </ChartCard>

      {/* 5 · Cascada de pérdidas */}
      <ChartCard
        titulo="Cascada de pérdidas OEE"
        Icon={TrendingDown}
        refrescando={perdidas.isFetching && !perdidas.isLoading}
        nota={
          <>
            Convierte los porcentajes en unidades y <strong>termina en las unidades buenas que
            realmente salieron</strong>: Disponibilidad = capacidad × horas de parada, Rendimiento =
            capacidad × horas de marcha − producción, Calidad = clase B + desecho. Una pérdida de
            Rendimiento negativa significa que la máquina produjo por encima de su estándar en el
            tiempo que figuraba en marcha (capacidad configurada baja o tickets más largos que la parada).
          </>
        }
        tabla={perdidas.data && <TablaCascada data={perdidas.data} />}
      >
        {perdidas.isLoading ? <Cargando label="Descomponiendo pérdidas…" />
          : perdidas.data ? <CascadaPerdidas data={perdidas.data} /> : <EstadoVacio />}
      </ChartCard>

      {/* 6 y 7 · Rankings */}
      {ranking.isLoading ? (
        <ChartCard titulo="Rankings" Icon={BarChart3}><Cargando label="Calculando rankings…" /></ChartCard>
      ) : ranking.data ? (
        <>
          <TopMejores data={ranking.data} />
          <TopCriticas data={ranking.data} />
        </>
      ) : null}

      {/* 8 · Pareto de paradas */}
      <ChartCard
        titulo="Pareto de paradas"
        Icon={Wrench}
        meta={paradas.data ? `${paradas.data.n_tickets} tickets` : undefined}
        refrescando={paradas.isFetching && !paradas.isLoading}
        controles={
          <Segmentado
            valor={dimParada}
            opciones={[
              { key: 'motivo' as const, label: 'Motivo' },
              { key: 'asunto' as const, label: 'Asunto' },
              { key: 'maquina' as const, label: 'Máquina' },
            ]}
            onChange={setDimParada}
          />
        }
        nota="Tickets de mantenimiento dentro de los turnos planificados más los turnos programados sin reporte: explican exactamente las horas que resta la Disponibilidad. El mantenimiento preventivo y la lubricación no aparecen porque no son pérdida del OEE."
        tabla={paradas.data && (
          <TablaPareto items={paradas.data.items.map(i => ({ ...i, valor: i.horas }))} unidad="h" nombreValor="Horas" />
        )}
      >
        {paradas.isLoading ? <Cargando label="Calculando Pareto…" />
          : paradas.data ? (
            <>
              <div className="grid gap-3 grid-cols-2 md:grid-cols-4 mb-4">
                <Tile label="Horas de parada" valor={fmtHoras(paradas.data.total_horas)} />
                <Tile label="MTTR" valor={`${paradas.data.mttr_h} h`} sub="media por reparación" />
                <Tile label="MTBF" valor={`${paradas.data.mtbf_h} h`} sub="media entre fallas" />
                <Tile
                  label="Tickets"
                  valor={fmtNum(paradas.data.n_tickets)}
                  sub={`${paradas.data.tickets_abiertos} abiertos`}
                />
              </div>
              <ParetoChart items={paradas.data.items.map(i => ({ ...i, valor: i.horas }))} unidad="h" nombreValor="Horas" />
            </>
          ) : <EstadoVacio />}
      </ChartCard>

      {/* 9 · Mapa de calor */}
      <ChartCard
        titulo={`Mapa de calor · ${labelKpi}`}
        Icon={Grid3x3}
        meta={heatmap.data ? `${heatmap.data.filas.length} máquinas` : undefined}
        refrescando={heatmap.isFetching && !heatmap.isLoading}
        nota="Revela lo que el promedio esconde: máquinas que caen siempre en la misma semana, o una caída puntual que arrastra todo el mes. El valor va impreso en cada celda, el color sólo lo refuerza."
      >
        {heatmap.isLoading ? <Cargando label="Construyendo matriz…" />
          : heatmap.data ? <HeatmapMaquinas data={heatmap.data} /> : <EstadoVacio />}
      </ChartCard>

      <p className="text-xs text-slate-400 flex items-center gap-1.5">
        <Layers size={12} />
        Todos los paneles respetan los filtros de mes, ruta y máquina de la cabecera.
      </p>
    </div>
  )
}
