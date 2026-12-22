import { api } from './client'

export const getBoard = (params?: { maquina_id?: number; semana?: string }) =>
  api.get('/api/planning/board', { params }).then(r => r.data)

export const getCapacidad = (semana?: string) =>
  api.get('/api/planning/capacidad', { params: semana ? { semana } : undefined }).then(r => r.data)

export const getFeasibility = (maquina_id: number, semana?: string) =>
  api.get(`/api/planning/feasibility/${maquina_id}`, { params: semana ? { semana } : undefined }).then(r => r.data)

export const createAsignacion = (data: unknown) =>
  api.post('/api/planning/asignaciones', data).then(r => r.data)

export const updateAsignacion = (id: number, data: unknown) =>
  api.patch(`/api/planning/asignaciones/${id}`, data).then(r => r.data)

export const bulkPrioridades = (items: Array<{ asignacion_id: number; prioridad: number }>) =>
  api.patch('/api/planning/prioridades', items).then(r => r.data)

export const getKanban = () =>
  api.get('/api/planning/kanban').then(r => r.data)

export const bulkKanbanPrioridades = (
  maquina_id: number,
  items: Array<{ op_docto: number; prioridad: number }>,
) => api.patch('/api/planning/kanban/prioridades', { maquina_id, items }).then(r => r.data)

export const resetKanbanPrioridades = (maquina_id: number) =>
  api.delete(`/api/planning/kanban/prioridades/${maquina_id}`).then(r => r.data)

export const suspenderOrden = (id: number, motivo: string) =>
  api.patch(`/api/planning/asignaciones/${id}/suspender`, { motivo }).then(r => r.data)

export const reactivarOrden = (id: number) =>
  api.patch(`/api/planning/asignaciones/${id}/reactivar`).then(r => r.data)

export const getTimeline = () =>
  api.get('/api/planning/timeline').then(r => r.data)

export const createParada = (data: unknown) =>
  api.post('/api/planning/paradas', data).then(r => r.data)

export const deleteParada = (id: number) =>
  api.delete(`/api/planning/paradas/${id}`).then(r => r.data)

export const cerrarOP = (op_docto: number) =>
  api.post(`/api/planning/cerrar-op/${op_docto}`).then(r => r.data)

export const toggleKanbanCheck = (op_docto: number, field: string) =>
  api.patch('/api/planning/kanban/checks', { op_docto, field }).then(r => r.data)

// ── Kanban por Máquina ──────────────────────────────────────────
export type NivelPrioridad = 'normal' | 'alto' | 'muy_alto'

export type MaqOp = {
  op_docto: number
  orden: number
  item?: string | null
  marca?: string | null
  calibre?: string | null
  clientes?: string | null
  cantidad?: number | null
  cant_consumida?: number | null
  pendiente: number              // de toda la OP
  parcial?: number | null        // cantidad del parcial (null = se programa toda la OP)
  parcial_producido?: number | null  // producidas desde que se puso el parcial
  parcial_cumplido: boolean      // ya se produjo: va al final de la lista y no suma carga
  a_producir: number             // lo que se programa: lo que falta del parcial o todo el pendiente
  pendiente_maquina: number      // la parte de esta máquina de a_producir (OP repartida según capacidad)
  participacion: number          // % de la OP que hace esta máquina
  compartida_con: string[]       // otras máquinas que hacen la misma OP
  pct_completado: number
  horas?: number | null          // horas de esta máquina para su parte
  fecha_entrega?: string | null
  fin_maquina?: string | null    // cuándo termina esta máquina su parte
  fin_estimado?: string | null   // cuándo termina la OP (la última máquina)
  llega_tarde: boolean
  completada: boolean
  etapas: MaqEtapa[]             // impresión y troquelado de la OP: ¿ya se hicieron?
}

/** Avance de un componente de semiproceso de la OP (renglón 1410K en Siesa). */
export type MaqEtapa = {
  etapa: 'impresion' | 'troquelado'
  estado: 'completo' | 'parcial' | 'pendiente'  // completo = cumplido en Siesa o todo entregado
  cantidad: number
  entregado: number
}

