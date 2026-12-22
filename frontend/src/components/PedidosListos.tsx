import { Fragment, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { format, formatDistanceToNow, startOfDay } from 'date-fns'
import { es } from 'date-fns/locale'
import { AlertTriangle, ChevronDown, ChevronRight, PackageCheck } from 'lucide-react'
import { getPedidosListos, MINIMO_PEDIDOS_LISTOS as MINIMO, type PedidoListo } from '../api/gantt'
import Loading from './Loading'

// Pestaña "Pedidos listos" del Gantt: pedidos activos (sin mirar la cartera) que ya tienen
// hecho al menos el 80 % de lo que les falta despachar. Solo con permiso valores_pedidos.

const PESOS = new Intl.NumberFormat('es-CO', { style: 'currency', currency: 'COP', maximumFractionDigits: 0 })
const unidades = (n: number) => Math.round(n).toLocaleString('es-CO')
const fmtFecha = (s?: string | null) => (s ? format(new Date(s), 'dd MMM yyyy', { locale: es }) : '—')
const pct = (n: number) => `${Math.floor(n * 100)} %`
// "001-PK-00020902" → "PK 20902"
const numeroPedido = (p: string) => p.replace(/^\d+-/, '').replace(/-0*/, ' ')

// Filtros (casillas): Retenidos y Aprobados se suman entre sí; Atrasados se cruza con ellos.
type Filtro = 'atrasados' | 'retenidos' | 'aprobados'
const FILTROS: { clave: Filtro; label: string; titulo: string }[] = [
  { clave: 'atrasados', label: 'Atrasados', titulo: 'Fecha de entrega ya vencida' },
  { clave: 'retenidos', label: 'Retenidos', titulo: 'Pedido retenido por cartera en Siesa' },
  { clave: 'aprobados', label: 'Aprobados', titulo: 'Pedido aprobado en Siesa' },
]
const conEstado = (p: PedidoListo, estado: string) => p.estados.some(e => e.toLowerCase() === estado)
const atrasado = (p: PedidoListo, hoy: Date) => !!p.fecha_entrega && new Date(p.fecha_entrega) < hoy
const cumple = (p: PedidoListo, f: Filtro, hoy: Date) =>
  f === 'atrasados' ? atrasado(p, hoy) : conEstado(p, f === 'retenidos' ? 'retenido' : 'aprobado')

const COLOR_ESTADO: Record<string, string> = {
  retenido: 'bg-amber-50 text-amber-700 ring-amber-200',
  aprobado: 'bg-emerald-50 text-emerald-700 ring-emerald-200',
}

type ErrorApi = { response?: { data?: { detail?: unknown } }; message?: string }
const mensajeError = (err: unknown): string => {
  const e = err as ErrorApi
  const detail = e?.response?.data?.detail
  return typeof detail === 'string' ? detail : String(e?.message ?? 'Error desconocido')
}

function Barra({ valor }: { valor: number }) {
  return (
    <div className="flex items-center gap-2">
      <div className="w-20 h-1.5 rounded-full bg-slate-100 overflow-hidden">
        <div className="h-full rounded-full bg-emerald-500" style={{ width: `${Math.min(valor, 1) * 100}%` }} />
      </div>
      <span className="text-xs font-semibold text-slate-700 tabular-nums w-10 text-right">{pct(valor)}</span>
    </div>
  )
}

function Detalle({ pedido }: { pedido: PedidoListo }) {
  return (
    <table className="w-full text-xs">
      <thead>
        <tr className="text-left text-slate-500 uppercase tracking-wide">
          <th className="px-2 py-1.5 font-semibold">Ítem</th>
          <th className="px-2 py-1.5 font-semibold">OPs</th>
          <th className="px-2 py-1.5 font-semibold text-right" title="Unidades terminadas ÷ unidades de sus OPs">Hecho / OP</th>
          <th className="px-2 py-1.5 font-semibold text-right">Despachado</th>
          <th className="px-2 py-1.5 font-semibold text-right">Pendiente</th>
          <th className="px-2 py-1.5 font-semibold text-right" title="Existencia en bodega según Siesa (ítem + marca)">En bodega</th>
          <th className="px-2 py-1.5 font-semibold text-right" title="Hecho y sin despachar, hasta lo pendiente">Listo</th>
          <th className="px-2 py-1.5 font-semibold text-right">Valor listo</th>
        </tr>
      </thead>
      <tbody>
        {pedido.items.map(i => {
          const sinOp = i.listo == null
          return (
            <tr key={i.item} className={`border-t border-slate-200/70 ${sinOp ? 'text-slate-400' : 'text-slate-700'}`}>
              <td className="px-2 py-1.5">
                <span className="font-medium">{i.item}</span>
                {i.marcas.length > 0 && <span className="text-slate-400"> · {i.marcas.join(', ')}</span>}
              </td>
              <td className="px-2 py-1.5 font-mono">{sinOp ? 'Sin OP' : i.ops.join(', ')}</td>
              <td className="px-2 py-1.5 text-right tabular-nums">
                {sinOp ? '—' : `${unidades(i.producido)} / ${unidades(i.cantidad_op)}`}
              </td>
              <td className="px-2 py-1.5 text-right tabular-nums">{unidades(i.despachado)}</td>
              <td className="px-2 py-1.5 text-right tabular-nums">{unidades(i.pendiente)}</td>
              <td className="px-2 py-1.5 text-right tabular-nums">{unidades(i.existencia)}</td>
              <td className="px-2 py-1.5 text-right tabular-nums">
                {sinOp ? 'No cuenta' : `${unidades(i.listo ?? 0)} (${pct(i.avance ?? 0)})`}
              </td>
              <td className="px-2 py-1.5 text-right tabular-nums whitespace-nowrap">
                {sinOp ? PESOS.format(i.valor_pendiente) : PESOS.format(i.valor_listo ?? 0)}
              </td>
            </tr>
          )
        })}
      </tbody>
    </table>
  )
}

export default function PedidosListos() {
  const { data, isLoading, error } = useQuery({
    // Bajo la llave 'gantt': se refresca cuando cambian las OPs en Siesa.
    queryKey: ['gantt', 'pedidos-listos', MINIMO],
    queryFn: () => getPedidosListos(MINIMO),
  })
  const [abiertos, setAbiertos] = useState<Set<string>>(new Set())
  const alternar = (p: string) => setAbiertos(prev => {
    const next = new Set(prev)
    if (next.has(p)) next.delete(p); else next.add(p)
    return next
  })
  const [filtros, setFiltros] = useState<Set<Filtro>>(new Set())
  const alternarFiltro = (f: Filtro) => setFiltros(prev => {
    const next = new Set(prev)
    if (next.has(f)) next.delete(f); else next.add(f)
    return next
  })

  if (isLoading) return <Loading label="Consultando pedidos en Siesa..." />
  const fallo = error ? mensajeError(error) : data?.error
  if (fallo) {
    return (
      <div className="bg-white rounded-2xl border border-slate-100 shadow-sm p-6 flex items-start gap-3 text-sm text-rose-700">
        <AlertTriangle size={18} className="shrink-0 mt-0.5" /> No se pudieron cargar los pedidos: {fallo}
      </div>
    )
  }

  const pedidos = data?.pedidos ?? []
  const hoy = startOfDay(new Date())
  const porEstado = [...filtros].filter(f => f !== 'atrasados')
  const visibles = pedidos.filter(p =>
    (!filtros.has('atrasados') || atrasado(p, hoy)) &&
    (porEstado.length === 0 || porEstado.some(f => cumple(p, f, hoy))))
  const vencidos = visibles.filter(p => atrasado(p, hoy))
  const suma = (ps: PedidoListo[], k: 'valor_listo' | 'valor_pendiente') => ps.reduce((s, p) => s + p[k], 0)

  const tarjetas = [
    { titulo: 'Pedidos listos', valor: String(visibles.length), nota: `con el ${MINIMO} % o más de lo pendiente ya hecho` },
    { titulo: 'Valor listo para despachar', valor: PESOS.format(suma(visibles, 'valor_listo')), nota: `de ${PESOS.format(suma(visibles, 'valor_pendiente'))} pendiente en esos pedidos` },
    { titulo: 'Con entrega vencida', valor: String(vencidos.length), nota: `${PESOS.format(suma(vencidos, 'valor_listo'))} listo` },
  ]

  return (
    <div className="space-y-4">
      <div className="bg-white rounded-2xl border border-slate-100 shadow-sm px-4 py-3 flex flex-wrap items-center gap-2">
        <span className="text-xs font-medium text-slate-500 uppercase tracking-wide mr-1">Filtrar</span>
        {FILTROS.map(f => {
          const ps = pedidos.filter(p => cumple(p, f.clave, hoy))
          const activo = filtros.has(f.clave)
          return (
            <label
              key={f.clave}
              title={f.titulo}
              className={`flex items-center gap-2 px-3 py-1.5 rounded-xl border text-sm cursor-pointer select-none transition ${
                activo ? 'bg-blue-50 border-blue-200 text-blue-800' : 'border-slate-200 text-slate-600 hover:bg-slate-50'
              }`}
            >
              <input
                type="checkbox"
                checked={activo}
                onChange={() => alternarFiltro(f.clave)}
                className="w-4 h-4 accent-blue-600 cursor-pointer"
              />
              <span className="font-medium">{f.label}</span>
              <span className="text-xs text-slate-400 tabular-nums">
                {ps.length} · {PESOS.format(suma(ps, 'valor_listo'))}
              </span>
            </label>
          )
        })}
        {filtros.size > 0 && (
          <button type="button" onClick={() => setFiltros(new Set())} className="ml-1 text-xs text-slate-500 hover:text-slate-700 underline">
            Quitar filtros
          </button>
        )}
      </div>

      <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
        {tarjetas.map(t => (
          <div key={t.titulo} className="bg-white rounded-2xl border border-slate-100 shadow-sm px-5 py-4">
            <p className="text-xs font-medium text-slate-500 uppercase tracking-wide">{t.titulo}</p>
            <p className="text-2xl font-bold text-slate-800 mt-1 tabular-nums">{t.valor}</p>
            <p className="text-xs text-slate-400 mt-0.5">{t.nota}</p>
          </div>
        ))}
      </div>

      <div className="bg-white rounded-2xl border border-slate-100 shadow-sm overflow-hidden">
        <div className="flex flex-wrap items-center justify-between gap-2 px-5 py-3 border-b border-slate-100 bg-slate-50">
          <h2 className="flex items-center gap-2 font-semibold text-slate-700">
            <PackageCheck size={18} className="text-emerald-600" /> Pedidos listos para despachar
          </h2>
          {data?.actualizado && (
            <span className="text-xs text-slate-400">
              Pedidos de Siesa consultados {formatDistanceToNow(new Date(data.actualizado), { locale: es, addSuffix: true })}
            </span>
          )}
        </div>

        {visibles.length === 0 ? (
          <p className="px-5 py-10 text-center text-sm text-slate-400">
            {pedidos.length === 0
              ? `Ningún pedido activo tiene todavía el ${MINIMO} % de lo pendiente hecho.`
              : 'Ningún pedido cumple los filtros marcados.'}
          </p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="text-left text-xs text-slate-500 uppercase tracking-wide border-b border-slate-100">
                  <th className="w-8" />
                  <th className="px-3 py-2 font-semibold">Pedido</th>
                  <th className="px-3 py-2 font-semibold">Cliente</th>
                  <th className="px-3 py-2 font-semibold">Vendedor</th>
                  <th className="px-3 py-2 font-semibold">Entrega</th>
                  <th className="px-3 py-2 font-semibold">Estado</th>
                  <th className="px-3 py-2 font-semibold">Listo</th>
                  <th className="px-3 py-2 font-semibold text-right">Valor listo</th>
                </tr>
              </thead>
              <tbody>
                {visibles.map(p => {
                  const abierto = abiertos.has(p.pedido)
                  const vencido = atrasado(p, hoy)
                  return (
                    <Fragment key={p.pedido}>
                      <tr
                        onClick={() => alternar(p.pedido)}
                        className={`border-t border-slate-100 cursor-pointer ${abierto ? 'bg-slate-50' : 'hover:bg-slate-50/70'}`}
                      >
                        <td className="pl-3 text-slate-400">{abierto ? <ChevronDown size={16} /> : <ChevronRight size={16} />}</td>
                        <td className="px-3 py-2.5 font-mono font-semibold text-slate-700 whitespace-nowrap" title={p.pedido}>
                          {numeroPedido(p.pedido)}
                        </td>
                        <td className="px-3 py-2.5 text-slate-700 max-w-[280px] truncate" title={p.cliente ?? ''}>{p.cliente || '—'}</td>
                        <td className="px-3 py-2.5 text-slate-500 max-w-[200px] truncate" title={p.vendedor ?? ''}>{p.vendedor || '—'}</td>
                        <td className={`px-3 py-2.5 whitespace-nowrap ${vencido ? 'text-rose-600 font-semibold' : 'text-slate-600'}`}>
                          {fmtFecha(p.fecha_entrega)}{vencido && <span className="ml-1 text-[11px] font-medium">· vencida</span>}
                        </td>
                        <td className="px-3 py-2.5">
                          <div className="flex flex-wrap gap-1">
                            {p.estados.map(e => (
                              <span
                                key={e}
                                className={`text-[11px] font-semibold px-1.5 py-0.5 rounded ring-1 ring-inset ${COLOR_ESTADO[e.toLowerCase()] ?? 'bg-slate-50 text-slate-600 ring-slate-200'}`}
                              >
                                {e}
                              </span>
                            ))}
                          </div>
                        </td>
                        <td className="px-3 py-2.5"><Barra valor={p.avance} /></td>
                        <td className="px-3 py-2.5 text-right whitespace-nowrap">
                          <span className="font-semibold text-slate-800 tabular-nums">{PESOS.format(p.valor_listo)}</span>
                          {p.valor_pendiente - p.valor_listo >= 1 && (
                            <span className="block text-[11px] text-slate-400 tabular-nums">de {PESOS.format(p.valor_pendiente)}</span>
                          )}
                          {p.valor_sin_op >= 1 && (
                            <span className="block text-[11px] text-slate-400 tabular-nums" title="Ítems del pedido sin OP: no se suman">
                              + {PESOS.format(p.valor_sin_op)} sin OP
                            </span>
                          )}
                        </td>
                      </tr>
                      {abierto && (
                        <tr className="bg-slate-50/80">
                          <td />
                          <td colSpan={7} className="px-3 pb-3">
                            <Detalle pedido={p} />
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

        <p className="px-5 py-3 border-t border-slate-100 text-xs text-slate-400 leading-relaxed">
          Pedidos activos en Siesa, sin importar si la cartera los tiene retenidos o aprobados. De cada ítem con OP,
          <b className="font-semibold text-slate-500"> listo</b> es lo hecho que aún no se ha despachado: lo que terminaron
          sus OPs menos lo ya despachado, o lo que hay en bodega si es más, hasta lo pendiente. Aparece el pedido cuando lo
          listo cubre el {MINIMO} % o más de lo pendiente de sus ítems con OP. Los ítems sin OP se muestran aparte y no se suman.
        </p>
      </div>
    </div>
  )
}
