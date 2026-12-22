import { useEffect, useMemo, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  DndContext, closestCenter, MouseSensor, TouchSensor, useSensor, useSensors,
  type DragEndEvent, type DragStartEvent,
} from '@dnd-kit/core'
import { SortableContext, verticalListSortingStrategy, useSortable, arrayMove } from '@dnd-kit/sortable'
import { CSS } from '@dnd-kit/utilities'
import { format, parseISO, differenceInCalendarDays } from 'date-fns'
import { es } from 'date-fns/locale'
import {
  AlertTriangle, CalendarDays, CheckCircle2, Clock, Factory, Flag, GripVertical,
  Info, Inbox, Layers, Loader2, Package, Plus, Scissors, Search, Split, X,
} from 'lucide-react'
import {
  getKanbanMaquinas, getOpsDisponiblesMaquina, agregarOpsMaquina, quitarOpMaquina,
  ordenarOpsMaquina, cambiarNivelMaquina, ponerParcialOp, quitarParcialOp, getDetalleOpMaquina,
  type GrupoMaquina, type MaqColumna, type MaqComponente, type MaqEtapa, type MaqOp, type NivelPrioridad,
} from '../api/planning'
import { useAuthStore, usePermiso } from '../store/auth'
import Loading from './Loading'
import TextoDesplazable from './TextoDesplazable'

const KANBAN_MAQUINAS_KEY = ['kanban-maquinas'] as const

const NIVELES: Record<NivelPrioridad, {
  label: string; barra: string; chip: string; activo: string; borde: string
}> = {
  muy_alto: {
    label: 'Muy alto', barra: 'bg-rose-500', chip: 'bg-rose-100 text-rose-700',
    activo: 'bg-rose-600 text-white shadow-sm', borde: 'border-rose-300 ring-1 ring-rose-200',
  },
  alto: {
    label: 'Alto', barra: 'bg-amber-400', chip: 'bg-amber-100 text-amber-800',
    activo: 'bg-amber-500 text-white shadow-sm', borde: 'border-amber-300',
  },
  normal: {
    label: 'Normal', barra: 'bg-slate-300', chip: 'bg-slate-100 text-slate-600',
    activo: 'bg-slate-600 text-white shadow-sm', borde: 'border-slate-200',
  },
}
const ORDEN_NIVEL: NivelPrioridad[] = ['muy_alto', 'alto', 'normal']

// Semiproceso va arriba: prepara la hojilla impresa y troquelada que consume la formación.
const GRUPOS: { id: GrupoMaquina; titulo: string; detalle: string; Icono: typeof Layers; icono: string }[] = [
  {
    id: 'semiproceso', titulo: 'Semiproceso', Icono: Layers, icono: 'bg-violet-100 text-violet-600',
    detalle: 'Impresión (Flexo, digitales) y troquelado (Punching, Troquelado Chino) · prepara la hojilla que usa la formación',
  },
  {
    id: 'terminado', titulo: 'Producto terminado', Icono: Package, icono: 'bg-blue-100 text-blue-600',
    detalle: 'Formación de vasos, contenedores, tapas y platos',
  },
]

const fmtDia = (iso?: string | null) => (iso ? format(parseISO(iso), 'd MMM', { locale: es }) : '—')
const fmtNum = (n?: number | null) => (n ?? 0).toLocaleString('es-CO')
const diasPara = (iso?: string | null) => (iso ? differenceInCalendarDays(parseISO(iso), new Date()) : null)
const fmtCarga = (h: number) => (h <= 0 ? 'sin carga' : `${Math.round(h)} h · ${(h / 24).toFixed(1)} días`)

type ErrorApi = { response?: { data?: { detail?: unknown } }, message?: string }
const textoError = (err: unknown) => {
  const e = err as ErrorApi
  const d = e?.response?.data?.detail
  return typeof d === 'string' ? d : JSON.stringify(d ?? e?.message ?? 'Error desconocido')
}

// ── Tarjeta de OP ──────────────────────────────────────────────

const ETAPAS: Record<MaqEtapa['etapa'], { letra: string; hecho: string; enCurso: string }> = {
  impresion:  { letra: 'I', hecho: 'Impreso',    enCurso: 'Impresión en curso' },
  troquelado: { letra: 'T', hecho: 'Troquelado', enCurso: 'Troquelado en curso' },
}

/** I (impreso) y T (troquelado) bajo el número de orden, según los componentes de
 *  semiproceso de la OP en Siesa: verde = cumplido, ámbar = con entregas parciales. */
function MarcasEtapa({ etapas }: { etapas?: MaqEtapa[] }) {
  const hechas = (etapas ?? []).filter(e => e.estado !== 'pendiente')
  return (
    <>
      {hechas.map(e => {
        const info = ETAPAS[e.etapa]
        const completo = e.estado === 'completo'
        const titulo = `${completo ? info.hecho : info.enCurso}: ${fmtNum(e.entregado)} de ${fmtNum(e.cantidad)} entregadas`
        return (
          <span
            key={e.etapa}
            title={titulo}
            aria-label={titulo}
            className={`w-6 h-5 rounded text-[10px] font-bold flex items-center justify-center ${
              completo ? 'bg-emerald-600 text-white' : 'bg-amber-50 text-amber-700 ring-1 ring-inset ring-amber-300'
            }`}
          >
            {info.letra}
          </span>
        )
      })}
    </>
  )
}

