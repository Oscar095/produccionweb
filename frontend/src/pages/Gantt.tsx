import { useMemo, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  format, addDays,
  differenceInMinutes, differenceInDays, startOfDay,
} from 'date-fns'
import { es } from 'date-fns/locale'
import { ChevronLeft, ChevronRight, ChevronDown, ChevronRight as ChevronRightSm, CalendarRange, Layers, GanttChartSquare, ListChecks, Loader2, PackageCheck, X } from 'lucide-react'
import { getGanttData, MINIMO_PEDIDOS_LISTOS } from '../api/gantt'
import { cerrarOPsMasivo, resumenCierreMasivo } from '../api/planning'
import Loading from '../components/Loading'
import PedidosListos from '../components/PedidosListos'
import { invalidarConsultasDeOps, OPS_LIVE_KEY } from '../hooks/useOpsLive'
import { usePermiso } from '../store/auth'

type ErrorApi = { response?: { data?: { detail?: unknown } }, message?: string }
const mensajeError = (err: unknown): string => {
  const e = err as ErrorApi
  const detail = e?.response?.data?.detail
  return typeof detail === 'string' ? detail : JSON.stringify(detail ?? e?.message ?? 'Error desconocido')
}

type GanttOpDetalle = {
  docto: number
  item?: string | null
  marca?: string | null
  cantidad: number
  cant_consumida: number
  unidades_pendientes: number
  fecha_entrega?: string | null
  dias_estimados: number
  fecha_fin_proyectada?: string | null
  clase: 'atrasada' | 'en_riesgo' | 'a_tiempo'
  color: string
  // Solo con permiso valores_pedidos y en renglones de producto terminado.
  valor_pendiente?: number | null
  precio_unitario?: number | null
  pedido?: string | null
  valor_estado?: string | null
}

type GanttTarea = {
  id: string
  texto: string
  inicio: string
  fin: string
  tipo: string
  estado: string
  ruta_id: number
  ruta_nombre: string
  num_ops: number
  unidades_total: number
  unidades_pendientes: number
  horas_estimadas: number
  dias_estimados: number
  capacidad_diaria: number
  dias_atrasado: number
  dias_riesgo: number
  dias_a_tiempo: number
  num_ops_atrasado: number
  num_ops_riesgo: number
  num_ops_a_tiempo: number
  fecha_entrega_min?: string | null
}

type GanttRecurso = {
  id: number
  nombre: string
  orden?: number | null
  num_maquinas: number
  capacidad_hora_total: number
  capacidad_diaria: number
  num_ops: number
  unidades_pendientes: number
  dias_estimados: number
  sobrecargada: boolean
  ops: GanttOpDetalle[]
}

type ViewMode = 'monthly' | 'weekly'

const COLOR_ATRASADO = '#EF4444'
const COLOR_RIESGO   = '#F59E0B'
const COLOR_A_TIEMPO = '#3B82F6'
const COLOR_VACIO    = '#9CA3AF'

const ESTADO_LABEL: Record<string, { label: string, color: string }> = {
  'Atrasado':  { label: 'Atrasado',  color: COLOR_ATRASADO },
  'En riesgo': { label: 'En riesgo', color: COLOR_RIESGO   },
  'A tiempo':  { label: 'A tiempo',  color: COLOR_A_TIEMPO },
  'Sin carga': { label: 'Sin carga', color: COLOR_VACIO    },
}

const CLASE_LABEL: Record<GanttOpDetalle['clase'], string> = {
  atrasada:   'Atrasada',
  en_riesgo:  'En riesgo',
  a_tiempo:   'A tiempo',
}

const COLOR_CLASE: Record<GanttOpDetalle['clase'], string> = {
  atrasada:   COLOR_ATRASADO,
  en_riesgo:  COLOR_RIESGO,
  a_tiempo:   COLOR_A_TIEMPO,
}

// Entradas de la leyenda que filtran las OPs por clase ('Sin carga' es del centro, no filtra).
const CLASE_DE_ESTADO: Partial<Record<string, GanttOpDetalle['clase']>> = {
  'Atrasado':  'atrasada',
  'En riesgo': 'en_riesgo',
  'A tiempo':  'a_tiempo',
}

const DAY_INITIALS: Record<number, string> = {
  1: 'L', 2: 'M', 3: 'X', 4: 'J', 5: 'V', 6: 'S', 0: 'D',
}

const ROW_HEIGHT = 56
const HEADER_HEIGHT = 78
const LABEL_COL_WIDTH = 280
const MIN_DAY_WIDTH_WEEKLY = 120
const MIN_DAY_WIDTH_MONTHLY = 56

// Ventana rolling: el rango siempre arranca en `cursor` (= hoy por defecto).
const DIAS_MENSUAL = 31
const DIAS_SEMANAL = 7

const fmtUnidades = (n: number): string => {
  if (n >= 1_000_000) return `${(n / 1_000_000).toFixed(1)}M`
  if (n >= 1_000) return `${(n / 1_000).toFixed(1)}K`
  return n.toLocaleString()
}

const fmtFecha = (s?: string | null) => s ? format(new Date(s), 'dd MMM yyyy', { locale: es }) : '—'

const PESOS = new Intl.NumberFormat('es-CO', { style: 'currency', currency: 'COP', maximumFractionDigits: 0 })
const PRECIO = new Intl.NumberFormat('es-CO', { style: 'currency', currency: 'COP', maximumFractionDigits: 2 })
// Etiqueta de la barra: $132,9 M, $850 k
const PESOS_CORTO = new Intl.NumberFormat('es-CO', { style: 'currency', currency: 'COP', notation: 'compact', maximumFractionDigits: 1 })

