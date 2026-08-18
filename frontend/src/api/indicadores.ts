import { api } from './client'

export type KpiKey = 'tasa_servicio' | 'disponibilidad' | 'eficiencia' | 'calidad' | 'oee'

export interface PeriodoIndicador {
  inicio: string
  fin: string
  mes_label: string
}

export interface SemanaValor {
  semana_label: string
  inicio: string
  fin: string
  valor: number
  estado?: 'pasada' | 'en_curso' | 'futura'
}

export interface MaquinaValor {
  maquina_id: number
  maquina_nombre: string | null
  valor: number
  // campos detallados opcionales por KPI
  dias_trabajados?: number | null
  horas_disponibles?: number | null
  horas_parada?: number | null
  horas_operativas?: number | null
  capacidad_hora?: number | null
  produccion_real?: number | null
  produccion_teorica?: number | null
  produccion_buena?: number | null
  clase_b?: number | null
  desecho?: number | null
  desecho_kg?: number | null
  produccion_total?: number | null
  total_ops?: number | null
  ops_atrasadas?: number | null
  // oee (valor = OEE%; estos son los tres pilares que lo componen)
  disponibilidad_pct?: number | null
  rendimiento_pct?: number | null
  calidad_pct?: number | null
}

export interface IndicadorData {
  kpi: KpiKey
  periodo: PeriodoIndicador
  meta: number | null
  valor_periodo: number
  por_semana: SemanaValor[]
  por_maquina: MaquinaValor[]
}

export const fetchIndicador = (
  kpi: KpiKey,
  mes?: string,
  maquinaId?: number,
  ytd?: boolean,
  rutaId?: number,
): Promise<IndicadorData> => {
  const params: Record<string, string | number | boolean> = {}
  if (mes) params.mes = mes
  if (maquinaId != null) params.maquina_id = maquinaId
  if (rutaId != null) params.ruta_id = rutaId
  if (ytd) params.ytd = true
  return api.get(`/api/indicadores/${kpi}`, { params }).then(r => r.data)
}

export type EstadoOp = 'A tiempo' | 'Completada tarde' | 'Atrasada' | 'En plazo' | 'Completada'

export interface OpTasaServicio {
  op_docto: number
  item: string | null
  referencia: string | null   // ext1 (referencia/color)
  marca: string | null
  maquina_id: number | null
  maquina_nombre: string | null
  fecha_prometida: string     // ISO date
  fecha_completada: string | null  // ISO date — último registro de producción
  cantidad: number
  cant_consumida: number
  pct_completado: number
  estado: EstadoOp
  dias_atraso: number | null
}

export const fetchOpsTasaServicio = (mes?: string): Promise<OpTasaServicio[]> =>
  api.get('/api/indicadores/tasa_servicio/ops', { params: mes ? { mes } : {} }).then(r => r.data)