function TarjetaOp({
  op, arrastrable, puedeEditar, onQuitar, onParcial, onInfo,
}: {
  op: MaqOp
  arrastrable: boolean
  puedeEditar: boolean
  onQuitar: () => void
  onParcial: () => void
  onInfo: () => void
}) {
  const { attributes, listeners, setNodeRef, transform, transition, isDragging } =
    useSortable({ id: op.op_docto, disabled: !arrastrable })
  const dias = diasPara(op.fecha_entrega)
  const cumplido = op.parcial_cumplido && !op.completada
  const vencida = !op.completada && !cumplido && dias !== null && dias < 0
  const repartida = op.compartida_con.length > 0
  const enParcial = op.parcial != null && !op.parcial_cumplido && !op.completada
  const pctParcial = enParcial && op.parcial
    ? Math.min(((op.parcial_producido ?? 0) / op.parcial) * 100, 100)
    : 0

  let etiqueta: { texto: string; clase: string; titulo: string } | null = null
  if (op.completada) {
    etiqueta = { texto: 'Producida', clase: 'bg-emerald-100 text-emerald-700', titulo: 'Ya produjo lo ordenado: falta cerrarla en Siesa' }
  } else if (cumplido) {
    etiqueta = {
      texto: 'Parcial cumplido',
      clase: 'bg-emerald-100 text-emerald-700',
      titulo: `Ya se produjo el parcial de ${fmtNum(op.parcial)} u. A la OP le faltan ${fmtNum(op.pendiente)} u.: ponle otro parcial o quítalo para programar el resto.`,
    }
  } else if (vencida) {
    etiqueta = { texto: 'Vencida', clase: 'bg-rose-100 text-rose-700', titulo: `La fecha de entrega pasó hace ${-dias!} día(s)` }
  } else if (op.llega_tarde) {
    etiqueta = { texto: 'No alcanza', clase: 'bg-amber-100 text-amber-800', titulo: 'Con este orden de trabajo termina después de la fecha de entrega' }
  }

  // Toda la tarjeta se arrastra. Con mouse, el arrastre empieza tras mover 6 px (los clics siguen
  // funcionando). En pantalla táctil hay que mantenerla presionada: deslizar el dedo de una vez
  // desplaza la lista (por eso touch-manipulation y no touch-none).
  return (
    <div
      ref={setNodeRef}
      {...(arrastrable ? { ...attributes, ...listeners } : {})}
      style={{ transform: CSS.Transform.toString(transform), transition, opacity: isDragging ? 0.5 : 1 }}
      title={op.clientes ? `Cliente: ${op.clientes}` : undefined}
      className={`rounded-xl border p-2.5 shadow-sm transition-shadow ${
        cumplido ? 'bg-slate-50 border-dashed border-slate-300'
          : vencida ? 'bg-rose-50/60 border-rose-200' : 'bg-white border-slate-200'
      } ${isDragging ? 'ring-2 ring-blue-400 shadow-lg' : 'hover:shadow-md'} ${
        arrastrable ? 'cursor-grab active:cursor-grabbing select-none touch-manipulation [-webkit-touch-callout:none]' : ''
      }`}
    >
      <div className="flex items-start gap-2">
        {arrastrable && (
          <GripVertical size={15} className="mt-1 shrink-0 text-slate-300" aria-label="Arrastra para cambiar el orden" />
        )}
        <div className="shrink-0 mt-0.5 flex flex-col items-center gap-1">
          <span
            title="Orden de trabajo en esta máquina"
            className="w-6 h-6 rounded-md bg-slate-800 text-white text-xs font-bold flex items-center justify-center tabular-nums"
          >
            {op.orden}
          </span>
          <MarcasEtapa etapas={op.etapas} />
        </div>
        <div className="flex-1 min-w-0">
          <div className="flex items-center justify-between gap-2">
            <span className="inline-flex items-center gap-0.5 min-w-0">
              <span className="text-xs font-bold text-blue-700">OP {op.op_docto}</span>
              <button
                type="button"
                onMouseDown={e => e.stopPropagation()}
                onTouchStart={e => e.stopPropagation()}
                onClick={onInfo}
                title="Ver detalle de la OP: pedido, cliente y estado de cada componente"
                aria-label={`Detalle de la OP ${op.op_docto}`}
                className="text-slate-400 hover:text-blue-600 hover:bg-blue-50 rounded p-0.5 transition-colors"
              >
                <Info size={12} />
              </button>
            </span>
            {etiqueta && (
              <span title={etiqueta.titulo} className={`text-[10px] px-1.5 py-0.5 rounded-full font-semibold uppercase tracking-wide ${etiqueta.clase}`}>
                {etiqueta.texto}
              </span>
            )}
          </div>
          <TextoDesplazable
            className="text-sm font-medium text-slate-800"
            title={[op.item, op.marca].filter(Boolean).join(' · ')}
          >
            {op.item || '—'}
            {op.marca && (
              <span className="text-xs text-slate-500 font-normal">
                <span className="mx-1.5 text-slate-300">·</span>{op.marca}
              </span>
            )}
          </TextoDesplazable>
          {repartida && (
            <p
              title="La OP se reparte entre las máquinas según su capacidad: cada una hace su parte al mismo tiempo"
              className="mt-1 inline-flex items-center gap-1 text-[11px] font-medium text-violet-700 bg-violet-50 rounded-md px-1.5 py-0.5"
            >
              <Split size={10} /> Repartida con {op.compartida_con.join(', ')} · {Math.round(op.participacion)}% aquí
            </p>
          )}
          <div className="flex flex-wrap items-center gap-1 mt-1.5 text-[11px]">
            {enParcial && (
              <span
                title={`Se programa solo este parcial: ${fmtNum(op.parcial_producido)} de ${fmtNum(op.parcial)} producidas desde que se puso. A la OP le faltan ${fmtNum(op.pendiente)} en total.`}
                className="inline-flex items-center gap-1 bg-indigo-50 text-indigo-700 font-medium rounded-md px-1.5 py-0.5"
              >
                <Scissors size={10} /> Parcial {fmtNum(op.parcial)} · faltan {fmtNum(op.a_producir)}
                {repartida && ` (aquí ${fmtNum(op.pendiente_maquina)})`}
              </span>
            )}
            <span className="inline-flex items-center gap-1 bg-slate-100 text-slate-600 rounded-md px-1.5 py-0.5" title={`Ordenadas: ${fmtNum(op.cantidad)}`}>
              <Package size={10} />
              {op.parcial != null && !op.completada
                ? `${fmtNum(op.pendiente)} pend. OP`
                : repartida ? `${fmtNum(op.pendiente_maquina)} de ${fmtNum(op.pendiente)} pend.` : `${fmtNum(op.pendiente)} pend.`}
            </span>
            {op.horas != null && op.horas > 0 && (
              <span className="inline-flex items-center gap-1 bg-slate-100 text-slate-600 rounded-md px-1.5 py-0.5">
                <Clock size={10} /> {op.horas.toFixed(1)} h
              </span>
            )}
            <span className={`inline-flex items-center gap-1 rounded-md px-1.5 py-0.5 ${
              vencida ? 'bg-rose-100 text-rose-700 font-semibold' : 'bg-slate-100 text-slate-600'
            }`}>
              <CalendarDays size={10} /> Entrega {fmtDia(op.fecha_entrega)}
            </span>
            {op.fin_estimado && !op.completada && (
              <span
                title={repartida
                  ? `Esta máquina termina su parte ≈ ${fmtDia(op.fin_maquina)}. La OP completa termina ≈ ${fmtDia(op.fin_estimado)}, cuando acaba la última máquina (Lun–Vie, 24 h)`
                  : 'Fecha estimada en que termina si se trabaja en este orden (Lun–Vie, 24 h)'}
                className={`inline-flex items-center gap-1 rounded-md px-1.5 py-0.5 font-medium ${
                  op.llega_tarde ? 'bg-amber-50 text-amber-800' : 'bg-emerald-50 text-emerald-700'
                }`}
              >
                Termina ≈ {fmtDia(op.fin_estimado)}
              </span>
            )}
          </div>
          {enParcial ? (
            <div
              className="mt-2 h-1.5 bg-indigo-100 rounded-full overflow-hidden"
              title={`Parcial: ${fmtNum(op.parcial_producido)} de ${fmtNum(op.parcial)} producidas`}
            >
              <div className="h-full bg-indigo-500 rounded-full" style={{ width: `${pctParcial}%` }} />
            </div>
          ) : op.pct_completado > 0 && (
            <div className="mt-2 h-1.5 bg-slate-100 rounded-full overflow-hidden" title={`${op.pct_completado}% producido`}>
              <div className="h-full bg-blue-500 rounded-full" style={{ width: `${op.pct_completado}%` }} />
            </div>
          )}
        </div>
        {puedeEditar && (
          <div className="flex flex-col gap-0.5 shrink-0">
            <button
              type="button"
              onMouseDown={e => e.stopPropagation()}
              onTouchStart={e => e.stopPropagation()}
              onClick={onQuitar}
              title="Quitar de esta máquina"
              className="text-slate-300 hover:text-rose-500 hover:bg-rose-50 rounded-md p-0.5 transition-colors"
            >
              <X size={14} />
            </button>
            {!op.completada && (
              <button
                type="button"
                onMouseDown={e => e.stopPropagation()}
                onTouchStart={e => e.stopPropagation()}
                onClick={onParcial}
                title={op.parcial != null ? 'Cambiar o quitar el parcial' : 'Programar solo un parcial de la OP'}
                className={`rounded-md p-0.5 transition-colors ${
                  op.parcial != null
                    ? 'text-indigo-500 hover:text-indigo-700 hover:bg-indigo-50'
                    : 'text-slate-300 hover:text-indigo-600 hover:bg-indigo-50'
                }`}
              >
                <Scissors size={14} />
              </button>
            )}
          </div>
        )}
      </div>
    </div>
  )
}

// ── Selector de nivel ──────────────────────────────────────────

