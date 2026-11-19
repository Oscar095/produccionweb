import React, { useMemo, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import {
  BarChart, Bar, XAxis, YAxis, Tooltip, ResponsiveContainer, Cell,
  ReferenceLine,
} from 'recharts'
import {
  BarChart3, Target, Gauge, Zap, ShieldCheck, TrendingUp, Layers, Table2,
  Loader2, AlertCircle, CheckCircle2, Clock, PackageCheck, Activity,
  LayoutDashboard, Grid3x3, Factory, type LucideIcon,
} from 'lucide-react'
import {
  fetchIndicador, fetchOpsTasaServicio,
  type KpiKey, type IndicadorData, type MaquinaValor, type OpTasaServicio, type EstadoOp,
  type DesgloseDisponibilidad, type CausaDisponibilidadKey,
} from '../api/indicadores'
import { fetchHeatmap, fetchRanking, fetchTendencia, type FiltroAnalitica } from '../api/analitica'
import { getMaquinas, getRutasSiesa } from '../api/config'
import CapacidadesPanel from '../components/CapacidadesPanel'
import ResumenPanel from '../components/analitica/ResumenPanel'
import ProduccionPanel from '../components/analitica/ProduccionPanel'
import ChartCard, { EstadoVacio } from '../components/analitica/ChartCard'
import TendenciaChart, { TablaTendencia } from '../components/analitica/TendenciaChart'
import HeatmapMaquinas from '../components/analitica/HeatmapMaquinas'
import { TopCriticas, TopMejores } from '../components/analitica/RankingPanel'
import { colorPorValor } from '../components/analitica/viz'

type TabKey = KpiKey | 'capacidad' | 'resumen' | 'produccion'

type TabDef = {
  key: TabKey
  label: string
  Icon: LucideIcon
  accent: string
  description: string
}

const TABS: TabDef[] = [
  {
    key: 'resumen',
    label: 'Resumen',
    Icon: LayoutDashboard,
    accent: 'text-blue-600 bg-blue-100',
    description: 'Vista ejecutiva: tendencias, acumulados, participación y focos de acción',
  },
  {
    key: 'produccion',
    label: 'Producción',
    Icon: Factory,
    accent: 'text-blue-600 bg-blue-100',
    description: 'Producción diaria por turno, acumulados, por proceso, por máquina, por operario y por líder',
  },
  {
    key: 'oee',
    label: 'OEE',
    Icon: Activity,
    accent: 'text-indigo-600 bg-indigo-100',
    description: 'Disponibilidad × Rendimiento × Calidad = unidades buenas ÷ (capacidad × tiempo planificado)',
  },
  {
    key: 'tasa_servicio',
    label: 'Tasa de Servicio',
    Icon: Target,
    accent: 'text-violet-600 bg-violet-100',
    description: 'OPs entregadas a tiempo / total comprometidas en el mes',
  },
  {
    key: 'disponibilidad',
    label: 'Disponibilidad',
    Icon: Gauge,
    accent: 'text-teal-600 bg-teal-100',
    description: 'Tiempo planificado por turnos menos las paradas: mantenimiento, cambios de referencia y turnos programados sin reporte',
  },
  {
    key: 'eficiencia',
    label: 'Rendimiento',
    Icon: Zap,
    accent: 'text-orange-600 bg-orange-100',
    description: 'Producción real vs. capacidad × tiempo de marcha (planificado − paradas)',
  },
  {
    key: 'calidad',
    label: 'Calidad',
    Icon: ShieldCheck,
    accent: 'text-cyan-600 bg-cyan-100',
    description: 'Buenas / (buenas + clase B + desecho). Todo en unidades, sin conversión',
  },
  {
    key: 'capacidad',
    label: 'Capacidad',
    Icon: Layers,
    accent: 'text-indigo-600 bg-indigo-100',
    description: 'Ocupación de máquinas vs. capacidad teórica por período',
  },
]

function currentMonthString(): string {
  const d = new Date()
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}`
}

interface MaquinaOpt { id: number; nombre: string; rutas_siesa_id: number | null }
interface RutaOpt { id: number; nombre_ruta: string }

// El semáforo vive en components/analitica/viz.ts para que gráficos, tablas y
// tarjetas nuevas compartan exactamente el mismo criterio y los mismos hex.
const colorForValue = colorPorValor

// ── Columnas por KPI para la tabla detallada ───────────────

type ColDef = {
  key: string
  label: string
  render: (m: MaquinaValor) => string | number
  align?: 'right' | 'left'
}

function getColumns(kpi: KpiKey, hayOtras = false): ColDef[] {
  if (kpi === 'oee') return [
    { key: 'disp', label: 'Disponibilidad', render: m => m.disponibilidad_pct != null ? `${m.disponibilidad_pct.toFixed(1)}%` : '—', align: 'right' },
    { key: 'rend', label: 'Rendimiento', render: m => m.rendimiento_pct != null ? `${m.rendimiento_pct.toFixed(1)}%` : '—', align: 'right' },
    { key: 'cal', label: 'Calidad', render: m => m.calidad_pct != null ? `${m.calidad_pct.toFixed(1)}%` : '—', align: 'right' },
    { key: 'util', label: 'Utilización', render: m => m.utilizacion_pct != null ? `${m.utilizacion_pct.toFixed(1)}%` : '—', align: 'right' },
  ]
  if (kpi === 'disponibilidad') return [
    { key: 'dias', label: 'Días con prod.', render: m => m.dias_trabajados ?? '—', align: 'right' },
    { key: 'hrs_disp', label: 'Hrs planificadas', render: m => m.horas_disponibles?.toFixed(1) ?? '—', align: 'right' },
    { key: 'hrs_mant', label: 'Mantenimiento (h)', render: m => m.horas_parada_mant?.toFixed(1) ?? '—', align: 'right' },
    { key: 'hrs_cambio', label: 'Cambio ref. (h)', render: m => m.horas_parada_cambio?.toFixed(1) ?? '—', align: 'right' },
    { key: 'hrs_sin_rep', label: 'Sin reporte (h)', render: m => m.horas_sin_reporte?.toFixed(1) ?? '—', align: 'right' },
    ...(hayOtras ? [{
      key: 'hrs_otra', label: 'Otras (h)', align: 'right' as const,
      render: (m: MaquinaValor) => m.horas_parada_otra?.toFixed(1) ?? '—',
    }] : []),
    {
      key: 'disp_mant', label: 'Disp. mantenimiento', align: 'right',
      render: m => m.disponibilidad_mant_pct != null ? `${m.disponibilidad_mant_pct.toFixed(1)}%` : '—',
    },
  ]
  if (kpi === 'eficiencia') return [
    { key: 'dias', label: 'Días', render: m => m.dias_trabajados ?? '—', align: 'right' },
    {
      key: 'cap', label: 'Cap. OEE/hora', align: 'right',
      render: m => m.capacidad_hora == null ? '—'
        : `${m.capacidad_hora.toLocaleString()}${m.capacidad_nominal === false ? ' (estándar)' : ''}`,
    },
    { key: 'hrs_op', label: 'Hrs planificadas', render: m => m.horas_operativas?.toFixed(1) ?? '—', align: 'right' },
    { key: 'hrs_marcha', label: 'Hrs marcha', render: m => m.horas_marcha?.toFixed(1) ?? '—', align: 'right' },
    { key: 'prod_real', label: 'Prod. real', render: m => m.produccion_real?.toLocaleString() ?? '—', align: 'right' },
    { key: 'prod_teo', label: 'Prod. teórica (marcha)', render: m => m.produccion_teorica?.toFixed(0) ?? '—', align: 'right' },
  ]
  if (kpi === 'calidad') return [
    { key: 'buena', label: 'Buena (und)', render: m => m.produccion_buena?.toLocaleString() ?? '—', align: 'right' },
    { key: 'claseb', label: 'Clase B (und)', render: m => m.clase_b?.toLocaleString() ?? '—', align: 'right' },
    { key: 'desecho', label: 'Desecho (und)', render: m => m.desecho?.toLocaleString() ?? '—', align: 'right' },
    { key: 'total', label: 'Total (und)', render: m => m.produccion_total?.toLocaleString() ?? '—', align: 'right' },
  ]
  // tasa_servicio
  return [
    { key: 'total_ops', label: 'Total OPs', render: m => m.total_ops ?? '—', align: 'right' },
    { key: 'atrasadas', label: 'Atrasadas', render: m => m.ops_atrasadas ?? '—', align: 'right' },
  ]
}

export default function Indicadores() {
  const [activeTab, setActiveTab] = useState<TabKey>('resumen')
  const [mes, setMes] = useState<string>(currentMonthString())
  const [maquinaId, setMaquinaId] = useState<number | undefined>(undefined)
  const [rutaId, setRutaId] = useState<number | undefined>(undefined)
  const [ytd, setYtd] = useState(false)
  const [opsFiltro, setOpsFiltro] = useState<EstadoOp | 'Todas'>('Todas')

  const isKpiTab = activeTab !== 'capacidad' && activeTab !== 'resumen' && activeTab !== 'produccion'
  const conFiltros = activeTab !== 'capacidad'

  const filtro: FiltroAnalitica = useMemo(
    () => ({ mes, ytd, maquinaId, rutaId }),
    [mes, ytd, maquinaId, rutaId],
  )

  const { data: maquinas = [] } = useQuery<MaquinaOpt[]>({
    queryKey: ['maquinas-config'],
    queryFn: getMaquinas,
    staleTime: 600_000,
  })

  const { data: rutas = [] } = useQuery<RutaOpt[]>({
    queryKey: ['rutas-siesa'],
    queryFn: getRutasSiesa,
    staleTime: 600_000,
  })

  const maquinasFiltradas = rutaId
    ? maquinas.filter(m => m.rutas_siesa_id === rutaId)
    : maquinas

  const { data, isLoading, isFetching, isError, error } = useQuery<IndicadorData>({
    queryKey: ['indicador', activeTab, mes, maquinaId, rutaId, ytd],
    queryFn: () => fetchIndicador(activeTab as KpiKey, mes, maquinaId, ytd, rutaId),
    enabled: isKpiTab,
  })

  // Tendencia y rankings del KPI activo — las mismas piezas que usa el Resumen.
  const tendencia = useQuery({
    queryKey: ['analitica', 'tendencia', activeTab, 'mes', mes, maquinaId, rutaId],
    queryFn: () => fetchTendencia(filtro, activeTab as KpiKey, 'mes', 12),
    enabled: isKpiTab,
    staleTime: 300_000,
  })

  const ranking = useQuery({
    queryKey: ['analitica', 'ranking', activeTab, mes, ytd, maquinaId, rutaId],
    queryFn: () => fetchRanking(filtro, activeTab as KpiKey, 10, 10),
    enabled: isKpiTab,
    staleTime: 300_000,
  })

  const heatmap = useQuery({
    queryKey: ['analitica', 'heatmap', activeTab, mes, ytd, maquinaId, rutaId],
    queryFn: () => fetchHeatmap(filtro, activeTab as KpiKey, ytd ? 'mes' : 'semana'),
    enabled: isKpiTab,
    staleTime: 300_000,
  })

  const { data: opsData = [], isLoading: opsLoading } = useQuery<OpTasaServicio[]>({
    queryKey: ['ops-tasa-servicio', mes],
    queryFn: () => fetchOpsTasaServicio(mes),
    enabled: activeTab === 'tasa_servicio',
    staleTime: 60_000,
  })

  const tab = TABS.find(t => t.key === activeTab)!

  const deltaMeta = useMemo(() => {
    if (!data || data.meta == null) return null
    return Number((data.valor_periodo - data.meta).toFixed(1))
  }, [data])

  const hayOtras = !!data?.por_maquina.some(m => (m.horas_parada_otra ?? 0) > 0)
  const extraCols = isKpiTab ? getColumns(activeTab as KpiKey, hayOtras) : []

  return (
    <div className="min-h-screen bg-slate-50">
      {/* Hero */}
      <div className="bg-gradient-to-br from-slate-800 via-blue-900 to-blue-800 px-6 pt-6 pb-10">
        <div className="max-w-full mx-auto">
          <div className="flex items-start justify-between flex-wrap gap-4">
            <div>
              <div className="flex items-center gap-2 mb-1">
                <BarChart3 size={20} className="text-blue-300" />
                <span className="text-blue-300 text-sm font-medium uppercase tracking-widest">Análisis</span>
              </div>
              <h1 className="text-3xl font-bold text-white">Indicadores de Planta</h1>
              <p className="text-blue-200 text-sm mt-1">
                OEE, Tasa de Servicio, Disponibilidad, Rendimiento, Calidad y Capacidad — vista mensual, acumulada y por máquina
              </p>
            </div>
            {conFiltros && (
              <div className="flex items-center gap-3 flex-wrap">
                <div className="inline-flex rounded-xl border border-white/20 overflow-hidden bg-white/5 backdrop-blur-sm">
                  <button
                    onClick={() => setYtd(false)}
                    className={`px-3 py-2 text-sm font-medium transition-all ${!ytd ? 'bg-white text-slate-800' : 'text-white hover:bg-white/10'}`}
                  >
                    Mensual
                  </button>
                  <button
                    onClick={() => setYtd(true)}
                    className={`px-3 py-2 text-sm font-medium transition-all ${ytd ? 'bg-white text-slate-800' : 'text-white hover:bg-white/10'}`}
                  >
                    Acumulado
                  </button>
                </div>
                <label className="flex items-center gap-2 px-3 py-2 bg-white/10 hover:bg-white/20 border border-white/20 backdrop-blur-sm rounded-xl text-white text-sm">
                  <span className="text-blue-200 text-xs uppercase tracking-wide">Mes</span>
                  <input
                    type="month"
                    value={mes}
                    onChange={e => setMes(e.target.value)}
                    className="bg-transparent text-white text-sm outline-none [color-scheme:dark]"
                  />
                </label>
                <label className="flex items-center gap-2 px-3 py-2 bg-white/10 hover:bg-white/20 border border-white/20 backdrop-blur-sm rounded-xl text-white text-sm">
                  <span className="text-blue-200 text-xs uppercase tracking-wide">Ruta</span>
                  <select
                    value={rutaId ?? ''}
                    onChange={e => {
                      setRutaId(e.target.value ? Number(e.target.value) : undefined)
                      setMaquinaId(undefined)
                    }}
                    className="bg-transparent text-white text-sm outline-none [color-scheme:dark]"
                  >
                    <option value="" className="text-slate-800">Todas</option>
                    {rutas.map(r => (
                      <option key={r.id} value={r.id} className="text-slate-800">{r.nombre_ruta}</option>
                    ))}
                  </select>
                </label>
                <label className="flex items-center gap-2 px-3 py-2 bg-white/10 hover:bg-white/20 border border-white/20 backdrop-blur-sm rounded-xl text-white text-sm">
                  <span className="text-blue-200 text-xs uppercase tracking-wide">Máquina</span>
                  <select
                    value={maquinaId ?? ''}
                    onChange={e => setMaquinaId(e.target.value ? Number(e.target.value) : undefined)}
                    className="bg-transparent text-white text-sm outline-none [color-scheme:dark]"
                  >
                    <option value="" className="text-slate-800">Todas</option>
                    {maquinasFiltradas.filter(m => m.id !== 0).map(m => (
                      <option key={m.id} value={m.id} className="text-slate-800">{m.nombre}</option>
                    ))}
                  </select>
                </label>
              </div>
            )}
          </div>
        </div>
      </div>

      <div className="px-6 -mt-5 pb-10 max-w-full mx-auto space-y-6">
        {/* Tabs */}
        <div className="bg-white rounded-2xl border border-slate-100 shadow-sm p-2 flex gap-2 flex-wrap">
          {TABS.map(t => {
            const active = t.key === activeTab
            const Icon = t.Icon
            return (
              <button
                key={t.key}
                onClick={() => setActiveTab(t.key)}
                className={`flex items-center gap-2 px-4 py-2.5 rounded-xl text-sm font-medium transition-all ${
                  active
                    ? 'bg-blue-600 text-white shadow-sm'
                    : 'text-slate-600 hover:bg-slate-100'
                }`}
              >
                <Icon size={16} />
                {t.label}
              </button>
            )
          })}
        </div>

        {/* Panel Resumen ejecutivo */}
        {activeTab === 'resumen' && <ResumenPanel filtro={filtro} />}

        {/* Panel Producción */}
        {activeTab === 'produccion' && <ProduccionPanel filtro={filtro} />}

        {/* Panel Capacidad */}
        {activeTab === 'capacidad' && <CapacidadesPanel cursorInicial={new Date()} />}

        {/* KPI sections — solo cuando NO es capacidad */}
        {isKpiTab && <>

        {/* Loading overlay cuando se cambia de indicador */}
        {isFetching && !isLoading && (
          <div className="flex items-center justify-center gap-3 py-8">
            <Loader2 size={24} className="animate-spin text-blue-500" />
            <span className="text-sm text-slate-500">Cargando {tab.label}...</span>
          </div>
        )}

        {/* Error / Loading */}
        {isError && (
          <div className="bg-rose-50 border border-rose-200 text-rose-700 rounded-2xl p-5 text-sm">
            Error cargando datos: {(error as Error)?.message ?? 'desconocido'}
          </div>
        )}

        {/* Sección 1: KPI grande */}
        <div className="rounded-2xl shadow-sm p-6 bg-gradient-to-br from-slate-50 via-white to-slate-50 border border-slate-100">
          <div className="flex items-center gap-4 flex-wrap">
            <div className={`flex-shrink-0 w-16 h-16 rounded-2xl flex items-center justify-center ${tab.accent}`}>
              <tab.Icon size={32} />
            </div>
            <div className="flex-1 min-w-0">
              <p className="text-xs font-semibold uppercase tracking-widest text-slate-400">
                {tab.label} · {data?.periodo.mes_label ?? '—'}
              </p>
              {isLoading ? (
                <div className="h-12 w-36 bg-slate-200 animate-pulse rounded-lg mt-1" />
              ) : (
                <p className="text-5xl font-bold text-slate-800 leading-tight mt-1">
                  {`${data?.valor_periodo ?? 0}%`}
                </p>
              )}
              <p className="text-xs text-slate-500 mt-1">{tab.description}</p>
              {!isLoading && data?.utilizacion != null && (
                <p className="text-xs text-slate-600 mt-1" title="Utilización: tiempo planificado vs. plantilla estándar (L-V 3 turnos + sábado 1). TEEP = OEE × Utilización.">
                  Utilización <strong>{data.utilizacion.toFixed(1)}%</strong> · TEEP <strong>{data.teep?.toFixed(1)}%</strong>
                </p>
              )}
              {!isLoading && data?.semanas_periodo != null && data.semanas_periodo > 0 && (
                data.semanas_programadas === data.semanas_periodo ? (
                  <p className="text-xs text-emerald-700 mt-1">Tiempo planificado: programación de turnos de Planeación.</p>
                ) : (
                  <p className="text-xs text-amber-700 mt-1">
                    {data.semanas_periodo - (data.semanas_programadas ?? 0)} de {data.semanas_periodo} semana(s) sin programar:
                    turnos deducidos de la producción y los tickets.{' '}
                    <Link to="/turnos" className="underline font-medium">Programar turnos</Link>
                  </p>
                )
              )}
            </div>
            {isLoading ? (
              <div className="text-right space-y-1">
                <div className="h-3 w-12 bg-slate-200 animate-pulse rounded ml-auto" />
                <div className="h-7 w-20 bg-slate-200 animate-pulse rounded ml-auto" />
              </div>
            ) : data?.meta != null && (
              <div className="text-right">
                <p className="text-xs font-semibold uppercase tracking-wide text-slate-400">Meta</p>
                <p className="text-2xl font-bold text-slate-700">{data.meta.toFixed(1)}%</p>
                {deltaMeta != null && (
                  <p className={`text-xs mt-1 font-semibold flex items-center justify-end gap-1 ${
                    deltaMeta >= 0 ? 'text-emerald-600' : 'text-rose-600'
                  }`}>
                    <TrendingUp size={12} className={deltaMeta < 0 ? 'rotate-180' : ''} />
                    {deltaMeta >= 0 ? '+' : ''}{deltaMeta} pts vs meta
                  </p>
                )}
              </div>
            )}
          </div>
        </div>

        {/* Sección 1b: Disponibilidad por causa (sólo Disponibilidad) */}
        {activeTab === 'disponibilidad' && !isLoading && data?.desglose && (
          <DesgloseDisponibilidadPanel desglose={data.desglose} disponibilidad={data.valor_periodo} />
        )}

        {/* Sección 2: Por semana / Por mes (YTD) */}
        <div className="bg-white rounded-2xl border border-slate-100 shadow-sm p-5">
          <div className="flex items-center gap-2 mb-4">
            <BarChart3 size={15} className="text-slate-400" />
            <span className="text-sm font-semibold text-slate-600 uppercase tracking-wide">
              {ytd ? 'Por mes (acumulado)' : 'Por semana del mes'}
            </span>
            <span className="ml-auto text-xs text-slate-400">
              {ytd ? `${data?.por_semana.length ?? 0} meses` : `${data?.por_semana.length ?? 0} semanas`}
            </span>
          </div>
          {isLoading ? (
            <div className="flex items-end gap-3 h-[300px] px-4 pb-2">
              {[70, 85, 60, 90, 75].map((h, i) => (
                <div key={i} className="flex-1 bg-slate-200 animate-pulse rounded-t-md" style={{ height: `${h}%` }} />
              ))}
            </div>
          ) : data && data.por_semana.length > 0 ? (
            <ResponsiveContainer width="100%" height={300}>
              <BarChart data={data.por_semana} margin={{ left: 0, right: 10 }}>
                <XAxis dataKey="semana_label" tick={{ fontSize: 11, fill: '#64748b' }} />
                <YAxis tickFormatter={v => `${v}%`} tick={{ fontSize: 11, fill: '#64748b' }} domain={[0, (max: number) => Math.max(100, Math.ceil(max / 10) * 10)]} />
                <Tooltip
                  formatter={(val: unknown) => [`${(val as number).toFixed(1)}%`, tab.label]}
                  contentStyle={{
                    borderRadius: '12px',
                    border: '1px solid #e2e8f0',
                    boxShadow: '0 4px 12px rgba(0,0,0,0.08)',
                    fontSize: '12px',
                  }}
                />
                {data.meta != null && (
                  <ReferenceLine y={data.meta} stroke="#94a3b8" strokeDasharray="4 4" label={{ value: `Meta ${data.meta}%`, position: 'right', fontSize: 10, fill: '#64748b' }} />
                )}
                <Bar dataKey="valor" radius={[6, 6, 0, 0]}>
                  {data.por_semana.map((entry, i) => (
                    <Cell
                      key={i}
                      fill={entry.estado === 'futura' ? '#cbd5e1' : colorForValue(entry.valor, data.meta)}
                      opacity={entry.estado === 'futura' ? 0.7 : 1}
                    />
                  ))}
                </Bar>
              </BarChart>
            </ResponsiveContainer>
          ) : (
            <div className="py-12 text-center text-slate-400 text-sm">
              Sin datos para este período.
            </div>
          )}
          {data && data.por_semana.some(s => s.estado === 'futura') && (
            <p className="text-xs text-slate-400 mt-2 text-right">
              Barras grises = semanas futuras (proyección)
            </p>
          )}
        </div>

        {/* Sección 3: Por máquina — gráfico */}
        <div className="bg-white rounded-2xl border border-slate-100 shadow-sm p-5">
          <div className="flex items-center gap-2 mb-4">
            <Gauge size={15} className="text-slate-400" />
            <span className="text-sm font-semibold text-slate-600 uppercase tracking-wide">
              Por máquina · {data?.periodo.mes_label ?? '—'}
            </span>
            <span className="ml-auto text-xs text-slate-400">
              {data?.por_maquina.length ?? 0} máquinas
            </span>
          </div>
          {isLoading ? (
            <div className="space-y-2 px-2 py-4">
              {[80, 65, 90, 45, 72].map((w, i) => (
                <div key={i} className="flex gap-3 items-center">
                  <div className="h-3 w-24 bg-slate-200 animate-pulse rounded" />
                  <div className="h-5 bg-slate-200 animate-pulse rounded" style={{ width: `${w}%` }} />
                </div>
              ))}
            </div>
          ) : data && data.por_maquina.length > 0 ? (
            <ResponsiveContainer width="100%" height={Math.max(300, data.por_maquina.length * 32)}>
              <BarChart
                data={[...data.por_maquina].sort((a, b) => b.valor - a.valor)}
                layout="vertical"
                margin={{ left: 30, right: 30, top: 8, bottom: 8 }}
              >
                <XAxis type="number" domain={[0, (max: number) => Math.max(100, Math.ceil(max / 10) * 10)]} tickFormatter={v => `${v}%`} tick={{ fontSize: 11, fill: '#64748b' }} />
                <YAxis
                  type="category"
                  dataKey="maquina_nombre"
                  tick={{ fontSize: 11, fill: '#64748b' }}
                  width={120}
                />
                <Tooltip
                  formatter={(val: unknown) => [`${(val as number).toFixed(1)}%`, tab.label]}
                  contentStyle={{
                    borderRadius: '12px',
                    border: '1px solid #e2e8f0',
                    boxShadow: '0 4px 12px rgba(0,0,0,0.08)',
                    fontSize: '12px',
                  }}
                />
                {data.meta != null && (
                  <ReferenceLine x={data.meta} stroke="#94a3b8" strokeDasharray="4 4" />
                )}
                <Bar dataKey="valor" radius={[0, 6, 6, 0]}>
                  {[...data.por_maquina].sort((a, b) => b.valor - a.valor).map((entry, i) => (
                    <Cell key={i} fill={colorForValue(entry.valor, data.meta)} />
                  ))}
                </Bar>
              </BarChart>
            </ResponsiveContainer>
          ) : (
            <div className="py-12 text-center text-slate-400 text-sm">
              Sin datos para este período.
            </div>
          )}
          {!isLoading && (
            <div className="flex items-center gap-4 mt-3 pt-3 border-t border-slate-100 text-xs text-slate-500">
              <div className="flex items-center gap-1.5">
                <span className="w-3 h-3 rounded bg-emerald-500" />
                <span>≥ meta</span>
              </div>
              <div className="flex items-center gap-1.5">
                <span className="w-3 h-3 rounded bg-amber-500" />
                <span>80% – &lt;100% meta</span>
              </div>
              <div className="flex items-center gap-1.5">
                <span className="w-3 h-3 rounded bg-rose-500" />
                <span>&lt; 80% meta</span>
              </div>
            </div>
          )}
        </div>

        {/* Sección 4: Tabla detallada por máquina */}
        {!isLoading && data && data.por_maquina.length > 0 && (
          <div className="bg-white rounded-2xl border border-slate-100 shadow-sm p-5">
            <div className="flex items-center gap-2 mb-4">
              <Table2 size={15} className="text-slate-400" />
              <span className="text-sm font-semibold text-slate-600 uppercase tracking-wide">
                Detalle por máquina
              </span>
            </div>
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead>
                  <tr className="border-b border-slate-100">
                    <th className="text-left py-2 px-3 text-xs font-semibold text-slate-500 uppercase tracking-wide">Máquina</th>
                    {extraCols.map(c => (
                      <th key={c.key} className={`py-2 px-3 text-xs font-semibold text-slate-500 uppercase tracking-wide ${c.align === 'right' ? 'text-right' : 'text-left'}`}>
                        {c.label}
                      </th>
                    ))}
                    <th className="text-right py-2 px-3 text-xs font-semibold text-slate-500 uppercase tracking-wide">%</th>
                    <th className="text-center py-2 px-3 text-xs font-semibold text-slate-500 uppercase tracking-wide">Estado</th>
                  </tr>
                </thead>
                <tbody>
                  {[...data.por_maquina].sort((a, b) => a.valor - b.valor).map((m, i) => {
                    const color = colorForValue(m.valor, data.meta)
                    const isSinAsignar = m.maquina_id === 0
                    return (
                      <tr
                        key={m.maquina_id}
                        className={`border-b border-slate-50 hover:bg-slate-50 transition-colors ${isSinAsignar ? 'bg-slate-50/60' : i % 2 === 0 ? 'bg-white' : 'bg-slate-50/30'}`}
                      >
                        <td className={`py-2.5 px-3 font-medium text-slate-700 ${isSinAsignar ? 'italic text-slate-400' : ''}`}>
                          {m.maquina_nombre ?? `#${m.maquina_id}`}
                        </td>
                        {extraCols.map(c => (
                          <td key={c.key} className={`py-2.5 px-3 text-slate-600 tabular-nums ${c.align === 'right' ? 'text-right' : ''}`}>
                            {c.render(m)}
                          </td>
                        ))}
                        <td className="py-2.5 px-3 text-right font-semibold tabular-nums" style={{ color }}>
                          {m.valor.toFixed(1)}%
                        </td>
                        <td className="py-2.5 px-3 text-center">
                          <span
                            className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-xs font-medium"
                            style={{ backgroundColor: `${color}20`, color }}
                          >
                            <span className="w-1.5 h-1.5 rounded-full" style={{ backgroundColor: color }} />
                            {color === '#10B981' ? 'Verde' : color === '#F59E0B' ? 'Amarillo' : 'Rojo'}
                          </span>
                        </td>
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            </div>
            {activeTab === 'tasa_servicio' && data.por_maquina.some(m => m.maquina_id === 0) && (
              <p className="text-xs text-slate-400 mt-3 italic">
                * "Sin asignar": OPs del mes cuya ruta no tiene máquina configurada. Cada OP cuenta para una sola máquina, así que la suma por máquina cuadra con el total mensual.
              </p>
            )}
          </div>
        )}

        {/* Sección 5: Tendencia de 12 meses del KPI activo */}
        <ChartCard
          titulo={`Tendencia · ${tab.label}`}
          Icon={TrendingUp}
          meta="últimos 12 meses"
          refrescando={tendencia.isFetching && !tendencia.isLoading}
          nota="La banda gris es media ± 1σ: dentro de ella la variación es la normal del proceso, fuera hay algo que explicar. La pendiente resume si el indicador sube o baja."
          tabla={tendencia.data && <TablaTendencia data={tendencia.data} />}
        >
          {tendencia.isLoading ? (
            <div className="flex items-center justify-center gap-2 py-10 text-slate-400 text-sm">
              <Loader2 size={16} className="animate-spin" /> Calculando tendencia…
            </div>
          ) : tendencia.data ? (
            <TendenciaChart data={tendencia.data} />
          ) : <EstadoVacio />}
        </ChartCard>

        {/* Sección 6: Rankings del KPI activo */}
        {ranking.data && (
          <>
            <TopMejores data={ranking.data} />
            <TopCriticas data={ranking.data} />
          </>
        )}

        {/* Sección 7: Mapa de calor + carga por máquina */}
        <ChartCard
          titulo={`Mapa de calor · ${tab.label}`}
          Icon={Grid3x3}
          meta={heatmap.data ? `${heatmap.data.filas.length} máquinas` : undefined}
          refrescando={heatmap.isFetching && !heatmap.isLoading}
          nota="El panel derecho es el contrapeso del indicador: la carga que mueve cada máquina en el período. Un mismo porcentaje no cuesta lo mismo en una máquina cargada que en una casi parada."
        >
          {heatmap.isLoading ? (
            <div className="flex items-center justify-center gap-2 py-10 text-slate-400 text-sm">
              <Loader2 size={16} className="animate-spin" /> Construyendo matriz…
            </div>
          ) : heatmap.data ? (
            <HeatmapMaquinas data={heatmap.data} />
          ) : <EstadoVacio />}
        </ChartCard>

        {/* Sección 7: Listado de OPs — solo en tasa_servicio */}
        {activeTab === 'tasa_servicio' && (
          <OpsListado ops={opsData} isLoading={opsLoading} filtro={opsFiltro} setFiltro={setOpsFiltro} />
        )}
        </>}
      </div>
    </div>
  )
}

