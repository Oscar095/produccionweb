import { useState, useEffect } from 'react'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { format } from 'date-fns'
import {
  Activity, CalendarClock, CheckCircle, Clock, Loader2, ListChecks, MessageSquareText,
  Package, Plus, Timer, User, Users, Wrench, X,
} from 'lucide-react'
import { getTicket, updateTicket, getBitacora, createBitacora, getRepuestos } from '../../api/maintenance'
import { getOperarios } from '../../api/production'
import { CAPTURA_MANTENIMIENTO } from '../../config/features'
import Loading from '../Loading'
import {
  ESTADO_CONFIG, INPUT, SELECT, TEXTAREA, claseAsunto, claseTipoBitacora, fmtDuracion, nombrePropio,
  type BitacoraEntry, type Operario, type Repuesto, type Ticket,
} from './comun'

export function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="space-y-1">
      <label className="text-xs font-semibold text-slate-500 uppercase tracking-wide">{label}</label>
      {children}
    </div>
  )
}

function Dato({ label, children, icon }: { label: string; children: React.ReactNode; icon?: React.ReactNode }) {
  return (
    <div className="min-w-0">
      <p className="text-[11px] font-medium text-slate-400 uppercase tracking-wide flex items-center gap-1">{icon}{label}</p>
      <div className="text-sm text-slate-700 font-medium break-words">{children}</div>
    </div>
  )
}

const fmtFecha = (iso: string) => format(new Date(iso), 'dd/MM/yyyy HH:mm')

/**
 * Panel lateral con el detalle de un ticket de mantenimiento y su bitácora completa
 * (qué se hizo, quién y cuándo). `inicial` (el ticket de la lista) lo muestra al instante
 * mientras llega el detalle.
 */