// Por qué una OP de producto terminado no tiene valor (valor_estado del backend).
const SIN_VALOR: Record<string, { texto: string; detalle: string }> = {
  sin_pedido:           { texto: 'Sin pedido',           detalle: 'La OP no tiene pedido de venta en Siesa.' },
  pedido_no_encontrado: { texto: 'Pedido no llega',      detalle: 'El pedido no sale en la consulta de pedidos de Siesa.' },
  item_no_encontrado:   { texto: 'No está en el pedido', detalle: 'El ítem de la OP no aparece en su pedido.' },
  ambiguo:              { texto: 'Precio ambiguo',       detalle: 'El pedido tiene este ítem en varios renglones con precios distintos.' },
  sin_datos:            { texto: 'Sin conexión',         detalle: 'No se pudo consultar los pedidos en Siesa.' },
}

// Fila de total del listado de OPs de un centro (solo las que se ven con el filtro).
function FilaTotal({ ops, conCasilla, conValor, filtrado }: {
  ops: GanttOpDetalle[]; conCasilla: boolean; conValor: boolean; filtrado: boolean
}) {
  const unidades = ops.reduce((s, o) => s + o.unidades_pendientes, 0)
  const producto = ops.filter(o => o.valor_estado) // renglones de producto terminado
  const valor = producto.reduce((s, o) => s + (o.valor_pendiente ?? 0), 0)
  const sinValor = producto.filter(o => o.valor_pendiente == null).length
  return (
    <tfoot>
      <tr className="border-t-2 border-slate-300 font-semibold text-slate-700">
        {conCasilla && <td />}
        <td className="px-2 py-2" colSpan={3}>
          Total · {ops.length} OP{ops.length === 1 ? '' : 's'}{filtrado ? ' (filtradas)' : ''}
        </td>
        <td className="px-2 py-2 text-right tabular-nums">{unidades.toLocaleString()}</td>
        {conValor && (
          <td className="px-2 py-2 text-right tabular-nums whitespace-nowrap">
            {producto.length
              ? PESOS.format(valor)
              : <span className="font-normal text-slate-400" title="El semiproceso no tiene precio en el pedido">—</span>}
            {sinValor > 0 && (
              <span className="block text-[10px] font-normal text-slate-400" title="OPs sin pedido o cuyo pedido no llega de Siesa">
                {sinValor} sin valor
              </span>
            )}
          </td>
        )}
        <td colSpan={3} />
      </tr>
    </tfoot>
  )
}

// Valor de lo que falta producir: unidades pendientes × precio unitario del pedido.
function CeldaValor({ op }: { op: GanttOpDetalle }) {
  if (!op.valor_estado) return null // semiproceso: el pedido no tiene su precio
  if (op.valor_pendiente != null && op.precio_unitario != null) {
    return (
      <span title={`${op.unidades_pendientes.toLocaleString()} u × ${PRECIO.format(op.precio_unitario)} · pedido ${op.pedido}`}>
        {PESOS.format(op.valor_pendiente)}
      </span>
    )
  }
  const info = SIN_VALOR[op.valor_estado] ?? { texto: '—', detalle: '' }
  return (
    <span className="text-slate-400" title={[info.detalle, op.pedido ? `Pedido ${op.pedido}.` : ''].filter(Boolean).join(' ')}>
      {info.texto}
    </span>
  )
}

