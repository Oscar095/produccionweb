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
    produccion_teorica: float
    horas_operativas: float
    horas_parada: float
    n_maquinas: int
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


# ── /desglose-maquina ───────────────────────────────────────

class FilaDesgloseOut(BaseModel):
    """KPIs de una máquina en un día, semana o mes. None = sin base para ese KPI."""
    clave: str
    label: str
    inicio: date
    fin: date
    dias: int
    horas_operativas: float
    horas_parada: float
    disponibilidad: Optional[float] = None
    produccion_real: int
    produccion_teorica: float
    eficiencia: Optional[float] = None
    buena: int
    clase_b: int
    desecho: int
    produccion_total: int
    calidad: Optional[float] = None
    oee: Optional[float] = None


class DesgloseMaquinaOut(BaseModel):
    maquina_id: int
    maquina_nombre: Optional[str] = None
    granularidad: Literal["dia", "semana", "mes"]
    periodo: PeriodoOut
    filas: List[FilaDesgloseOut]


# ── /produccion ─────────────────────────────────────────────

DimensionProduccion = Literal["maquina", "operario", "lider", "turno", "ruta", "dia", "semana", "mes"]


class FilaProduccionOut(BaseModel):
    clave: str
    etiqueta: str
    buena: int = 0
    clase_b: int = 0
    desecho: int = 0
    total: int = 0
    pct_calidad: Optional[float] = None   # buenas / total
    registros: int = 0
    turnos: int = 0                       # (día, turno) distintos con producción
    dias: int = 0
    maquinas: int = 0
    prom_turno: Optional[int] = None      # buenas por turno trabajado
    pct_participacion: float = 0.0        # % de las buenas de la tabla
    # Eficiencia por turnos atendidos (ver services/produccion_service.py):
    # real / (capacidad × 8 h por turno y máquina). None sin máquinas con capacidad.
    eficiencia: Optional[float] = None
    produccion_real: int = 0
    produccion_teorica: int = 0
    horas_maquina: float = 0.0


class ProduccionTablaOut(BaseModel):
    periodo: PeriodoOut
    dimension: DimensionProduccion
    totales: FilaProduccionOut
    filas: List[FilaProduccionOut]


class ProduccionTendenciaOut(BaseModel):
    puntos: List[FilaProduccionOut]       # uno por mes (clave YYYY-MM)
