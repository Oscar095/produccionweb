import { useEffect, useMemo, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  AlertTriangle, CalendarClock, CheckCircle2, ChevronLeft, ChevronRight, Copy, Eraser,
  Info, Loader2, Save, Undo2, Wand2,
} from 'lucide-react'
import {
  getTurnosSemana, guardarTurnosSemana,
  type MaquinaTurnos, type SemanaTurnos, type TurnoProgramado,
} from '../api/planning'
import { usePermiso } from '../store/auth'

/**
 * Programación semanal de turnos por máquina.
 *
 * Es la base del tiempo planificado del OEE: Disponibilidad, Rendimiento,
 * Utilización y TEEP se calculan sobre los turnos que se marcan aquí. Una semana
 * sin ningún turno marcado se calcula con turnos deducidos de la producción.
 *
 * El día es productivo (06:00 → 06:00): el turno 3 del viernes termina el sábado
 * a las 06:00.
 */

const TURNOS = [
  { n: 1, label: 'T1', horas: '06–14' },
  { n: 2, label: 'T2', horas: '14–22' },
  { n: 3, label: 'T3', horas: '22–06' },
]
const FIN_TURNO_H: Record<number, number> = { 1: 14, 2: 22, 3: 30 }
const DIAS_CORTO = ['Lun', 'Mar', 'Mié', 'Jue', 'Vie', 'Sáb', 'Dom']
const MESES_CORTO = ['ene', 'feb', 'mar', 'abr', 'may', 'jun', 'jul', 'ago', 'sep', 'oct', 'nov', 'dic']
// Plantilla estándar: lunes a viernes 3 turnos, sábado T1.
const PLANTILLA: number[][] = [[1, 2, 3], [1, 2, 3], [1, 2, 3], [1, 2, 3], [1, 2, 3], [1], []]
const HORAS_TURNO = 8

// ── Fechas (siempre en hora local, sin pasar por UTC) ───────

function iso(d: Date): string {
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
}
function desdeIso(s: string): Date {
  const [y, m, d] = s.split('-').map(Number)
  return new Date(y, m - 1, d)
}
function sumarDias(s: string, n: number): string {
  const d = desdeIso(s)
  d.setDate(d.getDate() + n)
  return iso(d)
}
function lunesDe(d: Date): string {
  const x = new Date(d.getFullYear(), d.getMonth(), d.getDate())
  x.setDate(x.getDate() - ((x.getDay() + 6) % 7))
  return iso(x)
}
function etiquetaSemana(lunes: string): string {
  const a = desdeIso(lunes)
  const b = desdeIso(sumarDias(lunes, 6))
  const fa = `${a.getDate()} ${MESES_CORTO[a.getMonth()]}`
  const fb = `${b.getDate()} ${MESES_CORTO[b.getMonth()]} ${b.getFullYear()}`
  return `Semana del ${fa} al ${fb}`
}
function turnoTerminado(fecha: string, turno: number, ahora: Date): boolean {
  const fin = desdeIso(fecha)
  fin.setHours(FIN_TURNO_H[turno], 0, 0, 0)
  return fin <= ahora
}

const clave = (maquinaId: number, fecha: string, turno: number) => `${maquinaId}|${fecha}|${turno}`

function seleccionDe(data: SemanaTurnos | undefined): Set<string> {
  const s = new Set<string>()
  data?.maquinas.forEach(m =>
    Object.entries(m.programados).forEach(([f, ts]) => ts.forEach(t => s.add(clave(m.maquina_id, f, t)))),
  )
  return s
}

function mismoConjunto(a: Set<string>, b: Set<string>): boolean {
  if (a.size !== b.size) return false
  for (const k of a) if (!b.has(k)) return false
  return true
}

// ── Página ──────────────────────────────────────────────────

