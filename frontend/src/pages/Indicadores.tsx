/**
 * Indicadores de planta: OEE (con Disponibilidad, Eficiencia y Calidad),
 * Capacidad, Producción y OTIF. Filtros comunes: mensual / acumulado, mes, ruta
 * y máquina (Capacidad tiene los suyos).
 */
import { useMemo, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import {
  Activity, BarChart3, Gauge, Layers, Loader2, Package, ShieldCheck, Target, Zap,
  type LucideIcon,
} from 'lucide-react'
import { fetchIndicador, type KpiKey } from '../api/indicadores'
import type { FiltroAnalitica } from '../api/analitica'
import { getMaquinas, getRutasSiesa } from '../api/config'
import CapacidadesPanel from '../components/CapacidadesPanel'
import VistaKpi from '../components/indicadores/VistaKpi'
import VistaProduccion from '../components/indicadores/VistaProduccion'
import { INFO_KPI, KPIS_OEE } from '../components/indicadores/kpis'
import { colorPorValor } from '../components/analitica/viz'

type Tab = 'oee' | 'capacidad' | 'produccion' | 'otif'

const TABS: { key: Tab; label: string; Icon: LucideIcon }[] = [
  { key: 'oee', label: 'OEE', Icon: Activity },
  { key: 'capacidad', label: 'Capacidad', Icon: Layers },
  { key: 'produccion', label: 'Producción', Icon: Package },
  { key: 'otif', label: 'OTIF', Icon: Target },
]

const ESTILO_KPI: Record<KpiKey, { Icon: LucideIcon; accent: string }> = {
  oee: { Icon: Activity, accent: 'text-indigo-600 bg-indigo-100' },
  disponibilidad: { Icon: Gauge, accent: 'text-teal-600 bg-teal-100' },
  eficiencia: { Icon: Zap, accent: 'text-orange-600 bg-orange-100' },
  calidad: { Icon: ShieldCheck, accent: 'text-cyan-600 bg-cyan-100' },
  tasa_servicio: { Icon: Target, accent: 'text-violet-600 bg-violet-100' },
}

interface MaquinaOpt { id: number; nombre: string; rutas_siesa_id: number | null }
interface RutaOpt { id: number; nombre_ruta: string }

function mesActual(): string {
  const d = new Date()
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}`
}

/** Sub-pestaña del OEE con el valor del período (comparte la consulta con su vista). */
function SubTabOee({ kpi, activo, filtro, onClick }: {
  kpi: KpiKey
  activo: boolean
  filtro: FiltroAnalitica
  onClick: () => void
}) {
  const q = useQuery({
    queryKey: ['indicador', kpi, filtro.mes, filtro.maquinaId, filtro.rutaId, filtro.ytd],
    queryFn: () => fetchIndicador(kpi, filtro.mes, filtro.maquinaId, filtro.ytd, filtro.rutaId),
    staleTime: 300_000,
  })
  const { Icon } = ESTILO_KPI[kpi]
  const v = q.data?.valor_periodo
  return (
    <button
      type="button"
      onClick={onClick}
      aria-pressed={activo}
      className={`flex items-center gap-3 px-4 py-2.5 rounded-xl border text-left transition-all ${
        activo ? 'border-blue-600 bg-blue-50 shadow-sm' : 'border-slate-200 bg-white hover:bg-slate-50'
      }`}
    >
      <Icon size={18} className={activo ? 'text-blue-600' : 'text-slate-400'} />
      <span>
        <span className={`block text-xs font-semibold uppercase tracking-wide ${activo ? 'text-blue-700' : 'text-slate-500'}`}>
          {INFO_KPI[kpi].label}
        </span>
        <span className="flex items-center gap-1.5 text-lg font-bold text-slate-800 tabular-nums leading-tight">
          {q.isLoading ? <Loader2 size={14} className="animate-spin text-slate-400" /> : v != null ? (
            <>
              <span className="w-2 h-2 rounded-full" style={{ backgroundColor: colorPorValor(v, q.data?.meta) }} />
              {v}%
            </>
          ) : '—'}
        </span>
      </span>
    </button>
  )
}

export default function Indicadores() {
  const [tab, setTab] = useState<Tab>('oee')
  const [kpiOee, setKpiOee] = useState<KpiKey>('oee')
  const [mes, setMes] = useState<string>(mesActual())
  const [maquinaId, setMaquinaId] = useState<number | undefined>(undefined)
  const [rutaId, setRutaId] = useState<number | undefined>(undefined)
  const [ytd, setYtd] = useState(false)

  const conFiltros = tab !== 'capacidad'
  const filtro: FiltroAnalitica = useMemo(() => ({ mes, ytd, maquinaId, rutaId }), [mes, ytd, maquinaId, rutaId])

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
  const maquinasFiltradas = rutaId ? maquinas.filter(m => m.rutas_siesa_id === rutaId) : maquinas

  return (
    <div className="min-h-screen bg-slate-50">
      {/* Encabezado y filtros */}
      <div className="bg-gradient-to-br from-slate-800 via-blue-900 to-blue-800 px-6 pt-6 pb-10">
        <div className="flex items-start justify-between flex-wrap gap-4">
          <div>
            <div className="flex items-center gap-2 mb-1">
              <BarChart3 size={20} className="text-blue-300" />
              <span className="text-blue-300 text-sm font-medium uppercase tracking-widest">Análisis</span>
            </div>
            <h1 className="text-3xl font-bold text-white">Indicadores de Planta</h1>
            <p className="text-blue-200 text-sm mt-1">
              OEE, Capacidad, Producción y OTIF — vista mensual, acumulada y por máquina
            </p>
          </div>
          {conFiltros && (
            <div className="flex items-center gap-3 flex-wrap">
              <div className="inline-flex rounded-xl border border-white/20 overflow-hidden bg-white/5 backdrop-blur-sm">
                <button
                  type="button"
                  onClick={() => setYtd(false)}
                  className={`px-3 py-2 text-sm font-medium transition-all ${!ytd ? 'bg-white text-slate-800' : 'text-white hover:bg-white/10'}`}
                >
                  Mensual
                </button>
                <button
                  type="button"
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

      <div className="px-6 -mt-5 pb-10 space-y-6">
        {/* Pestañas */}
        <div className="bg-white rounded-2xl border border-slate-100 shadow-sm p-2 flex gap-2 flex-wrap">
          {TABS.map(t => {
            const activo = t.key === tab
            return (
              <button
                key={t.key}
                type="button"
                onClick={() => setTab(t.key)}
                aria-pressed={activo}
                className={`flex items-center gap-2 px-4 py-2.5 rounded-xl text-sm font-medium transition-all ${
                  activo ? 'bg-blue-600 text-white shadow-sm' : 'text-slate-600 hover:bg-slate-100'
                }`}
              >
                <t.Icon size={16} />
                {t.label}
              </button>
            )
          })}
        </div>

        {tab === 'oee' && (
          <>
            <div className="flex gap-2 flex-wrap">
              {KPIS_OEE.map(k => (
                <SubTabOee key={k} kpi={k} activo={k === kpiOee} filtro={filtro} onClick={() => setKpiOee(k)} />
              ))}
            </div>
            <VistaKpi key={kpiOee} kpi={kpiOee} filtro={filtro} {...ESTILO_KPI[kpiOee]} />
          </>
        )}

        {tab === 'capacidad' && <CapacidadesPanel cursorInicial={new Date()} />}

        {tab === 'produccion' && <VistaProduccion filtro={filtro} />}

        {tab === 'otif' && <VistaKpi kpi="tasa_servicio" filtro={filtro} {...ESTILO_KPI.tasa_servicio} />}
      </div>
    </div>
  )
}
