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

/** Estados del OTIF por OPK. Cuentan: A tiempo, Tarde, Incompleta, Atrasada. */
export type EstadoOp = 'A tiempo' | 'Tarde' | 'Incompleta' | 'Atrasada' | 'En plazo' | 'Anulada' | 'Sin fecha'

export interface OpTasaServicio {
  op_docto: number
  item: string | null
  referencia: string | null   // ext1 (referencia/color)
  marca: string | null
  pedidos: string | null      // pedido(s) PK
  clientes: string | null
  maquina_id: number | null   // máquina de formación
  maquina_nombre: string | null
  fecha_creada: string | null // ISO date — Fecha_docto de la OP en Siesa
  fecha_prometida: string     // ISO date
  fecha_completada: string | null  // ISO date — día en que llegó al 90 %
  fuente_fecha: 'registros' | 'siesa' | 'ultimo_registro' | 'kos' | null
  cantidad: number
  cant_consumida: number      // entregado en Siesa
  pct_completado: number
  estado: EstadoOp
  cuenta: boolean             // entra en el denominador del OTIF
  dias_atraso: number | null
}

/** OPs del OTIF del período (mes o acumulado), opcionalmente de una máquina (0 = sin asignar) o ruta. */
export const fetchOpsTasaServicio = (f: {
  mes?: string; ytd?: boolean; maquinaId?: number; rutaId?: number
}): Promise<OpTasaServicio[]> => {
  const params: Record<string, string | number | boolean> = {}
  if (f.mes) params.mes = f.mes
  if (f.ytd) params.ytd = true
  if (f.maquinaId != null) params.maquina_id = f.maquinaId
  else if (f.rutaId != null) params.ruta_id = f.rutaId
  return api.get('/api/indicadores/tasa_servicio/ops', { params }).then(r => r.data)
}
