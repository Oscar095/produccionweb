"""
Schemas de respuesta para /api/analitica.

A diferencia de `MaquinaValorOut` (un modelo genérico lleno de Optional que sirve
para los cinco KPIs), aquí cada endpoint tiene su forma explícita: el cliente TS
va tipado de punta a punta y no debe adivinar qué campos vienen rellenos.
"""
from datetime import date
from typing import List, Literal, Optional

from pydantic import BaseModel

KpiKey = Literal["oee", "tasa_servicio", "disponibilidad", "eficiencia", "calidad"]
Granularidad = Literal["mes", "semana"]
DimensionParticipacion = Literal["maquina", "ruta", "centro", "marca", "item"]
MetricaParticipacion = Literal["produccion", "buena", "desecho", "horas_parada", "horas_operativas"]
DimensionPareto = Literal["motivo", "asunto", "maquina"]


class PeriodoOut(BaseModel):
    inicio: date
    fin: date
    label: str


class BucketOut(BaseModel):
    clave: str
    label: str
    inicio: date
    fin: date


class DescriptivaOut(BaseModel):
    n: int
    media: float
    mediana: float
    desv_std: float
    cv: float
    minimo: float
    maximo: float
    p10: float
    p50: float
    p90: float


# ── /resumen ────────────────────────────────────────────────

class KpiResumenOut(BaseModel):
    kpi: KpiKey
    label: str
    valor: float
    meta: Optional[float] = None
    delta_meta: Optional[float] = None
    delta_periodo_anterior: Optional[float] = None
    delta_anio_anterior: Optional[float] = None
    sparkline: List[Optional[float]] = []
    # Distribución semáforo de las máquinas en este KPI
    maquinas_verde: int = 0
    maquinas_amarillo: int = 0
    maquinas_rojo: int = 0


class VolumenesOut(BaseModel):
    produccion_buena: int
    clase_b: int
    desecho_raw: int
    desecho_und: int
    produccion_total: int
    produccion_real: int
    produccion_teorica: float          # capacidad × horas planificadas
    horas_operativas: float            # horas planificadas (turnos)
    horas_parada: float                # tickets + sin reporte
    horas_marcha: float = 0.0          # planificadas − paradas: base del Rendimiento
    horas_sin_reporte: float = 0.0     # turnos programados sin producción ni ticket
    horas_mant_planificado: float = 0.0
    horas_plantilla: float = 0.0       # L-V 3 turnos + sáb T1: base de Utilización
    utilizacion_pct: float = 0.0
    teep_pct: float = 0.0
    # Toda la planta, incluidas las máquinas sin capacidad (fuera del OEE)
    produccion_buena_planta: int = 0
    produccion_total_planta: int = 0
    n_maquinas_planta: int = 0
    n_maquinas: int                    # máquinas del universo OEE (con capacidad)
    n_registros: int
    dias_con_registro: int
    ops_comprometidas: int
    ops_atrasadas: int


class ResumenOut(BaseModel):
    periodo: PeriodoOut
    kpis: List[KpiResumenOut]
    volumenes: VolumenesOut
    sparkline_labels: List[str]


# ── /tendencia ──────────────────────────────────────────────

class PuntoTendenciaOut(BaseModel):
    bucket: str
    label: str
    inicio: date
    fin: date
    valor: Optional[float] = None
    valor_acumulado: Optional[float] = None
    media_movil: Optional[float] = None
    valor_anio_anterior: Optional[float] = None
    meta_acumulada: Optional[float] = None
    base: float = 0.0            # horas operativas, o nº de OPs en tasa_servicio
    n_maquinas: int = 0


class TendenciaOut(BaseModel):
    kpi: KpiKey
    granularidad: Granularidad
    meta: Optional[float] = None
    pendiente: float = 0.0       # puntos de KPI por período (mínimos cuadrados)
    descriptiva: DescriptivaOut
    puntos: List[PuntoTendenciaOut]


# ── /ranking ────────────────────────────────────────────────