function SelectorNivel({
  col, onCambiar,
}: { col: MaqColumna; onCambiar: (n: NivelPrioridad) => void }) {
  const titulo = col.nivel_por
    ? `Prioridad puesta por ${col.nivel_por}${col.nivel_at ? ` el ${format(parseISO(col.nivel_at), "d MMM, HH:mm", { locale: es })}` : ''}`
    : 'Prioridad de la máquina'
  return (
    <div className="flex items-center gap-1.5 mt-3" title={titulo}>
      <Flag size={12} className="text-slate-400 shrink-0" />
      <div className="flex flex-1 gap-0.5 bg-slate-100 rounded-lg p-0.5">
        {(['normal', 'alto', 'muy_alto'] as NivelPrioridad[]).map(n => (
          <button
            key={n}
            type="button"
            onClick={() => n !== col.nivel && onCambiar(n)}
            className={`flex-1 text-[11px] font-semibold px-1.5 py-1 rounded-md transition-all ${
              col.nivel === n ? NIVELES[n].activo : 'text-slate-500 hover:text-slate-800 hover:bg-white'
            }`}
          >
            {NIVELES[n].label}
          </button>
        ))}
      </div>
    </div>
  )
}

// ── Columna de máquina ─────────────────────────────────────────

function ColumnaMaquina({
  col, ops, puedeEditar, arrastrable, onNivel, onAgregar, onQuitar, onOrden, onParcial, onInfo,
}: {
  col: MaqColumna
  ops: MaqOp[]
  puedeEditar: boolean
  arrastrable: boolean
  onNivel: (n: NivelPrioridad) => void
  onAgregar: () => void
  onQuitar: (op_docto: number) => void
  onOrden: (doctos: number[]) => void
  onParcial: (op: MaqOp) => void
  onInfo: (op: MaqOp) => void
}) {
  // Las OPs con el parcial cumplido van al final, fuera del orden de trabajo (no se arrastran).
  const activas = ops.filter(o => !o.parcial_cumplido)
  const cumplidas = ops.filter(o => o.parcial_cumplido)
  const cfg = NIVELES[col.nivel]
  // Mouse: arrastra al mover 6 px. Táctil: arrastra solo tras mantener presionado 250 ms sin mover
  // el dedo más de 8 px; si el dedo se mueve antes, es scroll normal.
  const sensores = useSensors(
    useSensor(MouseSensor, { activationConstraint: { distance: 6 } }),
    useSensor(TouchSensor, { activationConstraint: { delay: 250, tolerance: 8 } }),
  )
  // Vibración corta (Android) para avisar que la OP ya quedó "agarrada".
  const onDragStart = ({ activatorEvent }: DragStartEvent) => {
    if (activatorEvent.type === 'touchstart') navigator.vibrate?.(25)
  }
  // Solo se ordenan las activas; el servidor deja al final las que no van en la lista.
  const onDragEnd = ({ active, over }: DragEndEvent) => {
    if (!over || active.id === over.id) return
    const orden = col.ops.filter(o => !o.parcial_cumplido)
    const desde = orden.findIndex(o => o.op_docto === active.id)
    const hasta = orden.findIndex(o => o.op_docto === over.id)
    if (desde < 0 || hasta < 0) return
    onOrden(arrayMove(orden, desde, hasta).map(o => o.op_docto))
  }

  return (
    <div className={`bg-white rounded-2xl border shadow-sm overflow-hidden flex flex-col min-w-0 ${cfg.borde} ${
      col.disponible ? '' : 'opacity-75'
    }`}>
      <div className={`h-1.5 ${cfg.barra}`} />
      <div className="p-4 flex-1 flex flex-col">
        <div className="flex items-start gap-2">
          <div className="w-9 h-9 rounded-lg bg-slate-100 flex items-center justify-center shrink-0">
            <Factory size={16} className="text-slate-500" />
          </div>
          <div className="flex-1 min-w-0">
            <h3 className="text-base font-bold text-slate-800 truncate" title={col.maquina_nombre}>{col.maquina_nombre}</h3>
            <p className="text-[11px] text-slate-500 truncate" title={col.ruta_nombre}>
              {col.ruta_nombre} · {fmtNum(col.capacidad_hora)} u/h
            </p>
          </div>
          {!puedeEditar && (
            <span className={`shrink-0 inline-flex items-center gap-1 text-[11px] font-bold px-2 py-0.5 rounded-full ${cfg.chip}`}>
              <Flag size={10} /> {cfg.label}
            </span>
          )}
        </div>

        {!col.disponible && (
          <div className="mt-2 inline-flex items-center gap-1 self-start text-[11px] font-semibold px-2 py-0.5 rounded-md bg-slate-200 text-slate-700">
            <AlertTriangle size={11} /> {col.estado || 'No disponible'}
          </div>
        )}

        {puedeEditar && <SelectorNivel col={col} onCambiar={onNivel} />}

        <div className="flex items-center justify-between gap-2 mt-3 mb-2.5">
          <span className="text-xs text-slate-500">
            <b className="text-slate-700">{col.ops.length}</b> OP{col.ops.length === 1 ? '' : 's'} · {fmtCarga(col.carga_horas)}
          </span>
          {puedeEditar && (
            <button
              type="button"
              onClick={onAgregar}
              title={col.sin_programar ? `${col.sin_programar} OP(s) de la ruta sin máquina asignada` : 'Agregar OPs de la ruta'}
              className="inline-flex items-center gap-1 text-xs font-semibold px-2.5 py-1.5 rounded-lg bg-blue-600 hover:bg-blue-700 text-white shadow-sm transition-colors"
            >
              <Plus size={13} /> Agregar OP
              {col.sin_programar > 0 && (
                <span className="ml-0.5 px-1.5 rounded bg-white/25 tabular-nums">{col.sin_programar}</span>
              )}
            </button>
          )}
        </div>

        <DndContext sensors={sensores} collisionDetection={closestCenter} onDragStart={onDragStart} onDragEnd={onDragEnd}>
          <div className="space-y-2 flex-1 max-h-[480px] overflow-y-auto pr-1 -mr-1">
            <SortableContext items={activas.map(o => o.op_docto)} strategy={verticalListSortingStrategy}>
              {activas.map(op => (
                <TarjetaOp
                  key={op.op_docto}
                  op={op}
                  arrastrable={arrastrable}
                  puedeEditar={puedeEditar}
                  onQuitar={() => onQuitar(op.op_docto)}
                  onParcial={() => onParcial(op)}
                  onInfo={() => onInfo(op)}
                />
              ))}
            </SortableContext>
            {cumplidas.length > 0 && (
              <>
                <p
                  className="pt-1 text-[10px] font-semibold uppercase tracking-wide text-slate-400"
                  title="Ya se produjo su parcial: siguen en la máquina pero no suman carga. Ponles otro parcial o quítalo para programar el resto."
                >
                  Parcial cumplido
                </p>
                {cumplidas.map(op => (
                  <TarjetaOp
                    key={op.op_docto}
                    op={op}
                    arrastrable={false}
                    puedeEditar={puedeEditar}
                    onQuitar={() => onQuitar(op.op_docto)}
                    onParcial={() => onParcial(op)}
                    onInfo={() => onInfo(op)}
                  />
                ))}
              </>
            )}
            {ops.length === 0 && (
              <div className="border-2 border-dashed border-slate-200 rounded-xl p-5 text-center text-slate-400 text-xs">
                {col.ops.length ? 'Sin coincidencias' : puedeEditar ? 'Sin OPs programadas. Usa “Agregar OP”.' : 'Sin OPs programadas'}
              </div>
            )}
          </div>
        </DndContext>
      </div>
    </div>
  )
}