export default function ProgramacionTurnos() {
  const qc = useQueryClient()
  const puedeEditar = usePermiso('planeacion').editar
  const [semana, setSemana] = useState<string>(() => lunesDe(new Date()))
  const [sel, setSel] = useState<Set<string>>(new Set())
  const [aviso, setAviso] = useState<{ tipo: 'ok' | 'error' | 'info'; texto: string } | null>(null)

  const { data, isLoading, isError, error } = useQuery({
    queryKey: ['turnos-semana', semana],
    queryFn: () => getTurnosSemana(semana),
  })

  const original = useMemo(() => seleccionDe(data), [data])
  useEffect(() => { setSel(new Set(original)) }, [original])
  const sucio = !mismoConjunto(sel, original)

  const guardar = useMutation({
    mutationFn: () => {
      const turnos: TurnoProgramado[] = [...sel].map(k => {
        const [maquina_id, fecha, turno] = k.split('|')
        return { maquina_id: Number(maquina_id), fecha, turno: Number(turno) }
      })
      return guardarTurnosSemana(semana, turnos)
    },
    onSuccess: res => {
      qc.setQueryData(['turnos-semana', semana], res)
      qc.invalidateQueries({ queryKey: ['indicador'] })
      qc.invalidateQueries({ queryKey: ['analitica'] })
      setAviso({
        tipo: 'ok',
        texto: res.programada
          ? `Programación guardada: ${res.total_turnos} turnos. Los indicadores ya usan esta semana.`
          : 'Semana sin turnos: el OEE vuelve a deducir los turnos de la producción.',
      })
    },
    onError: (e: unknown) => {
      const detalle = (e as { response?: { data?: { detail?: string } } })?.response?.data?.detail
      setAviso({ tipo: 'error', texto: detalle ?? 'No se pudo guardar la programación.' })
    },
  })

  const ahora = new Date()
  const dias = data?.dias ?? Array.from({ length: 7 }, (_, i) => sumarDias(semana, i))
  const maquinas = useMemo(() => data?.maquinas ?? [], [data])

  const grupos = useMemo(() => {
    const out: { centro: string; maquinas: MaquinaTurnos[] }[] = []
    for (const m of maquinas) {
      const c = m.centro ?? 'Sin centro'
      const g = out.find(x => x.centro === c)
      if (g) g.maquinas.push(m)
      else out.push({ centro: c, maquinas: [m] })
    }
    return out
  }, [maquinas])

  // ── Acciones ──
  function cambiarSemana(nueva: string) {
    if (sucio && !window.confirm('Hay cambios sin guardar en esta semana. ¿Descartarlos?')) return
    setAviso(null)
    setSemana(nueva)
  }

  function alternar(k: string) {
    if (!puedeEditar) return
    setSel(prev => {
      const s = new Set(prev)
      if (s.has(k)) s.delete(k)
      else s.add(k)
      return s
    })
  }

  function alternarColumna(fecha: string, turno: number) {
    if (!puedeEditar) return
    const ks = maquinas.map(m => clave(m.maquina_id, fecha, turno))
    const todos = ks.every(k => sel.has(k))
    setSel(prev => {
      const s = new Set(prev)
      ks.forEach(k => (todos ? s.delete(k) : s.add(k)))
      return s
    })
  }

  function aplicarPlantilla(maquinaIds: number[]) {
    setSel(prev => {
      const s = new Set(prev)
      for (const mid of maquinaIds) {
        dias.forEach((f, i) => {
          TURNOS.forEach(t => s.delete(clave(mid, f, t.n)))
          PLANTILLA[i].forEach(t => s.add(clave(mid, f, t)))
        })
      }
      return s
    })
  }

  function limpiarFila(maquinaId: number) {
    setSel(prev => new Set([...prev].filter(k => !k.startsWith(`${maquinaId}|`))))
  }

  async function copiarSemanaAnterior() {
    const anterior = sumarDias(semana, -7)
    try {
      const prev = await qc.fetchQuery({
        queryKey: ['turnos-semana', anterior],
        queryFn: () => getTurnosSemana(anterior),
      })
      if (!prev.programada) {
        setAviso({ tipo: 'info', texto: 'La semana anterior no tiene programación para copiar.' })
        return
      }
      const validas = new Set(maquinas.map(m => m.maquina_id))
      const s = new Set<string>()
      prev.maquinas.forEach(m => {
        if (!validas.has(m.maquina_id)) return
        Object.entries(m.programados).forEach(([f, ts]) =>
          ts.forEach(t => s.add(clave(m.maquina_id, sumarDias(f, 7), t))),
        )
      })
      setSel(s)
      setAviso({ tipo: 'info', texto: `Copiados ${s.size} turnos de la semana anterior. Revisa y guarda.` })
    } catch {
      setAviso({ tipo: 'error', texto: 'No se pudo leer la semana anterior.' })
    }
  }

  // ── Totales ──
  const horasProgramadas = sel.size * HORAS_TURNO
  const capacidadProgramada = useMemo(() => {
    const cap = new Map(maquinas.map(m => [m.maquina_id, m.capacidad_hora]))
    let total = 0
    sel.forEach(k => { total += (cap.get(Number(k.split('|')[0])) ?? 0) * HORAS_TURNO })
    return total
  }, [sel, maquinas])
  const sinReporte = useMemo(() => {
    let n = 0
    for (const m of maquinas) {
      for (const f of dias) {
        for (const t of TURNOS) {
          if (sel.has(clave(m.maquina_id, f, t.n)) && turnoTerminado(f, t.n, ahora)
            && !(m.con_registro[f] ?? []).includes(t.n)) n++
        }
      }
    }
    return n
  }, [sel, maquinas, dias]) // eslint-disable-line react-hooks/exhaustive-deps

  // Turnos recién marcados que ya terminaron sin producción: se volverán «Sin reporte».
  const nuevosSinReporte = useMemo(() => {
    const ahoraTmp = new Date()
    const reg = new Map(maquinas.map(m => [m.maquina_id, m.con_registro]))
    let n = 0
    sel.forEach(k => {
      if (original.has(k)) return
      const [mid, f, t] = k.split('|')
      if (turnoTerminado(f, Number(t), ahoraTmp) && !(reg.get(Number(mid))?.[f] ?? []).includes(Number(t))) n++
    })
    return n
  }, [sel, original, maquinas])

  const esSemanaActual = semana === lunesDe(new Date())
  const semanasDesdeHoy = Math.round(
    (desdeIso(semana).getTime() - desdeIso(lunesDe(new Date())).getTime()) / (7 * 24 * 3600 * 1000),
  )

  return (
    <div className="min-h-screen bg-slate-50">
      {/* Hero */}
      <div className="bg-gradient-to-br from-slate-800 via-blue-900 to-blue-800 px-6 pt-6 pb-10">
        <div className="flex items-start justify-between flex-wrap gap-4">
          <div>
            <div className="flex items-center gap-2 mb-1">
              <CalendarClock size={20} className="text-blue-300" />
              <span className="text-blue-300 text-sm font-medium uppercase tracking-widest">Planeación</span>
            </div>
            <h1 className="text-3xl font-bold text-white">Programación de turnos</h1>
            <p className="text-blue-200 text-sm mt-1 max-w-3xl">
              Marca qué turnos corre cada máquina en la semana. Es el tiempo planificado del OEE:
              un turno programado sin producción ni ticket cuenta como parada «Sin reporte».
            </p>
          </div>
        </div>
      </div>

      <div className="px-6 -mt-5 pb-10 space-y-4">
        {/* Navegación de semanas */}
        <div className="bg-white rounded-2xl border border-slate-100 shadow-sm p-3 flex items-center gap-2 flex-wrap">
          <button
            onClick={() => cambiarSemana(sumarDias(semana, -7))}
            className="inline-flex items-center gap-1 px-3 py-2 rounded-xl border border-slate-200 text-sm text-slate-700 hover:bg-slate-50"
          >
            <ChevronLeft size={16} /> Anterior
          </button>
          <div className="px-4 py-2 rounded-xl bg-slate-800 text-white text-sm font-semibold min-w-[250px] text-center">
            {etiquetaSemana(semana)}
          </div>
          <button
            onClick={() => cambiarSemana(sumarDias(semana, 7))}
            className="inline-flex items-center gap-1 px-3 py-2 rounded-xl border border-slate-200 text-sm text-slate-700 hover:bg-slate-50"
          >
            Siguiente <ChevronRight size={16} />
          </button>
          <span className={`text-xs font-semibold px-2.5 py-1 rounded-lg ${
            semanasDesdeHoy === 0 ? 'bg-blue-50 text-blue-700'
              : semanasDesdeHoy > 0 ? 'bg-violet-50 text-violet-700'
                : 'bg-slate-100 text-slate-500'
          }`}>
            {semanasDesdeHoy === 0 ? 'Semana actual'
              : semanasDesdeHoy === 1 ? 'Próxima semana'
                : semanasDesdeHoy > 1 ? `Dentro de ${semanasDesdeHoy} semanas`
                  : semanasDesdeHoy === -1 ? 'Semana pasada'
                    : `Hace ${-semanasDesdeHoy} semanas`}
          </span>

          <div className="ml-auto flex items-center gap-2 flex-wrap">
            <div className="inline-flex rounded-xl border border-slate-200 overflow-hidden">
              <button
                onClick={() => cambiarSemana(lunesDe(new Date()))}
                className={`px-3 py-2 text-sm font-medium ${esSemanaActual ? 'bg-blue-600 text-white' : 'text-slate-700 hover:bg-slate-50'}`}
              >
                Esta semana
              </button>
              <button
                onClick={() => cambiarSemana(sumarDias(lunesDe(new Date()), 7))}
                className={`px-3 py-2 text-sm font-medium border-l border-slate-200 ${semanasDesdeHoy === 1 ? 'bg-blue-600 text-white' : 'text-slate-700 hover:bg-slate-50'}`}
              >
                Próxima semana
              </button>
            </div>
            <label className="inline-flex items-center gap-2 text-sm text-slate-500">
              Ir a
              <input
                type="date"
                value={semana}
                onChange={e => { if (e.target.value) cambiarSemana(lunesDe(desdeIso(e.target.value))) }}
                className="px-2 py-1.5 rounded-lg border border-slate-200 text-sm text-slate-700"
              />
            </label>
          </div>
        </div>

        {/* Estado y acciones */}
        <div className="bg-white rounded-2xl border border-slate-100 shadow-sm p-4 flex items-center gap-3 flex-wrap">
          {isLoading ? (
            <span className="text-sm text-slate-400 flex items-center gap-2"><Loader2 size={16} className="animate-spin" /> Cargando…</span>
          ) : data?.programada ? (
            <span className="inline-flex items-center gap-1.5 text-sm font-medium text-emerald-700 bg-emerald-50 px-3 py-1.5 rounded-lg">
              <CheckCircle2 size={16} /> Semana programada · {data.total_turnos} turnos guardados
            </span>
          ) : (
            <span className="inline-flex items-center gap-1.5 text-sm font-medium text-amber-700 bg-amber-50 px-3 py-1.5 rounded-lg">
              <AlertTriangle size={16} /> Sin programar: el OEE deduce los turnos de la producción
            </span>
          )}
          {sucio && <span className="text-sm text-blue-700 font-medium">Cambios sin guardar</span>}

          {puedeEditar ? (
            <div className="ml-auto flex items-center gap-2 flex-wrap">
              <button
                onClick={() => aplicarPlantilla(maquinas.map(m => m.maquina_id))}
                className="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl border border-slate-200 text-sm text-slate-700 hover:bg-slate-50"
                title="Lunes a viernes 3 turnos y sábado T1, para todas las máquinas"
              >
                <Wand2 size={15} /> Plantilla estándar
              </button>
              <button
                onClick={copiarSemanaAnterior}
                className="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl border border-slate-200 text-sm text-slate-700 hover:bg-slate-50"
              >
                <Copy size={15} /> Copiar semana anterior
              </button>
              <button
                onClick={() => setSel(new Set())}
                className="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl border border-slate-200 text-sm text-slate-700 hover:bg-slate-50"
              >
                <Eraser size={15} /> Limpiar
              </button>
              <button
                onClick={() => setSel(new Set(original))}
                disabled={!sucio}
                className="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl border border-slate-200 text-sm text-slate-700 hover:bg-slate-50 disabled:opacity-40"
              >
                <Undo2 size={15} /> Descartar
              </button>
              <button
                onClick={() => {
                  if (nuevosSinReporte > 0 && !window.confirm(
                    `Vas a programar ${nuevosSinReporte} turno(s) que ya terminaron sin producción.\n\n`
                    + 'Contarán como parada «Sin reporte» y bajarán la Disponibilidad de esas máquinas. '
                    + 'Programa en el pasado sólo si esos turnos de verdad estaban planeados.\n\n¿Guardar igual?',
                  )) return
                  guardar.mutate()
                }}
                disabled={!sucio || guardar.isPending}
                className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-blue-600 text-white text-sm font-semibold hover:bg-blue-700 disabled:opacity-40"
              >
                {guardar.isPending ? <Loader2 size={15} className="animate-spin" /> : <Save size={15} />} Guardar
              </button>
            </div>
          ) : (
            <span className="ml-auto text-xs text-slate-400">Sólo lectura: tu rol no puede editar Planeación.</span>
          )}
        </div>

        {aviso && (
          <div className={`rounded-xl px-4 py-3 text-sm border ${
            aviso.tipo === 'ok' ? 'bg-emerald-50 border-emerald-200 text-emerald-800'
              : aviso.tipo === 'error' ? 'bg-rose-50 border-rose-200 text-rose-700'
                : 'bg-blue-50 border-blue-200 text-blue-800'
          }`}>
            {aviso.texto}
          </div>
        )}

        {!isLoading && data && !data.programada && semanasDesdeHoy > 0 && sel.size === 0 && puedeEditar && (
          <div className="rounded-xl px-4 py-3 text-sm border bg-violet-50 border-violet-200 text-violet-800 flex items-center gap-2 flex-wrap">
            <Info size={16} />
            Esta semana aún no está programada. Empieza con
            <button onClick={copiarSemanaAnterior} className="font-semibold underline">copiar la semana anterior</button>
            o con la
            <button onClick={() => aplicarPlantilla(maquinas.map(m => m.maquina_id))} className="font-semibold underline">plantilla estándar</button>,
            ajusta los turnos de cada máquina y guarda.
          </div>
        )}

        {isError && (
          <div className="bg-rose-50 border border-rose-200 text-rose-700 rounded-2xl p-5 text-sm">
            Error cargando la programación: {(error as Error)?.message ?? 'desconocido'}
          </div>
        )}

        {/* Totales */}
        {!isLoading && data && (
          <div className="grid gap-3 grid-cols-2 md:grid-cols-4">
            <Resumen label="Turnos programados" valor={sel.size.toLocaleString('es-CO')} sub={`${maquinas.length} máquinas`} />
            <Resumen label="Horas programadas" valor={horasProgramadas.toLocaleString('es-CO')} sub="8 h por turno" />
            <Resumen label="Capacidad programada" valor={Math.round(capacidadProgramada).toLocaleString('es-CO')} sub="und a capacidad estándar" />
            <Resumen
              label="Programados sin reporte"
              valor={sinReporte.toLocaleString('es-CO')}
              sub="turnos ya cerrados sin producción"
              alerta={sinReporte > 0}
            />
          </div>
        )}

        {/* Grilla */}
        {!isLoading && data && (
          <div className="bg-white rounded-2xl border border-slate-100 shadow-sm overflow-x-auto">
            <table className="text-sm border-collapse min-w-full">
              <thead>
                <tr className="bg-slate-50">
                  <th rowSpan={2} className="sticky left-0 z-10 bg-slate-50 text-left px-4 py-2 text-xs font-semibold text-slate-500 uppercase tracking-wide min-w-[200px] border-b border-slate-200">
                    Máquina
                  </th>
                  {dias.map((f, i) => (
                    <th key={f} colSpan={3} className={`px-1 py-2 text-center text-xs font-semibold border-b border-l border-slate-200 ${i >= 5 ? 'text-slate-400' : 'text-slate-600'}`}>
                      {DIAS_CORTO[i]} {desdeIso(f).getDate()}
                    </th>
                  ))}
                  <th rowSpan={2} className="px-3 py-2 text-right text-xs font-semibold text-slate-500 uppercase tracking-wide border-b border-l border-slate-200">
                    Horas
                  </th>
                </tr>
                <tr className="bg-slate-50">
                  {dias.flatMap(f => TURNOS.map(t => (
                    <th key={`${f}-${t.n}`} className={`px-0.5 py-1 text-center border-b border-slate-200 ${t.n === 1 ? 'border-l' : ''}`}>
                      <button
                        onClick={() => alternarColumna(f, t.n)}
                        disabled={!puedeEditar}
                        title={`${t.label} ${t.horas} — marcar o desmarcar para todas las máquinas`}
                        className="text-[10px] font-semibold text-slate-500 hover:text-blue-700 disabled:hover:text-slate-500"
                      >
                        {t.label}
                      </button>
                    </th>
                  )))}
                </tr>
              </thead>
              <tbody>
                {grupos.map(g => (
                  <GrupoFilas
                    key={g.centro}
                    centro={g.centro}
                    maquinas={g.maquinas}
                    dias={dias}
                    sel={sel}
                    ahora={ahora}
                    puedeEditar={puedeEditar}
                    alternar={alternar}
                    aplicarPlantilla={aplicarPlantilla}
                    limpiarFila={limpiarFila}
                  />
                ))}
              </tbody>
            </table>
          </div>
        )}

        {/* Leyenda */}
        <div className="flex items-center gap-5 flex-wrap text-xs text-slate-500">
          <span className="flex items-center gap-1.5"><Celda programado /> Programado</span>
          <span className="flex items-center gap-1.5"><Celda programado registro /> Programado con producción</span>
          <span className="flex items-center gap-1.5"><Celda programado sinReporte /> Programado sin reporte</span>
          <span className="flex items-center gap-1.5"><Celda registro /> Producción no programada</span>
          <span className="flex items-center gap-1.5 ml-auto">
            <Info size={13} />
            T3 de un día termina a las 06:00 del día siguiente. Clic en T1/T2/T3 marca la columna completa.
          </span>
        </div>
      </div>
    </div>
  )
}