export default function GanttPage({ kiosk = false }: { kiosk?: boolean } = {}) {
  const [viewMode, setViewMode] = useState<ViewMode>('monthly')
  const [cursor, setCursor] = useState<Date>(() => startOfDay(new Date()))
  const [expandedIds, setExpandedIds] = useState<Set<number>>(new Set())
  // Cierre de OPs desde el detalle de cada centro (checkbox por OP → "Cerrar OPs").
  const permisoCerrar = usePermiso('cerrar_op')
  const puedeCerrarOps = permisoCerrar.ver && !kiosk
  const [seleccion, setSeleccion] = useState<Set<number>>(new Set())
  const qc = useQueryClient()

  const toggleExpand = (id: number) => {
    setExpandedIds(prev => {
      const next = new Set(prev)
      if (next.has(id)) next.delete(id); else next.add(id)
      return next
    })
  }

  const { rangeStart, rangeEnd, dias, minDayWidth } = useMemo(() => {
    const start = startOfDay(cursor)
    const totalDias = viewMode === 'monthly' ? DIAS_MENSUAL : DIAS_SEMANAL
    return {
      rangeStart: start,
      rangeEnd: addDays(start, totalDias - 1),
      dias: totalDias,
      minDayWidth: viewMode === 'monthly' ? MIN_DAY_WIDTH_MONTHLY : MIN_DAY_WIDTH_WEEKLY,
    }
  }, [cursor, viewMode])

  const desde = format(rangeStart, "yyyy-MM-dd'T'00:00:00")
  const hasta = format(rangeEnd, "yyyy-MM-dd'T'23:59:59")

  // La TV nunca pide valores en pesos; fuera de ella el backend decide según el permiso.
  const { data, isLoading } = useQuery({
    queryKey: ['gantt', viewMode, desde, hasta, kiosk ? 'tv' : 'app'],
    queryFn: () => getGanttData({ desde, hasta, valores: !kiosk }),
    refetchInterval: kiosk ? 60_000 : false,
  })
  const verValores = !kiosk && !!data?.valores_visibles
  // Pestaña "Pedidos listos" (valores en pesos): solo con el permiso, nunca en la TV.
  const [vista, setVista] = useState<'gantt' | 'pedidos'>('gantt')
  const enPedidos = verValores && vista === 'pedidos'

  const recursos = useMemo<GanttRecurso[]>(() => data?.recursos ?? [], [data])
  const tareas: GanttTarea[] = data?.tareas ?? []

  // Filtro desde la leyenda: clases de OP a mostrar (vacío = todas).
  const [clasesVer, setClasesVer] = useState<Set<GanttOpDetalle['clase']>>(new Set())
  const filtrando = clasesVer.size > 0
  const alternarClase = (c: GanttOpDetalle['clase']) => setClasesVer(prev => {
    const next = new Set(prev)
    if (next.has(c)) next.delete(c); else next.add(c)
    return next
  })
  const visiblesDe = (rec: GanttRecurso) => (filtrando ? rec.ops.filter(o => clasesVer.has(o.clase)) : rec.ops)

  // Ordenar las filas por nivel de ocupación (días de carga) de mayor a menor.
  // Las tareas se emparejan por ruta_id, así que reordenar las filas es suficiente.
  // Con filtro, solo los centros que tienen alguna OP de esas clases.
  const recursosOrdenados = useMemo(() => {
    const orden = [...recursos].sort((a, b) => b.dias_estimados - a.dias_estimados)
    return clasesVer.size ? orden.filter(r => r.ops.some(o => clasesVer.has(o.clase))) : orden
  }, [recursos, clasesVer])

  // Valor pendiente de lo que se está viendo (con el filtro de la leyenda).
  const valorVisible = recursosOrdenados.reduce(
    (s, r) => s + visiblesDe(r).reduce((t, o) => t + (o.valor_pendiente ?? 0), 0), 0)

  // Solo cuentan las OPs seleccionadas que siguen en el Gantt (si otra persona las
  // cerró o Siesa ya no las trae, se descartan solas de la selección) y que se ven
  // con el filtro de la leyenda: nunca se cierra una OP que no está a la vista.
  const seleccionadas = useMemo(() => {
    const visibles = new Set(recursos.flatMap(r =>
      r.ops.filter(o => !clasesVer.size || clasesVer.has(o.clase)).map(o => o.docto)))
    return [...seleccion].filter(d => visibles.has(d)).sort((a, b) => a - b)
  }, [recursos, seleccion, clasesVer])

  const toggleOp = (docto: number) => {
    setSeleccion(prev => {
      const next = new Set(prev)
      if (next.has(docto)) next.delete(docto); else next.add(docto)
      return next
    })
  }

  // Marca o desmarca las OPs del centro que están a la vista (respeta el filtro).
  const toggleTodasDelCentro = (ops: GanttOpDetalle[]) => {
    setSeleccion(prev => {
      const next = new Set(prev)
      const todas = ops.every(o => next.has(o.docto))
      for (const o of ops) {
        if (todas) next.delete(o.docto); else next.add(o.docto)
      }
      return next
    })
  }

  const mutCerrar = useMutation({
    mutationFn: (doctos: number[]) => cerrarOPsMasivo(doctos),
    onSettled: (resp, err) => {
      // El backend ya trajo de Siesa el estado nuevo: basta con refrescar las pantallas.
      invalidarConsultasDeOps(qc)
      qc.invalidateQueries({ queryKey: OPS_LIVE_KEY })

      if (err || !resp) {
        alert(`Error al cerrar las OPs:\n${mensajeError(err)}`)
        return
      }

      // Las que Siesa no cerró quedan seleccionadas; las cerradas salen del Gantt.
      const { mensaje, pendientes } = resumenCierreMasivo(resp)
      setSeleccion(new Set(pendientes))
      alert(mensaje)
    },
  })

  const onCerrarOps = () => {
    if (!seleccionadas.length || mutCerrar.isPending) return
    const lista = seleccionadas.length <= 20
      ? seleccionadas.join(', ')
      : `${seleccionadas.slice(0, 20).join(', ')} y ${seleccionadas.length - 20} más`
    if (!confirm(`Vas a cerrar ${seleccionadas.length} OP(s) en Siesa:\n${lista}\n\n¿Continuar?`)) return
    mutCerrar.mutate(seleccionadas)
  }

  // Posición de la barra agregada dentro del rango actual.
  const posicionBarra = (inicio: string, fin: string) => {
    const inicioDate = new Date(inicio)
    const finDate = new Date(fin)
    const startRef = startOfDay(rangeStart)
    const totalMins = dias * 24 * 60

    const startMins = Math.max(differenceInMinutes(inicioDate, startRef), 0)
    const endMins = Math.min(differenceInMinutes(finDate, startRef), totalMins)
    if (endMins <= 0 || startMins >= totalMins) return null
    const left = (startMins / totalMins) * 100
    const width = Math.max(((endMins - startMins) / totalMins) * 100, 0.5)
    return { left: `${left}%`, width: `${width}%`, fin: left + width } // fin: % donde termina
  }

  // Posición vertical de "hoy" dentro del grid (% sobre el ancho del rango).
  const todayLeftPct = useMemo(() => {
    const now = new Date()
    const startRef = startOfDay(rangeStart)
    const totalMins = dias * 24 * 60
    const mins = differenceInMinutes(now, startRef)
    if (mins < 0 || mins > totalMins) return null
    return (mins / totalMins) * 100
  }, [rangeStart, dias])

  const today = useMemo(() => startOfDay(new Date()), [])
  const blockSize = viewMode === 'monthly' ? DIAS_MENSUAL : DIAS_SEMANAL
  const isAtToday = differenceInDays(cursor, today) <= 0

  const handlePrev = () => {
    if (isAtToday) return
    setCursor(c => {
      const candidate = addDays(c, -blockSize)
      return candidate < today ? today : candidate
    })
  }
  const handleNext = () => setCursor(c => addDays(c, blockSize))
  const handleToday = () => setCursor(today)

  const headerLabel = viewMode === 'monthly'
    ? `Próximos ${DIAS_MENSUAL} días`
    : `Próximos ${DIAS_SEMANAL} días`

  const headerSubLabel = `${format(rangeStart, 'dd MMM yyyy', { locale: es })} – ${format(rangeEnd, 'dd MMM yyyy', { locale: es })}`

  const gridWidth = LABEL_COL_WIDTH + dias * minDayWidth

  return (
    <div className="min-h-screen bg-slate-50">
      {/* Encabezado compacto (solo modo TV): título sin banner, para ganar espacio */}
      {kiosk && (
        <div className="flex items-center gap-2.5 px-6 py-3 bg-slate-900 text-white">
          <CalendarRange size={20} className="text-blue-300" />
          <h1 className="text-xl font-bold">Gantt por Centro de Trabajo</h1>
          <span className="ml-auto text-sm font-medium text-blue-200">{headerSubLabel}</span>
        </div>
      )}

      {/* Hero (oculto en modo TV) */}
      {!kiosk && (
      <div className="bg-gradient-to-br from-slate-800 via-blue-900 to-blue-800 px-6 pt-6 pb-10">
        <div className="max-w-full mx-auto">
          {verValores && (
            <div className="inline-flex rounded-xl border border-white/20 overflow-hidden bg-white/5 backdrop-blur-sm mb-5">
              {([
                ['gantt', 'Gantt', GanttChartSquare],
                ['pedidos', 'Pedidos listos', PackageCheck],
              ] as const).map(([clave, label, Icono]) => (
                <button
                  key={clave}
                  onClick={() => setVista(clave)}
                  className={`flex items-center gap-2 px-4 py-2 text-sm font-medium transition-all ${vista === clave ? 'bg-white text-slate-800' : 'text-white hover:bg-white/10'}`}
                >
                  <Icono size={16} /> {label}
                </button>
              ))}
            </div>
          )}
          <div className="flex items-start justify-between flex-wrap gap-4 mb-4">
            {enPedidos ? (
              <div>
                <div className="flex items-center gap-2 mb-1">
                  <PackageCheck size={20} className="text-blue-300" />
                  <span className="text-blue-300 text-sm font-medium uppercase tracking-widest">Proyección de venta</span>
                </div>
                <h1 className="text-3xl font-bold text-white">Pedidos listos para despachar</h1>
                <p className="text-blue-200 text-sm mt-1">
                  Pedidos activos con el {MINIMO_PEDIDOS_LISTOS} % o más de lo pendiente ya hecho, sin importar si la cartera los tiene retenidos.
                </p>
              </div>
            ) : (
            <div>
              <div className="flex items-center gap-2 mb-1">
                <CalendarRange size={20} className="text-blue-300" />
                <span className="text-blue-300 text-sm font-medium uppercase tracking-widest">Carga proyectada</span>
              </div>
              <h1 className="text-3xl font-bold text-white">Gantt por Centro de Trabajo</h1>
              <p className="text-blue-200 text-sm mt-1">
                Cada barra muestra los días hábiles necesarios, segmentados en atrasado, en riesgo y a tiempo.
              </p>
            </div>
            )}
            {!enPedidos && (
            <div className="flex items-center gap-2">
                <div className="inline-flex rounded-xl border border-white/20 overflow-hidden bg-white/5 backdrop-blur-sm">
                  <button
                    onClick={() => setViewMode('monthly')}
                    className={`px-3 py-2 text-sm font-medium transition-all ${viewMode === 'monthly' ? 'bg-white text-slate-800' : 'text-white hover:bg-white/10'}`}
                  >
                    Mensual
                  </button>
                  <button
                    onClick={() => setViewMode('weekly')}
                    className={`px-3 py-2 text-sm font-medium transition-all ${viewMode === 'weekly' ? 'bg-white text-slate-800' : 'text-white hover:bg-white/10'}`}
                  >
                    Semanal
                  </button>
                </div>
                <button
                  onClick={handleToday}
                  className="flex items-center gap-2 px-4 py-2 bg-white/10 hover:bg-white/20 text-white text-sm font-medium rounded-xl border border-white/20 transition-all backdrop-blur-sm"
                >
                  Hoy
                </button>
                {puedeCerrarOps && (
                  <button
                    onClick={onCerrarOps}
                    disabled={!seleccionadas.length || mutCerrar.isPending}
                    title={seleccionadas.length
                      ? `Cerrar en Siesa las ${seleccionadas.length} OP(s) seleccionadas`
                      : 'Despliega un centro de trabajo y marca las OPs a cerrar'}
                    className="flex items-center gap-2 px-4 py-2 bg-emerald-500 hover:bg-emerald-600 disabled:bg-white/10 disabled:text-white/50 disabled:border-white/20 disabled:cursor-not-allowed text-white text-sm font-medium rounded-xl border border-emerald-500 shadow-sm transition-all"
                  >
                    {mutCerrar.isPending ? <Loader2 size={16} className="animate-spin" /> : <ListChecks size={16} />}
                    Cerrar OPs
                    {seleccionadas.length > 0 && (
                      <span className="ml-0.5 px-1.5 py-0.5 rounded-md bg-white/25 text-xs font-bold tabular-nums">
                        {seleccionadas.length}
                      </span>
                    )}
                  </button>
                )}
              </div>
            )}
          </div>

          {!enPedidos && (
          <div className="flex items-center justify-center gap-3">
            <button
              onClick={handlePrev}
              disabled={isAtToday}
              title={isAtToday ? 'Ya estás en el bloque actual' : 'Bloque anterior'}
              className={`p-2 rounded-xl border transition-all ${
                isAtToday
                  ? 'bg-white/5 text-white/30 border-white/10 cursor-not-allowed'
                  : 'bg-white/10 hover:bg-white/20 text-white border-white/20'
              }`}
            >
              <ChevronLeft size={18} />
            </button>
            <div className="text-center px-6 py-3 bg-white/10 backdrop-blur-sm rounded-2xl border border-white/20 min-w-[260px]">
              <p className="text-white font-semibold text-lg">{headerLabel}</p>
              <p className="text-blue-200 text-xs mt-0.5">{headerSubLabel}</p>
            </div>
            <button
              onClick={handleNext}
              className="p-2 rounded-xl bg-white/10 hover:bg-white/20 text-white border border-white/20 transition-all"
            >
              <ChevronRight size={18} />
            </button>
          </div>
          )}
        </div>
      </div>
      )}

      <div className={`px-6 max-w-full mx-auto space-y-6 ${kiosk ? 'pt-4 pb-10' : '-mt-5 pb-10'}`}>

        {enPedidos && <PedidosListos />}

        {!enPedidos && isLoading && <Loading label="Calculando carga..." />}

        {!enPedidos && !isLoading && recursos.length === 0 && (
          <div className="bg-white rounded-2xl border border-slate-100 shadow-sm p-12 text-center">
            <GanttChartSquare size={40} className="mx-auto text-slate-200 mb-3" />
            <p className="text-slate-400 font-medium">Sin Rutas SIESA configuradas.</p>
            <p className="text-slate-300 text-sm mt-1">Crea rutas y asígnales máquinas en Configuración.</p>
          </div>
        )}

        {!enPedidos && !isLoading && recursos.length > 0 && (
          <div className="bg-white rounded-2xl border border-slate-100 shadow-sm overflow-hidden">
            {/* Leyenda: Atrasado / En riesgo / A tiempo filtran las OPs (casillas) */}
            <div className="flex flex-wrap items-center gap-x-4 gap-y-2 px-5 py-3 border-b border-slate-100 bg-slate-50">
              <span className="text-xs text-slate-400 font-medium uppercase tracking-wide">Leyenda:</span>
              {Object.entries(ESTADO_LABEL).map(([k, v]) => {
                const clase = CLASE_DE_ESTADO[k]
                if (!clase) {
                  return (
                    <span key={k} className="flex items-center gap-1.5 text-xs text-slate-600">
                      <span className="w-3 h-3 rounded-sm inline-block" style={{ backgroundColor: v.color }} />
                      {v.label}
                    </span>
                  )
                }
                const activo = clasesVer.has(clase)
                const n = recursos.reduce((s, r) => s + r.ops.filter(o => o.clase === clase).length, 0)
                return (
                  <label
                    key={k}
                    title={activo ? `Quitar el filtro "${v.label}"` : `Ver solo las OPs en "${v.label}"`}
                    className={`flex items-center gap-1.5 text-xs px-2 py-1 -my-1 rounded-lg border cursor-pointer select-none transition ${
                      activo ? 'bg-white border-slate-300 shadow-sm text-slate-800 font-semibold' : 'border-transparent text-slate-600 hover:bg-white'
                    }`}
                  >
                    <input
                      type="checkbox"
                      checked={activo}
                      onChange={() => alternarClase(clase)}
                      className="w-3.5 h-3.5 cursor-pointer"
                      style={{ accentColor: v.color }}
                    />
                    <span className="w-3 h-3 rounded-sm inline-block" style={{ backgroundColor: v.color }} />
                    {v.label}
                    <span className="font-normal text-slate-400 tabular-nums">({n})</span>
                  </label>
                )
              })}
              {filtrando && (
                <button type="button" onClick={() => setClasesVer(new Set())} className="text-xs text-blue-600 hover:underline">
                  Ver todas
                </button>
              )}
              <div className="flex flex-wrap items-center gap-x-4 gap-y-2 ml-auto">
                {verValores && (
                  <span className="text-xs text-slate-600" title="Suma del valor pendiente de las OPs que se están viendo">
                    Valor pendiente{filtrando ? ' (filtrado)' : ''}:{' '}
                    <span className="font-bold text-slate-800 tabular-nums">{PESOS.format(valorVisible)}</span>
                  </span>
                )}
                <span className="flex items-center gap-1.5 text-xs text-slate-500">
                  <span className="w-2.5 h-2.5 rounded-sm inline-block bg-slate-300" />
                  Sáb / Dom (sin producción)
                </span>
                <span className="flex items-center gap-1.5 text-xs text-slate-500">
                  <span className="w-[2px] h-3 inline-block bg-blue-600" />
                  Hoy
                </span>
              </div>
            </div>

            {filtrando && recursosOrdenados.length === 0 && (
              <p className="px-5 py-8 text-center text-sm text-slate-400">Ningún centro tiene OPs con ese filtro.</p>
            )}

            <div className="overflow-x-auto">
              <div style={{ minWidth: gridWidth }}>
                {/* Header de días */}
                <div className="flex border-b border-slate-200 bg-white">
                  <div
                    className="shrink-0 px-5 py-3 border-r border-slate-200 sticky left-0 bg-white z-10 flex items-center"
                    style={{ width: LABEL_COL_WIDTH, height: HEADER_HEIGHT }}
                  >
                    <span className="text-xs font-semibold text-slate-600 uppercase tracking-wide">Centro de Trabajo</span>
                  </div>
                  <div className="flex flex-1 relative">
                    {Array.from({ length: dias }).map((_, i) => {
                      const dia = addDays(rangeStart, i)
                      const dow = dia.getDay()
                      const isWeekend = dow === 0 || dow === 6
                      const esHoy = format(dia, 'yyyy-MM-dd') === format(new Date(), 'yyyy-MM-dd')
                      const dayInitial = DAY_INITIALS[dow] ?? format(dia, 'EEEEE', { locale: es }).toUpperCase()
                      const bg = esHoy ? 'bg-blue-100' : isWeekend ? 'bg-slate-200/70' : ''
                      return (
                        <div
                          key={i}
                          className={`flex-1 flex flex-col items-center justify-center gap-1 border-r border-slate-100 last:border-r-0 ${bg} ${esHoy ? 'border-b-2 border-b-blue-600' : ''}`}
                          style={{ height: HEADER_HEIGHT, minWidth: minDayWidth }}
                        >
                          <div
                            className={`w-7 h-7 rounded-full font-bold text-xs flex items-center justify-center ${
                              esHoy ? 'bg-blue-600 text-white ring-2 ring-blue-300'
                                : isWeekend ? 'bg-slate-300 text-slate-600'
                                : 'bg-blue-100 text-blue-700'
                            }`}
                          >
                            {dayInitial}
                          </div>
                          <span className={`text-[10px] font-medium ${esHoy ? 'text-blue-800 font-bold' : isWeekend ? 'text-slate-500' : 'text-slate-400'}`}>
                            {format(dia, viewMode === 'monthly' ? 'dd' : 'dd/MM', { locale: es })}
                          </span>
                          {esHoy && (
                            <span className="text-[9px] font-bold uppercase tracking-wider text-blue-700">Hoy</span>
                          )}
                        </div>
                      )
                    })}
                  </div>
                </div>

                {/* Filas por Centro de Trabajo */}
                {recursosOrdenados.map((rec, idx) => {
                  const tarea = tareas.find(t => t.ruta_id === rec.id)
                  const rowBg = idx % 2 === 0 ? 'bg-white' : 'bg-slate-50/60'
                  const expanded = expandedIds.has(rec.id)
                  const estadoInfo = tarea ? ESTADO_LABEL[tarea.estado] : null
                  const opsVisibles = visiblesDe(rec)
                  const selEnCentro = puedeCerrarOps ? opsVisibles.filter(o => seleccion.has(o.docto)).length : 0
                  const todasSel = selEnCentro > 0 && selEnCentro === opsVisibles.length

                  return (
                    <div key={rec.id} className="border-b border-slate-100 last:border-b-0">
                      {/* Fila principal */}
                      <div className={`flex ${rowBg} transition-colors hover:bg-blue-50/40`}>
                        {/* Etiqueta + dropdown */}
                        <div
                          className={`shrink-0 px-3 py-2 border-r border-slate-200 sticky left-0 z-10 ${rowBg} flex items-center gap-2`}
                          style={{ width: LABEL_COL_WIDTH }}
                        >
                          <button
                            onClick={() => toggleExpand(rec.id)}
                            disabled={rec.num_ops === 0}
                            className="w-6 h-6 rounded-md flex items-center justify-center text-slate-500 hover:bg-slate-200 disabled:opacity-30 disabled:cursor-not-allowed transition"
                            title={rec.num_ops === 0 ? 'Sin OPs' : (expanded ? 'Ocultar OPs' : 'Ver OPs')}
                          >
                            {expanded ? <ChevronDown size={16} /> : <ChevronRightSm size={16} />}
                          </button>
                          <div className="w-9 h-9 rounded-lg bg-blue-100 flex items-center justify-center flex-shrink-0">
                            <Layers size={16} className="text-blue-600" />
                          </div>
                          <div className="min-w-0 flex-1">
                            <p className="font-semibold text-slate-700 text-sm leading-tight truncate" title={rec.nombre}>
                              {rec.nombre}
                            </p>
                            <div className="flex flex-wrap items-center gap-x-2 gap-y-0.5 mt-0.5">
                              <span className="text-[10px] text-slate-400">
                                {rec.num_maquinas} máq · {fmtUnidades(rec.capacidad_diaria)} u/día
                              </span>
                              {rec.num_ops > 0 ? (
                                <span className="text-[10px] font-semibold text-slate-600">
                                  {filtrando ? `${opsVisibles.length} de ${rec.num_ops}` : rec.num_ops} OPs · {rec.dias_estimados.toFixed(1)} días
                                </span>
                              ) : (
                                <span className="text-[10px] text-slate-400 italic">sin OPs</span>
                              )}
                              {estadoInfo && rec.num_ops > 0 && (
                                <span
                                  className="text-[10px] font-bold px-1.5 py-0.5 rounded-md"
                                  style={{ backgroundColor: `${estadoInfo.color}20`, color: estadoInfo.color }}
                                >
                                  {estadoInfo.label}
                                </span>
                              )}
                              {selEnCentro > 0 && (
                                <span className="text-[10px] font-bold px-1.5 py-0.5 rounded-md bg-emerald-100 text-emerald-700">
                                  {selEnCentro} sel.
                                </span>
                              )}
                            </div>
                          </div>
                        </div>

                        {/* Grid + barra segmentada */}
                        <div className="flex-1 relative" style={{ height: ROW_HEIGHT }}>
                          {/* Fondos de columnas (hoy + sáb/dom) */}
                          {Array.from({ length: dias }).map((_, i) => {
                            const dia = addDays(rangeStart, i)
                            const dow = dia.getDay()
                            const isWeekend = dow === 0 || dow === 6
                            const esHoy = format(dia, 'yyyy-MM-dd') === format(new Date(), 'yyyy-MM-dd')
                            const bg = esHoy ? 'bg-blue-100/50' : isWeekend ? 'bg-slate-200/60' : ''
                            return (
                              <div
                                key={i}
                                className={`absolute top-0 bottom-0 ${bg}`}
                                style={{
                                  left: `${(i / dias) * 100}%`,
                                  width: `${(1 / dias) * 100}%`,
                                  borderRight: '1px dashed #e2e8f0',
                                }}
                              />
                            )
                          })}

                          {/* Línea vertical de "hoy" */}
                          {todayLeftPct !== null && todayLeftPct > 0.5 && (
                            <div
                              className="absolute top-0 bottom-0 w-[2px] bg-blue-600 z-[6] pointer-events-none"
                              style={{ left: `${todayLeftPct}%` }}
                            />
                          )}

                          {/* Barra segmentada */}
                          {tarea && (() => {
                            const pos = posicionBarra(tarea.inicio, tarea.fin)
                            if (!pos) return null
                            const totalDias = tarea.dias_estimados || 1
                            const segmentos = [
                              { dias: tarea.dias_atrasado, color: COLOR_ATRASADO, label: 'Atrasado',  ops: tarea.num_ops_atrasado },
                              { dias: tarea.dias_riesgo,   color: COLOR_RIESGO,   label: 'En riesgo', ops: tarea.num_ops_riesgo   },
                              { dias: tarea.dias_a_tiempo, color: COLOR_A_TIEMPO, label: 'A tiempo',  ops: tarea.num_ops_a_tiempo },
                            ].filter(s => s.dias > 0)

                            if (segmentos.length === 0) {
                              // Sin carga: barra gris fina con texto
                              return (
                                <div
                                  className="absolute top-2 rounded-lg overflow-hidden flex items-center px-2"
                                  style={{
                                    left: pos.left,
                                    width: pos.width,
                                    height: ROW_HEIGHT - 16,
                                    background: COLOR_VACIO,
                                    opacity: 0.5,
                                  }}
                                >
                                  <span className="text-white text-[11px] font-medium truncate">{tarea.texto}</span>
                                </div>
                              )
                            }

                            return (
                              <div
                                className="absolute top-2 rounded-lg overflow-hidden flex shadow-sm"
                                style={{
                                  left: pos.left,
                                  width: pos.width,
                                  height: ROW_HEIGHT - 16,
                                }}
                                title={[
                                  `Centro: ${tarea.ruta_nombre}`,
                                  `OPs activas: ${tarea.num_ops}`,
                                  `Pendiente: ${tarea.unidades_pendientes.toLocaleString()} u`,
                                  `Capacidad: ${tarea.capacidad_diaria.toLocaleString()} u/día`,
                                  `Total: ${tarea.dias_estimados.toFixed(1)} días`,
                                  tarea.dias_atrasado > 0 ? `  • Atrasado: ${tarea.dias_atrasado.toFixed(1)} días (${tarea.num_ops_atrasado} OPs)` : '',
                                  tarea.dias_riesgo   > 0 ? `  • En riesgo: ${tarea.dias_riesgo.toFixed(1)} días (${tarea.num_ops_riesgo} OPs)` : '',
                                  tarea.dias_a_tiempo > 0 ? `  • A tiempo: ${tarea.dias_a_tiempo.toFixed(1)} días (${tarea.num_ops_a_tiempo} OPs)` : '',
                                ].filter(Boolean).join('\n')}
                              >
                                {segmentos.map((s, i) => (
                                  <div
                                    key={s.label}
                                    className="h-full flex items-center justify-center overflow-hidden relative"
                                    style={{
                                      flex: s.dias / totalDias,
                                      background: `linear-gradient(to bottom, ${s.color}EE, ${s.color}CC)`,
                                      borderRight: i < segmentos.length - 1 ? '1px solid rgba(255,255,255,0.5)' : 'none',
                                    }}
                                  >
                                    <span className="text-white text-[10px] font-bold px-1 truncate drop-shadow">
                                      {s.dias.toFixed(1)}d
                                    </span>
                                  </div>
                                ))}
                              </div>
                            )
                          })()}

                          {/* Etiqueta de datos: valor pendiente del centro al final de la barra (respeta el filtro) */}
                          {verValores && tarea && (() => {
                            const valor = opsVisibles.reduce((s, o) => s + (o.valor_pendiente ?? 0), 0)
                            const pos = valor > 0 ? posicionBarra(tarea.inicio, tarea.fin) : null
                            if (!pos) return null
                            // Sin espacio a la derecha: se pone dentro del final de la barra.
                            const adentro = pos.fin > 85
                            const unaClase = clasesVer.size === 1 ? [...clasesVer][0] : null
                            return (
                              <div
                                className="absolute top-1/2 -translate-y-1/2 z-[7] px-1.5 py-0.5 rounded-md bg-white/95 border border-slate-200 shadow-sm text-[11px] font-bold tabular-nums whitespace-nowrap"
                                style={{
                                  ...(adentro ? { right: `calc(${100 - pos.fin}% + 4px)` } : { left: `calc(${pos.fin}% + 6px)` }),
                                  color: unaClase ? COLOR_CLASE[unaClase] : '#334155',
                                }}
                                title={`Valor pendiente${filtrando ? ' de las OPs filtradas' : ''}: ${PESOS.format(valor)}`}
                              >
                                {PESOS_CORTO.format(valor)}
                              </div>
                            )
                          })()}
                        </div>
                      </div>

                      {/* Listado de OPs (dropdown) */}
                      {expanded && opsVisibles.length > 0 && (
                        <div className="bg-slate-50/80 border-t border-slate-200">
                          <div className="px-4 py-3" style={{ paddingLeft: 24 }}>
                            <div className="overflow-x-auto">
                              <table className="w-full text-xs">
                                <thead>
                                  <tr className="text-left text-slate-500 uppercase tracking-wide">
                                    {puedeCerrarOps && (
                                      <th className="px-2 py-1.5 w-8">
                                        <input
                                          type="checkbox"
                                          checked={todasSel}
                                          ref={el => { if (el) el.indeterminate = selEnCentro > 0 && !todasSel }}
                                          onChange={() => toggleTodasDelCentro(opsVisibles)}
                                          title={todasSel ? 'Quitar todas' : `Seleccionar todas las OPs ${filtrando ? 'que se ven en' : 'de'} este centro`}
                                          className="w-4 h-4 accent-emerald-500 cursor-pointer align-middle"
                                        />
                                      </th>
                                    )}
                                    <th className="px-2 py-1.5 font-semibold">Estado</th>
                                    <th className="px-2 py-1.5 font-semibold">OP</th>
                                    <th className="px-2 py-1.5 font-semibold">Item</th>
                                    <th className="px-2 py-1.5 font-semibold text-right">Pendiente</th>
                                    {verValores && (
                                      <th className="px-2 py-1.5 font-semibold text-right" title="Unidades pendientes × precio unitario del pedido (solo producto terminado)">
                                        Valor pendiente
                                      </th>
                                    )}
                                    <th className="px-2 py-1.5 font-semibold text-right">Días</th>
                                    <th className="px-2 py-1.5 font-semibold">Entrega</th>
                                    <th className="px-2 py-1.5 font-semibold">Fin proyectado</th>
                                  </tr>
                                </thead>
                                <tbody>
                                  {opsVisibles.map(op => {
                                    const marcada = puedeCerrarOps && seleccion.has(op.docto)
                                    return (
                                    <tr
                                      key={op.docto}
                                      onClick={puedeCerrarOps ? () => toggleOp(op.docto) : undefined}
                                      className={`border-t border-slate-200/70 ${
                                        marcada ? 'bg-emerald-50' : 'hover:bg-white'
                                      } ${puedeCerrarOps ? 'cursor-pointer' : ''}`}
                                      style={{ borderLeft: `3px solid ${op.color}` }}
                                    >
                                      {puedeCerrarOps && (
                                        <td className="px-2 py-1.5">
                                          <input
                                            type="checkbox"
                                            checked={marcada}
                                            onChange={() => toggleOp(op.docto)}
                                            onClick={e => e.stopPropagation()}
                                            title={`Seleccionar OP ${op.docto} para cerrar`}
                                            className="w-4 h-4 accent-emerald-500 cursor-pointer align-middle"
                                          />
                                        </td>
                                      )}
                                      <td className="px-2 py-1.5">
                                        <span
                                          className="inline-flex items-center gap-1.5 font-semibold text-[11px] px-1.5 py-0.5 rounded"
                                          style={{ backgroundColor: `${op.color}22`, color: op.color }}
                                        >
                                          <span className="w-1.5 h-1.5 rounded-full" style={{ backgroundColor: op.color }} />
                                          {CLASE_LABEL[op.clase]}
                                        </span>
                                      </td>
                                      <td className="px-2 py-1.5 font-mono font-semibold text-slate-700">
                                        {op.docto}
                                      </td>
                                      <td className="px-2 py-1.5 text-slate-600 truncate max-w-[260px]" title={op.item ?? ''}>
                                        {op.item ?? '—'}
                                        {op.marca && <span className="text-slate-400 ml-1">· {op.marca}</span>}
                                      </td>
                                      <td className="px-2 py-1.5 text-right text-slate-700 tabular-nums">
                                        {op.unidades_pendientes.toLocaleString()}
                                      </td>
                                      {verValores && (
                                        <td className="px-2 py-1.5 text-right text-slate-700 tabular-nums whitespace-nowrap">
                                          <CeldaValor op={op} />
                                        </td>
                                      )}
                                      <td className="px-2 py-1.5 text-right text-slate-700 tabular-nums">
                                        {op.dias_estimados.toFixed(2)}
                                      </td>
                                      <td className="px-2 py-1.5 text-slate-600">{fmtFecha(op.fecha_entrega)}</td>
                                      <td className="px-2 py-1.5 text-slate-600">{fmtFecha(op.fecha_fin_proyectada)}</td>
                                    </tr>
                                    )
                                  })}
                                </tbody>
                                <FilaTotal ops={opsVisibles} conCasilla={puedeCerrarOps} conValor={verValores} filtrado={filtrando} />
                              </table>
                            </div>
                          </div>
                        </div>
                      )}
                    </div>
                  )
                })}
              </div>
            </div>
          </div>
        )}
      </div>

      {/* Barra flotante: el botón del encabezado queda arriba al bajar por la lista */}
      {puedeCerrarOps && !enPedidos && seleccionadas.length > 0 && (
        <div className="fixed bottom-6 left-1/2 -translate-x-1/2 z-40 flex items-center gap-3 pl-5 pr-2 py-2 rounded-2xl bg-slate-900 text-white shadow-2xl border border-white/10">
          <span className="text-sm">
            <span className="font-bold tabular-nums">{seleccionadas.length}</span>{' '}
            OP{seleccionadas.length === 1 ? '' : 's'} seleccionada{seleccionadas.length === 1 ? '' : 's'}
          </span>
          <button
            onClick={() => setSeleccion(new Set())}
            disabled={mutCerrar.isPending}
            className="flex items-center gap-1 px-2.5 py-1.5 rounded-lg text-xs text-slate-300 hover:text-white hover:bg-white/10 disabled:opacity-50 transition"
          >
            <X size={14} /> Limpiar
          </button>
          <button
            onClick={onCerrarOps}
            disabled={mutCerrar.isPending}
            className="flex items-center gap-2 px-4 py-2 rounded-xl bg-emerald-500 hover:bg-emerald-600 disabled:opacity-60 text-white text-sm font-medium transition"
          >
            {mutCerrar.isPending ? <Loader2 size={15} className="animate-spin" /> : <ListChecks size={15} />}
            {mutCerrar.isPending ? 'Cerrando en Siesa…' : 'Cerrar OPs'}
          </button>
        </div>
      )}
    </div>
  )
}
