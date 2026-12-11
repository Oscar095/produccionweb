import { useState } from 'react'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { format, isToday, isTomorrow, parseISO } from 'date-fns'
import { es } from 'date-fns/locale'
import {
  CalendarClock, Play, Loader2, ChevronDown, ChevronRight, AlertTriangle,
} from 'lucide-react'
import {
  getCierreAuto, ejecutarCierreAuto,
  CierreAutoEstado, CierreAutoCorrida, CierreAutoResultado, CierreAutoEstadoCorrida,
} from '../api/planning'
import { invalidarConsultasDeOps, OPS_LIVE_KEY } from '../hooks/useOpsLive'

const CIERRE_AUTO_KEY = ['cierre-auto'] as const

const fmtNum = (n?: number | null) => (n == null ? '—' : n.toLocaleString('es-CO'))
const fmtHora = (iso: string) => format(parseISO(iso), 'h:mm a', { locale: es })
const fmtFechaHora = (iso: string) => format(parseISO(iso), "d MMM yyyy, h:mm a", { locale: es })

function textoProxima(e: CierreAutoEstado): string {
  if (!e.activo) return 'Desactivado (CIERRE_AUTO_ACTIVO=0)'
  if (!e.proxima_ejecucion) return '—'
  const p = parseISO(e.proxima_ejecucion)
  if (p.getTime() <= Date.now()) return 'Pendiente la de hoy · se ejecuta en los próximos minutos'
  if (isToday(p)) return `Hoy, ${fmtHora(e.proxima_ejecucion)}`
  if (isTomorrow(p)) return `Mañana, ${fmtHora(e.proxima_ejecucion)}`
  return fmtFechaHora(e.proxima_ejecucion)
}

const ESTADO_CORRIDA: Record<CierreAutoEstadoCorrida, { label: string; cls: string }> = {
  ok:       { label: 'Completa',  cls: 'bg-emerald-100 text-emerald-700' },
  parcial:  { label: 'Parcial',   cls: 'bg-amber-100 text-amber-700' },
  error:    { label: 'Error',     cls: 'bg-rose-100 text-rose-700' },
  en_curso: { label: 'En curso',  cls: 'bg-sky-100 text-sky-700' },
}

const RESULTADO: Record<CierreAutoResultado, { label: string; cls: string }> = {
  cerrada:       { label: 'Cerrada',       cls: 'bg-emerald-100 text-emerald-700' },
  fallida:       { label: 'Rechazada',     cls: 'bg-rose-100 text-rose-700' },
  sin_confirmar: { label: 'Sin confirmar', cls: 'bg-amber-100 text-amber-700' },
  enviada:       { label: 'Enviada',       cls: 'bg-slate-100 text-slate-600' },
}

function Badge({ label, cls }: { label: string; cls: string }) {
  return <span className={`inline-block px-2 py-0.5 rounded-full text-[11px] font-medium ${cls}`}>{label}</span>
}

function resumenCorrida(c: CierreAutoCorrida): string {
  if (c.estado === 'en_curso') return 'en curso…'
  if (c.estado === 'error' && !c.candidatas) return c.error ?? 'error'
  if (!c.candidatas) return 'ninguna OP cumplía la regla'
  const partes = [`${c.cerradas} de ${c.candidatas} cerrada${c.candidatas === 1 ? '' : 's'}`]
  if (c.fallidas) partes.push(`${c.fallidas} rechazada${c.fallidas === 1 ? '' : 's'} por Siesa`)
  if (c.sin_confirmar) partes.push(`${c.sin_confirmar} sin confirmar`)
  return partes.join(' · ')
}

function mensajeEjecucion(c: CierreAutoCorrida): string {
  const partes = [`Cierre automático: ${resumenCorrida(c)}.`]
  const rechazadas = c.ops.filter(o => o.resultado === 'fallida')
  if (rechazadas.length) {
    const MAX = 15
    const lineas = rechazadas.slice(0, MAX).map(o => `• OP ${o.op_docto}: ${o.error ?? ''}`)
    if (rechazadas.length > MAX) lineas.push(`… y ${rechazadas.length - MAX} más`)
    partes.push(`Rechazadas por Siesa:\n${lineas.join('\n')}`)
  }
  if (c.error && c.candidatas) partes.push(c.error)
  return partes.join('\n\n')
}

/**
 * Panel del cierre automático diario (backend: services/cierre_auto.py): cuándo
 * corre, qué OPs cumplen hoy la regla y qué hicieron las últimas corridas.
 */