export default function TicketDetalle({ ticketId, inicial, onClose }: {
  ticketId: number
  inicial?: Ticket
  onClose: () => void
}) {
  const qc = useQueryClient()
  const [addingEntry, setAddingEntry] = useState(false)
  const [repSearch, setRepSearch] = useState('')
  const [entryForm, setEntryForm] = useState({
    fecha: format(new Date(), "yyyy-MM-dd'T'HH:mm"),
    row_mecanico: '',
    bitacora: '',
    observaciones: '',
    Tipo: '',
    id_repuesto: '',
    cantidad: '',
  })
  const [updatingEstado, setUpdatingEstado] = useState(false)
  const [nuevoEstado, setNuevoEstado] = useState('')
  const [fechaSolucion, setFechaSolucion] = useState('')

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') onClose() }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [onClose])

  const { data: ticket, isLoading } = useQuery<Ticket>({
    queryKey: ['ticket', ticketId],
    queryFn: () => getTicket(ticketId),
    placeholderData: inicial,
  })
  const { data: bitacoras = [], isLoading: cargandoBitacora } = useQuery<BitacoraEntry[]>({
    queryKey: ['bitacora', ticketId],
    queryFn: () => getBitacora(ticketId),
  })
  const { data: repuestos = [] } = useQuery<Repuesto[]>({
    queryKey: ['repuestos', repSearch],
    queryFn: () => getRepuestos(repSearch || undefined),
    enabled: CAPTURA_MANTENIMIENTO && repSearch.length >= 2,
  })
  const { data: operariosModal = [] } = useQuery<Operario[]>({
    queryKey: ['mecanicos'],
    queryFn: () => getOperarios({ mecanicos_only: true }),
    enabled: CAPTURA_MANTENIMIENTO,
  })

  const mutBitacora = useMutation({
    mutationFn: (data: unknown) => createBitacora(ticketId, data),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['bitacora', ticketId] })
      qc.invalidateQueries({ queryKey: ['tickets'] })
      qc.invalidateQueries({ queryKey: ['tickets-activos'] })
      setAddingEntry(false)
      setEntryForm({ fecha: format(new Date(), "yyyy-MM-dd'T'HH:mm"), row_mecanico: '', bitacora: '', observaciones: '', Tipo: '', id_repuesto: '', cantidad: '' })
      setRepSearch('')
    },
  })

  const mutUpdate = useMutation({
    mutationFn: (data: unknown) => updateTicket(ticketId, data),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['ticket', ticketId] })
      qc.invalidateQueries({ queryKey: ['tickets'] })
      qc.invalidateQueries({ queryKey: ['tickets-activos'] })
      setUpdatingEstado(false)
    },
  })

  // En AppSheet el rechazo se guarda como "Pruebas No Aprobadas".
  const hasEnPruebas = bitacoras.some(b => b.Tipo === 'En Pruebas')
  const hasResult    = bitacoras.some(b => b.Tipo === 'Pruebas Aprobadas' || b.Tipo === 'Pruebas No Aprobadas' || b.Tipo === 'Pruebas Rechazadas')

  const QUICK_ACTIONS = [
    {
      tipo: 'En Pruebas',
      label: 'En Pruebas',
      desc: 'Máquina en pruebas de funcionamiento',
      enabled: !hasEnPruebas && !hasResult,
      color: 'bg-amber-50 border-amber-200 text-amber-800 hover:bg-amber-100 disabled:opacity-40',
    },
    {
      tipo: 'Pruebas Aprobadas',
      label: 'Pruebas Aprobadas',
      desc: 'Pruebas aprobadas. Máquina lista para producción',
      enabled: hasEnPruebas && !hasResult,
      color: 'bg-emerald-50 border-emerald-200 text-emerald-800 hover:bg-emerald-100 disabled:opacity-40',
    },
    {
      tipo: 'Pruebas No Aprobadas',
      label: 'Pruebas No Aprobadas',
      desc: 'Pruebas no aprobadas. Máquina requiere intervención adicional',
      enabled: hasEnPruebas && !hasResult,
      color: 'bg-rose-50 border-rose-200 text-rose-800 hover:bg-rose-100 disabled:opacity-40',
    },
  ]

  const handleQuickAction = (tipo: string, desc: string) => {
    setEntryForm(f => ({
      ...f,
      Tipo: tipo,
      bitacora: desc,
      fecha: format(new Date(), "yyyy-MM-dd'T'HH:mm"),
      row_mecanico: '',
      observaciones: '',
      id_repuesto: '',
      cantidad: '',
    }))
    setAddingEntry(true)
  }

  const setEF = (k: string, v: string) => setEntryForm(f => ({ ...f, [k]: v }))

  const handleAddEntry = () => {
    mutBitacora.mutate({
      fecha: entryForm.fecha,
      row_mecanico: Number(entryForm.row_mecanico),
      bitacora: entryForm.bitacora,
      observaciones: entryForm.observaciones || undefined,
      Tipo: entryForm.Tipo || undefined,
      id_repuesto: entryForm.id_repuesto ? Number(entryForm.id_repuesto) : undefined,
      cantidad: entryForm.cantidad ? Number(entryForm.cantidad) : undefined,
    })
  }

  const handleUpdateEstado = () => {
    const payload: Record<string, unknown> = { row_estado: Number(nuevoEstado) }
    if (fechaSolucion) payload.fecha_solucion = fechaSolucion
    mutUpdate.mutate(payload)
  }

  const cerrarAlFondo = (e: React.MouseEvent) => { if (e.target === e.currentTarget) onClose() }

  if (isLoading || !ticket) {
    return (
      <div className="fixed inset-0 bg-slate-900/50 backdrop-blur-sm flex items-center justify-center z-50" onClick={cerrarAlFondo}>
        <div className="bg-white rounded-2xl px-12 py-10 min-w-[320px] shadow-2xl">
          <Loading label="Cargando ticket..." fullPanel={false} />
        </div>
      </div>
    )
  }

  const cfg = ESTADO_CONFIG[ticket.row_estado ?? 1] ?? ESTADO_CONFIG[1]
  const abierto = ticket.row_estado === 1
  const mecanicosBitacora = [...new Set(bitacoras.map(b => nombrePropio(b.mecanico_nombre)).filter(Boolean))]
  const primera = bitacoras[0]

  return (
    <div className="fixed inset-0 bg-slate-900/50 backdrop-blur-sm flex items-center justify-end z-50" onClick={cerrarAlFondo}>
      <div className="bg-slate-50 h-full w-full max-w-full md:max-w-xl flex flex-col shadow-2xl overflow-hidden">
        {/* Encabezado */}
        <div className="bg-gradient-to-br from-slate-800 via-blue-900 to-blue-800 px-6 pt-5 pb-6">
          <div className="flex items-start justify-between gap-3">
            <div className="min-w-0 flex-1">
              <div className="flex items-center gap-2 mb-1">
                <Wrench size={14} className="text-blue-300" />
                <span className="text-blue-300 text-xs font-medium uppercase tracking-widest">Ticket {ticket.ticket}</span>
              </div>
              <h3 className="text-xl font-bold text-white truncate">{ticket.maquina_nombre || 'Máquina sin nombre'}</h3>
              <div className="flex items-center gap-2 mt-2 flex-wrap">
                <span className={`text-xs px-2.5 py-0.5 rounded-full font-bold inline-flex items-center gap-1 ${cfg.color}`}>
                  <cfg.Icon size={12} /> {cfg.label}
                </span>
                {ticket.asunto && (
                  <span className={`text-xs px-2.5 py-0.5 rounded-full font-semibold ${claseAsunto(ticket.asunto)}`}>{ticket.asunto}</span>
                )}
              </div>
            </div>
            <button onClick={onClose} title="Cerrar (Esc)" className="p-1.5 rounded-lg bg-white/10 hover:bg-white/20 text-white border border-white/20 transition shrink-0">
              <X size={18} />
            </button>
          </div>
        </div>

        <div className="flex-1 overflow-y-auto px-6 -mt-3 pb-6 space-y-4">
          {/* Detalle del ticket */}
          <div className="bg-white rounded-2xl border border-slate-100 shadow-sm p-5 space-y-4">
            <div className="grid grid-cols-2 gap-x-4 gap-y-3">
              <Dato label="Apertura" icon={<CalendarClock size={11} />}>{fmtFecha(ticket.fecha)}</Dato>
              {/* AppSheet llena fecha_solucion al crear el ticket: mientras está abierto no es el cierre. */}
              <Dato label={abierto ? 'Estado' : 'Cierre'} icon={<CheckCircle size={11} />}>
                {abierto
                  ? <span className="text-rose-600">Sigue abierto</span>
                  : ticket.fecha_solucion ? <span className="text-emerald-700">{fmtFecha(ticket.fecha_solucion)}</span> : '—'}
              </Dato>
              <Dato label={abierto ? 'Tiempo parada (hasta ahora)' : 'Tiempo parada'} icon={<Timer size={11} />}>
                <span className={abierto ? 'text-amber-700' : ''}>
                  {abierto ? fmtDuracion(ticket.fecha) : ticket.fecha_solucion ? fmtDuracion(ticket.fecha, ticket.fecha_solucion) : '—'}
                </span>
              </Dato>
              <Dato label="Primera atención" icon={<Clock size={11} />}>
                {primera
                  ? <>{fmtDuracion(ticket.fecha, primera.fecha)} <span className="text-slate-400 font-normal">después de abrir</span></>
                  : <span className="text-slate-400 font-normal">{cargandoBitacora ? '…' : 'Sin registro en bitácora'}</span>}
              </Dato>
              <Dato label="Asunto">{ticket.asunto || '—'}</Dato>
              <Dato label="Motivo">{ticket.motivo || '—'}</Dato>
              <Dato label="Reportado por" icon={<User size={11} />}>{nombrePropio(ticket.operario_nombre) || '—'}</Dato>
              <Dato label="Mecánico asignado" icon={<Wrench size={11} />}>
                {nombrePropio(ticket.mecanico_nombre) || <span className="text-slate-400 font-normal">Sin asignar</span>}
              </Dato>
              {mecanicosBitacora.length > 0 && (
                <div className="col-span-2">
                  <Dato label="Intervinieron (bitácora)" icon={<Users size={11} />}>{mecanicosBitacora.join(', ')}</Dato>
                </div>
              )}
            </div>
            <div className="pt-3 border-t border-slate-100">
              <p className="text-[11px] font-medium text-slate-400 uppercase tracking-wide mb-1 flex items-center gap-1">
                <MessageSquareText size={11} /> Descripción del problema
              </p>
              {ticket.descripcion_problema
                ? <p className="text-sm text-slate-700 whitespace-pre-line">{ticket.descripcion_problema}</p>
                : <p className="text-sm text-slate-400">Sin descripción</p>}
            </div>
          </div>

          {/* Actualizar estado */}
          {CAPTURA_MANTENIMIENTO && abierto && (
            <div className="bg-white rounded-2xl border border-slate-100 shadow-sm p-5">
              {!updatingEstado ? (
                <button onClick={() => { setUpdatingEstado(true); setNuevoEstado('2') }}
                  className="text-sm text-blue-600 hover:text-blue-700 font-semibold inline-flex items-center gap-2">
                  <CheckCircle size={15} /> Cambiar estado del ticket
                </button>
              ) : (
                <div className="space-y-3">
                  <div className="flex items-center gap-2 mb-1">
                    <Activity size={15} className="text-slate-400" />
                    <span className="text-sm font-semibold text-slate-600 uppercase tracking-wide">Actualizar estado</span>
                  </div>
                  <Field label="Nuevo estado">
                    <select className={SELECT} value={nuevoEstado} onChange={e => setNuevoEstado(e.target.value)}>
                      <option value="2">Solucionado</option>
                      <option value="3">Cancelado</option>
                    </select>
                  </Field>
                  {nuevoEstado === '2' && (
                    <Field label="Fecha de solución">
                      <input type="datetime-local" className={INPUT} value={fechaSolucion}
                        onChange={e => setFechaSolucion(e.target.value)} />
                    </Field>
                  )}
                  <div className="flex gap-2 pt-1">
                    <button onClick={handleUpdateEstado} disabled={mutUpdate.isPending}
                      className="px-4 py-2 bg-blue-600 text-white rounded-xl text-sm font-medium hover:bg-blue-700 disabled:opacity-50 shadow-sm transition">
                      {mutUpdate.isPending ? 'Guardando...' : 'Confirmar'}
                    </button>
                    <button onClick={() => setUpdatingEstado(false)}
                      className="px-4 py-2 bg-white border border-slate-200 text-slate-700 rounded-xl text-sm font-medium hover:bg-slate-50 transition">
                      Cancelar
                    </button>
                  </div>
                </div>
              )}
            </div>
          )}

          {/* Bitácora */}
          <div className="bg-white rounded-2xl border border-slate-100 shadow-sm p-5 space-y-4">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2">
                <ListChecks size={15} className="text-slate-400" />
                <span className="text-sm font-semibold text-slate-600 uppercase tracking-wide">
                  Bitácora{!cargandoBitacora && ` (${bitacoras.length})`}
                </span>
              </div>
              {CAPTURA_MANTENIMIENTO && (
                <button onClick={() => setAddingEntry(v => !v)}
                  className="flex items-center gap-1 text-xs text-blue-600 hover:text-blue-700 font-semibold">
                  <Plus size={14} /> Agregar entrada
                </button>
              )}
            </div>

            {/* Botones de flujo de pruebas */}
            {CAPTURA_MANTENIMIENTO && <div className="flex gap-2 flex-wrap">
              {QUICK_ACTIONS.map(action => (
                <button
                  key={action.tipo}
                  disabled={!action.enabled}
                  onClick={() => handleQuickAction(action.tipo, action.desc)}
                  className={`text-xs px-3 py-1.5 rounded-full border font-bold transition ${action.color}`}
                >
                  {action.label}
                </button>
              ))}
            </div>}

            {/* Formulario nueva entrada */}
            {CAPTURA_MANTENIMIENTO && addingEntry && (
              <div className="border border-blue-100 rounded-2xl p-4 space-y-3 bg-blue-50/60">
                <div className="grid grid-cols-2 gap-3">
                  <Field label="Fecha">
                    <input type="datetime-local" className={INPUT} value={entryForm.fecha}
                      onChange={e => setEF('fecha', e.target.value)} />
                  </Field>
                  <Field label="Tipo">
                    <select className={SELECT} value={entryForm.Tipo} onChange={e => setEF('Tipo', e.target.value)}>
                      <option value="">Actividad</option>
                      <option value="En Pruebas">En Pruebas</option>
                      <option value="Pruebas Aprobadas">Pruebas Aprobadas</option>
                      <option value="Pruebas No Aprobadas">Pruebas No Aprobadas</option>
                      <option value="Repuesto Usado">Repuesto Usado</option>
                    </select>
                  </Field>
                </div>
                <Field label="Mecánico *">
                  <select className={SELECT} value={entryForm.row_mecanico}
                    onChange={e => setEF('row_mecanico', e.target.value)}>
                    <option value="">Seleccionar mecánico...</option>
                    {operariosModal.map(o => (
                      <option key={o.Id} value={o.Id}>{o.nombre_operario}</option>
                    ))}
                  </select>
                </Field>
                <Field label="Descripción *">
                  <textarea rows={2} className={TEXTAREA} value={entryForm.bitacora}
                    onChange={e => setEF('bitacora', e.target.value)} />
                </Field>
                <Field label="Observaciones">
                  <textarea rows={2} className={TEXTAREA} value={entryForm.observaciones}
                    onChange={e => setEF('observaciones', e.target.value)} />
                </Field>
                <Field label="Buscar repuesto">
                  <input className={INPUT} placeholder="Escriba al menos 2 caracteres..."
                    value={repSearch} onChange={e => setRepSearch(e.target.value)} />
                </Field>
                {repuestos.length > 0 && (
                  <Field label="Repuesto">
                    <select className={SELECT} value={entryForm.id_repuesto}
                      onChange={e => setEF('id_repuesto', e.target.value)}>
                      <option value="">Sin repuesto</option>
                      {repuestos.map(r => (
                        <option key={r.Id} value={r.Id}>
                          {r.item} {r.existencia != null ? `(stock: ${r.existencia})` : ''}
                        </option>
                      ))}
                    </select>
                  </Field>
                )}
                {entryForm.id_repuesto && (
                  <Field label="Cantidad usada">
                    <input type="number" min="1" className={INPUT} value={entryForm.cantidad}
                      onChange={e => setEF('cantidad', e.target.value)} />
                  </Field>
                )}
                <div className="flex gap-2">
                  <button onClick={handleAddEntry}
                    disabled={mutBitacora.isPending || !entryForm.bitacora || !entryForm.row_mecanico}
                    className="px-4 py-2 bg-blue-600 text-white rounded-xl text-sm font-medium hover:bg-blue-700 disabled:opacity-50 shadow-sm transition">
                    {mutBitacora.isPending ? 'Guardando...' : 'Agregar'}
                  </button>
                  <button onClick={() => setAddingEntry(false)}
                    className="px-4 py-2 bg-white border border-slate-200 text-slate-700 rounded-xl text-sm font-medium hover:bg-slate-50 transition">
                    Cancelar
                  </button>
                </div>
              </div>
            )}

            {/* Línea de tiempo: qué se hizo, quién y cuándo */}
            {cargandoBitacora ? (
              <div className="flex items-center justify-center gap-2 py-6 text-sm text-slate-400">
                <Loader2 size={15} className="animate-spin" /> Cargando bitácora…
              </div>
            ) : bitacoras.length === 0 ? (
              <div className="text-center py-6">
                <ListChecks size={28} className="mx-auto text-slate-200 mb-2" />
                <p className="text-sm text-slate-400 font-medium">Sin entradas en bitácora</p>
                {abierto && <p className="text-xs text-slate-400 mt-1">Ningún mecánico ha registrado actividad en este ticket.</p>}
              </div>
            ) : (
              <ol className="space-y-1">
                {bitacoras.map((b, idx) => (
                  <li key={b.Id} className="flex gap-3">
                    <div className="flex flex-col items-center">
                      <div className="w-8 h-8 rounded-full bg-blue-100 flex items-center justify-center shrink-0 border-2 border-white shadow-sm">
                        <Wrench size={13} className="text-blue-600" />
                      </div>
                      {idx < bitacoras.length - 1 && <div className="w-0.5 flex-1 bg-slate-200 my-1" />}
                    </div>
                    <div className="flex-1 min-w-0 pb-4">
                      <div className="flex items-center gap-x-2 gap-y-1 flex-wrap">
                        <span className="text-xs text-slate-600 font-semibold tabular-nums">{fmtFecha(b.fecha)}</span>
                        <span className="text-[11px] text-slate-400" title="Tiempo desde que se abrió el ticket">
                          +{fmtDuracion(ticket.fecha, b.fecha)}
                        </span>
                        {b.Tipo && (
                          <span className={`text-[10px] px-2 py-0.5 rounded-full font-bold uppercase tracking-wide ${claseTipoBitacora(b.Tipo)}`}>
                            {b.Tipo}
                          </span>
                        )}
                      </div>
                      <p className="text-xs text-slate-500 mt-0.5 flex items-center gap-1">
                        <User size={11} className="shrink-0" />
                        <span className="font-medium text-slate-600 truncate">{nombrePropio(b.mecanico_nombre) || 'Sin mecánico'}</span>
                      </p>
                      <p className="text-sm text-slate-800 mt-1 whitespace-pre-line break-words">{b.bitacora}</p>
                      {b.observaciones && (
                        <p className="text-xs text-slate-600 mt-1.5 bg-slate-50 border border-slate-100 rounded-lg px-2.5 py-1.5 whitespace-pre-line break-words">
                          <span className="font-semibold text-slate-500">Observaciones: </span>{b.observaciones}
                        </p>
                      )}
                      {(b.id_repuesto != null || b.cantidad != null) && (
                        <p className="text-xs text-blue-700 mt-1.5 inline-flex items-center gap-1 bg-blue-50 rounded-md px-2 py-0.5 font-medium">
                          <Package size={11} />
                          {b.repuesto_nombre || (b.id_repuesto != null ? `Repuesto código ${b.id_repuesto}` : 'Repuesto')}
                          {b.cantidad != null && ` × ${b.cantidad}`}
                        </p>
                      )}
                    </div>
                  </li>
                ))}
              </ol>
            )}
          </div>
        </div>
      </div>
    </div>
  )
}