// ── Ventana "Parcial" ──────────────────────────────────────────

// ── Detalle de la OP (botón de información) ────────────────────

const COMPONENTE: Record<NonNullable<MaqComponente['etapa']>, { letra: string; nombre: string }> = {
  impresion:  { letra: 'I', nombre: 'Impresión' },
  troquelado: { letra: 'T', nombre: 'Troquelado' },
  formacion:  { letra: 'F', nombre: 'Formación' },
}

const ESTADO_COMPONENTE: Record<MaqComponente['estado'], { texto: string; letra: string; barra: string; chip: string }> = {
  completo:  { texto: 'Cumplido',     letra: 'bg-emerald-600 text-white', barra: 'bg-emerald-500', chip: 'bg-emerald-50 text-emerald-700' },
  parcial:   { texto: 'En proceso',   letra: 'bg-amber-50 text-amber-700 ring-1 ring-inset ring-amber-300', barra: 'bg-amber-400', chip: 'bg-amber-50 text-amber-800' },
  pendiente: { texto: 'Sin entregas', letra: 'bg-slate-100 text-slate-500', barra: 'bg-slate-300', chip: 'bg-slate-100 text-slate-600' },
}

const fmtFecha = (iso?: string | null) => (iso ? format(parseISO(iso), 'd MMM yyyy', { locale: es }) : '—')

function DetalleOpModal({ op, cols, onClose }: { op: MaqOp; cols: MaqColumna[]; onClose: () => void }) {
  // Bajo la llave del tablero: se refresca cuando cambian las OPs en Siesa.
  const { data, isLoading, error } = useQuery({
    queryKey: [...KANBAN_MAQUINAS_KEY, 'op', op.op_docto],
    queryFn: () => getDetalleOpMaquina(op.op_docto),
  })

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') onClose() }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [onClose])

  // Máquinas del tablero que tienen programado el componente (las de la ruta del renglón).
  const programadaEn = (ruta?: string | null) => cols.flatMap(c => {
    const o = ruta && c.ruta_nombre === ruta ? c.ops.find(x => x.op_docto === op.op_docto) : undefined
    return o ? [`${c.maquina_nombre} (#${o.orden})`] : []
  })

  return (
    <div
      className="fixed inset-0 bg-slate-900/50 backdrop-blur-sm flex items-center justify-center z-50 p-4"
      onClick={e => { if (e.target === e.currentTarget) onClose() }}
    >
      <div className="w-full max-w-lg max-h-[90vh] flex flex-col bg-white rounded-2xl shadow-xl border border-slate-100 overflow-hidden">
        <div className="px-5 py-4 border-b border-slate-200 flex items-start justify-between gap-3">
          <div className="min-w-0">
            <h3 className="text-lg font-semibold text-slate-800 flex items-center gap-2">
              <Info size={17} className="text-blue-600" /> OP {op.op_docto}
            </h3>
            <p className="text-xs text-slate-500 mt-0.5 truncate" title={op.item ?? ''}>
              {op.item || '—'}{(data?.marca ?? op.marca) ? ` · ${data?.marca ?? op.marca}` : ''}
            </p>
          </div>
          <button type="button" onClick={onClose} title="Cerrar" className="text-slate-400 hover:text-slate-600 hover:bg-slate-100 rounded-lg p-1 transition">
            <X size={20} />
          </button>
        </div>

        <div className="px-5 py-4 space-y-4 overflow-y-auto">
          {isLoading && <Loading label="Cargando OP..." />}
          {error && (
            <p className="text-sm text-rose-700 bg-rose-50 rounded-lg px-3 py-2">No se pudo cargar la OP: {textoError(error)}</p>
          )}
          {data && (
            <>
              <dl className="grid grid-cols-2 gap-2">
                {([
                  { k: 'Número de OP', v: String(data.op_docto) },
                  // La consulta de OPs de Siesa no trae el calibre: solo lo tienen las OPs antiguas.
                  {
                    k: 'Calibre', v: data.calibre || 'No llega de Siesa', tenue: !data.calibre,
                    title: data.calibre ? undefined : 'La consulta de OPs de Siesa no envía el calibre; solo lo tienen las OPs anteriores.',
                  },
                  { k: 'Pedido (PK)', v: data.pedidos || 'Sin pedido en Siesa', ancho: true },
                  { k: 'Cliente', v: data.clientes || '—', ancho: true },
                  { k: 'Fecha de la OP', v: fmtFecha(data.fecha_docto) },
                  { k: 'Entrega', v: fmtFecha(data.fecha_entrega) },
                ] as { k: string; v: string; ancho?: boolean; tenue?: boolean; title?: string }[]).map(({ k, v, ancho, tenue, title }) => (
                  <div key={k} title={title} className={`rounded-xl bg-slate-50 border border-slate-100 px-3 py-2 min-w-0 ${ancho ? 'col-span-2' : ''}`}>
                    <dt className="text-[11px] text-slate-500">{k}</dt>
                    <dd className={`text-sm break-words ${tenue ? 'font-normal text-slate-400' : 'font-semibold text-slate-800'}`}>{v}</dd>
                  </div>
                ))}
              </dl>

              {!data.en_siesa && (
                <p className="text-xs text-slate-600 bg-slate-100 rounded-lg px-3 py-2">
                  Esta OP ya no sale en Siesa (cerrada): los datos son los últimos que se recibieron.
                </p>
              )}

              <div>
                <p className="text-xs font-semibold uppercase tracking-wide text-slate-500 mb-2">Componentes</p>
                <ol className="space-y-2">
                  {data.componentes.map((c, i) => {
                    const info = c.etapa ? COMPONENTE[c.etapa] : null
                    const est = ESTADO_COMPONENTE[c.estado]
                    const pct = c.cantidad > 0 ? Math.min((c.entregado / c.cantidad) * 100, 100) : 0
                    const maquinas = programadaEn(c.ruta)
                    return (
                      <li key={i} className="rounded-xl border border-slate-200 p-3">
                        <div className="flex items-start gap-2.5">
                          <span className={`w-7 h-7 rounded-md text-xs font-bold flex items-center justify-center shrink-0 ${est.letra}`}>
                            {info?.letra ?? '·'}
                          </span>
                          <div className="flex-1 min-w-0">
                            <div className="flex items-center justify-between gap-2">
                              <p className="text-sm font-semibold text-slate-800">{info?.nombre ?? 'Otro componente'}</p>
                              <span className={`shrink-0 text-[11px] font-semibold px-1.5 py-0.5 rounded-md ${est.chip}`}>{est.texto}</span>
                            </div>
                            <p className="text-xs text-slate-500 truncate" title={[c.item, c.ruta].filter(Boolean).join(' · ')}>
                              {c.item || '—'}{c.ruta ? ` · ${c.ruta}` : ''}
                            </p>
                            <div className="mt-2 h-1.5 bg-slate-100 rounded-full overflow-hidden">
                              <div className={`h-full rounded-full ${est.barra}`} style={{ width: `${pct}%` }} />
                            </div>
                            <div className="mt-1 flex justify-between gap-2 text-[11px] text-slate-600 tabular-nums">
                              <span>{fmtNum(c.entregado)} de {fmtNum(c.cantidad)} entregadas</span>
                              <span>{c.pendiente > 0 ? `faltan ${fmtNum(c.pendiente)}` : 'sin pendiente'}</span>
                            </div>
                            <div className="mt-1.5 flex flex-wrap gap-x-3 gap-y-0.5 text-[11px] text-slate-500">
                              <span className="inline-flex items-center gap-1">
                                <CalendarDays size={10} /> Terminación {fmtFecha(c.fecha_terminacion)}
                              </span>
                              {c.fecha_cumplida && (
                                <span className="inline-flex items-center gap-1 text-emerald-700">
                                  <CheckCircle2 size={10} /> Cumplido {fmtFecha(c.fecha_cumplida)}
                                </span>
                              )}
                              {c.estado_siesa && <span>Siesa: {c.estado_siesa}</span>}
                            </div>
                            {maquinas.length > 0 && (
                              <p className="mt-1 text-[11px] text-blue-700">Programada en {maquinas.join(', ')}</p>
                            )}
                          </div>
                        </div>
                      </li>
                    )
                  })}
                </ol>
              </div>
            </>
          )}
        </div>
      </div>
    </div>
  )
}