export default function CierreAutomatico() {
  const qc = useQueryClient()
  const [verCandidatas, setVerCandidatas] = useState(false)
  const [verHistorial, setVerHistorial] = useState(false)
  const [corridaAbierta, setCorridaAbierta] = useState<number | null>(null)

  const { data, isLoading, error } = useQuery<CierreAutoEstado>({
    queryKey: CIERRE_AUTO_KEY,
    queryFn: getCierreAuto,
    refetchInterval: 60_000,
  })

  const mutEjecutar = useMutation({
    mutationFn: ejecutarCierreAuto,
    onSettled: (resp, err) => {
      qc.invalidateQueries({ queryKey: CIERRE_AUTO_KEY })
      invalidarConsultasDeOps(qc)
      qc.invalidateQueries({ queryKey: OPS_LIVE_KEY })
      if (err || !resp) {
        const e = err as { response?: { data?: { detail?: unknown } }, message?: string } | null
        const detail = e?.response?.data?.detail
        alert(`No se pudo ejecutar el cierre automático:\n${typeof detail === 'string' ? detail : e?.message ?? 'Error desconocido'}`)
        return
      }
      alert(mensajeEjecucion(resp))
    },
  })

  if (isLoading) {
    return (
      <div className="bg-white rounded-2xl shadow-sm border border-slate-200 p-4 mb-4 text-sm text-slate-500 flex items-center">
        <Loader2 size={15} className="animate-spin mr-2" /> Cargando cierre automático…
      </div>
    )
  }
  if (error || !data) {
    return (
      <div className="bg-white rounded-2xl shadow-sm border border-slate-200 p-4 mb-4 text-sm text-rose-600 flex items-center gap-2">
        <AlertTriangle size={15} /> No se pudo cargar el estado del cierre automático.
      </div>
    )
  }

  const umbral = `${data.umbral_pct.toLocaleString('es-CO')} %`
  const ultima = data.corridas[0]
  const nCand = data.candidatas.length

  const onEjecutar = () => {
    const msg = nCand
      ? `Se sincronizará con Siesa y se cerrarán las OPs con pendiente menor al ${umbral} (hoy: ${nCand}). ¿Continuar?`
      : `Se sincronizará con Siesa y se cerrarán las OPs con pendiente menor al ${umbral} (ahora no hay ninguna). ¿Continuar?`
    if (confirm(msg)) mutEjecutar.mutate()
  }

  return (
    <div className="bg-white rounded-2xl shadow-sm border border-slate-200 mb-4 overflow-hidden">
      <div className="p-4 flex items-start justify-between flex-wrap gap-3">
        <div className="space-y-1.5 min-w-0">
          <div className="flex items-center gap-2 flex-wrap">
            <CalendarClock size={18} className="text-emerald-600" />
            <h2 className="text-base font-semibold text-slate-800">Cierre automático</h2>
            <Badge
              label={data.activo ? 'Activo' : 'Desactivado'}
              cls={data.activo ? 'bg-emerald-100 text-emerald-700' : 'bg-slate-100 text-slate-500'}
            />
            <span className="text-xs text-slate-500">
              Todos los días a las {data.hora} (hora Colombia) cierra en Siesa las OPs con pendiente menor al {umbral} de lo ordenado.
            </span>
          </div>

          <div className="text-sm text-slate-600 flex items-center gap-x-4 gap-y-1 flex-wrap">
            <span><span className="text-slate-400">Próxima:</span> {textoProxima(data)}</span>
            <button
              onClick={() => setVerCandidatas(v => !v)}
              className="inline-flex items-center gap-1 text-emerald-700 hover:text-emerald-800"
            >
              {verCandidatas ? <ChevronDown size={14} /> : <ChevronRight size={14} />}
              Hoy cumplen la regla: <b>{nCand}</b> OP{nCand === 1 ? '' : 's'}
            </button>
          </div>

          <div className="text-sm text-slate-600 flex items-center gap-x-2 gap-y-1 flex-wrap">
            <span className="text-slate-400">Última:</span>
            {ultima ? (
              <>
                <span>{fmtFechaHora(ultima.inicio)}</span>
                <Badge {...ESTADO_CORRIDA[ultima.estado]} />
                <span className="truncate max-w-xl" title={resumenCorrida(ultima)}>{resumenCorrida(ultima)}</span>
                <button
                  onClick={() => setVerHistorial(v => !v)}
                  className="inline-flex items-center gap-1 text-emerald-700 hover:text-emerald-800"
                >
                  {verHistorial ? <ChevronDown size={14} /> : <ChevronRight size={14} />}
                  Historial
                </button>
              </>
            ) : (
              <span>todavía no ha corrido</span>
            )}
          </div>
        </div>

        <button
          onClick={onEjecutar}
          disabled={mutEjecutar.isPending}
          className="flex items-center gap-2 px-4 py-2 rounded-xl border border-emerald-300 text-emerald-700 hover:bg-emerald-50 disabled:opacity-50 disabled:cursor-not-allowed text-sm font-medium transition-all"
        >
          {mutEjecutar.isPending ? <Loader2 size={15} className="animate-spin" /> : <Play size={15} />}
          {mutEjecutar.isPending ? 'Ejecutando…' : 'Ejecutar ahora'}
        </button>
      </div>

      {verCandidatas && (
        <div className="border-t border-slate-100 overflow-x-auto">
          {nCand === 0 ? (
            <p className="p-4 text-sm text-slate-400">Ninguna OP abierta cumple la regla en este momento.</p>
          ) : (
            <table className="w-full text-sm">
              <thead className="bg-slate-50 text-slate-600 text-xs uppercase tracking-wide">
                <tr>
                  <th className="px-3 py-2 text-left">OP</th>
                  <th className="px-3 py-2 text-left">Item</th>
                  <th className="px-3 py-2 text-left">Marca</th>
                  <th className="px-3 py-2 text-right">Producido</th>
                  <th className="px-3 py-2 text-right">Ordenado</th>
                  <th className="px-3 py-2 text-right">Pendiente</th>
                </tr>
              </thead>
              <tbody>
                {data.candidatas.map(c => (
                  <tr key={c.docto} className="border-t border-slate-100">
                    <td className="px-3 py-1.5 font-mono font-semibold text-slate-800">{c.docto}</td>
                    <td className="px-3 py-1.5 text-slate-700 max-w-xs truncate" title={c.item ?? ''}>{c.item ?? '—'}</td>
                    <td className="px-3 py-1.5 text-slate-600">{c.marca ?? '—'}</td>
                    <td className="px-3 py-1.5 text-right tabular-nums">{fmtNum(c.cant_consumida)}</td>
                    <td className="px-3 py-1.5 text-right tabular-nums">{fmtNum(c.cantidad)}</td>
                    <td className="px-3 py-1.5 text-right tabular-nums">
                      {c.pendiente > 0
                        ? `${fmtNum(c.pendiente)} (${c.pct_pendiente.toLocaleString('es-CO')} %)`
                        : <span className="text-emerald-700">completa ({c.pct_avance.toLocaleString('es-CO')} %)</span>}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      )}

      {verHistorial && data.corridas.length > 0 && (
        <div className="border-t border-slate-100 divide-y divide-slate-100">
          {data.corridas.map(c => {
            const abierta = corridaAbierta === c.id
            return (
              <div key={c.id}>
                <button
                  onClick={() => setCorridaAbierta(abierta ? null : c.id)}
                  className="w-full px-4 py-2 flex items-center gap-3 text-sm text-left hover:bg-slate-50"
                >
                  {abierta ? <ChevronDown size={14} className="text-slate-400" /> : <ChevronRight size={14} className="text-slate-400" />}
                  <span className="w-44 shrink-0 text-slate-700">{fmtFechaHora(c.inicio)}</span>
                  <span className="w-40 shrink-0 text-xs text-slate-500">
                    {c.disparador === 'programado' ? 'Programado' : `Manual${c.usuario ? ` · ${c.usuario}` : ''}`}
                  </span>
                  <Badge {...ESTADO_CORRIDA[c.estado]} />
                  <span className="text-slate-600 truncate" title={resumenCorrida(c)}>{resumenCorrida(c)}</span>
                </button>
                {abierta && (
                  <div className="px-4 pb-3 pl-11">
                    {c.error && <p className="text-xs text-rose-600 mb-2">{c.error}</p>}
                    {c.ops.length === 0 ? (
                      <p className="text-xs text-slate-400">Sin OPs.</p>
                    ) : (
                      <table className="w-full text-xs">
                        <thead className="text-slate-500">
                          <tr>
                            <th className="py-1 pr-3 text-left font-medium">OP</th>
                            <th className="py-1 pr-3 text-left font-medium">Item</th>
                            <th className="py-1 pr-3 text-right font-medium">Producido / Ordenado</th>
                            <th className="py-1 pr-3 text-right font-medium">Pend.</th>
                            <th className="py-1 pr-3 text-left font-medium">Resultado</th>
                          </tr>
                        </thead>
                        <tbody>
                          {c.ops.map(o => (
                            <tr key={o.op_docto} className="border-t border-slate-100 align-top">
                              <td className="py-1 pr-3 font-mono font-semibold text-slate-800">{o.op_docto}</td>
                              <td className="py-1 pr-3 text-slate-700 max-w-xs truncate" title={o.item ?? ''}>{o.item ?? '—'}</td>
                              <td className="py-1 pr-3 text-right tabular-nums">{fmtNum(o.cant_consumida)} / {fmtNum(o.cantidad)}</td>
                              <td className="py-1 pr-3 text-right tabular-nums">{o.pct_pendiente != null ? `${o.pct_pendiente.toLocaleString('es-CO')} %` : '—'}</td>
                              <td className="py-1 pr-3">
                                <Badge {...RESULTADO[o.resultado]} />
                                {o.error && <span className="ml-2 text-rose-600">{o.error}</span>}
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    )}
                  </div>
                )}
              </div>
            )
          })}
        </div>
      )}
    </div>
  )
}