// ── Disponibilidad por causa ────────────────────────────────

// Orden fijo de la paleta categórica validada (azul, naranja, aqua, amarillo,
// magenta): el color sigue a la causa, nunca a su posición ni a su tamaño.
const CAUSA_COLOR: Record<'disponible' | CausaDisponibilidadKey, string> = {
  disponible: '#2a78d6',
  mantenimiento: '#eb6834',
  cambio_referencia: '#1baf7a',
  sin_reporte: '#eda100',
  otra: '#e87ba4',
}
// Tinta del rótulo dentro del relleno: blanca, salvo negra sobre el amarillo
const CAUSA_TINTA: Partial<Record<'disponible' | CausaDisponibilidadKey, string>> = { sin_reporte: '#0b0b0b' }

const CAUSA_AYUDA: Record<CausaDisponibilidadKey, string> = {
  mantenimiento: 'Tickets con asunto Mantenimiento (correctivo)',
  cambio_referencia: 'Tickets con asunto Cambio de Referencia',
  sin_reporte: 'Turnos programados que cerraron sin producción ni ticket: personal, material o falta de registro',
  otra: 'Tickets con otro asunto',
}

type Segmento = { key: 'disponible' | CausaDisponibilidadKey; label: string; horas: number; puntos: number; ayuda: string }