function ParcialModal({
  col, op, onClose, onGuardado,
}: { col: MaqColumna; op: MaqOp; onClose: () => void; onGuardado: () => Promise<unknown> }) {
  // Parcial en curso: se cambia su cantidad y se conserva lo ya producido de él.
  // Sin parcial o con el anterior cumplido: el nuevo se cuenta desde lo que la OP lleva hoy.
  const enCurso = op.parcial != null && !op.parcial_cumplido
  const producido = enCurso ? op.parcial_producido ?? 0 : 0
  const maximo = op.pendiente + producido
  const [texto, setTexto] = useState(enCurso ? String(op.parcial) : '')
  const terminar = async () => { await onGuardado(); onClose() }
  const mutGuardar = useMutation({
    mutationFn: (cantidad: number) => ponerParcialOp(col.maquina_id, op.op_docto, cantidad),
    onSuccess: terminar,
  })
  const mutQuitar = useMutation({
    mutationFn: () => quitarParcialOp(col.maquina_id, op.op_docto),
    onSuccess: terminar,
  })
  const ocupado = mutGuardar.isPending || mutQuitar.isPending
  const error = mutGuardar.error ?? mutQuitar.error

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape' && !ocupado) onClose() }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [onClose, ocupado])

  const cantidad = Number(texto)
  const valida = texto !== '' && Number.isInteger(cantidad) && cantidad >= 1 && cantidad <= maximo
  const falta = valida ? Math.max(cantidad - producido, 0) : 0
  // Si la OP está repartida, todas las máquinas hacen su parte a la vez: tardan falta / capacidad total.
  const capTotal = op.participacion > 0 ? (col.capacidad_hora * 100) / op.participacion : col.capacidad_hora
  const horas = capTotal > 0 ? falta / capTotal : null
  const repartida = op.compartida_con.length > 0

  return (
    <div className="fixed inset-0 bg-slate-900/50 backdrop-blur-sm flex items-center justify-center z-50 p-4">
      <form
        onSubmit={e => { e.preventDefault(); if (valida && !ocupado) mutGuardar.mutate(cantidad) }}
        className="w-full max-w-md bg-white rounded-2xl shadow-xl border border-slate-100 overflow-hidden"
      >
        <div className="px-5 py-4 border-b border-slate-200 flex items-start justify-between gap-3">
          <div className="min-w-0">
            <h3 className="text-lg font-semibold text-slate-800 flex items-center gap-2">
              <Scissors size={17} className="text-indigo-600" /> Parcial · OP {op.op_docto}
            </h3>
            <p className="text-xs text-slate-500 mt-0.5 truncate" title={op.item ?? ''}>
              {op.item || '—'}{op.marca ? ` · ${op.marca}` : ''}
            </p>
          </div>
          <button type="button" onClick={onClose} disabled={ocupado} title="Cerrar" className="text-slate-400 hover:text-slate-600 hover:bg-slate-100 rounded-lg p-1 transition">
            <X size={20} />
          </button>
        </div>

        <div className="px-5 py-4 space-y-3">
          <div className="grid grid-cols-3 gap-2 text-center">
            {([
              ['Ordenadas', op.cantidad],
              ['Producidas', op.cant_consumida],
              ['Faltan', op.pendiente],
            ] as const).map(([k, v]) => (
              <div key={k} className="rounded-xl bg-slate-50 border border-slate-100 py-2">
                <p className="text-[11px] text-slate-500">{k}</p>
                <p className="text-sm font-semibold text-slate-800 tabular-nums">{fmtNum(v)}</p>
              </div>
            ))}
          </div>

          {enCurso && (
            <p className="text-xs text-indigo-700 bg-indigo-50 rounded-lg px-3 py-2">
              Parcial actual: {fmtNum(op.parcial)} u. Ya se produjeron {fmtNum(producido)} desde que se puso.
            </p>
          )}
          {op.parcial_cumplido && (
            <p className="text-xs text-emerald-700 bg-emerald-50 rounded-lg px-3 py-2">
              El parcial de {fmtNum(op.parcial)} u. ya se cumplió. El nuevo se cuenta desde hoy y la OP vuelve al final del orden de trabajo.
            </p>
          )}

          <label className="block">
            <span className="text-sm font-medium text-slate-700">Cantidad del parcial (unidades)</span>
            <input
              autoFocus
              type="number"
              inputMode="numeric"
              min={1}
              max={maximo}
              step={1}
              value={texto}
              onChange={e => setTexto(e.target.value)}
              placeholder={`Hasta ${fmtNum(maximo)}`}
              className="mt-1 w-full px-3 py-2 rounded-xl border border-slate-200 text-sm tabular-nums focus:outline-none focus:ring-2 focus:ring-indigo-300"
            />
            <span className="block mt-1 text-[11px] text-slate-500">
              {enCurso
                ? `Cuenta desde que se puso el parcial. Máximo ${fmtNum(maximo)} (lo que falta de la OP más lo ya producido del parcial).`
                : `Unidades a producir desde hoy. Máximo ${fmtNum(maximo)}, lo que le falta a la OP.`}
            </span>
          </label>

          {texto !== '' && !valida && (
            <p className="text-xs text-rose-600">Escribe un número entero entre 1 y {fmtNum(maximo)}.</p>
          )}
          {valida && (
            <div className="text-xs text-slate-600 bg-slate-50 rounded-lg px-3 py-2 space-y-0.5">
              <p>
                Se programan <b className="text-slate-800">{fmtNum(falta)} u.</b>
                {horas != null && <> · ≈ <b className="text-slate-800">{horas.toFixed(1)} h</b> de máquina</>}
                {repartida && <> (repartidas con {op.compartida_con.join(', ')}, al mismo tiempo)</>}
              </p>
              <p className="text-slate-500">
                La fecha de terminación se recalcula al guardar, según el orden de trabajo de la máquina.
                Al cumplirse, la OP queda al final de la lista.
              </p>
            </div>
          )}
          {error && <p className="text-xs text-rose-600">No se pudo guardar: {textoError(error)}</p>}
        </div>

        <div className="px-5 py-3 border-t border-slate-200 flex items-center justify-between gap-2 flex-wrap">
          {op.parcial != null ? (
            <button
              type="button"
              onClick={() => mutQuitar.mutate()}
              disabled={ocupado}
              title="Vuelve a programar todo lo que le falta a la OP"
              className="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl text-sm text-rose-600 hover:bg-rose-50 disabled:opacity-50 transition"
            >
              {mutQuitar.isPending && <Loader2 size={14} className="animate-spin" />}
              Quitar parcial
            </button>
          ) : <span />}
          <div className="flex gap-2">
            <button type="button" onClick={onClose} disabled={ocupado} className="px-4 py-2 rounded-xl text-sm text-slate-600 hover:bg-slate-100 transition">
              Cancelar
            </button>
            <button
              type="submit"
              disabled={!valida || ocupado}
              className="inline-flex items-center gap-2 px-4 py-2 rounded-xl bg-indigo-600 hover:bg-indigo-700 disabled:opacity-50 disabled:cursor-not-allowed text-white text-sm font-medium shadow-sm transition"
            >
              {mutGuardar.isPending ? <Loader2 size={15} className="animate-spin" /> : <Scissors size={15} />}
              Guardar parcial
            </button>
          </div>
        </div>
      </form>
    </div>
  )
}

