import { useState, useRef, useEffect } from 'react'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { format } from 'date-fns'
import { getTickets, createTicket, getCatalogos } from '../api/maintenance'
import { getCenters, getOperarios } from '../api/production'
import {
  AlertTriangle, CheckCircle, Plus, X, ChevronRight, ChevronDown,
  Wrench, Timer, Gauge, Search, Factory, Calendar,
} from 'lucide-react'
import Loading from '../components/Loading'
import { CAPTURA_MANTENIMIENTO } from '../config/features'
import TicketDetalle, { Field } from '../components/mantenimiento/TicketDetalle'
import ResumenTicket from '../components/mantenimiento/ResumenTicket'
import {
  ESTADO_CONFIG, INPUT, TEXTAREA, claseAsunto, fmtDuracion,
  type Operario, type Ticket,
} from '../components/mantenimiento/comun'

type Catalogo = { Id: number; asunto?: string; motivo?: string; estado?: string }
type Maquina = { Id: number; nombre: string }

// ── KPI Card ─────────────────────────────────────────────────────────────────
function KpiCard({
  icon, label, value, sub, accent,
}: {
  icon: React.ReactNode
  label: string
  value: string
  sub?: string
  accent: string
}) {
  return (
    <div className="relative overflow-hidden rounded-2xl bg-white border border-slate-100 shadow-sm p-5 flex gap-4 items-start">
      <div className={`flex-shrink-0 w-12 h-12 rounded-xl flex items-center justify-center ${accent}`}>
        {icon}
      </div>
      <div className="flex-1 min-w-0">
        <p className="text-xs font-medium text-slate-400 uppercase tracking-wide">{label}</p>
        <p className="text-2xl font-bold text-slate-800 leading-tight mt-0.5">{value}</p>
        {sub && <p className="text-xs text-slate-400 mt-0.5">{sub}</p>}
      </div>
      <div className={`absolute -right-4 -bottom-4 w-20 h-20 rounded-full opacity-10 ${accent}`} />
    </div>
  )
}

function SearchableSelect({ value, onChange, options, placeholder = 'Seleccionar...' }: {
  value: string
  onChange: (v: string) => void
  options: { value: string; label: string }[]
  placeholder?: string
}) {
  const [search, setSearch] = useState('')
  const [open, setOpen] = useState(false)
  const ref = useRef<HTMLDivElement>(null)

  useEffect(() => {
    const handler = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false)
    }
    document.addEventListener('mousedown', handler)
    return () => document.removeEventListener('mousedown', handler)
  }, [])

  const filtered = options.filter(o => o.label.toLowerCase().includes(search.toLowerCase()))
  const selected = options.find(o => o.value === value)

  return (
    <div ref={ref} className="relative">
      <div
        className={`${INPUT} cursor-pointer flex items-center justify-between`}
        onClick={() => setOpen(v => !v)}
      >
        <span className={selected ? 'text-slate-700' : 'text-slate-400'}>
          {selected ? selected.label : placeholder}
        </span>
        <ChevronDown size={14} className="text-slate-400 shrink-0" />
      </div>
      {open && (
        <div className="absolute z-50 w-full bg-white border border-slate-200 rounded-xl shadow-lg mt-1 max-h-60 flex flex-col overflow-hidden">
          <div className="p-2 border-b border-slate-100">
            <div className="relative">
              <Search size={14} className="absolute left-2.5 top-1/2 -translate-y-1/2 text-slate-400" />
              <input
                className={`${INPUT} pl-8`}
                placeholder="Buscar..."
                value={search}
                onChange={e => setSearch(e.target.value)}
                autoFocus
                onClick={e => e.stopPropagation()}
              />
            </div>
          </div>
          <div className="overflow-y-auto">
            <div
              className="px-3 py-2 text-sm text-slate-400 hover:bg-slate-50 cursor-pointer"
              onClick={() => { onChange(''); setSearch(''); setOpen(false) }}
            >
              {placeholder}
            </div>
            {filtered.map(o => (
              <div
                key={o.value}
                className={`px-3 py-2 text-sm cursor-pointer hover:bg-blue-50 ${o.value === value ? 'bg-blue-50 text-blue-700 font-medium' : 'text-slate-700'}`}
                onClick={() => { onChange(o.value); setSearch(''); setOpen(false) }}
              >
                {o.label}
              </div>
            ))}
            {filtered.length === 0 && (
              <div className="px-3 py-4 text-sm text-slate-400 text-center">Sin resultados</div>
            )}
          </div>
        </div>
      )}
    </div>
  )
}

