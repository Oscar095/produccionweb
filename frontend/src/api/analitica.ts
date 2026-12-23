import { api } from './client'
import type { KpiKey } from './indicadores'

// ── Filtros comunes ─────────────────────────────────────────

export interface FiltroAnalitica {
  mes?: string
  ytd?: boolean
  maquinaId?: number
  rutaId?: number
}

function baseParams(f: FiltroAnalitica): Record<string, string | number | boolean> {
  const p: Record<string, string | number | boolean> = {}
  if (f.mes) p.mes = f.mes
  if (f.ytd) p.ytd = true
  if (f.maquinaId != null) p.maquina_id = f.maquinaId
  if (f.rutaId != null) p.ruta_id = f.rutaId
  return p
}

// ── Tipos ───────────────────────────────────────────────────

export interface Periodo {
  inicio: string
  fin: string
  label: string
}

export interface Bucket {
  clave: string
  label: string
  inicio: string
  fin: string
}

export interface Descriptiva {
  n: number
  media: number
  mediana: number
  desv_std: number
  cv: number
  minimo: number
  maximo: number
  p10: number
  p50: number
  p90: number
}

export interface KpiResumen {
  kpi: KpiKey
  label: string
  valor: number
  meta: number | null
  delta_meta: number | null
  delta_periodo_anterior: number | null
  delta_anio_anterior: number | null
  sparkline: (number | null)[]
  maquinas_verde: number
  maquinas_amarillo: number
  maquinas_rojo: number
}

export interface Volumenes {
  produccion_buena: number
  clase_b: number
  desecho_raw: number
  desecho_und: number
  produccion_total: number
  produccion_real: number
  produccion_teorica: number
  horas_operativas: number
  horas_parada: number
  n_maquinas: number
  n_registros: number
  dias_con_registro: number
  ops_comprometidas: number
  ops_atrasadas: number
}

export interface ResumenData {
  periodo: Periodo
  kpis: KpiResumen[]
  volumenes: Volumenes
  sparkline_labels: string[]
}

export interface PuntoTendencia {
  bucket: string
  label: string
  inicio: string
  fin: string
  valor: number | null
  valor_acumulado: number | null
  media_movil: number | null
  valor_anio_anterior: number | null
  meta_acumulada: number | null
  base: number
  n_maquinas: number
}

export interface TendenciaData {
  kpi: KpiKey
  granularidad: 'mes' | 'semana'
  meta: number | null
  pendiente: number
  descriptiva: Descriptiva
  puntos: PuntoTendencia[]
}

export interface ItemRanking {
  maquina_id: number
  maquina_nombre: string | null
  valor: number
  gap_pts: number | null
  base_horas: number
  base_unidades: number
  impacto_unidades: number
  tendencia_pts: number | null
  disponibilidad_pct: number | null
  rendimiento_pct: number | null
  calidad_pct: number | null
  pilar_debil: string | null
  motivo_top: string | null
  motivo_top_horas: number | null
  sparkline: (number | null)[]
}

export interface Excluida {
  maquina_id: number
  maquina_nombre: string | null
  motivo: string
  base_horas: number
}

export interface RankingData {
  kpi: KpiKey
  meta: number | null
  min_horas: number
  n_evaluadas: number
  mejores: ItemRanking[]
  criticas: ItemRanking[]
  excluidas: Excluida[]
}

export type DimensionParticipacion = 'maquina' | 'ruta' | 'centro' | 'marca' | 'item'
export type MetricaParticipacion =
  | 'produccion' | 'buena' | 'desecho' | 'horas_parada' | 'horas_operativas'

export interface ItemParticipacion {
  clave: string
  etiqueta: string
  valor: number
  pct: number
  pct_acumulado: number
}

export interface ParticipacionData {
  dimension: DimensionParticipacion
  metrica: MetricaParticipacion
  unidad: string
  total: number
  n_categorias: number
  items: ItemParticipacion[]
}

export interface EtapaCascada {
  clave: string
  label: string
  tipo: 'total' | 'perdida' | 'resultado'
  valor: number
  base: number
  pct: number
}

export interface PerdidasData {
  periodo: Periodo
  produccion_teorica: number
  perdida_disponibilidad: number
  perdida_rendimiento: number
  perdida_calidad: number
  buenas_equivalentes: number
  disponibilidad_pct: number
  rendimiento_pct: number
  calidad_pct: number
  oee_pct: number
  etapas: EtapaCascada[]
  observado: {
    produccion_buena: number
    clase_b: number
    desecho_raw: number
    desecho_und: number
    produccion_real: number
  }
}

export type DimensionPareto = 'motivo' | 'asunto' | 'maquina'

export interface ItemPareto {
  clave: string
  etiqueta: string
  horas: number
  n_eventos: number
  pct: number
  pct_acumulado: number
  mttr_h: number
}

export interface ParetoParadasData {
  dimension: DimensionPareto
  periodo: Periodo
  total_horas: number
  n_tickets: number
  tickets_abiertos: number
  mttr_h: number
  mtbf_h: number
  items: ItemPareto[]
}

export interface FilaHeatmap {
  maquina_id: number
  maquina_nombre: string | null
  valores: (number | null)[]
  promedio: number
  base_horas: number
  carga: number
  carga_pct: number
  impacto_unidades: number
  sin_capacidad: boolean
}

export interface HeatmapData {
  kpi: KpiKey
  granularidad: 'mes' | 'semana'
  meta: number | null
  buckets: Bucket[]
  filas: FilaHeatmap[]
  carga_label: string
  carga_unidad: string
  carga_total: number
}

// ── Endpoints ───────────────────────────────────────────────

