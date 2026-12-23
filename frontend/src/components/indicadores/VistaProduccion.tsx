/**
 * Producción: tendencia mensual, totales del período y tablas por máquina,
 * operario, líder de turno, turno y ruta. Cada fila se despliega por otra
 * dimensión (una máquina por día, un operario por máquina…). Se puede acotar
 * a varias máquinas para comparar operarios en ellas; los operarios llevan su
 * eficiencia (por turnos y máquinas atendidos).
 */
import { Fragment, useMemo, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import {
  Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis,
} from 'recharts'
import { Factory, Package, TrendingUp } from 'lucide-react'
import {
  fetchProduccionTabla, fetchProduccionTendencia,
  type DimensionProduccion, type FiltroAnalitica, type FilaProduccion, type GrupoProduccion,
  type OpcionesProduccion,
} from '../../api/analitica'
import ChartCard, { EstadoVacio, Th } from '../analitica/ChartCard'
import { EJE_TICK, REJILLA, SERIE_1, TOOLTIP_STYLE, fmtNum } from '../analitica/viz'
import { Cargando, Flecha, Segmentado } from './piezas'
import SelectorMaquinas, { type OpcionMaquina } from './SelectorMaquinas'

const DIM_LABEL: Record<DimensionProduccion, string> = {
  maquina: 'Máquina', operario: 'Operario', lider: 'Líder de turno', turno: 'Turno',
  ruta: 'Ruta', dia: 'Día', semana: 'Semana', mes: 'Mes',
}
const DIMENSIONES: DimensionProduccion[] = ['maquina', 'operario', 'lider', 'turno', 'ruta']
const DESGLOSE_DEFECTO: Partial<Record<DimensionProduccion, DimensionProduccion>> = {
  maquina: 'dia', operario: 'maquina', lider: 'operario', turno: 'maquina', ruta: 'maquina',
}

type Grupo = 'todo' | GrupoProduccion
const grupoParam = (g: Grupo): GrupoProduccion | undefined => (g === 'todo' ? undefined : g)

const compacto = new Intl.NumberFormat('es-CO', { notation: 'compact', maximumFractionDigits: 1 })
const pct = (v: number | null | undefined) => (v == null ? '—' : `${v.toFixed(1)}%`)

function Tile({ label, valor, sub }: { label: string; valor: string; sub?: string }) {
  return (
    <div className="px-4 py-3 rounded-xl bg-slate-50 border border-slate-100 min-w-0">
      <p className="text-xs text-slate-400 uppercase tracking-wide truncate">{label}</p>
      <p className="text-lg font-bold text-slate-800 leading-tight tabular-nums">{valor}</p>
      {sub && <p className="text-xs text-slate-400 truncate" title={sub}>{sub}</p>}
    </div>
  )
}

/** Qué columnas opcionales lleva una tabla de producción. */
interface Columnas { maquinas: boolean; eficiencia: boolean }
const nColumnas = (c: Columnas) => 7 + (c.maquinas ? 1 : 0) + (c.eficiencia ? 1 : 0)

/** Celdas numéricas de una fila de producción (comparten la tabla principal y el desglose). */
function CeldasProduccion({ f, cols }: { f: FilaProduccion; cols: Columnas }) {
  const td = 'py-2 px-3 text-right tabular-nums text-slate-600 whitespace-nowrap'
  return (
    <>
      <td className={`${td} font-semibold text-slate-800`}>{fmtNum(f.buena)}</td>
      <td className={td}>{fmtNum(f.clase_b)}</td>
      <td className={td}>{fmtNum(f.desecho)}</td>
      <td className={td}>{pct(f.pct_calidad)}</td>
      {cols.eficiencia && (
        <td
          className={`${td} font-semibold text-slate-800`}
          title={f.eficiencia == null
            ? 'Sin máquinas con capacidad configurada'
            : `${fmtNum(f.produccion_real)} und de ${fmtNum(f.produccion_teorica)} teóricas · ${fmtNum(f.horas_maquina)} h-máquina`}
        >
          {pct(f.eficiencia)}
        </td>
      )}
      <td className={td}>{fmtNum(f.turnos)}</td>
      <td className={td}>{fmtNum(f.prom_turno)}</td>
      {cols.maquinas && <td className={td}>{fmtNum(f.maquinas)}</td>}
      <td className="py-2 px-3">
        <div className="flex items-center justify-end gap-2">
          <div className="w-16 h-1.5 rounded-full bg-slate-100 overflow-hidden">
            <div className="h-full rounded-full" style={{ width: `${Math.min(f.pct_participacion, 100)}%`, backgroundColor: SERIE_1 }} />
          </div>
          <span className="text-xs tabular-nums text-slate-500 w-11 text-right">{f.pct_participacion.toFixed(1)}%</span>
        </div>
      </td>
    </>
  )
}

function Encabezados({ cols }: { cols: Columnas }) {
  return (
    <>
      <Th align="right">Buenas</Th>
      <Th align="right">Clase B</Th>
      <Th align="right">Desecho</Th>
      <Th align="right">Calidad</Th>
      {cols.eficiencia && <Th align="right">Eficiencia</Th>}
      <Th align="right">Turnos</Th>
      <Th align="right">Prom./turno</Th>
      {cols.maquinas && <Th align="right">Máquinas</Th>}
      <Th align="right">Participación</Th>
    </>
  )
}

function Desglose({ dim, clave, filtro, opts, selKey }: {
  dim: DimensionProduccion
  clave: string
  filtro: FiltroAnalitica
  opts: OpcionesProduccion
  selKey: string
}) {
  const opciones = (filtro.ytd
    ? ['mes', 'semana', 'maquina', 'operario', 'lider', 'turno']
    : ['dia', 'semana', 'maquina', 'operario', 'lider', 'turno']
  ).filter(k => k !== dim) as DimensionProduccion[]
  const defecto = DESGLOSE_DEFECTO[dim] === 'dia' && filtro.ytd ? 'mes' : DESGLOSE_DEFECTO[dim] ?? opciones[0]
  const [por, setPor] = useState<DimensionProduccion>(defecto)

  const q = useQuery({
    queryKey: ['produccion', 'desglose', dim, clave, por, filtro.mes, filtro.ytd, filtro.maquinaId, filtro.rutaId, opts.grupo, selKey],
    queryFn: () => fetchProduccionTabla(filtro, por, opts, { dimension: dim, clave }),
    staleTime: 300_000,
  })
  // La eficiencia es del operario: va cuando se despliega un operario o se abre por operario.
  const cols: Columnas = { maquinas: por !== 'maquina', eficiencia: dim === 'operario' || por === 'operario' }

  return (
    <div className="bg-slate-50/70 border border-slate-100 rounded-xl p-3 my-1">
      <div className="flex items-center gap-2 mb-2 flex-wrap">
        <span className="text-xs font-semibold text-slate-500 uppercase tracking-wide">Desglose por</span>
        <Segmentado
          valor={por}
          opciones={opciones.map(k => ({ key: k, label: DIM_LABEL[k] }))}
          onChange={setPor}
          tamano="xs"
        />
      </div>
      {q.isLoading ? <Cargando label="Calculando desglose…" />
        : !q.data || q.data.filas.length === 0 ? <EstadoVacio mensaje="Sin producción." />
        : (
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b border-slate-200">
                  <Th>{DIM_LABEL[por]}</Th>
                  <Encabezados cols={cols} />
                </tr>
              </thead>
              <tbody>
                {q.data.filas.map(f => (
                  <tr key={f.clave} className="border-b border-slate-100 last:border-0">
                    <td className="py-2 px-3 text-slate-600 whitespace-nowrap">{f.etiqueta}</td>
                    <CeldasProduccion f={f} cols={cols} />
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
    </div>
  )
}

function TendenciaProduccion({ puntos }: { puntos: FilaProduccion[] }) {
  if (puntos.every(p => p.buena === 0)) return <EstadoVacio mensaje="Sin producción en estos meses." />
  return (
    <ResponsiveContainer width="100%" height={280}>
      <BarChart data={puntos} margin={{ left: 0, right: 12, top: 8, bottom: 0 }}>
        <CartesianGrid stroke={REJILLA} vertical={false} />
        <XAxis dataKey="etiqueta" tick={EJE_TICK} tickLine={false} axisLine={{ stroke: REJILLA }} />
        <YAxis tickFormatter={v => compacto.format(v as number)} tick={EJE_TICK} tickLine={false} axisLine={false} width={52} />
        <Tooltip
          contentStyle={TOOLTIP_STYLE}
          cursor={{ fill: 'rgba(148,163,184,0.12)' }}
          content={({ active, payload }) => {
            const p = active && payload?.[0]?.payload as FilaProduccion | undefined
            if (!p) return null
            return (
              <div style={TOOLTIP_STYLE} className="bg-white px-3 py-2">
                <p className="font-semibold text-slate-700 mb-1">{p.etiqueta}</p>
                <p className="text-slate-600">Buenas: <strong>{fmtNum(p.buena)}</strong></p>
                <p className="text-slate-500">Clase B: {fmtNum(p.clase_b)} · Desecho: {fmtNum(p.desecho)}</p>
                <p className="text-slate-500">Calidad: {pct(p.pct_calidad)} · {fmtNum(p.turnos)} turnos</p>
              </div>
            )
          }}
        />
        <Bar dataKey="buena" name="Buenas" fill={SERIE_1} radius={[4, 4, 0, 0]} maxBarSize={38} />
      </BarChart>
    </ResponsiveContainer>
  )
}

function TablaTendenciaProduccion({ puntos }: { puntos: FilaProduccion[] }) {
  const td = 'py-2 px-3 text-right tabular-nums text-slate-600'
  return (
    <table className="w-full text-sm">
      <thead>
        <tr className="border-b border-slate-100">
          <Th>Mes</Th>
          <Th align="right">Buenas</Th>
          <Th align="right">Clase B</Th>
          <Th align="right">Desecho</Th>
          <Th align="right">Total</Th>
          <Th align="right">Calidad</Th>
          <Th align="right">Turnos</Th>
          <Th align="right">Prom./turno</Th>
        </tr>
      </thead>
      <tbody>
        {puntos.map(p => (
          <tr key={p.clave} className="border-b border-slate-50">
            <td className="py-2 px-3 text-slate-700">{p.etiqueta}</td>
            <td className={`${td} font-semibold text-slate-800`}>{fmtNum(p.buena)}</td>
            <td className={td}>{fmtNum(p.clase_b)}</td>
            <td className={td}>{fmtNum(p.desecho)}</td>
            <td className={td}>{fmtNum(p.total)}</td>
            <td className={td}>{pct(p.pct_calidad)}</td>
            <td className={td}>{fmtNum(p.turnos)}</td>
            <td className={td}>{fmtNum(p.prom_turno)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}

type Orden = 'buenas' | 'eficiencia'

export default function VistaProduccion({ filtro }: { filtro: FiltroAnalitica }) {
  const [grupo, setGrupo] = useState<Grupo>('todo')
  const [dim, setDim] = useState<DimensionProduccion>('maquina')
  const [orden, setOrden] = useState<Orden>('buenas')
  const [abiertas, setAbiertas] = useState<Set<string>>(new Set())

  // Máquinas elegidas. Valen mientras no cambien la ruta, la máquina del filtro
  // general o el grupo (la "firma"); si cambian, se vuelve a todas.
  const firma = `${filtro.rutaId ?? ''}|${filtro.maquinaId ?? ''}|${grupo}`
  const [sel, setSel] = useState<{ firma: string; maquinas: OpcionMaquina[] }>({ firma: '', maquinas: [] })
  const elegidas = sel.firma === firma ? sel.maquinas : []
  const ids = elegidas.map(m => m.id).sort((a, b) => a - b)
  const selKey = ids.join(',')
  const opts: OpcionesProduccion = { grupo: grupoParam(grupo), maquinas: ids }

  const tend = useQuery({
    queryKey: ['produccion', 'tendencia', filtro.mes, filtro.maquinaId, filtro.rutaId, grupo, selKey],
    queryFn: () => fetchProduccionTendencia(filtro, opts),
    staleTime: 300_000,
  })
  const tabla = useQuery({
    queryKey: ['produccion', 'tabla', dim, filtro.mes, filtro.ytd, filtro.maquinaId, filtro.rutaId, grupo, selKey],
    queryFn: () => fetchProduccionTabla(filtro, dim, opts),
    staleTime: 300_000,
  })
  // Opciones del selector: máquinas con producción en el período (misma consulta
  // que la tabla por máquina sin selección, así que suele salir de la caché).
  const catalogo = useQuery({
    queryKey: ['produccion', 'tabla', 'maquina', filtro.mes, filtro.ytd, filtro.maquinaId, filtro.rutaId, grupo, ''],
    queryFn: () => fetchProduccionTabla(filtro, 'maquina', { grupo: grupoParam(grupo) }),
    staleTime: 300_000,
    enabled: filtro.maquinaId == null,
  })
  const opcionesMaquina = useMemo<OpcionMaquina[]>(
    () => (catalogo.data?.filas ?? []).map(f => ({
      id: Number(f.clave), nombre: f.etiqueta, detalle: `${compacto.format(f.buena)} buenas`,
    })),
    [catalogo.data],
  )

  const elegir = (maquinas: OpcionMaquina[]) => { setSel({ firma, maquinas }); setAbiertas(new Set()) }
  const cambiarDim = (d: DimensionProduccion) => { setDim(d); setAbiertas(new Set()) }
  const toggle = (k: string) => setAbiertas(prev => {
    const s = new Set(prev)
    if (s.has(k)) s.delete(k)
    else s.add(k)
    return s
  })

  const t = tabla.data?.totales
  const cols: Columnas = { maquinas: dim !== 'maquina', eficiencia: dim === 'operario' }
  const filas = useMemo(() => {
    const base = tabla.data?.filas ?? []
    if (!cols.eficiencia || orden === 'buenas') return base
    return [...base].sort((a, b) => (b.eficiencia ?? -1) - (a.eficiencia ?? -1))
  }, [tabla.data, cols.eficiencia, orden])
  const puntos = tend.data?.puntos ?? []

  return (
    <div className="space-y-6">
      <div className="rounded-2xl shadow-sm p-5 bg-white border border-slate-100">
        <div className="flex items-center gap-3 flex-wrap mb-4">
          <div className="w-11 h-11 rounded-xl flex items-center justify-center text-blue-600 bg-blue-100">
            <Package size={22} />
          </div>
          <div className="flex-1 min-w-[12rem]">
            <p className="text-xs font-semibold uppercase tracking-widest text-slate-400">
              Producción · {tabla.data?.periodo.label ?? '—'}
            </p>
            <p className="text-xs text-slate-500">
              Unidades reportadas en el registro de producción. Turno por la hora del registro: T1 06–14, T2 14–22, T3 22–06.
            </p>
          </div>
          <Segmentado
            valor={grupo}
            opciones={[
              { key: 'todo', label: 'Todo' },
              { key: 'terminado', label: 'Producto terminado' },
              { key: 'semiproceso', label: 'Semiproceso' },
            ]}
            onChange={g => { setGrupo(g); setAbiertas(new Set()) }}
          />
          {filtro.maquinaId == null && (
            <SelectorMaquinas
              opciones={opcionesMaquina}
              seleccion={elegidas}
              onChange={elegir}
              cargando={catalogo.isLoading}
            />
          )}
        </div>
        {elegidas.length > 0 && (
          <p className="text-xs text-blue-700 bg-blue-50 border border-blue-100 rounded-lg px-3 py-1.5 mb-3">
            Solo {elegidas.length === 1 ? 'la máquina' : `las ${elegidas.length} máquinas`}: {elegidas.map(m => m.nombre).join(', ')}.
            Los totales, la tendencia y las tablas cuentan solo su producción.
          </p>
        )}
        {tabla.isLoading || !t ? <Cargando label="Sumando producción…" /> : (
          <div className="grid gap-3 grid-cols-2 md:grid-cols-3 xl:grid-cols-6">
            <Tile label="Buenas" valor={fmtNum(t.buena)} sub={`${fmtNum(t.total)} en total`} />
            <Tile label="Clase B" valor={fmtNum(t.clase_b)} sub={t.total ? `${(t.clase_b / t.total * 100).toFixed(1)}% del total` : undefined} />
            <Tile label="Desecho" valor={fmtNum(t.desecho)} sub={t.total ? `${(t.desecho / t.total * 100).toFixed(1)}% del total` : undefined} />
            <Tile label="Calidad" valor={pct(t.pct_calidad)} sub="buenas / total" />
            <Tile label="Máquinas" valor={fmtNum(t.maquinas)} sub={`${fmtNum(t.dias)} días con producción`} />
            <Tile label="Registros" valor={fmtNum(t.registros)} sub={`${fmtNum(t.turnos)} turnos con producción`} />
          </div>
        )}
        {grupo === 'todo' && (
          <p className="text-[11px] text-slate-400 mt-3">
            "Todo" suma unidades de semiproceso (impresión, troquelado) y de producto terminado; para comparar
            volúmenes de producto usa "Producto terminado".
          </p>
        )}
      </div>

      <ChartCard
        titulo="Tendencia mensual · producción buena"
        Icon={TrendingUp}
        meta="últimos 12 meses"
        refrescando={tend.isFetching && !tend.isLoading}
        tabla={puntos.length > 0 && <TablaTendenciaProduccion puntos={puntos} />}
        nota="Unidades buenas por mes. En el tooltip y en la vista de tabla están la clase B, el desecho, la calidad y los turnos."
      >
        {tend.isLoading ? <Cargando label="Construyendo tendencia…" /> : <TendenciaProduccion puntos={puntos} />}
      </ChartCard>

      <ChartCard
        titulo={`Producción por ${DIM_LABEL[dim].toLowerCase()} · ${tabla.data?.periodo.label ?? '—'}`}
        Icon={Factory}
        meta={tabla.data ? `${tabla.data.filas.length} filas` : undefined}
        refrescando={tabla.isFetching && !tabla.isLoading}
        controles={
          <div className="flex items-center gap-2 flex-wrap">
            {cols.eficiencia && (
              <Segmentado
                valor={orden}
                opciones={[{ key: 'buenas', label: 'Por buenas' }, { key: 'eficiencia', label: 'Por eficiencia' }]}
                onChange={setOrden}
                tamano="xs"
              />
            )}
            <Segmentado
              valor={dim}
              opciones={DIMENSIONES.map(k => ({ key: k, label: DIM_LABEL[k] }))}
              onChange={cambiarDim}
            />
          </div>
        }
        nota={
          'Turnos = turnos (día × turno) con producción; Prom./turno = buenas por turno trabajado. Participación = % de las buenas del período. '
          + (cols.eficiencia
            ? 'Eficiencia del operario = (buenas + clase B + desecho) / (capacidad/hora × 8 h por cada máquina y turno que atendió); si dos operarios registran en la misma máquina y turno, las 8 h se reparten. No cuenta máquinas sin capacidad configurada. '
            : '')
          + 'Despliega una fila para verla por día, máquina, operario, turno…'
        }
      >
        {tabla.isLoading ? <Cargando label="Calculando…" />
          : tabla.isError ? <EstadoVacio mensaje="No se pudo calcular la producción." />
          : !tabla.data || tabla.data.filas.length === 0 ? <EstadoVacio />
          : (
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead>
                  <tr className="border-b border-slate-100">
                    <th className="w-8" />
                    <Th>{DIM_LABEL[dim]}</Th>
                    <Encabezados cols={cols} />
                  </tr>
                </thead>
                <tbody>
                  {filas.map(f => {
                    const abierta = abiertas.has(f.clave)
                    return (
                      <Fragment key={f.clave}>
                        <tr
                          onClick={() => toggle(f.clave)}
                          className={`border-b border-slate-50 cursor-pointer transition-colors ${abierta ? 'bg-blue-50/40' : 'hover:bg-slate-50'}`}
                        >
                          <td className="py-2 pl-3"><Flecha abierta={abierta} /></td>
                          <td className="py-2 px-3 font-medium text-slate-700 whitespace-nowrap">{f.etiqueta}</td>
                          <CeldasProduccion f={f} cols={cols} />
                        </tr>
                        {abierta && (
                          <tr>
                            <td colSpan={2 + nColumnas(cols)} className="px-3 pb-2">
                              <Desglose dim={dim} clave={f.clave} filtro={filtro} opts={opts} selKey={selKey} />
                            </td>
                          </tr>
                        )}
                      </Fragment>
                    )
                  })}
                </tbody>
                {t && (
                  <tfoot>
                    <tr className="border-t-2 border-slate-200 bg-slate-50/60">
                      <td />
                      <td className="py-2 px-3 font-semibold text-slate-700">Total</td>
                      <CeldasProduccion f={t} cols={cols} />
                    </tr>
                  </tfoot>
                )}
              </table>
            </div>
          )}
      </ChartCard>
    </div>
  )
}