function GrupoFilas({
  centro, maquinas, dias, sel, ahora, puedeEditar, alternar, aplicarPlantilla, limpiarFila,
}: {
  centro: string
  maquinas: MaquinaTurnos[]
  dias: string[]
  sel: Set<string>
  ahora: Date
  puedeEditar: boolean
  alternar: (k: string) => void
  aplicarPlantilla: (ids: number[]) => void
  limpiarFila: (id: number) => void
}) {
  return (
    <>
      <tr className="bg-slate-100/70">
        <td colSpan={2 + dias.length * 3} className="sticky left-0 px-4 py-1.5 text-xs font-semibold text-slate-600 uppercase tracking-wide">
          {centro.replace(/_/g, ' ')}
          {puedeEditar && (
            <button
              onClick={() => aplicarPlantilla(maquinas.map(m => m.maquina_id))}
              className="ml-3 text-[11px] font-medium normal-case tracking-normal text-blue-600 hover:underline"
            >
              plantilla estándar al centro
            </button>
          )}
        </td>
      </tr>
      {maquinas.map(m => {
        const horas = dias.reduce(
          (acc, f) => acc + TURNOS.filter(t => sel.has(clave(m.maquina_id, f, t.n))).length * HORAS_TURNO, 0,
        )
        return (
          <tr key={m.maquina_id} className="border-b border-slate-50 hover:bg-slate-50/60 group">
            <td className="sticky left-0 z-10 bg-white group-hover:bg-slate-50 px-4 py-1.5">
              <div className="flex items-center gap-2">
                <span className="font-medium text-slate-700 truncate max-w-[150px]" title={m.maquina_nombre}>{m.maquina_nombre}</span>
                {puedeEditar && (
                  <span className="ml-auto flex gap-1 opacity-0 group-hover:opacity-100 transition-opacity">
                    <button onClick={() => aplicarPlantilla([m.maquina_id])} className="text-[10px] text-blue-600 hover:underline" title="Plantilla estándar a esta máquina">std</button>
                    <button onClick={() => limpiarFila(m.maquina_id)} className="text-[10px] text-slate-400 hover:text-rose-600" title="Quitar todos los turnos de esta máquina">×</button>
                  </span>
                )}
              </div>
            </td>
            {dias.flatMap(f => TURNOS.map(t => {
              const k = clave(m.maquina_id, f, t.n)
              const programado = sel.has(k)
              const registro = (m.con_registro[f] ?? []).includes(t.n)
              const sinReporte = programado && !registro && turnoTerminado(f, t.n, ahora)
              return (
                <td key={k} className={`px-0.5 py-1 text-center ${t.n === 1 ? 'border-l border-slate-100' : ''}`}>
                  <button
                    onClick={() => alternar(k)}
                    disabled={!puedeEditar}
                    title={`${m.maquina_nombre} · ${f} · ${t.label} ${t.horas}${registro ? ' · con producción' : ''}${sinReporte ? ' · sin reporte' : ''}`}
                    className="disabled:cursor-default"
                  >
                    <Celda programado={programado} registro={registro} sinReporte={sinReporte} />
                  </button>
                </td>
              )
            }))}
            <td className="px-3 py-1.5 text-right tabular-nums text-slate-600 border-l border-slate-100">{horas}</td>
          </tr>
        )
      })}
    </>
  )
}