export const fetchResumen = (f: FiltroAnalitica): Promise<ResumenData> =>
  api.get('/api/analitica/resumen', { params: baseParams(f) }).then(r => r.data)

export const fetchTendencia = (
  f: FiltroAnalitica,
  kpi: KpiKey,
  granularidad: 'mes' | 'semana' = 'mes',
  periodos = 12,
): Promise<TendenciaData> =>
  api
    .get('/api/analitica/tendencia', {
      // La tendencia siempre recorre N períodos hacia atrás desde el mes
      // seleccionado; el flag `ytd` no aplica aquí.
      params: { ...baseParams({ ...f, ytd: false }), kpi, granularidad, periodos },
    })
    .then(r => r.data)

export const fetchRanking = (
  f: FiltroAnalitica,
  kpi: KpiKey,
  top = 10,
  criticas = 10,
): Promise<RankingData> =>
  api
    .get('/api/analitica/ranking', { params: { ...baseParams(f), kpi, top, criticas } })
    .then(r => r.data)

export const fetchParticipacion = (
  f: FiltroAnalitica,
  dimension: DimensionParticipacion,
  metrica: MetricaParticipacion,
  top = 10,
): Promise<ParticipacionData> =>
  api
    .get('/api/analitica/participacion', {
      params: { ...baseParams(f), dimension, metrica, top },
    })
    .then(r => r.data)

export const fetchPerdidas = (f: FiltroAnalitica): Promise<PerdidasData> =>
  api.get('/api/analitica/perdidas', { params: baseParams(f) }).then(r => r.data)

export const fetchParetoParadas = (
  f: FiltroAnalitica,
  dimension: DimensionPareto = 'motivo',
  top = 10,
): Promise<ParetoParadasData> =>
  api
    .get('/api/analitica/paradas/pareto', { params: { ...baseParams(f), dimension, top } })
    .then(r => r.data)

export const fetchHeatmap = (
  f: FiltroAnalitica,
  kpi: KpiKey,
  granularidad: 'mes' | 'semana' = 'semana',
): Promise<HeatmapData> =>
  api
    .get('/api/analitica/heatmap', { params: { ...baseParams(f), kpi, granularidad } })
    .then(r => r.data)

// ── Desglose de una máquina (OEE, Disponibilidad, Eficiencia, Calidad) ──

export type GranularidadDesglose = 'dia' | 'semana' | 'mes'

export interface FilaDesglose {
  clave: string
  label: string
  inicio: string
  fin: string
  dias: number
  horas_operativas: number
  horas_parada: number
  disponibilidad: number | null
  produccion_real: number
  produccion_teorica: number
  eficiencia: number | null
  buena: number
  clase_b: number
  desecho: number
  produccion_total: number
  calidad: number | null
  oee: number | null
}

export interface DesgloseMaquinaData {
  maquina_id: number
  maquina_nombre: string | null
  granularidad: GranularidadDesglose
  periodo: Periodo
  filas: FilaDesglose[]
}

export const fetchDesgloseMaquina = (
  f: FiltroAnalitica,
  maquinaId: number,
  granularidad: GranularidadDesglose,
): Promise<DesgloseMaquinaData> =>
  api
    .get('/api/analitica/desglose-maquina', {
      params: { ...baseParams({ mes: f.mes, ytd: f.ytd }), maquina_id: maquinaId, granularidad },
    })
    .then(r => r.data)

// ── Producción ──────────────────────────────────────────────

export type DimensionProduccion =
  | 'maquina' | 'operario' | 'lider' | 'turno' | 'ruta' | 'dia' | 'semana' | 'mes'
export type GrupoProduccion = 'terminado' | 'semiproceso'

export interface FilaProduccion {
  clave: string
  etiqueta: string
  buena: number
  clase_b: number
  desecho: number
  total: number
  pct_calidad: number | null
  registros: number
  turnos: number
  dias: number
  maquinas: number
  prom_turno: number | null
  pct_participacion: number
  /** Real / (capacidad × 8 h por turno y máquina atendidos). null sin máquinas con capacidad. */
  eficiencia: number | null
  produccion_real: number
  produccion_teorica: number
  horas_maquina: number
}

export interface ProduccionTablaData {
  periodo: Periodo
  dimension: DimensionProduccion
  totales: FilaProduccion
  filas: FilaProduccion[]
}

/** Acotan la vista de Producción: grupo de máquinas y lista de máquinas elegidas (vacía = todas). */
export interface OpcionesProduccion {
  grupo?: GrupoProduccion
  maquinas?: number[]
}

function paramsProduccion(o: OpcionesProduccion): Record<string, string> {
  return {
    ...(o.grupo ? { grupo: o.grupo } : {}),
    ...(o.maquinas && o.maquinas.length > 0 ? { maquinas: o.maquinas.join(',') } : {}),
  }
}

export const fetchProduccionTendencia = (
  f: FiltroAnalitica,
  o: OpcionesProduccion = {},
  meses = 12,
): Promise<{ puntos: FilaProduccion[] }> =>
  api
    .get('/api/analitica/produccion/tendencia', {
      params: { ...baseParams({ ...f, ytd: false }), ...paramsProduccion(o), meses },
    })
    .then(r => r.data)

export const fetchProduccionTabla = (
  f: FiltroAnalitica,
  dimension: DimensionProduccion,
  o: OpcionesProduccion = {},
  desglosar?: { dimension: DimensionProduccion; clave: string },
): Promise<ProduccionTablaData> =>
  api
    .get('/api/analitica/produccion/tabla', {
      params: {
        ...baseParams(f),
        dimension,
        ...paramsProduccion(o),
        ...(desglosar ? { filtro_dimension: desglosar.dimension, filtro_clave: desglosar.clave } : {}),
      },
    })
    .then(r => r.data)