// ─── Modal: Nuevo Ticket ─────────────────────────────────────────────────────
function NuevoTicketModal({ onClose }: { onClose: () => void }) {
  const qc = useQueryClient()
  const [form, setForm] = useState({
    fecha: format(new Date(), "yyyy-MM-dd'T'HH:mm"),
    row_maquina: '',
    row_operario: '',
    row_motivo: '',
    row_asunto: '',
    descripcion_problema: '',
    row_mecanico: '',
  })

  const { data: maquinas = [] } = useQuery<Maquina[]>({
    queryKey: ['centers'],
    queryFn: getCenters,
  })
  const { data: operarios = [] } = useQuery<Operario[]>({
    queryKey: ['operarios'],
    queryFn: () => getOperarios(),
  })
  const { data: mecanicos = [] } = useQuery<Operario[]>({
    queryKey: ['mecanicos'],
    queryFn: () => getOperarios({ mecanicos_only: true }),
  })
  const { data: catalogos } = useQuery({
    queryKey: ['catalogos'],
    queryFn: getCatalogos,
  })

  const mutCreate = useMutation({
    mutationFn: createTicket,
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['tickets'] })
      onClose()
    },
  })

  const set = (k: string, v: string) => setForm(f => ({ ...f, [k]: v }))
  const canSubmit = form.row_maquina && form.row_operario && form.row_motivo && form.row_asunto

  const handleSubmit = () => {
    mutCreate.mutate({
      fecha: form.fecha,
      row_maquina: Number(form.row_maquina),
      row_operario: Number(form.row_operario),
      row_motivo: Number(form.row_motivo),
      row_asunto: Number(form.row_asunto),
      descripcion_problema: form.descripcion_problema || undefined,
      row_mecanico: form.row_mecanico ? Number(form.row_mecanico) : undefined,
    })
  }

  return (
    <div className="fixed inset-0 bg-slate-900/50 backdrop-blur-sm flex items-center justify-center z-50 p-4">
      <div className="bg-white rounded-2xl shadow-2xl w-full max-w-lg max-h-[90vh] overflow-hidden flex flex-col">
        <div className="bg-gradient-to-br from-slate-800 via-blue-900 to-blue-800 px-6 py-5">
          <div className="flex items-center justify-between">
            <div>
              <div className="flex items-center gap-2 mb-1">
                <Plus size={14} className="text-blue-300" />
                <span className="text-blue-300 text-xs font-medium uppercase tracking-widest">Nuevo</span>
              </div>
              <h3 className="text-xl font-bold text-white">Ticket de Mantenimiento</h3>
            </div>
            <button onClick={onClose} className="p-1.5 rounded-lg bg-white/10 hover:bg-white/20 text-white border border-white/20 transition">
              <X size={18} />
            </button>
          </div>
        </div>

        <div className="p-6 space-y-4 overflow-y-auto">
          <Field label="Fecha y hora">
            <input type="datetime-local" className={INPUT} value={form.fecha}
              onChange={e => set('fecha', e.target.value)} />
          </Field>

          <Field label="Máquina *">
            <SearchableSelect
              value={form.row_maquina}
              onChange={v => set('row_maquina', v)}
              options={maquinas.map(m => ({ value: String(m.Id), label: m.nombre }))}
            />
          </Field>

          <div className="grid grid-cols-2 gap-4">
            <Field label="Asunto *">
              <SearchableSelect
                value={form.row_asunto}
                onChange={v => set('row_asunto', v)}
                options={(catalogos?.asuntos ?? []).map((a: Catalogo) => ({ value: String(a.Id), label: a.asunto ?? '' }))}
              />
            </Field>
            <Field label="Motivo *">
              <SearchableSelect
                value={form.row_motivo}
                onChange={v => set('row_motivo', v)}
                options={(catalogos?.motivos ?? []).map((m: Catalogo) => ({ value: String(m.Id), label: m.motivo ?? '' }))}
              />
            </Field>
          </div>

          <div className="grid grid-cols-2 gap-4">
            <Field label="Reporta *">
              <SearchableSelect
                value={form.row_operario}
                onChange={v => set('row_operario', v)}
                options={operarios.map(o => ({ value: String(o.Id), label: o.nombre_operario }))}
              />
            </Field>
            <Field label="Mecánico asignado">
              <SearchableSelect
                value={form.row_mecanico}
                onChange={v => set('row_mecanico', v)}
                options={mecanicos.map(o => ({ value: String(o.Id), label: o.nombre_operario }))}
                placeholder="Sin asignar"
              />
            </Field>
          </div>

          <Field label="Descripción del problema">
            <textarea rows={3} className={TEXTAREA} value={form.descripcion_problema}
              onChange={e => set('descripcion_problema', e.target.value)} />
          </Field>

          <button onClick={handleSubmit} disabled={!canSubmit || mutCreate.isPending}
            className="w-full py-2.5 bg-blue-600 text-white rounded-xl text-sm font-semibold hover:bg-blue-700 disabled:opacity-50 transition shadow-sm">
            {mutCreate.isPending ? 'Guardando...' : 'Crear Ticket'}
          </button>
          {mutCreate.isError && <p className="text-rose-600 text-xs text-center font-medium">Error al crear ticket</p>}
        </div>
      </div>
    </div>
  )
}