function DesgloseDisponibilidadPanel({ desglose, disponibilidad }: { desglose: DesgloseDisponibilidad; disponibilidad: number }) {
  const [activo, setActivo] = useState<Segmento['key'] | null>(null)

  const segmentos: Segmento[] = [
    {
      key: 'disponible', label: 'En marcha (Disponibilidad)',
      horas: Math.max(0, desglose.horas_planificadas - desglose.horas_parada),
      puntos: disponibilidad, ayuda: 'Horas planificadas en que la máquina no estuvo parada',
    },
    ...desglose.causas.map(c => ({ key: c.causa, label: c.label, horas: c.horas, puntos: c.puntos, ayuda: CAUSA_AYUDA[c.causa] })),
  ]
  const visibles = segmentos.filter(s => s.puntos > 0)
  const mant = desglose.causas.find(c => c.causa === 'mantenimiento')
  const dm = desglose.disponibilidad_mant
  const metaMant = desglose.meta_mant
  const dmColor = dm == null ? '#94a3b8' : colorForValue(dm, metaMant)

  return (
    <div className="bg-white rounded-2xl border border-slate-100 shadow-sm p-5">
      <div className="flex items-center gap-2 mb-4">
        <Gauge size={15} className="text-slate-400" />
        <span className="text-sm font-semibold text-slate-600 uppercase tracking-wide">
          ¿Dónde se pierde la Disponibilidad?
        </span>
        <span className="ml-auto text-xs text-slate-400">
          {desglose.horas_planificadas.toFixed(1)} h planificadas = 100%
        </span>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        {/* Barra 100 % + leyenda con horas y puntos */}
        <div className="lg:col-span-2">
          <div className="flex h-9 w-full gap-[2px] bg-white" role="img"
               aria-label={visibles.map(s => `${s.label} ${s.puntos.toFixed(1)}%`).join(', ')}>
            {visibles.map((s, i) => (
              <div
                key={s.key}
                title={`${s.label}: ${s.horas.toFixed(1)} h · ${s.puntos.toFixed(1)}%`}
                onMouseEnter={() => setActivo(s.key)}
                onMouseLeave={() => setActivo(null)}
                className="flex items-center justify-center min-w-[3px] transition-opacity"
                style={{
                  flexGrow: s.puntos, flexBasis: 0,
                  backgroundColor: CAUSA_COLOR[s.key],
                  opacity: activo && activo !== s.key ? 0.35 : 1,
                  borderTopLeftRadius: i === 0 ? 4 : 0, borderBottomLeftRadius: i === 0 ? 4 : 0,
                  borderTopRightRadius: i === visibles.length - 1 ? 4 : 0,
                  borderBottomRightRadius: i === visibles.length - 1 ? 4 : 0,
                }}
              >
                {s.puntos >= 7 && (
                  <span className="text-xs font-semibold tabular-nums" style={{ color: CAUSA_TINTA[s.key] ?? '#ffffff' }}>
                    {s.puntos.toFixed(1)}%
                  </span>
                )}
              </div>
            ))}
          </div>

          <table className="w-full text-sm mt-4">
            <thead>
              <tr className="border-b border-slate-100 text-xs text-slate-500 uppercase tracking-wide">
                <th className="text-left font-semibold py-1.5">Causa</th>
                <th className="text-right font-semibold py-1.5">Horas</th>
                <th className="text-right font-semibold py-1.5">Puntos de Disponibilidad</th>
              </tr>
            </thead>
            <tbody>
              {segmentos.map(s => (
                <tr
                  key={s.key}
                  onMouseEnter={() => setActivo(s.key)}
                  onMouseLeave={() => setActivo(null)}
                  className={`border-b border-slate-50 transition-colors ${activo === s.key ? 'bg-slate-50' : ''}`}
                >
                  <td className="py-2 text-slate-700">
                    <div className="flex items-center gap-2">
                      <span className="w-3 h-3 rounded-sm flex-shrink-0" style={{ backgroundColor: CAUSA_COLOR[s.key] }} />
                      <span className={s.key === 'disponible' ? 'font-semibold' : ''}>{s.label}</span>
                    </div>
                    <p className="text-xs text-slate-400 ml-5">{s.ayuda}</p>
                  </td>
                  <td className="py-2 text-right tabular-nums text-slate-600">{s.horas.toFixed(1)}</td>
                  <td className={`py-2 text-right tabular-nums ${s.key === 'disponible' ? 'font-semibold text-slate-800' : 'text-slate-600'}`}>
                    {s.key === 'disponible' ? `${s.puntos.toFixed(1)}%` : s.puntos > 0 ? `−${s.puntos.toFixed(1)} pts` : '0 pts'}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="text-xs text-slate-400 mt-2">
            Disponibilidad = 100% − puntos perdidos por cada causa (puede diferir 0.1 por redondeo).
            Con varias máquinas, los puntos se ponderan por capacidad, igual que la Disponibilidad.
          </p>
        </div>

        {/* Disponibilidad de mantenimiento */}
        <div className="rounded-xl border border-slate-100 bg-slate-50/60 p-4 flex flex-col">
          <p className="text-xs font-semibold uppercase tracking-widest text-slate-400">Disponibilidad de mantenimiento</p>
          <div className="flex items-end gap-3 mt-1">
            <p className="text-4xl font-bold text-slate-800 leading-tight tabular-nums">
              {dm != null ? `${dm.toFixed(1)}%` : '—'}
            </p>
            {dm != null && metaMant != null && (
              <span
                className="mb-1.5 inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-xs font-medium"
                style={{ backgroundColor: `${dmColor}20`, color: dmColor }}
              >
                {dm >= metaMant ? <CheckCircle2 size={12} /> : <AlertCircle size={12} />}
                Meta {metaMant.toFixed(1)}%
              </span>
            )}
          </div>
          {dm != null ? (
            <p className="text-xs text-slate-600 mt-2 tabular-nums">
              ({desglose.horas_demanda.toFixed(1)} h − {(mant?.horas ?? 0).toFixed(1)} h de mantenimiento) ÷ {desglose.horas_demanda.toFixed(1)} h con demanda
            </p>
          ) : (
            <p className="text-xs text-slate-600 mt-2">La máquina no tuvo horas con demanda en el período.</p>
          )}
          <p className="text-xs text-slate-400 mt-3 leading-relaxed">
            Sólo cuenta los tickets de mantenimiento correctivo. Horas con demanda = planificadas − sin reporte:
            los turnos en que la máquina produjo o tuvo un ticket. Un turno sin personal ni ticket no se le cobra
            a mantenimiento, pero tampoco lo mejora — una máquina quieta no se daña.
          </p>
          <p className="text-xs text-slate-400 mt-2">La meta se ajusta en Configuración → Metas.</p>
        </div>
      </div>
    </div>
  )
}

// ── Helpers de estado ───────────────────────────────────────

const ESTADO_CFG: Record<EstadoOp | 'Todas', { label: string; color: string; bg: string; Icon: React.ElementType }> = {
  'Todas':            { label: 'Todas',           color: '#64748b', bg: 'bg-slate-100 text-slate-600',     Icon: Table2 },
  'Atrasada':         { label: 'Atrasada',         color: '#F43F5E', bg: 'bg-rose-100 text-rose-700',       Icon: AlertCircle },
  'Completada tarde': { label: 'Completada tarde', color: '#8B5CF6', bg: 'bg-violet-100 text-violet-700',   Icon: Clock },
  'En plazo':         { label: 'En plazo',         color: '#F59E0B', bg: 'bg-amber-100 text-amber-700',     Icon: TrendingUp },
  'A tiempo':         { label: 'A tiempo',         color: '#10B981', bg: 'bg-emerald-100 text-emerald-700', Icon: CheckCircle2 },
  'Completada':       { label: 'Completada',       color: '#94a3b8', bg: 'bg-slate-100 text-slate-500',     Icon: PackageCheck },
}

function estadoBadge(estado: EstadoOp) {
  const cfg = ESTADO_CFG[estado]
  const Icon = cfg.Icon
  return (
    <span className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-xs font-medium ${cfg.bg}`}>
      <Icon size={11} />
      {cfg.label}
    </span>
  )
}

// ── Componente tabla de OPs ─────────────────────────────────

interface OpsListadoProps {
  ops: OpTasaServicio[]
  isLoading: boolean
  filtro: EstadoOp | 'Todas'
  setFiltro: (f: EstadoOp | 'Todas') => void
}

function OpsListado({ ops, isLoading, filtro, setFiltro }: OpsListadoProps) {
  const filtros: (EstadoOp | 'Todas')[] = ['Todas', 'Atrasada', 'Completada tarde', 'En plazo', 'A tiempo', 'Completada']

  const visible = filtro === 'Todas' ? ops : ops.filter(o => o.estado === filtro)

  const counts: Partial<Record<EstadoOp | 'Todas', number>> = { Todas: ops.length }
  for (const op of ops) {
    counts[op.estado] = (counts[op.estado] ?? 0) + 1
  }

  const atrasadasTotal = (counts['Atrasada'] ?? 0) + (counts['Completada tarde'] ?? 0)

  return (
    <div className="bg-white rounded-2xl border border-slate-100 shadow-sm p-5">
      <div className="flex items-center justify-between flex-wrap gap-3 mb-4">
        <div className="flex items-center gap-2">
          <Table2 size={15} className="text-slate-400" />
          <span className="text-sm font-semibold text-slate-600 uppercase tracking-wide">
            Órdenes de producción del mes
          </span>
          {atrasadasTotal > 0 && (
            <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-xs font-semibold bg-rose-100 text-rose-700">
              <AlertCircle size={11} />
              {atrasadasTotal} con atraso
            </span>
          )}
        </div>
        {/* Filtros pill */}
        <div className="flex flex-wrap gap-1.5">
          {filtros.map(f => {
            const cfg = ESTADO_CFG[f]
            const count = counts[f] ?? 0
            const active = filtro === f
            return (
              <button
                key={f}
                onClick={() => setFiltro(f)}
                className={`inline-flex items-center gap-1 px-2.5 py-1 rounded-full text-xs font-medium transition-all ${
                  active ? cfg.bg : 'bg-slate-100 text-slate-500 hover:bg-slate-200'
                }`}
              >
                {f} {count > 0 && <span className="opacity-70">({count})</span>}
              </button>
            )
          })}
        </div>
      </div>

      {isLoading ? (
        <div className="py-10 flex items-center justify-center gap-2 text-slate-400 text-sm">
          <Loader2 size={16} className="animate-spin" />
          Cargando órdenes…
        </div>
      ) : visible.length === 0 ? (
        <div className="py-10 text-center text-slate-400 text-sm">
          {filtro === 'Todas' ? 'Sin órdenes comprometidas en este mes.' : `Sin órdenes con estado "${filtro}".`}
        </div>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b border-slate-100">
                <th className="text-left py-2 px-3 text-xs font-semibold text-slate-500 uppercase tracking-wide">OP</th>
                <th className="text-left py-2 px-3 text-xs font-semibold text-slate-500 uppercase tracking-wide">Item / Marca</th>
                <th className="text-left py-2 px-3 text-xs font-semibold text-slate-500 uppercase tracking-wide">Máquina</th>
                <th className="text-right py-2 px-3 text-xs font-semibold text-slate-500 uppercase tracking-wide">Compromiso</th>
                <th className="text-right py-2 px-3 text-xs font-semibold text-slate-500 uppercase tracking-wide">Completada</th>
                <th className="text-right py-2 px-3 text-xs font-semibold text-slate-500 uppercase tracking-wide">Avance</th>
                <th className="text-right py-2 px-3 text-xs font-semibold text-slate-500 uppercase tracking-wide">Atraso</th>
                <th className="text-center py-2 px-3 text-xs font-semibold text-slate-500 uppercase tracking-wide">Estado</th>
              </tr>
            </thead>
            <tbody>
              {visible.map((op, i) => (
                <tr
                  key={op.op_docto}
                  className={`border-b border-slate-50 hover:bg-slate-50 transition-colors ${i % 2 === 0 ? 'bg-white' : 'bg-slate-50/30'}`}
                >
                  <td className="py-2.5 px-3 font-mono text-xs text-slate-600">{op.op_docto}</td>
                  <td className="py-2.5 px-3 text-slate-700">
                    <div className="font-medium leading-tight">{op.item ?? '—'}</div>
                    {op.marca && <div className="text-xs text-slate-400">{op.marca}</div>}
                  </td>
                  <td className="py-2.5 px-3 text-slate-600 text-xs">
                    {op.maquina_nombre ?? <span className="italic text-slate-400">Sin registros</span>}
                  </td>
                  <td className="py-2.5 px-3 text-right text-slate-600 tabular-nums text-xs whitespace-nowrap">
                    {op.fecha_prometida}
                  </td>
                  <td className="py-2.5 px-3 text-right tabular-nums text-xs whitespace-nowrap">
                    {op.fecha_completada
                      ? <span className="text-slate-600">{op.fecha_completada}</span>
                      : <span className="text-slate-300">—</span>
                    }
                  </td>
                  <td className="py-2.5 px-3 text-right">
                    <div className="flex items-center justify-end gap-2">
                      <div className="w-14 h-1.5 rounded-full bg-slate-100 overflow-hidden">
                        <div
                          className="h-full rounded-full"
                          style={{
                            width: `${op.pct_completado}%`,
                            backgroundColor: op.pct_completado >= 100 ? '#10B981' : op.pct_completado > 0 ? '#F59E0B' : '#e2e8f0',
                          }}
                        />
                      </div>
                      <span className="text-xs tabular-nums text-slate-500 w-8 text-right">
                        {op.pct_completado.toFixed(0)}%
                      </span>
                    </div>
                  </td>
                  <td className="py-2.5 px-3 text-right tabular-nums text-xs">
                    {op.dias_atraso != null ? (
                      <span className={op.estado === 'Completada tarde' ? 'text-violet-600 font-semibold' : 'text-rose-600 font-semibold'}>
                        +{op.dias_atraso}d
                      </span>
                    ) : <span className="text-slate-300">—</span>}
                  </td>
                  <td className="py-2.5 px-3 text-center">{estadoBadge(op.estado)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <p className="text-xs text-slate-400 mt-3 italic">
        "Completada tarde" y "A tiempo" se registran desde el primer acceso al indicador.
        OPs terminadas antes de ese momento aparecen como "Completada" sin clasificación.
      </p>
    </div>
  )
}
