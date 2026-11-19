import React, { useMemo, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import {
  BarChart, Bar, LineChart, Line, XAxis, YAxis, Tooltip, ResponsiveContainer,
  ReferenceLine, CartesianGrid, Legend,
} from 'recharts'
import {
  Factory, CalendarDays, TrendingUp, Trophy, Gauge, Users, UserCog, Layers, Cpu,
  Loader2, AlertTriangle, ArrowUpRight, ArrowDownRight, ChevronUp, ChevronDown, Clock,
} from 'lucide-react'
import { fetchProduccion, type FiltroAnalitica, type PersonaProduccion, type ProduccionData } from '../../api/analitica'
import { getCentrosCostos, getMetas } from '../../api/config'
import ChartCard, { EstadoVacio, Th } from './ChartCard'
import {
  SERIE_1, EJE_TICK, REJILLA, TINTA_TENUE, TOOLTIP_STYLE, colorPorValor, fmtNum, fmtPct, fmtHoras,
} from './viz'

// Turnos: los tres primeros slots de la paleta categórica validada (pasan
// todas las parejas CVD). El color sigue al turno, nunca a su tamaño.
const COLOR_TURNO = { t1: '#2a78d6', t2: '#eb6834', t3: '#1baf7a' } as const
const NOMBRE_TURNO = { t1: 'T1 · 06–14', t2: 'T2 · 14–22', t3: 'T3 · 22–06' } as const

const MIN_TURNOS = 3   // por debajo, el Rendimiento de una persona es poco representativo

interface Props { filtro: FiltroAnalitica }

// Se guardan los EXCLUIDOS (no los elegidos): un proceso nuevo aparece incluido
// por defecto y «todos» es el conjunto vacío. Comodidad por navegador, nada más.
const CLAVE_EXCLUIDOS = 'kos_produccion_procesos_excluidos'

function leerExcluidos(): Set<number> {
  try {
    const raw = localStorage.getItem(CLAVE_EXCLUIDOS)
    const ids = raw ? JSON.parse(raw) : []
    return new Set(Array.isArray(ids) ? ids.filter((x: unknown) => typeof x === 'number') : [])
  } catch {
    return new Set()
  }
}

function guardarExcluidos(s: Set<number>) {
  try {
    localStorage.setItem(CLAVE_EXCLUIDOS, JSON.stringify([...s]))
  } catch {
    /* almacenamiento bloqueado: la selección dura sólo esta visita */
  }
}

export default function ProduccionPanel({ filtro }: Props) {
  const [excluidos, setExcluidosState] = useState<Set<number>>(leerExcluidos)
  const setExcluidos = (s: Set<number>) => {
    setExcluidosState(s)
    guardarExcluidos(s)
  }

  const { data: centros = [] } = useQuery<{ id: number; centro: string }[]>({
    queryKey: ['centros-costos'],
    queryFn: getCentrosCostos,
    staleTime: 600_000,
  })
  const { data: metas = [] } = useQuery<{ kpi: string; valor: number }[]>({
    queryKey: ['config-metas'],
    queryFn: getMetas,
    staleTime: 300_000,
  })
  const metaRend = metas.find(m => m.kpi === 'eficiencia')?.valor ?? null
  const metaCal = metas.find(m => m.kpi === 'calidad')?.valor ?? null

  const centrosOrden = useMemo(
    () => [...centros].filter(c => c.centro.trim()).sort((a, b) => a.centro.localeCompare(b.centro)),
    [centros],
  )
  // Ids que existen hoy; un excluido que ya no está en el catálogo se ignora
  const excluidosVigentes = centrosOrden.filter(c => excluidos.has(c.id)).map(c => c.id)
  const todos = excluidosVigentes.length === 0
  const ninguno = centrosOrden.length > 0 && excluidosVigentes.length === centrosOrden.length
  const seleccion = todos ? undefined : centrosOrden.filter(c => !excluidos.has(c.id)).map(c => c.id)
  const porMaquina = filtro.maquinaId != null

  const q = useQuery<ProduccionData>({
    queryKey: ['analitica', 'produccion', filtro, seleccion ?? 'todos'],
    queryFn: () => fetchProduccion(filtro, seleccion),
    staleTime: 120_000,
    enabled: !ninguno || porMaquina,
  })
  const data = q.data

  const alternar = (id: number) => {
    const s = new Set(excluidosVigentes)
    if (s.has(id)) s.delete(id)
    else s.add(id)
    setExcluidos(s)
  }
  const soloEste = (id: number | undefined) => {
    if (id == null) return
    setExcluidos(new Set(centrosOrden.filter(c => c.id !== id).map(c => c.id)))
  }
  const variosProcesos = !porMaquina && (data?.por_proceso.length ?? 0) > 1

  return (
    <div className="space-y-6">
      {/* Selector de procesos */}
      <div className="bg-white rounded-2xl border border-slate-100 shadow-sm p-4">
        <div className="flex items-center gap-3 flex-wrap mb-3">
          <Factory size={16} className="text-slate-400" />
          <span className="text-xs font-semibold uppercase tracking-wide text-slate-500">Procesos</span>
          <span className="text-xs text-slate-400">
            {porMaquina
              ? 'el filtro de máquina manda sobre los procesos'
              : todos ? 'todos' : `${centrosOrden.length - excluidosVigentes.length} de ${centrosOrden.length}`}
          </span>
          <div className="inline-flex rounded-lg border border-slate-200 overflow-hidden">
            <button
              onClick={() => setExcluidos(new Set())}
              disabled={porMaquina || todos}
              className="px-2.5 py-1 text-xs font-medium text-slate-600 hover:bg-slate-50 disabled:opacity-40"
            >
              Todos
            </button>
            <button
              onClick={() => setExcluidos(new Set(centrosOrden.map(c => c.id)))}
              disabled={porMaquina || ninguno}
              className="px-2.5 py-1 text-xs font-medium text-slate-600 hover:bg-slate-50 border-l border-slate-200 disabled:opacity-40"
            >
              Ninguno
            </button>
          </div>
          {q.isFetching && !q.isLoading && <Loader2 size={14} className="animate-spin text-slate-400 ml-auto" />}
        </div>
        <div className={`flex flex-wrap gap-2 ${porMaquina ? 'opacity-50 pointer-events-none' : ''}`}>
          {centrosOrden.map(c => {
            const marcado = !excluidos.has(c.id)
            return (
              <label
                key={c.id}
                className={`inline-flex items-center gap-2 px-3 py-1.5 rounded-lg border text-xs font-medium cursor-pointer select-none transition-colors ${
                  marcado
                    ? 'border-blue-200 bg-blue-50 text-blue-800'
                    : 'border-slate-200 bg-white text-slate-500 hover:bg-slate-50'
                }`}
              >
                <input
                  type="checkbox"
                  checked={marcado}
                  onChange={() => alternar(c.id)}
                  className="w-3.5 h-3.5 rounded border-slate-300 text-blue-600 focus:ring-blue-500"
                />
                {c.centro}
              </label>
            )
          })}
        </div>
        {variosProcesos && (
          <p className="flex items-start gap-1.5 text-xs text-amber-700 mt-3">
            <AlertTriangle size={14} className="flex-shrink-0 mt-px" />
            <span>
              El total suma procesos distintos: lo que troquela Punching se vuelve a contar cuando se forma.
              Para el volumen de un producto, deja marcados sólo sus procesos.
            </span>
          </p>
        )}
      </div>

      {ninguno && !porMaquina ? (
        <div className="bg-white rounded-2xl border border-slate-100 shadow-sm">
          <EstadoVacio mensaje="Marca al menos un proceso para ver su producción." />
        </div>
      ) : q.isLoading ? (
        <div className="flex items-center justify-center gap-2 py-16 text-slate-400 text-sm">
          <Loader2 size={18} className="animate-spin" /> Calculando producción…
        </div>
      ) : q.isError ? (
        <div className="bg-rose-50 border border-rose-200 text-rose-700 rounded-2xl p-5 text-sm">
          Error cargando la producción: {(q.error as Error)?.message ?? 'desconocido'}
        </div>
      ) : !data || data.totales.n_registros === 0 ? (
        <div className="bg-white rounded-2xl border border-slate-100 shadow-sm"><EstadoVacio /></div>
      ) : (
        <>
          <Tarjetas data={data} metaRend={metaRend} />
          <div className="grid grid-cols-1 xl:grid-cols-3 gap-6">
            <div className="xl:col-span-2"><ProduccionDiaria data={data} refrescando={q.isFetching} /></div>
            <PorTurno data={data} metaRend={metaRend} />
          </div>
          <Acumulado data={data} refrescando={q.isFetching} />
          {data.por_proceso.length > 1 && <PorProceso data={data} metaRend={metaRend} onElegir={soloEste} />}
          <PorMaquina data={data} metaRend={metaRend} metaCal={metaCal} />
          <Personas
            titulo="Análisis por operario" Icon={Users} filas={data.operarios} lider={false}
            metaRend={metaRend} metaCal={metaCal}
          />
          <Personas
            titulo="Análisis por líder de turno" Icon={UserCog} filas={data.lideres} lider
            metaRend={metaRend} metaCal={metaCal}
          />
        </>
      )}
    </div>
  )
}

// ── Tarjetas ────────────────────────────────────────────────

function Tarjeta({ titulo, Icon, valor, detalle, children }: {
  titulo: string; Icon: typeof Factory; valor: string; detalle?: React.ReactNode; children?: React.ReactNode
}) {
  return (
    <div className="bg-white rounded-2xl border border-slate-100 shadow-sm p-4">
      <div className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wide text-slate-400">
        <Icon size={14} /> {titulo}
      </div>
      <p className="text-2xl font-bold text-slate-800 mt-1 tabular-nums">{valor}</p>
      {detalle && <div className="text-xs text-slate-500 mt-1">{detalle}</div>}
      {children}
    </div>
  )
}

function Tarjetas({ data, metaRend }: { data: ProduccionData; metaRend: number | null }) {
  const t = data.totales
  const c = data.comparativo
  const mejor = t.mejor_dia ? new Date(`${t.mejor_dia}T12:00:00`) : null
  return (
    <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-5 gap-4">
      <Tarjeta
        titulo="Unidades buenas" Icon={Factory} valor={fmtNum(t.buenas)}
        detalle={c && (
          <span className="inline-flex items-center gap-1">
            {c.variacion_pct != null && (
              <span className={`inline-flex items-center font-semibold ${c.variacion_pct >= 0 ? 'text-emerald-700' : 'text-rose-700'}`}>
                {c.variacion_pct >= 0 ? <ArrowUpRight size={13} /> : <ArrowDownRight size={13} />}
                {c.variacion_pct >= 0 ? '+' : ''}{c.variacion_pct.toFixed(1)}%
              </span>
            )}
            <span>vs {c.label} ({fmtNum(c.buenas)})</span>
          </span>
        )}
      />
      <Tarjeta
        titulo="Promedio por día" Icon={CalendarDays} valor={fmtNum(t.promedio_dia)}
        detalle={`${t.dias_con_produccion} días con producción · ${fmtNum(t.n_registros)} registros`}
      />
      <Tarjeta
        titulo="Mejor día" Icon={Trophy} valor={fmtNum(t.mejor_dia_buenas)}
        detalle={mejor ? mejor.toLocaleDateString('es-CO', { weekday: 'long', day: 'numeric', month: 'long' }) : '—'}
      />
      {data.proyeccion ? (
        <Tarjeta
          titulo="Proyección al cierre" Icon={TrendingUp} valor={fmtNum(data.proyeccion.buenas)}
          detalle={`Al ritmo actual: ${fmtHoras(data.proyeccion.horas_plantilla_transcurridas)} de ${fmtHoras(data.proyeccion.horas_plantilla_periodo)} de plantilla transcurridas`}
        />
      ) : (
        <Tarjeta
          titulo="Personas" Icon={Users} valor={`${t.n_operarios} operarios`}
          detalle={`${t.n_lideres} líderes · ${t.n_maquinas} máquinas`}
        />
      )}
      <Tarjeta
        titulo="Rendimiento · Calidad" Icon={Gauge}
        valor={`${fmtPct(t.rendimiento_pct)} · ${fmtPct(t.calidad_pct)}`}
        detalle={
          <span>
            Clase B {fmtNum(t.clase_b)} · Desecho {fmtNum(t.desecho)}
            {metaRend != null && t.rendimiento_pct != null && (
              <span className="block">Meta de Rendimiento {metaRend.toFixed(0)}%</span>
            )}
          </span>
        }
      />
    </div>
  )
}

// ── Producción diaria (o mensual en acumulado) ──────────────

function ProduccionDiaria({ data, refrescando }: { data: ProduccionData; refrescando: boolean }) {
  const mensual = data.granularidad === 'mes'
  const promedio = mensual ? null : data.totales.promedio_dia
  return (
    <ChartCard
      titulo={mensual ? 'Producción mensual por turno' : 'Producción diaria por turno'}
      Icon={CalendarDays}
      meta="unidades buenas"
      refrescando={refrescando}
      nota={
        <>
          Día productivo de 06:00 a 06:00: el turno noche del viernes cuenta en el viernes. Cada registro va al
          turno que contiene su hora.{promedio != null && ' La línea punteada es el promedio de los días con producción.'}
        </>
      }
      tabla={
        <table className="w-full text-sm">
          <thead><tr className="border-b border-slate-100">
            <Th>{mensual ? 'Mes' : 'Día'}</Th><Th align="right">T1</Th><Th align="right">T2</Th><Th align="right">T3</Th>
            <Th align="right">Buenas</Th><Th align="right">Clase B</Th><Th align="right">Desecho</Th>
          </tr></thead>
          <tbody>
            {data.serie.filter(p => !p.futuro).map(p => (
              <tr key={p.clave} className="border-b border-slate-50">
                <td className="py-1.5 px-3 text-slate-700">{p.label}</td>
                <td className="py-1.5 px-3 text-right tabular-nums">{fmtNum(p.t1)}</td>
                <td className="py-1.5 px-3 text-right tabular-nums">{fmtNum(p.t2)}</td>
                <td className="py-1.5 px-3 text-right tabular-nums">{fmtNum(p.t3)}</td>
                <td className="py-1.5 px-3 text-right tabular-nums font-semibold">{fmtNum(p.buenas)}</td>
                <td className="py-1.5 px-3 text-right tabular-nums text-slate-500">{fmtNum(p.clase_b)}</td>
                <td className="py-1.5 px-3 text-right tabular-nums text-slate-500">{fmtNum(p.desecho)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      }
    >
      <ResponsiveContainer width="100%" height={300}>
        <BarChart data={data.serie} margin={{ left: 8, right: 8, top: 8 }} barCategoryGap="20%">
          <CartesianGrid vertical={false} stroke={REJILLA} />
          <XAxis dataKey="label" tick={EJE_TICK} interval="preserveStartEnd" minTickGap={8} tickLine={false} axisLine={{ stroke: '#c3c2b7' }} />
          <YAxis tick={EJE_TICK} tickFormatter={v => abreviar(v)} width={52} tickLine={false} axisLine={false} />
          <Tooltip
            cursor={{ fill: 'rgba(15,23,42,0.04)' }}
            contentStyle={TOOLTIP_STYLE}
            formatter={(v: unknown, name: unknown) => [fmtNum(v as number), NOMBRE_TURNO[name as keyof typeof NOMBRE_TURNO] ?? String(name)]}
            labelFormatter={(l, p) => {
              const punto = p?.[0]?.payload
              return punto ? `${l} — ${fmtNum(punto.buenas)} buenas` : String(l)
            }}
          />
          <Legend formatter={v => NOMBRE_TURNO[v as keyof typeof NOMBRE_TURNO] ?? v} wrapperStyle={{ fontSize: 12, color: '#52514e' }} iconType="square" />
          {promedio != null && (
            <ReferenceLine y={promedio} stroke={TINTA_TENUE} strokeDasharray="4 4"
              label={{ value: `Prom. ${abreviar(promedio)}`, position: 'insideTopRight', fontSize: 10, fill: TINTA_TENUE }} />
          )}
          <Bar dataKey="t1" stackId="t" fill={COLOR_TURNO.t1} stroke="#ffffff" strokeWidth={1} maxBarSize={28} />
          <Bar dataKey="t2" stackId="t" fill={COLOR_TURNO.t2} stroke="#ffffff" strokeWidth={1} maxBarSize={28} />
          <Bar dataKey="t3" stackId="t" fill={COLOR_TURNO.t3} stroke="#ffffff" strokeWidth={1} maxBarSize={28} radius={[4, 4, 0, 0]} />
        </BarChart>
      </ResponsiveContainer>
    </ChartCard>
  )
}

function PorTurno({ data, metaRend }: { data: ProduccionData; metaRend: number | null }) {
  const total = data.totales.buenas || 1
  return (
    <div className="bg-white rounded-2xl border border-slate-100 shadow-sm p-5">
      <div className="flex items-center gap-2 mb-4">
        <Clock size={15} className="text-slate-400" />
        <span className="text-sm font-semibold text-slate-600 uppercase tracking-wide">Por turno</span>
      </div>
      <div className="space-y-4">
        {data.por_turno.map(t => {
          const key = `t${t.turno}` as keyof typeof COLOR_TURNO
          const pct = t.buenas / total * 100
          return (
            <div key={t.turno}>
              <div className="flex items-center justify-between text-sm">
                <span className="flex items-center gap-2 font-medium text-slate-700">
                  <span className="w-3 h-3 rounded-sm" style={{ backgroundColor: COLOR_TURNO[key] }} />
                  {t.label}
                </span>
                <span className="tabular-nums text-slate-700 font-semibold">{fmtNum(t.buenas)}</span>
              </div>
              <div className="h-1.5 rounded-full bg-slate-100 mt-1.5 overflow-hidden">
                <div className="h-full rounded-full" style={{ width: `${pct}%`, backgroundColor: COLOR_TURNO[key] }} />
              </div>
              <div className="flex justify-between text-xs text-slate-500 mt-1 tabular-nums">
                <span>{pct.toFixed(1)}% · {fmtNum(t.turnos)} turnos-máquina</span>
                <span>
                  Rend. <ValorSemaforo valor={t.rendimiento_pct} meta={metaRend} /> · Cal. {fmtPct(t.calidad_pct)}
                </span>
              </div>
            </div>
          )
        })}
      </div>
      <p className="text-xs text-slate-400 mt-4 leading-relaxed">
        El Rendimiento compara lo producido con la capacidad × horas de marcha del turno, así que turnos con
        máquinas distintas sí se pueden comparar.
      </p>
    </div>
  )
}

// ── Acumulado ───────────────────────────────────────────────

function Acumulado({ data, refrescando }: { data: ProduccionData; refrescando: boolean }) {
  const mensual = data.granularidad === 'mes'
  const filas = useMemo(() => {
    const reales = data.serie.filter(p => !p.futuro)
    const ultimo = reales[reales.length - 1]
    return data.serie.map(p => ({
      label: p.label,
      actual: p.futuro ? null : p.acumulado,
      anterior: p.acumulado_anterior,
      proyeccion:
        data.proyeccion && ultimo
          ? p.clave === ultimo.clave ? ultimo.acumulado
            : p.clave === data.serie[data.serie.length - 1].clave ? data.proyeccion.buenas : null
          : null,
    }))
  }, [data])
  const etiquetaActual = `Acumulado ${data.periodo.label}`
  const etiquetaAnterior = data.comparativo ? data.comparativo.label.replace(/ al mismo corte| a la misma fecha/, '') : 'Período anterior'

  return (
    <ChartCard
      titulo={mensual ? 'Acumulado del año' : 'Acumulado del mes'}
      Icon={TrendingUp}
      meta="unidades buenas"
      refrescando={refrescando}
      nota={
        data.proyeccion
          ? 'La proyección extiende el ritmo actual por horas de plantilla (L-V 3 turnos, sábado T1): no supone fines de semana trabajados.'
          : 'La línea gris es el mismo punto del período de comparación.'
      }
      tabla={
        <table className="w-full text-sm">
          <thead><tr className="border-b border-slate-100">
            <Th>{mensual ? 'Mes' : 'Día'}</Th><Th align="right">{etiquetaActual}</Th><Th align="right">{etiquetaAnterior}</Th>
          </tr></thead>
          <tbody>
            {filas.map(f => (
              <tr key={f.label} className="border-b border-slate-50">
                <td className="py-1.5 px-3 text-slate-700">{f.label}</td>
                <td className="py-1.5 px-3 text-right tabular-nums">{fmtNum(f.actual)}</td>
                <td className="py-1.5 px-3 text-right tabular-nums text-slate-500">{fmtNum(f.anterior)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      }
    >
      <ResponsiveContainer width="100%" height={280}>
        <LineChart data={filas} margin={{ left: 8, right: 16, top: 8 }}>
          <CartesianGrid vertical={false} stroke={REJILLA} />
          <XAxis dataKey="label" tick={EJE_TICK} interval="preserveStartEnd" minTickGap={8} tickLine={false} axisLine={{ stroke: '#c3c2b7' }} />
          <YAxis tick={EJE_TICK} tickFormatter={v => abreviar(v)} width={52} tickLine={false} axisLine={false} />
          <Tooltip
            contentStyle={TOOLTIP_STYLE}
            formatter={(v: unknown, name: unknown) => [fmtNum(v as number), String(name)]}
          />
          <Legend wrapperStyle={{ fontSize: 12, color: '#52514e' }} />
          <Line type="monotone" dataKey="anterior" name={etiquetaAnterior} stroke={TINTA_TENUE}
            strokeWidth={2} strokeDasharray="4 4" dot={false} connectNulls />
          <Line type="monotone" dataKey="actual" name={etiquetaActual} stroke={SERIE_1}
            strokeWidth={2} dot={false} activeDot={{ r: 4 }} />
          {data.proyeccion && (
            <Line type="linear" dataKey="proyeccion" name="Proyección al cierre" stroke={SERIE_1}
              strokeWidth={2} strokeDasharray="2 4" dot={{ r: 3 }} connectNulls />
          )}
        </LineChart>
      </ResponsiveContainer>
    </ChartCard>
  )
}

// ── Por proceso y por máquina ───────────────────────────────

function BarraParticipacion({ pct }: { pct: number }) {
  return (
    <div className="flex items-center justify-end gap-2">
      <div className="w-20 h-1.5 rounded-full bg-slate-100 overflow-hidden">
        <div className="h-full rounded-full" style={{ width: `${Math.min(pct, 100)}%`, backgroundColor: SERIE_1 }} />
      </div>
      <span className="text-xs tabular-nums text-slate-500 w-11 text-right">{pct.toFixed(1)}%</span>
    </div>
  )
}

function PorProceso({ data, metaRend, onElegir }: {
  data: ProduccionData; metaRend: number | null; onElegir: (id: number | undefined) => void
}) {
  return (
    <div className="bg-white rounded-2xl border border-slate-100 shadow-sm p-5">
      <div className="flex items-center gap-2 mb-4">
        <Layers size={15} className="text-slate-400" />
        <span className="text-sm font-semibold text-slate-600 uppercase tracking-wide">Por proceso</span>
        <span className="text-xs text-slate-400">centro de costos · clic en una fila para ver sólo ese proceso</span>
      </div>
      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead><tr className="border-b border-slate-100">
            <Th>Proceso</Th><Th align="right">Máquinas</Th><Th align="right">Turnos-máquina</Th>
            <Th align="right">Buenas</Th><Th align="right">Participación</Th>
            <Th align="right">Calidad</Th><Th align="right">Rendimiento</Th>
          </tr></thead>
          <tbody>
            {data.por_proceso.map(p => (
              <tr key={p.centro_id ?? 'sin'} className="border-b border-slate-50 hover:bg-slate-50 cursor-pointer"
                  onClick={() => p.centro_id != null && onElegir(p.centro_id)}>
                <td className="py-2 px-3 font-medium text-slate-700">{p.nombre}</td>
                <td className="py-2 px-3 text-right tabular-nums text-slate-600">{p.maquinas}</td>
                <td className="py-2 px-3 text-right tabular-nums text-slate-600">{fmtNum(p.turnos)}</td>
                <td className="py-2 px-3 text-right tabular-nums font-semibold text-slate-800">{fmtNum(p.buenas)}</td>
                <td className="py-2 px-3"><BarraParticipacion pct={p.participacion_pct} /></td>
                <td className="py-2 px-3 text-right tabular-nums text-slate-600">{fmtPct(p.calidad_pct)}</td>
                <td className="py-2 px-3 text-right tabular-nums"><ValorSemaforo valor={p.rendimiento_pct} meta={metaRend} /></td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )
}

function PorMaquina({ data, metaRend, metaCal }: { data: ProduccionData; metaRend: number | null; metaCal: number | null }) {
  return (
    <TablaOrdenable
      titulo="Por máquina" Icon={Cpu}
      sub={`${data.por_maquina.length} máquinas`}
      filas={data.por_maquina}
      clave={m => m.maquina_id}
      ordenInicial="buenas"
      nota="Rendimiento = el de la pestaña Rendimiento (capacidad nominal OEE × horas de marcha). «—» = máquina sin capacidad configurada."
      columnas={[
        { key: 'nombre', label: 'Máquina', sort: m => m.nombre, render: m => <span className="font-medium text-slate-700">{m.nombre}</span> },
        { key: 'dias', label: 'Días', align: 'right', sort: m => m.dias, render: m => m.dias },
        { key: 'turnos', label: 'Turnos', align: 'right', sort: m => m.turnos, render: m => m.turnos },
        { key: 'buenas', label: 'Buenas', align: 'right', sort: m => m.buenas, render: m => <strong className="text-slate-800">{fmtNum(m.buenas)}</strong> },
        { key: 'bpt', label: 'Buenas/turno', align: 'right', sort: m => m.buenas_por_turno ?? -1, render: m => fmtNum(m.buenas_por_turno) },
        { key: 'part', label: 'Participación', align: 'right', sort: m => m.participacion_pct, render: m => <BarraParticipacion pct={m.participacion_pct} /> },
        { key: 'claseb', label: 'Clase B', align: 'right', sort: m => m.clase_b, render: m => fmtNum(m.clase_b) },
        { key: 'desecho', label: 'Desecho', align: 'right', sort: m => m.desecho, render: m => fmtNum(m.desecho) },
        { key: 'cal', label: 'Calidad', align: 'right', sort: m => m.calidad_pct ?? -1, render: m => <ValorSemaforo valor={m.calidad_pct} meta={metaCal} /> },
        { key: 'rend', label: 'Rendimiento', align: 'right', sort: m => m.rendimiento_pct ?? -1, render: m => <ValorSemaforo valor={m.rendimiento_pct} meta={metaRend} /> },
      ]}
    />
  )
}

// ── Personas ────────────────────────────────────────────────

function Personas({ titulo, Icon, filas, lider, metaRend, metaCal }: {
  titulo: string; Icon: typeof Users; filas: PersonaProduccion[]; lider: boolean
  metaRend: number | null; metaCal: number | null
}) {
  const conRend = filas.filter(f => f.rendimiento_pct != null && f.turnos >= MIN_TURNOS)
  const mediana = (() => {
    const v = conRend.map(f => f.rendimiento_pct as number).sort((a, b) => a - b)
    if (!v.length) return null
    const m = Math.floor(v.length / 2)
    return v.length % 2 ? v[m] : (v[m - 1] + v[m]) / 2
  })()
  return (
    <TablaOrdenable
      titulo={titulo} Icon={Icon}
      sub={`${filas.length} ${lider ? 'líderes' : 'operarios'}${mediana != null ? ` · mediana de Rendimiento ${mediana.toFixed(1)}%` : ''}`}
      filas={filas}
      clave={f => f.persona_id}
      ordenInicial="buenas"
      atenuar={f => f.turnos < MIN_TURNOS}
      nota={
        <>
          {lider
            ? 'Cada registro trae su líder de turno: el líder responde por todas las máquinas que reportaron en sus turnos. '
            : 'Un operario que atiende varias máquinas a la vez carga con las horas de todas. '}
          Rendimiento = producción ÷ (capacidad × horas de marcha de los turnos-máquina en que reportó; si reportaron
          varias personas en el mismo turno-máquina, las horas se reparten según lo que reportó cada una). Así se pueden
          comparar personas en máquinas de capacidades distintas; las unidades no. «—» = sólo trabajó en máquinas sin
          capacidad configurada (p. ej. Punching). Filas atenuadas: menos de {MIN_TURNOS} turnos, base poco representativa.
          Un Rendimiento &gt; 100 % suele indicar que la máquina aún usa la capacidad estándar y no la nominal.
        </>
      }
      columnas={[
        { key: 'nombre', label: lider ? 'Líder' : 'Operario', sort: f => f.nombre, render: f => <span className="font-medium text-slate-700">{f.nombre}</span> },
        { key: 'turnos', label: 'Turnos', align: 'right', sort: f => f.turnos, render: f => f.turnos },
        ...(lider ? [{ key: 'operarios', label: 'Operarios', align: 'right' as const, sort: (f: PersonaProduccion) => f.operarios ?? 0, render: (f: PersonaProduccion) => f.operarios ?? '—' }] : []),
        { key: 'mpt', label: 'Máq./turno', align: 'right', sort: f => f.maquinas_por_turno, render: f => f.maquinas_por_turno.toFixed(1) },
        { key: 'buenas', label: 'Buenas', align: 'right', sort: f => f.buenas, render: f => <strong className="text-slate-800">{fmtNum(f.buenas)}</strong> },
        { key: 'bpt', label: 'Buenas/turno', align: 'right', sort: f => f.buenas_por_turno, render: f => fmtNum(f.buenas_por_turno) },
        { key: 'desecho', label: 'Desecho', align: 'right', sort: f => f.desecho, render: f => fmtNum(f.desecho) },
        { key: 'cal', label: 'Calidad', align: 'right', sort: f => f.calidad_pct ?? -1, render: f => <ValorSemaforo valor={f.calidad_pct} meta={metaCal} /> },
        { key: 'marcha', label: 'Hrs marcha', align: 'right', sort: f => f.horas_marcha, render: f => f.horas_marcha.toFixed(1) },
        { key: 'rend', label: 'Rendimiento', align: 'right', sort: f => f.rendimiento_pct ?? -1, render: f => <ValorSemaforo valor={f.rendimiento_pct} meta={metaRend} /> },
      ]}
    />
  )
}

// ── Piezas comunes ──────────────────────────────────────────

/** Valor con color de semáforo. El número siempre va escrito: el color refuerza, no informa. */
function ValorSemaforo({ valor, meta }: { valor: number | null | undefined; meta: number | null }) {
  if (valor == null) return <span className="text-slate-400">—</span>
  return <span className="font-semibold tabular-nums" style={{ color: colorPorValor(valor, meta) }}>{valor.toFixed(1)}%</span>
}

type Columna<T> = {
  key: string
  label: string
  align?: 'left' | 'right'
  sort: (f: T) => number | string
  render: (f: T) => React.ReactNode
}

function TablaOrdenable<T>({ titulo, Icon, sub, filas, columnas, clave, ordenInicial, nota, atenuar }: {
  titulo: string; Icon: typeof Users; sub?: string; filas: T[]; columnas: Columna<T>[]
  clave: (f: T) => number | string; ordenInicial: string; nota?: React.ReactNode; atenuar?: (f: T) => boolean
}) {
  const [orden, setOrden] = useState<{ key: string; desc: boolean }>({ key: ordenInicial, desc: true })
  const col = columnas.find(c => c.key === orden.key) ?? columnas[0]
  const ordenadas = useMemo(() => {
    const out = [...filas].sort((a, b) => {
      const va = col.sort(a), vb = col.sort(b)
      const cmp = typeof va === 'string' ? va.localeCompare(vb as string) : (va as number) - (vb as number)
      return orden.desc ? -cmp : cmp
    })
    return out
  }, [filas, col, orden.desc])

  return (
    <div className="bg-white rounded-2xl border border-slate-100 shadow-sm p-5">
      <div className="flex items-center gap-2 mb-4 flex-wrap">
        <Icon size={15} className="text-slate-400" />
        <span className="text-sm font-semibold text-slate-600 uppercase tracking-wide">{titulo}</span>
        {sub && <span className="text-xs text-slate-400">{sub}</span>}
      </div>
      {filas.length === 0 ? <EstadoVacio /> : (
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b border-slate-100">
                {columnas.map(c => (
                  <th key={c.key}
                      className={`py-2 px-3 text-xs font-semibold text-slate-500 uppercase tracking-wide whitespace-nowrap ${c.align === 'right' ? 'text-right' : 'text-left'}`}>
                    <button
                      onClick={() => setOrden(o => ({ key: c.key, desc: o.key === c.key ? !o.desc : c.key !== 'nombre' }))}
                      className="inline-flex items-center gap-0.5 hover:text-slate-800 uppercase"
                      aria-label={`Ordenar por ${c.label}`}
                    >
                      {c.label}
                      {orden.key === c.key && (orden.desc ? <ChevronDown size={12} /> : <ChevronUp size={12} />)}
                    </button>
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {ordenadas.map((f, i) => (
                <tr key={clave(f)}
                    className={`border-b border-slate-50 hover:bg-slate-50 ${atenuar?.(f) ? 'opacity-50' : ''} ${i % 2 ? 'bg-slate-50/30' : ''}`}>
                  {columnas.map(c => (
                    <td key={c.key} className={`py-2 px-3 tabular-nums text-slate-600 whitespace-nowrap ${c.align === 'right' ? 'text-right' : ''}`}>
                      {c.render(f)}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {nota && <p className="text-xs text-slate-400 mt-3 leading-relaxed">{nota}</p>}
    </div>
  )
}

function abreviar(v: number): string {
  const a = Math.abs(v)
  if (a >= 1_000_000) return `${(v / 1_000_000).toLocaleString('es-CO', { maximumFractionDigits: 1 })} M`
  if (a >= 1_000) return `${(v / 1_000).toLocaleString('es-CO', { maximumFractionDigits: 0 })} k`
  return v.toLocaleString('es-CO')
}