// ─── Página Principal ─────────────────────────────────────────────────────────
export default function Maintenance() {
  const [estado, setEstado] = useState<string>('1')
  const [page, setPage] = useState(1)
  const [selectedTicketId, setSelectedTicketId] = useState<number | null>(null)
  const [showNuevo, setShowNuevo] = useState(false)

  const { data, isLoading } = useQuery({
    queryKey: ['tickets', estado, page],
    queryFn: () => getTickets({ estado: estado || undefined, page, page_size: 30 }),
  })

  const tickets: Ticket[] = data?.items ?? []
  const total: number = data?.total ?? 0

  // Derived KPIs from current page (preserves data flow; no extra queries)
  const kpiActivos = tickets.filter(t => t.row_estado === 1).length
  const kpiSolucionados = tickets.filter(t => t.row_estado === 2).length
  const kpiHorasParada = tickets.reduce((s, t) => s + (t.horas_parada ?? 0), 0)
  const kpiMaquinas = new Set(tickets.map(t => t.maquina_nombre).filter(Boolean)).size

  const FILTERS = [
    { v: '',  l: 'Todos' },
    { v: '1', l: 'Activos' },
    { v: '2', l: 'Solucionados' },
    { v: '3', l: 'Cancelados' },
  ]

  return (
    <div className="min-h-screen bg-slate-50">
      {/* ── Top gradient hero ── */}
      <div className="bg-gradient-to-br from-slate-800 via-blue-900 to-blue-800 px-6 pt-6 pb-10">
        <div className="max-w-full mx-auto">
          <div className="flex items-start justify-between flex-wrap gap-4 mb-6">
            <div>
              <div className="flex items-center gap-2 mb-1">
                <Wrench size={20} className="text-blue-300" />
                <span className="text-blue-300 text-sm font-medium uppercase tracking-widest">Mantenimiento</span>
              </div>
              <h1 className="text-3xl font-bold text-white">Mantenimiento</h1>
            </div>
            {CAPTURA_MANTENIMIENTO && (
              <button
                onClick={() => setShowNuevo(true)}
                className="flex items-center gap-2 px-4 py-2 bg-white/10 hover:bg-white/20 text-white text-sm font-medium rounded-xl border border-white/20 transition-all backdrop-blur-sm"
              >
                <Plus size={15} /> Nuevo Ticket
              </button>
            )}
          </div>

          {/* Filters inside hero */}
          <div className="flex items-center justify-center gap-2 flex-wrap">
            {FILTERS.map(opt => {
              const active = estado === opt.v
              return (
                <button key={opt.v}
                  onClick={() => { setEstado(opt.v); setPage(1) }}
                  className={`px-4 py-2 text-sm rounded-xl border transition-all backdrop-blur-sm font-medium
                    ${active
                      ? 'bg-white text-blue-700 border-white shadow-sm'
                      : 'bg-white/10 hover:bg-white/20 text-white border-white/20'}`}>
                  {opt.l}
                </button>
              )
            })}
          </div>
        </div>
      </div>

      <div className="px-6 -mt-5 pb-10 max-w-full mx-auto space-y-6">

        {/* ── KPI cards ── */}
        <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
          <KpiCard
            icon={<AlertTriangle size={22} className="text-rose-600" />}
            label="Tickets activos"
            value={String(kpiActivos)}
            sub="en proceso en esta página"
            accent="bg-rose-100"
          />
          <KpiCard
            icon={<CheckCircle size={22} className="text-emerald-600" />}
            label="Solucionados"
            value={String(kpiSolucionados)}
            sub="cerrados en esta página"
            accent="bg-emerald-100"
          />
          <KpiCard
            icon={<Timer size={22} className="text-amber-600" />}
            label="Horas parada"
            value={kpiHorasParada.toLocaleString(undefined, { maximumFractionDigits: 1 })}
            sub="acumuladas visibles"
            accent="bg-amber-100"
          />
          <KpiCard
            icon={<Factory size={22} className="text-violet-600" />}
            label="Máquinas"
            value={String(kpiMaquinas)}
            sub={`de ${total} tickets totales`}
            accent="bg-violet-100"
          />
        </div>

        {/* ── Results header ── */}
        <div className="flex items-center justify-between gap-3 flex-wrap">
          <div className="flex items-center gap-2">
            <Gauge size={15} className="text-slate-400" />
            <span className="text-sm font-semibold text-slate-600 uppercase tracking-wide">
              {total} tickets encontrados
            </span>
          </div>
        </div>

        {isLoading && <Loading label="Cargando tickets..." />}

        {/* ── Tickets list ── */}
        {!isLoading && tickets.length > 0 && (
          <div className="space-y-3">
            {tickets.map(t => {
              const cfg = ESTADO_CONFIG[t.row_estado ?? 0] ?? ESTADO_CONFIG[1]
              const activa = t.row_estado === 1
              return (
                <div key={t.Id}
                  role="button"
                  tabIndex={0}
                  title="Ver detalle y bitácora"
                  onClick={() => setSelectedTicketId(t.Id)}
                  onKeyDown={e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); setSelectedTicketId(t.Id) } }}
                  className="bg-white rounded-2xl border border-slate-100 shadow-sm p-5 hover:border-blue-200 hover:shadow-md hover:bg-blue-50/20 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-400 transition cursor-pointer group">
                  <div className="flex items-start justify-between gap-4">
                    <div className="flex items-start gap-3 flex-1 min-w-0">
                      <div className="w-10 h-10 rounded-xl bg-blue-100 flex items-center justify-center flex-shrink-0">
                        <Factory size={18} className="text-blue-600" />
                      </div>
                      <div className="flex-1 min-w-0">
                        <div className="flex items-center gap-2 flex-wrap mb-1">
                          <p className="text-sm font-bold text-slate-800">{t.maquina_nombre}</p>
                          <span className="text-xs font-semibold text-slate-500 bg-slate-100 px-2 py-0.5 rounded-full">
                            {t.ticket}
                          </span>
                          <span className={`inline-flex px-2.5 py-0.5 text-xs font-bold rounded-full items-center gap-1 ${cfg.color}`}>
                            <cfg.Icon size={12} /> {cfg.label}
                          </span>
                          {t.asunto && (
                            <span className={`text-xs px-2.5 py-0.5 rounded-full font-semibold ${claseAsunto(t.asunto)}`}>{t.asunto}</span>
                          )}
                        </div>
                        <ResumenTicket t={t} />
                      </div>
                    </div>
                    <div className="text-right text-xs text-slate-500 shrink-0 flex flex-col items-end gap-1.5">
                      <div className="inline-flex items-center gap-1.5 px-2 py-1 bg-slate-50 rounded-lg border border-slate-100" title="Apertura">
                        <Calendar size={12} className="text-slate-400" />
                        <span className="font-medium">{format(new Date(t.fecha), 'dd/MM/yyyy HH:mm')}</span>
                      </div>
                      {!activa && t.fecha_solucion && (
                        <div className="inline-flex items-center gap-1.5 px-2 py-1 bg-emerald-50 rounded-lg border border-emerald-100 text-emerald-700" title="Cierre">
                          <CheckCircle size={12} />
                          <span className="font-medium">{format(new Date(t.fecha_solucion), 'dd/MM HH:mm')}</span>
                        </div>
                      )}
                      {(t.fecha_solucion || activa) && (
                        <div className="inline-flex items-center gap-1.5 px-2 py-1 bg-amber-50 rounded-lg border border-amber-100 text-amber-700"
                          title={activa ? 'Tiempo parada hasta ahora' : 'Tiempo parada'}>
                          <Timer size={12} />
                          <span className="font-bold">{activa ? `Lleva ${fmtDuracion(t.fecha)}` : fmtDuracion(t.fecha, t.fecha_solucion)}</span>
                        </div>
                      )}
                      <span className="inline-flex items-center gap-0.5 text-[11px] font-semibold text-slate-400 group-hover:text-blue-600 transition">
                        Ver bitácora{t.bitacora_total ? ` (${t.bitacora_total})` : ''} <ChevronRight size={14} />
                      </span>
                    </div>
                  </div>
                </div>
              )
            })}
          </div>
        )}

        {/* ── Empty state ── */}
        {!isLoading && tickets.length === 0 && (
          <div className="bg-white rounded-2xl border border-slate-100 shadow-sm p-12 text-center">
            <Wrench size={40} className="mx-auto text-slate-200 mb-3" />
            <p className="text-slate-400 font-medium">No hay tickets para mostrar.</p>
            <p className="text-slate-300 text-sm mt-1">
              {CAPTURA_MANTENIMIENTO ? 'Prueba cambiando el filtro o creando un ticket nuevo.' : 'Prueba cambiando el filtro.'}
            </p>
          </div>
        )}

        {/* ── Pagination ── */}
        {total > 30 && (
          <div className="flex items-center justify-center gap-4 pt-2">
            <button disabled={page === 1} onClick={() => setPage(p => p - 1)}
              className="px-4 py-2 bg-white border border-slate-200 rounded-xl text-sm font-medium text-slate-700 disabled:opacity-40 hover:bg-slate-50 shadow-sm transition">
              Anterior
            </button>
            <span className="text-sm text-slate-500 font-medium">
              Página <span className="text-slate-800 font-bold">{page}</span> de {Math.ceil(total / 30)}
            </span>
            <button disabled={page * 30 >= total} onClick={() => setPage(p => p + 1)}
              className="px-4 py-2 bg-white border border-slate-200 rounded-xl text-sm font-medium text-slate-700 disabled:opacity-40 hover:bg-slate-50 shadow-sm transition">
              Siguiente
            </button>
          </div>
        )}
      </div>

      {selectedTicketId != null && (
        <TicketDetalle
          ticketId={selectedTicketId}
          inicial={tickets.find(t => t.Id === selectedTicketId)}
          onClose={() => setSelectedTicketId(null)}
        />
      )}
      {CAPTURA_MANTENIMIENTO && showNuevo && <NuevoTicketModal onClose={() => setShowNuevo(false)} />}
    </div>
  )
}