/** semiproceso = impresión y troquelado (inventario 1410K); terminado = formación (1430K). */
export type GrupoMaquina = 'semiproceso' | 'terminado'

export type MaqColumna = {
  maquina_id: number
  maquina_nombre: string
  ruta_id: number
  ruta_nombre: string
  capacidad_hora: number
  grupo: GrupoMaquina
  estado?: string | null
  disponible: boolean
  nivel: NivelPrioridad
  nivel_por?: string | null
  nivel_at?: string | null
  carga_horas: number
  sin_programar: number
  ops: MaqOp[]
}

export type MaqDisponible = {
  op_docto: number
  item?: string | null
  marca?: string | null
  clientes?: string | null
  cantidad?: number | null
  pendiente: number
  horas?: number | null
  fecha_entrega?: string | null
  created_at?: string | null
  programada_en_ids: number[]    // otras máquinas de la ruta donde ya está
  programada_en?: string | null  // sus nombres
}

const KM = '/api/planning/kanban-maquinas'

export const getKanbanMaquinas = (): Promise<MaqColumna[]> =>
  api.get(KM).then(r => r.data)

export const getOpsDisponiblesMaquina = (maquina_id: number): Promise<MaqDisponible[]> =>
  api.get(`${KM}/${maquina_id}/disponibles`).then(r => r.data)

export const agregarOpsMaquina = (maquina_id: number, op_doctos: number[]): Promise<{ agregadas: number; repartidas: number }> =>
  api.post(`${KM}/${maquina_id}/ops`, { op_doctos }).then(r => r.data)

export const quitarOpMaquina = (maquina_id: number, op_docto: number) =>
  api.delete(`${KM}/${maquina_id}/ops/${op_docto}`).then(r => r.data)

export const ordenarOpsMaquina = (maquina_id: number, op_doctos: number[]) =>
  api.put(`${KM}/${maquina_id}/orden`, { op_doctos }).then(r => r.data)

export const cambiarNivelMaquina = (maquina_id: number, nivel: NivelPrioridad) =>
  api.put(`${KM}/${maquina_id}/nivel`, { nivel }).then(r => r.data)

/** Programa solo `cantidad` unidades más de la OP (en todas las máquinas de la ruta que la tienen). */
export const ponerParcialOp = (maquina_id: number, op_docto: number, cantidad: number) =>
  api.put(`${KM}/${maquina_id}/ops/${op_docto}/parcial`, { cantidad }).then(r => r.data)

/** Quita el parcial: se vuelve a programar todo lo que le falta a la OP. */
export const quitarParcialOp = (maquina_id: number, op_docto: number) =>
  api.delete(`${KM}/${maquina_id}/ops/${op_docto}/parcial`).then(r => r.data)

/** Un componente de la OP (renglón en Siesa): impresión, troquelado o formación. */
export type MaqComponente = {
  etapa?: 'impresion' | 'troquelado' | 'formacion' | null
  item?: string | null
  tipo_inv?: string | null
  ruta?: string | null
  estado_siesa?: string | null   // Aprobado | Comprometido | Cumplido | Cerrado
  estado: 'completo' | 'parcial' | 'pendiente'
  cantidad: number
  entregado: number
  pendiente: number
  fecha_terminacion?: string | null
  fecha_cumplida?: string | null
}

export type MaqOpDetalle = {
  op_docto: number
  pedidos?: string | null        // pedido(s) PK
  clientes?: string | null
  marca?: string | null
  calibre?: string | null        // código de Siesa (K012…); null si la consulta no lo trae
  fecha_docto?: string | null
  fecha_entrega?: string | null
  en_siesa: boolean              // false: ya no sale en la API (cerrada)
  componentes: MaqComponente[]   // impresión → troquelado → formación
}

export const getDetalleOpMaquina = (op_docto: number): Promise<MaqOpDetalle> =>
  api.get(`${KM}/op/${op_docto}`).then(r => r.data)

export type OpAbierta = {
  docto: number
  item?: string | null
  marca?: string | null
  cantidad?: number | null
  cant_consumida?: number | null
  ruta_op?: string | null
  f851_fecha_terminacion?: string | null
  created_at?: string | null
}

export const getOpsAbiertas = (): Promise<OpAbierta[]> =>
  api.get('/api/planning/ops-abiertas').then(r => r.data)

