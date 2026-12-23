// Tipos, estilos y formatos compartidos por la página de Mantenimiento y el Dashboard.
import { AlertTriangle, CheckCircle, XCircle } from 'lucide-react'
import type { ElementType } from 'react'

export type BitacoraResumen = {
  fecha: string; bitacora: string; mecanico_nombre?: string | null; Tipo?: string | null
}
export type Ticket = {
  Id: number; fecha: string; ticket: string
  maquina_nombre?: string; estado_descripcion?: string
  descripcion_problema?: string | null; motivo?: string | null; asunto?: string | null
  row_estado?: number; fecha_solucion?: string | null; horas_parada?: number | null
  row_maquina?: number; row_motivo?: number; row_asunto?: number
  row_operario?: number | null; operario_nombre?: string | null
  row_mecanico?: number | null; mecanico_nombre?: string | null
  bitacora_total?: number
  ultima_bitacora?: BitacoraResumen | null
}
export type BitacoraEntry = {
  Id: number; fecha: string; bitacora: string; observaciones?: string | null
  Tipo?: string | null; id_repuesto?: number | null; repuesto_nombre?: string | null; cantidad?: number | null
  row_mecanico?: number | null; mecanico_nombre?: string | null
}
export type Repuesto = { Id: number; item: string; existencia?: number; costo_unitario?: number }
export type Operario = { Id: number; nombre_operario: string }

export const ESTADO_CONFIG: Record<number, { label: string; color: string; Icon: ElementType }> = {
  1: { label: 'En proceso',  color: 'bg-rose-100 text-rose-700',       Icon: AlertTriangle },
  2: { label: 'Solucionado', color: 'bg-emerald-100 text-emerald-700', Icon: CheckCircle },
  3: { label: 'Cancelado',   color: 'bg-slate-100 text-slate-500',     Icon: XCircle },
}

export const INPUT = 'w-full border border-slate-200 rounded-xl px-3 py-2 text-sm text-slate-700 placeholder-slate-400 focus:outline-none focus:ring-2 focus:ring-blue-500 bg-white shadow-sm'
export const SELECT = `${INPUT} bg-white`
export const TEXTAREA = `${INPUT} resize-none`

/** Color del asunto: falla (Mantenimiento), cambio de referencia o planeado (preventivo, lubricación). */
export function claseAsunto(asunto?: string | null): string {
  const a = (asunto ?? '').toLowerCase()
  if (a.includes('cambio')) return 'bg-blue-100 text-blue-700'
  if (a.includes('preventiv') || a.includes('lubrica')) return 'bg-teal-100 text-teal-700'
  return 'bg-rose-100 text-rose-700'
}

/** Color del tipo de entrada de bitácora (sin tipo = actividad del mecánico). */
export function claseTipoBitacora(tipo?: string | null): string {
  const t = (tipo ?? '').toLowerCase()
  if (t.includes('no aprobad') || t.includes('rechazad')) return 'bg-rose-100 text-rose-700'
  if (t.includes('aprobad')) return 'bg-emerald-100 text-emerald-700'
  if (t.includes('prueba')) return 'bg-amber-100 text-amber-800'
  if (t.includes('repuesto')) return 'bg-blue-100 text-blue-700'
  return 'bg-slate-100 text-slate-600'
}

/** "JUAN  PEREZ gomez" → "Juan Perez Gomez" (los nombres vienen de AppSheet en cualquier formato). */
export function nombrePropio(nombre?: string | null): string {
  return (nombre ?? '')
    .trim()
    .toLocaleLowerCase('es-CO')
    .split(/\s+/)
    .filter(Boolean)
    .map(p => p.charAt(0).toLocaleUpperCase('es-CO') + p.slice(1))
    .join(' ')
}

/** Duración legible entre dos fechas (hasta = ahora si no hay): "45 min", "5.2 h", "2d 3h". */
export function fmtDuracion(desde: string, hasta?: string | null): string {
  const ms = (hasta ? new Date(hasta).getTime() : Date.now()) - new Date(desde).getTime()
  if (isNaN(ms) || ms < 0) return '—'
  const horas = ms / 3_600_000
  if (horas < 1) return `${Math.round(ms / 60_000)} min`
  if (horas < 24) return `${horas.toFixed(1)} h`
  const dias = Math.floor(horas / 24)
  const rem = Math.round(horas % 24)
  return rem === 24 ? `${dias + 1}d` : `${dias}d ${rem}h`
}
