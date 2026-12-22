import { api } from './client'

export const getGanttData = (params?: {
  desde?: string
  hasta?: string
  centros?: string
  valores?: boolean   // valor pendiente según el pedido (permiso valores_pedidos); la TV pide false
}) => api.get('/api/gantt', { params }).then(r => r.data)


// ─── Pedidos listos para despachar (permiso valores_pedidos) ─────────────────

export const MINIMO_PEDIDOS_LISTOS = 80   // % de lo pendiente que ya debe estar hecho

export type PedidoListoItem = {
  item: string
  marcas: string[]
  ops: number[]                  // vacía: el ítem no tiene OP (no cuenta en el avance)
  cantidad_op: number
  producido: number
  despachado: number
  pendiente: number
  existencia: number             // en bodega según Siesa
  listo?: number | null          // hecho y sin despachar, hasta lo pendiente
  avance?: number | null         // listo ÷ pendiente (0–1)
  valor_pendiente: number
  valor_listo?: number | null
  fecha_entrega?: string | null
}

export type PedidoListo = {
  pedido: string                 // 001-PK-00020902
  cliente?: string | null
  vendedor?: string | null
  fecha_entrega?: string | null
  estados: string[]              // de sus renglones pendientes: Aprobado, Retenido…
  avance: number                 // 0–1
  valor_listo: number
  valor_pendiente: number
  valor_sin_op: number
  items: PedidoListoItem[]
}

export type PedidosListosOut = {
  minimo: number
  pedidos: PedidoListo[]
  actualizado?: string | null    // última consulta buena a Siesa
  error?: string | null
}

export const getPedidosListos = (minimo = 80) =>
  api.get<PedidosListosOut>('/api/gantt/pedidos-listos', { params: { minimo } }).then(r => r.data)


export type CapacidadMaquinaItem = {
  maquina_id: number
  maquina_nombre: string
  centro_costos: string | null
  rutas_siesa_id: number | null
  rutas_siesa_nombre: string | null
  capacidad_hora: number
  horas_disponibles: number
  unidades_teoricas: number
  unidades_producidas: number
  ocupacion_pct: number
}

export type CapacidadTendenciaPunto = {
  bucket: string
  bucket_inicio: string
  bucket_fin: string
  maquina_id: number
  ocupacion_pct: number
}

export type CapacidadesDataOut = {
  desde: string
  hasta: string
  horas_disponibles_periodo: number
  maquinas: CapacidadMaquinaItem[]
  tendencia_mensual: CapacidadTendenciaPunto[]
}

export const getCapacidadesData = (params: { desde: string; hasta: string }) =>
  api.get<CapacidadesDataOut>('/api/gantt/capacidades', { params }).then(r => r.data)