export type CerrarMasivoResp = {
  ok: boolean
  enviados: number
  cerradas: number[]
  fallidas: Array<{ docto: number; error: string }>   // Siesa las rechazó: siguen abiertas
  sin_confirmar: number[]                            // Siesa las aceptó, pero aún aparecen abiertas
  sync?: { ok?: boolean | null } | null
}

/** Cierra varias OPs en Siesa. Si una falla, las demás se cierran igual y la fallida vuelve con su error. */
export const cerrarOPsMasivo = (op_doctos: number[]): Promise<CerrarMasivoResp> =>
  api.post('/api/planning/cerrar-ops-masivo', { op_doctos }).then(r => r.data)

// ── Cierre automático diario ───────────────────────────────────

/** OP abierta que hoy cumple la regla del cierre automático (pendiente < umbral %). */
export type CierreAutoCandidata = {
  docto: number
  item?: string | null
  marca?: string | null
  ruta_op?: string | null
  f851_fecha_terminacion?: string | null
  cantidad: number
  cant_consumida: number
  pendiente: number
  pct_pendiente: number
  pct_avance: number
}

export type CierreAutoResultado = 'enviada' | 'cerrada' | 'fallida' | 'sin_confirmar'
export type CierreAutoEstadoCorrida = 'en_curso' | 'ok' | 'parcial' | 'error'

export type CierreAutoCorrida = {
  id: number
  dia: string
  disparador: 'programado' | 'manual'
  usuario?: string | null
  inicio: string
  fin?: string | null
  estado: CierreAutoEstadoCorrida
  umbral_pct: number
  candidatas: number
  cerradas: number
  fallidas: number
  sin_confirmar: number
  error?: string | null
  ops: Array<{
    op_docto: number
    item?: string | null
    marca?: string | null
    cantidad?: number | null
    cant_consumida?: number | null
    pct_pendiente?: number | null
    resultado: CierreAutoResultado
    error?: string | null
  }>
}

export type CierreAutoEstado = {
  activo: boolean
  hora: string                       // HH:MM, hora Colombia
  umbral_pct: number
  proxima_ejecucion?: string | null
  candidatas: CierreAutoCandidata[]
  corridas: CierreAutoCorrida[]      // más reciente primero
}

export const getCierreAuto = (): Promise<CierreAutoEstado> =>
  api.get('/api/planning/cierre-auto').then(r => r.data)

/** Ejecuta ya el cierre automático (sincroniza con Siesa, cierra las que cumplen y confirma). */
export const ejecutarCierreAuto = (): Promise<CierreAutoCorrida> =>
  api.post('/api/planning/cierre-auto/ejecutar').then(r => r.data)

/** Mensaje para el usuario y OPs que conviene dejar seleccionadas (las que no se cerraron). */
export function resumenCierreMasivo(r: CerrarMasivoResp): { mensaje: string; pendientes: number[] } {
  const confirmado = r.sync?.ok === true
  const partes = [
    confirmado
      ? `${r.cerradas.length} de ${r.enviados} OP(s) cerradas en Siesa.`
      : `${r.cerradas.length} de ${r.enviados} OP(s) enviadas a Siesa. No se pudo confirmar el estado en este momento; ` +
        'el listado se actualizará en la próxima sincronización (≈1 min).',
  ]
  if (r.fallidas.length) {
    const MAX = 15
    const lineas = r.fallidas.slice(0, MAX).map(f => `• OP ${f.docto}: ${f.error}`)
    if (r.fallidas.length > MAX) lineas.push(`… y ${r.fallidas.length - MAX} más`)
    partes.push(`No se pudieron cerrar (${r.fallidas.length}):\n${lineas.join('\n')}`)
  }
  if (r.sin_confirmar.length) {
    partes.push(`Siesa las aceptó, pero aún aparecen abiertas: ${r.sin_confirmar.join(', ')}.`)
  }
  const pendientes = [...r.fallidas.map(f => f.docto), ...r.sin_confirmar]
  if (pendientes.length) partes.push('Quedan seleccionadas para revisarlas.')
  return { mensaje: partes.join('\n\n'), pendientes }
}
