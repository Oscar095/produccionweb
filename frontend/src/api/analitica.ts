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
  produccion_teorica: number          // capacidad × horas planificadas
  horas_operativas: number            // horas planificadas (turnos)
  horas_parada: number                // tickets + sin reporte
  horas_marcha?: number
  horas_sin_reporte?: number
  horas_mant_planificado?: number
  horas_plantilla?: number
  utilizacion_pct?: number
  teep_pct?: number
  produccion_buena_planta?: number    // toda la planta (incluye máquinas sin capacidad)
  produccion_total_planta?: number
  n_maquinas_planta?: number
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

// ── Producción ──────────────────────────────────────────────

export interface PuntoProduccion {
  clave: string            // YYYY-MM-DD (día productivo) o YYYY-MM
  label: string
  buenas: number
  t1: number
  t2: number
  t3: number
  clase_b: number
  desecho: number
  acumulado: number
  acumulado_anterior: number | null
  futuro: boolean
}

export interface TotalesProduccion {
  buenas: number
  clase_b: number
  desecho: number
  total: number
  calidad_pct: number | null
  rendimiento_pct: number | null
  dias_con_produccion: number
  promedio_dia: number | null
  mejor_dia: string | null
  mejor_dia_buenas: number | null
  n_maquinas: number
  n_operarios: number
  n_lideres: number
  n_registros: number
}

export interface ProcesoProduccion {
  centro_id: number | null
  nombre: string
  buenas: number
  total: number
  participacion_pct: number
  maquinas: number
  turnos: number
  calidad_pct: number | null
  rendimiento_pct: number | null
}

export interface MaquinaProduccion {
  maquina_id: number
  nombre: string
  buenas: number
  clase_b: number
  desecho: number
  total: number
  participacion_pct: number
  dias: number
  turnos: number
  buenas_por_turno: number | null
  calidad_pct: number | null
  rendimiento_pct: number | null
  capacidad_hora: number | null
}

export interface PersonaProduccion {
  persona_id: number
  nombre: string
  turnos: number
  maquinas: number
  maquinas_por_turno: number
  operarios: number | null     // sólo líderes
  buenas: number
  clase_b: number
  desecho: number
  total: number
  buenas_por_turno: number
  calidad_pct: number | null
  rendimiento_pct: number | null
  horas_marcha: number
}

export interface ProduccionData {
  periodo: Periodo
  granularidad: 'dia' | 'mes'
  corte: string
  totales: TotalesProduccion
  comparativo: { label: string; buenas: number; variacion_pct: number | null } | null
  proyeccion: { buenas: number; horas_plantilla_transcurridas: number; horas_plantilla_periodo: number } | null
  serie: PuntoProduccion[]
  por_turno: { turno: number; label: string; buenas: number; total: number; calidad_pct: number | null; rendimiento_pct: number | null; turnos: number }[]
  por_proceso: ProcesoProduccion[]
  por_maquina: MaquinaProduccion[]
  operarios: PersonaProduccion[]
  lideres: PersonaProduccion[]
}

/** `centros`: ids de los procesos (centros de costos) a incluir; undefined = todos. */
export const fetchProduccion = (f: FiltroAnalitica, centros?: number[]): Promise<ProduccionData> =>
  api
    .get('/api/analitica/produccion', {
      params: { ...baseParams(f), ...(centros?.length ? { centros: centros.join(',') } : {}) },
    })
    .then(r => r.data)