class ItemRankingOut(BaseModel):
    maquina_id: int
    maquina_nombre: Optional[str] = None
    valor: float
    gap_pts: Optional[float] = None          # valor − meta (negativo = por debajo)
    base_horas: float = 0.0
    base_unidades: int = 0
    impacto_unidades: float = 0.0            # unidades/período que cuesta el gap
    tendencia_pts: Optional[float] = None    # delta vs período anterior
    disponibilidad_pct: Optional[float] = None
    rendimiento_pct: Optional[float] = None
    calidad_pct: Optional[float] = None
    pilar_debil: Optional[str] = None        # sólo OEE
    motivo_top: Optional[str] = None         # motivo de parada dominante
    motivo_top_horas: Optional[float] = None
    sparkline: List[Optional[float]] = []


class ExcluidaOut(BaseModel):
    maquina_id: int
    maquina_nombre: Optional[str] = None
    motivo: str
    base_horas: float = 0.0


class RankingOut(BaseModel):
    kpi: KpiKey
    meta: Optional[float] = None
    min_horas: float
    n_evaluadas: int
    mejores: List[ItemRankingOut]
    criticas: List[ItemRankingOut]
    excluidas: List[ExcluidaOut]


# ── /participacion ──────────────────────────────────────────

class ItemParticipacionOut(BaseModel):
    clave: str
    etiqueta: str
    valor: float
    pct: float
    pct_acumulado: float


class ParticipacionOut(BaseModel):
    dimension: DimensionParticipacion
    metrica: MetricaParticipacion
    unidad: str
    total: float
    n_categorias: int
    items: List[ItemParticipacionOut]


# ── /perdidas ───────────────────────────────────────────────

class EtapaCascadaOut(BaseModel):
    clave: str
    label: str
    tipo: Literal["total", "perdida", "resultado"]
    valor: float          # magnitud de la barra (siempre positiva)
    base: float           # offset flotante para el waterfall
    pct: float            # % sobre la producción teórica


class ObservadoOut(BaseModel):
    produccion_buena: int
    clase_b: int
    desecho_raw: int
    desecho_und: int
    produccion_real: int


class PerdidasOut(BaseModel):
    periodo: PeriodoOut
    produccion_teorica: float
    perdida_disponibilidad: float
    perdida_rendimiento: float
    perdida_calidad: float
    buenas_equivalentes: float
    disponibilidad_pct: float
    rendimiento_pct: float
    calidad_pct: float
    oee_pct: float
    etapas: List[EtapaCascadaOut]
    observado: ObservadoOut


# ── /paradas/pareto ─────────────────────────────────────────

class ItemParetoOut(BaseModel):
    clave: str
    etiqueta: str
    horas: float
    n_eventos: int
    pct: float
    pct_acumulado: float
    mttr_h: float


class ParetoParadasOut(BaseModel):
    dimension: DimensionPareto
    periodo: PeriodoOut
    total_horas: float
    n_tickets: int
    tickets_abiertos: int
    mttr_h: float                # horas de parada / tickets
    mtbf_h: float                # horas operativas / tickets
    items: List[ItemParetoOut]


# ── /heatmap ────────────────────────────────────────────────

class FilaHeatmapOut(BaseModel):
    maquina_id: int
    maquina_nombre: Optional[str] = None
    valores: List[Optional[float]]
    promedio: float
    base_horas: float = 0.0
    # Carga de trabajo del período: el contrapeso del KPI. Un 40% en una máquina
    # que mueve el 15% de la planta no es lo mismo que en una casi parada.
    carga: float = 0.0
    carga_pct: float = 0.0            # % de la carga total de planta
    impacto_unidades: float = 0.0     # lo que cuesta la brecha contra la meta
    sin_capacidad: bool = False       # capacidad_hora = 0 o calcula_capacidad = False


class HeatmapOut(BaseModel):
    kpi: KpiKey
    granularidad: Granularidad
    meta: Optional[float] = None
    buckets: List[BucketOut]
    filas: List[FilaHeatmapOut]
    carga_label: str = "Capacidad del período"
    carga_unidad: str = "und"
    carga_total: float = 0.0