function Celda({ programado = false, registro = false, sinReporte = false }: {
  programado?: boolean
  registro?: boolean
  sinReporte?: boolean
}) {
  const base = 'w-6 h-6 rounded-md flex items-center justify-center transition-colors'
  const fondo = programado
    ? sinReporte ? 'bg-rose-100 border-2 border-rose-400' : 'bg-blue-600 border border-blue-600'
    : 'bg-white border border-slate-200 hover:border-blue-300'
  return (
    <span className={`${base} ${fondo}`}>
      {registro && (
        <span className={`w-2 h-2 rounded-full ${programado ? 'bg-white' : 'bg-amber-500'}`} />
      )}
    </span>
  )
}

function Resumen({ label, valor, sub, alerta = false }: { label: string; valor: string; sub?: string; alerta?: boolean }) {
  return (
    <div className={`px-4 py-3 rounded-2xl border shadow-sm ${alerta ? 'bg-rose-50 border-rose-100' : 'bg-white border-slate-100'}`}>
      <p className="text-xs text-slate-400 uppercase tracking-wide">{label}</p>
      <p className={`text-2xl font-bold leading-tight ${alerta ? 'text-rose-700' : 'text-slate-800'}`}>{valor}</p>
      {sub && <p className="text-xs text-slate-400">{sub}</p>}
    </div>
  )
}