// ── Ventana "Agregar OP" ───────────────────────────────────────

function AgregarOpsModal({
  col, onClose, onAgregado,
}: { col: MaqColumna; onClose: () => void; onAgregado: () => Promise<unknown> }) {
  const { data = [], isLoading, error } = useQuery({
    queryKey: ['kanban-maquinas-disponibles', col.maquina_id],
    queryFn: () => getOpsDisponiblesMaquina(col.maquina_id),
    staleTime: 0,
  })
  const [sel, setSel] = useState<Set<number>>(new Set())
  const [busq, setBusq] = useState('')
  const mut = useMutation({
    mutationFn: (doctos: number[]) => agregarOpsMaquina(col.maquina_id, doctos),
    // La ventana se cierra cuando el tablero ya muestra las OPs nuevas.
    onSuccess: async () => { await onAgregado(); onClose() },
  })

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape' && !mut.isPending) onClose() }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [onClose, mut.isPending])

  const q = busq.trim().toLowerCase()
  const visibles = q
    ? data.filter(o =>
        String(o.op_docto).includes(q) ||
        (o.item ?? '').toLowerCase().includes(q) ||
        (o.marca ?? '').toLowerCase().includes(q) ||
        (o.clientes ?? '').toLowerCase().includes(q))
    : data
  const toggle = (d: number) => setSel(prev => {
    const n = new Set(prev)
    if (n.has(d)) n.delete(d); else n.add(d)
    return n
  })
  const seleccionadas = data.filter(o => sel.has(o.op_docto))   // en el orden de la lista (fecha de entrega)
  const repartiendo = seleccionadas.filter(o => o.programada_en_ids.length > 0).length

  return (
    <div className="fixed inset-0 bg-slate-900/50 backdrop-blur-sm flex items-center justify-center z-50 p-4">
      <div className="w-full max-w-3xl h-[85vh] bg-white rounded-2xl shadow-xl border border-slate-100 flex flex-col overflow-hidden">
        <div className="px-5 py-4 border-b border-slate-200 flex items-start justify-between gap-3">
          <div>
            <h3 className="text-lg font-semibold text-slate-800">Agregar OPs a {col.maquina_nombre}</h3>
            <p className="text-xs text-slate-500 mt-0.5">
              Ruta {col.ruta_nombre} · OPs abiertas con unidades pendientes. Se agregan al final del orden de trabajo.
              Si una OP ya está en otra máquina, se reparte entre ambas según su capacidad y termina antes.
            </p>
          </div>
          <button onClick={onClose} disabled={mut.isPending} title="Cerrar" className="text-slate-400 hover:text-slate-600 hover:bg-slate-100 rounded-lg p-1 transition">
            <X size={20} />
          </button>
        </div>

        <div className="px-5 py-3 border-b border-slate-100">
          <div className="relative">
            <Search size={14} className="absolute left-3 top-1/2 -translate-y-1/2 text-slate-400" />
            <input
              autoFocus
              value={busq}
              onChange={e => setBusq(e.target.value)}
              placeholder="Buscar por OP, item, marca o cliente…"
              className="w-full pl-9 pr-3 py-2 rounded-xl border border-slate-200 text-sm focus:outline-none focus:ring-2 focus:ring-blue-300"
            />
          </div>
        </div>

        <div className="flex-1 overflow-auto min-h-0">
          {isLoading && (
            <div className="p-10 flex items-center justify-center text-slate-500 text-sm">
              <Loader2 size={16} className="animate-spin mr-2" /> Cargando OPs…
            </div>
          )}
          {error && <div className="p-6 text-rose-600 text-sm">No se pudieron cargar las OPs: {textoError(error)}</div>}
          {!isLoading && !error && visibles.length === 0 && (
            <div className="p-10 flex flex-col items-center text-slate-400 text-sm">
              <Inbox size={30} className="mb-2" />
              {data.length === 0 ? 'No hay OPs pendientes en esta ruta.' : 'Sin resultados para la búsqueda.'}
            </div>
          )}
          {!isLoading && visibles.length > 0 && (
            <table className="w-full text-sm">
              <thead className="bg-slate-50 text-slate-500 text-[11px] uppercase tracking-wide sticky top-0 z-10">
                <tr>
                  <th className="px-3 py-2 w-8"></th>
                  <th className="px-2 py-2 text-left">OP</th>
                  <th className="px-2 py-2 text-left">Item</th>
                  <th className="px-2 py-2 text-right">Pendiente</th>
                  <th className="px-2 py-2 text-right" title="Horas en esta máquina; si la OP se reparte, ya vienen divididas">Horas</th>
                  <th className="px-2 py-2 text-left">Entrega</th>
                  <th className="px-2 py-2 text-left">Máquina</th>
                </tr>
              </thead>
              <tbody>
                {visibles.map(o => {
                  const marcada = sel.has(o.op_docto)
                  const dias = diasPara(o.fecha_entrega)
                  return (
                    <tr
                      key={o.op_docto}
                      onClick={() => toggle(o.op_docto)}
                      className={`border-t border-slate-100 cursor-pointer ${marcada ? 'bg-blue-50' : 'hover:bg-slate-50'}`}
                    >
                      <td className="px-3 py-2">
                        <input
                          type="checkbox"
                          checked={marcada}
                          onChange={() => toggle(o.op_docto)}
                          onClick={e => e.stopPropagation()}
                          className="w-4 h-4 accent-blue-600 cursor-pointer align-middle"
                        />
                      </td>
                      <td className="px-2 py-2 font-mono font-semibold text-slate-800">{o.op_docto}</td>
                      <td className="px-2 py-2 max-w-[240px]">
                        <p className="truncate text-slate-700" title={o.item ?? ''}>{o.item || '—'}</p>
                        {(o.marca || o.clientes) && (
                          <p className="truncate text-[11px] text-slate-400" title={o.clientes ?? ''}>
                            {[o.marca, o.clientes].filter(Boolean).join(' · ')}
                          </p>
                        )}
                      </td>
                      <td className="px-2 py-2 text-right tabular-nums">{fmtNum(o.pendiente)}</td>
                      <td className="px-2 py-2 text-right tabular-nums text-slate-500">{o.horas != null ? o.horas.toFixed(1) : '—'}</td>
                      <td className={`px-2 py-2 whitespace-nowrap ${dias !== null && dias < 0 ? 'text-rose-600 font-semibold' : 'text-slate-600'}`}>
                        {fmtDia(o.fecha_entrega)}
                      </td>
                      <td className="px-2 py-2 whitespace-nowrap">
                        {o.programada_en
                          ? <span className="text-[11px] font-medium px-1.5 py-0.5 rounded bg-violet-100 text-violet-700" title="Si la agregas aquí, se reparte entre las máquinas según su capacidad">En {o.programada_en}</span>
                          : <span className="text-[11px] text-slate-400">Sin máquina</span>}
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          )}
        </div>

        <div className="px-5 py-3 border-t border-slate-200 flex items-center justify-between gap-3 flex-wrap">
          <div className="text-xs text-slate-500">
            {mut.error
              ? <span className="text-rose-600">No se pudieron agregar: {textoError(mut.error)}</span>
              : <>
                  <b className="text-slate-700">{seleccionadas.length}</b> seleccionada{seleccionadas.length === 1 ? '' : 's'}
                  {repartiendo > 0 && <span className="text-violet-700"> · {repartiendo} se repartirá{repartiendo === 1 ? '' : 'n'} con otra máquina</span>}
                </>}
          </div>
          <div className="flex gap-2">
            <button onClick={onClose} disabled={mut.isPending} className="px-4 py-2 rounded-xl text-sm text-slate-600 hover:bg-slate-100 transition">
              Cancelar
            </button>
            <button
              onClick={() => mut.mutate(seleccionadas.map(o => o.op_docto))}
              disabled={!seleccionadas.length || mut.isPending}
              className="inline-flex items-center gap-2 px-4 py-2 rounded-xl bg-blue-600 hover:bg-blue-700 disabled:opacity-50 disabled:cursor-not-allowed text-white text-sm font-medium shadow-sm transition"
            >
              {mut.isPending ? <Loader2 size={15} className="animate-spin" /> : <Plus size={15} />}
              Agregar {seleccionadas.length || ''}
            </button>
          </div>
        </div>
      </div>
    </div>
  )
}

// ── Tablero ────────────────────────────────────────────────────

export default function KanbanMaquinas() {
  const qc = useQueryClient()
  const user = useAuthStore(s => s.user)
  const permiso = usePermiso('planeacion')
  const puedeEditar = user?.rol === 'Administrador' || permiso.editar

  const [busqueda, setBusqueda] = useState('')
  const [filtroNivel, setFiltroNivel] = useState<NivelPrioridad | null>(null)
  const [soloConOps, setSoloConOps] = useState(false)
  const [agregarA, setAgregarA] = useState<MaqColumna | null>(null)
  const [parcialDe, setParcialDe] = useState<{ col: MaqColumna; op: MaqOp } | null>(null)
  const [infoDe, setInfoDe] = useState<MaqOp | null>(null)

  const { data: cols = [], isLoading, error } = useQuery({
    queryKey: KANBAN_MAQUINAS_KEY,
    queryFn: getKanbanMaquinas,
  })

  // La programación también alimenta el KPI de OPs sin asignar.
  const refrescar = () => Promise.all([
    qc.invalidateQueries({ queryKey: KANBAN_MAQUINAS_KEY }),
    qc.invalidateQueries({ queryKey: ['kpis'] }),
  ])

  const optimista = async (cambio: (cs: MaqColumna[]) => MaqColumna[]) => {
    await qc.cancelQueries({ queryKey: KANBAN_MAQUINAS_KEY })
    const previo = qc.getQueryData<MaqColumna[]>(KANBAN_MAQUINAS_KEY)
    qc.setQueryData<MaqColumna[]>(KANBAN_MAQUINAS_KEY, old => (old ? cambio(old) : old))
    return { previo }
  }
  const revertir = (ctx: { previo?: MaqColumna[] } | undefined, que: string, err: unknown) => {
    if (ctx?.previo) qc.setQueryData(KANBAN_MAQUINAS_KEY, ctx.previo)
    alert(`${que}:\n${textoError(err)}`)
  }
  const renumerar = (ops: MaqOp[]) => ops.map((o, i) => ({ ...o, orden: i + 1 }))

  const mutNivel = useMutation({
    mutationFn: ({ maquina_id, nivel }: { maquina_id: number; nivel: NivelPrioridad }) =>
      cambiarNivelMaquina(maquina_id, nivel),
    onMutate: ({ maquina_id, nivel }) => optimista(cs => cs.map(c =>
      c.maquina_id === maquina_id
        ? { ...c, nivel, nivel_por: user?.nombre ?? c.nivel_por, nivel_at: new Date().toISOString() }
        : c)),
    onError: (err, _v, ctx) => revertir(ctx, 'No se pudo cambiar la prioridad', err),
    onSettled: () => qc.invalidateQueries({ queryKey: KANBAN_MAQUINAS_KEY }),
  })

  const mutOrden = useMutation({
    mutationFn: ({ maquina_id, doctos }: { maquina_id: number; doctos: number[] }) =>
      ordenarOpsMaquina(maquina_id, doctos),
    onMutate: ({ maquina_id, doctos }) => optimista(cs => cs.map(c => {
      if (c.maquina_id !== maquina_id) return c
      const pos = new Map(doctos.map((d, i) => [d, i]))
      const ops = [...c.ops].sort((a, b) => (pos.get(a.op_docto) ?? 1e9) - (pos.get(b.op_docto) ?? 1e9))
      return { ...c, ops: renumerar(ops) }
    })),
    onError: (err, _v, ctx) => revertir(ctx, 'No se pudo guardar el orden', err),
    onSettled: () => qc.invalidateQueries({ queryKey: KANBAN_MAQUINAS_KEY }),
  })

  const mutQuitar = useMutation({
    mutationFn: ({ maquina_id, op_docto }: { maquina_id: number; op_docto: number }) =>
      quitarOpMaquina(maquina_id, op_docto),
    onMutate: ({ maquina_id, op_docto }) => optimista(cs => cs.map(c =>
      c.maquina_id === maquina_id
        ? { ...c, ops: renumerar(c.ops.filter(o => o.op_docto !== op_docto)) }
        : c)),
    onError: (err, _v, ctx) => revertir(ctx, 'No se pudo quitar la OP', err),
    onSettled: refrescar,
  })

  const q = busqueda.trim().toLowerCase()

  const visibles = useMemo(() => {
    const posServidor = new Map(cols.map((c, i) => [c.maquina_id, i]))
    return cols
      .filter(c => !filtroNivel || c.nivel === filtroNivel)
      .map(c => {
        if (!q) return { col: c, ops: c.ops, coincide: true }
        const coincideMaquina = c.maquina_nombre.toLowerCase().includes(q) || c.ruta_nombre.toLowerCase().includes(q)
        const ops = coincideMaquina ? c.ops : c.ops.filter(o =>
          String(o.op_docto).includes(q) ||
          (o.item ?? '').toLowerCase().includes(q) ||
          (o.marca ?? '').toLowerCase().includes(q) ||
          (o.clientes ?? '').toLowerCase().includes(q))
        return { col: c, ops, coincide: coincideMaquina || ops.length > 0 }
      })
      .filter(x => x.coincide && (!soloConOps || x.col.ops.length > 0))
      // Dentro de cada apartado: disponibles primero; luego Muy alto → Alto → Normal; luego el orden de las rutas.
      .sort((a, b) =>
        Number(!a.col.disponible) - Number(!b.col.disponible) ||
        ORDEN_NIVEL.indexOf(a.col.nivel) - ORDEN_NIVEL.indexOf(b.col.nivel) ||
        (posServidor.get(a.col.maquina_id) ?? 0) - (posServidor.get(b.col.maquina_id) ?? 0))
  }, [cols, filtroNivel, q, soloConOps])

  const resumen = useMemo(() => {
    const porNivel: Record<NivelPrioridad, number> = { muy_alto: 0, alto: 0, normal: 0 }
    const grupos: Record<GrupoMaquina, { maquinas: number; programadas: number; sinMaquina: number }> = {
      semiproceso: { maquinas: 0, programadas: 0, sinMaquina: 0 },
      terminado: { maquinas: 0, programadas: 0, sinMaquina: 0 },
    }
    const rutasContadas = new Set<number>()   // sin_programar es por ruta: se cuenta una vez
    const opsContadas = new Set<string>()     // una OP repartida en varias máquinas cuenta una vez
    for (const c of cols) {
      porNivel[c.nivel] += 1
      const g = grupos[c.grupo] ?? grupos.terminado
      g.maquinas += 1
      for (const o of c.ops) {
        const clave = `${c.ruta_id}-${o.op_docto}`
        if (!opsContadas.has(clave)) {
          opsContadas.add(clave)
          g.programadas += 1
        }
      }
      if (!rutasContadas.has(c.ruta_id)) {
        rutasContadas.add(c.ruta_id)
        g.sinMaquina += c.sin_programar
      }
    }
    return {
      porNivel,
      grupos,
      programadas: grupos.semiproceso.programadas + grupos.terminado.programadas,
      sinMaquina: grupos.semiproceso.sinMaquina + grupos.terminado.sinMaquina,
    }
  }, [cols])

  if (isLoading) return <Loading label="Cargando máquinas..." />
  if (error) {
    return (
      <div className="bg-white rounded-2xl border border-rose-100 shadow-sm p-8 text-center text-rose-600 text-sm">
        No se pudo cargar el tablero: {textoError(error)}
      </div>
    )
  }
  if (cols.length === 0) {
    return (
      <div className="bg-white rounded-2xl border border-slate-100 shadow-sm p-12 text-center">
        <Inbox size={40} className="mx-auto text-slate-200 mb-3" />
        <p className="text-slate-400 font-medium">No hay máquinas con ruta Siesa asociada.</p>
        <p className="text-slate-300 text-sm mt-1">Asigna una ruta a cada máquina en Configuración.</p>
      </div>
    )
  }

  return (
    <div className="space-y-4">
      <div className="bg-white rounded-2xl border border-slate-100 shadow-sm p-4 space-y-3">
        <div className="flex items-center gap-2 flex-wrap">
          <button
            type="button"
            onClick={() => setFiltroNivel(null)}
            className={`px-3 py-1.5 rounded-lg text-xs font-semibold transition ${
              filtroNivel === null ? 'bg-slate-800 text-white' : 'bg-slate-100 text-slate-600 hover:bg-slate-200'
            }`}
          >
            Todas · {cols.length}
          </button>
          {ORDEN_NIVEL.map(n => (
            <button
              key={n}
              type="button"
              onClick={() => setFiltroNivel(f => (f === n ? null : n))}
              className={`inline-flex items-center gap-1 px-3 py-1.5 rounded-lg text-xs font-semibold transition ${
                filtroNivel === n ? NIVELES[n].activo : `${NIVELES[n].chip} hover:brightness-95`
              }`}
            >
              <Flag size={11} /> {NIVELES[n].label} · {resumen.porNivel[n]}
            </button>
          ))}

          <label className="inline-flex items-center gap-2 text-xs text-slate-600 ml-2 cursor-pointer select-none">
            <input
              type="checkbox"
              checked={soloConOps}
              onChange={e => setSoloConOps(e.target.checked)}
              className="w-4 h-4 accent-blue-600"
            />
            Solo máquinas con OPs
          </label>

          <div className="relative ml-auto w-full sm:w-72">
            <Search size={14} className="absolute left-3 top-1/2 -translate-y-1/2 text-slate-400 pointer-events-none" />
            <input
              value={busqueda}
              onChange={e => setBusqueda(e.target.value)}
              placeholder="Buscar máquina, OP, item o marca…"
              className="w-full pl-9 pr-8 py-2 text-sm bg-white border border-slate-200 rounded-xl focus:outline-none focus:ring-2 focus:ring-blue-300"
            />
            {busqueda && (
              <button type="button" onClick={() => setBusqueda('')} className="absolute right-2 top-1/2 -translate-y-1/2 text-slate-400 hover:text-slate-600">
                <X size={14} />
              </button>
            )}
          </div>
        </div>

        <div className="flex items-center gap-x-4 gap-y-1 flex-wrap text-xs text-slate-500">
          <span className="inline-flex items-center gap-1.5">
            <AlertTriangle size={13} className="text-rose-500" />
            Si falta personal, se atienden primero las máquinas <b className="text-rose-600">Muy alto</b>, luego <b className="text-amber-600">Alto</b>.
          </span>
          <span className="inline-flex items-center gap-1">
            <CheckCircle2 size={13} className="text-blue-500" />
            <b className="text-slate-700">{resumen.programadas}</b> OPs programadas · <b className="text-slate-700">{resumen.sinMaquina}</b> sin máquina
          </span>
          {puedeEditar && q && <span className="text-amber-700">Para cambiar el orden arrastrando, borra la búsqueda.</span>}
          {puedeEditar && !q && (
            <span className="hidden [@media(pointer:coarse)]:inline">
              Para cambiar el orden, mantén presionada una OP y muévela; deslizar solo desplaza la lista.
            </span>
          )}
          {!puedeEditar && (
            <span className="text-slate-400" title="Se asigna en Usuarios → Roles">
              Solo lectura: para agregar OPs y poner prioridades se necesita el permiso Planeación → Editar.
            </span>
          )}
        </div>
      </div>

      {visibles.length === 0 ? (
        <div className="bg-white rounded-2xl border border-slate-100 shadow-sm p-10 text-center text-slate-400 text-sm">
          Ninguna máquina coincide con el filtro.
        </div>
      ) : (
        GRUPOS.map(({ id, titulo, detalle, Icono, icono }) => {
          const delGrupo = visibles.filter(x => (x.col.grupo ?? 'terminado') === id)
          if (delGrupo.length === 0) return null
          const r = resumen.grupos[id]
          return (
            <section key={id} className="space-y-3">
              <div className="flex items-center gap-3 flex-wrap pt-1">
                <div className={`w-9 h-9 rounded-xl flex items-center justify-center shrink-0 ${icono}`}>
                  <Icono size={18} />
                </div>
                <div className="min-w-0">
                  <h2 className="text-lg font-bold text-slate-800 leading-tight">{titulo}</h2>
                  <p className="text-xs text-slate-500">{detalle}</p>
                </div>
                <div className="ml-auto flex items-center gap-1.5 text-xs text-slate-600 flex-wrap">
                  <span className="px-2 py-1 rounded-lg bg-white border border-slate-200">
                    <b>{r.maquinas}</b> máquina{r.maquinas === 1 ? '' : 's'}
                  </span>
                  <span className="px-2 py-1 rounded-lg bg-white border border-slate-200">
                    <b>{r.programadas}</b> OP{r.programadas === 1 ? '' : 's'} programada{r.programadas === 1 ? '' : 's'}
                  </span>
                  <span className={`px-2 py-1 rounded-lg border ${
                    r.sinMaquina ? 'bg-amber-50 border-amber-200 text-amber-800' : 'bg-white border-slate-200'
                  }`}>
                    <b>{r.sinMaquina}</b> sin máquina
                  </span>
                </div>
              </div>
              <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4 2xl:grid-cols-5 gap-4 items-start">
                {delGrupo.map(({ col, ops }) => (
                  <ColumnaMaquina
                    key={col.maquina_id}
                    col={col}
                    ops={ops}
                    puedeEditar={puedeEditar}
                    arrastrable={puedeEditar && !q}
                    onNivel={nivel => mutNivel.mutate({ maquina_id: col.maquina_id, nivel })}
                    onAgregar={() => setAgregarA(col)}
                    onQuitar={op_docto => mutQuitar.mutate({ maquina_id: col.maquina_id, op_docto })}
                    onOrden={doctos => mutOrden.mutate({ maquina_id: col.maquina_id, doctos })}
                    onParcial={op => setParcialDe({ col, op })}
                    onInfo={setInfoDe}
                  />
                ))}
              </div>
            </section>
          )
        })
      )}

      {agregarA && (
        <AgregarOpsModal col={agregarA} onClose={() => setAgregarA(null)} onAgregado={refrescar} />
      )}
      {infoDe && <DetalleOpModal op={infoDe} cols={cols} onClose={() => setInfoDe(null)} />}
      {parcialDe && (
        <ParcialModal col={parcialDe.col} op={parcialDe.op} onClose={() => setParcialDe(null)} onGuardado={refrescar} />
      )}
    </div>
  )
}