# ── /produccion ─────────────────────────────────────────────
# Unidades: lo que se reporta en dbo.registro_produccion (desecho también en
# unidades). Los totales de planta suman máquinas de productos distintos: sirven
# como volumen, no para comparar personas — para eso está el Rendimiento.

class PuntoProduccionOut(BaseModel):
    clave: str                     # YYYY-MM-DD (día productivo) o YYYY-MM (mes)
    label: str
    buenas: int
    t1: int                        # buenas por turno (06–14, 14–22, 22–06)
    t2: int
    t3: int
    clase_b: int
    desecho: int
    acumulado: int                 # buenas acumuladas hasta este punto
    acumulado_anterior: Optional[int] = None   # mismo punto del período de comparación
    futuro: bool = False           # punto posterior al corte (todavía sin datos)


class TotalesProduccionOut(BaseModel):
    buenas: int
    clase_b: int
    desecho: int
    total: int
    calidad_pct: Optional[float] = None
    rendimiento_pct: Optional[float] = None   # el mismo de la pestaña Rendimiento
    dias_con_produccion: int
    promedio_dia: Optional[float] = None      # buenas ÷ días con producción
    mejor_dia: Optional[str] = None           # YYYY-MM-DD
    mejor_dia_buenas: Optional[int] = None
    n_maquinas: int
    n_operarios: int
    n_lideres: int
    n_registros: int


class ComparativoProduccionOut(BaseModel):
    label: str                     # p. ej. "Octubre 2026 al día 18"
    buenas: int
    variacion_pct: Optional[float] = None


class ProyeccionProduccionOut(BaseModel):
    buenas: int                    # al ritmo actual, por horas de plantilla
    horas_plantilla_transcurridas: float
    horas_plantilla_periodo: float


class TurnoProduccionOut(BaseModel):
    turno: int
    label: str
    buenas: int
    total: int
    calidad_pct: Optional[float] = None
    rendimiento_pct: Optional[float] = None
    turnos: int                    # turnos-máquina con producción


class ProcesoProduccionOut(BaseModel):
    """Centro de costos. Procesos distintos (troquelado, formado, impresión) no se suman."""
    centro_id: Optional[int] = None
    nombre: str
    buenas: int
    total: int
    participacion_pct: float
    maquinas: int
    turnos: int
    calidad_pct: Optional[float] = None
    rendimiento_pct: Optional[float] = None


class MaquinaProduccionOut(BaseModel):
    maquina_id: int
    nombre: str
    buenas: int
    clase_b: int
    desecho: int
    total: int
    participacion_pct: float       # de las buenas del período
    dias: int
    turnos: int
    buenas_por_turno: Optional[float] = None
    calidad_pct: Optional[float] = None
    rendimiento_pct: Optional[float] = None
    capacidad_hora: Optional[int] = None


class PersonaProduccionOut(BaseModel):
    persona_id: int
    nombre: str
    turnos: int                    # turnos (día + turno) con registros
    maquinas: int                  # máquinas distintas
    maquinas_por_turno: float
    operarios: Optional[int] = None   # sólo líderes: operarios distintos a cargo
    buenas: int
    clase_b: int
    desecho: int
    total: int
    buenas_por_turno: float
    calidad_pct: Optional[float] = None
    rendimiento_pct: Optional[float] = None
    horas_marcha: float            # horas de marcha atribuidas (base del Rendimiento)


class ProduccionOut(BaseModel):
    periodo: PeriodoOut
    granularidad: Literal["dia", "mes"]
    corte: str                     # último momento con datos (ISO)
    totales: TotalesProduccionOut
    comparativo: Optional[ComparativoProduccionOut] = None
    proyeccion: Optional[ProyeccionProduccionOut] = None
    serie: List[PuntoProduccionOut]
    por_turno: List[TurnoProduccionOut]
    por_proceso: List[ProcesoProduccionOut]
    por_maquina: List[MaquinaProduccionOut]
    operarios: List[PersonaProduccionOut]
    lideres: List[PersonaProduccionOut]
