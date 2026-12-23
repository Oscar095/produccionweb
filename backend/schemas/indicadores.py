from datetime import date
from typing import List, Literal, Optional
from pydantic import BaseModel

# Estados del OTIF por OPK (ver indicadores_service.evaluar_otif)
EstadoOp = Literal["A tiempo", "Tarde", "Incompleta", "Atrasada", "En plazo", "Anulada", "Sin fecha"]


class PeriodoIndicadorOut(BaseModel):
    inicio: date
    fin: date
    mes_label: str  # ej. "Mayo 2026"


class SemanaValorOut(BaseModel):
    semana_label: str  # ej. "Sem 21 (18-22 May)"
    inicio: date
    fin: date
    valor: float
    estado: Literal["pasada", "en_curso", "futura"] = "pasada"


class MaquinaValorOut(BaseModel):
    maquina_id: int
    maquina_nombre: Optional[str] = None
    valor: float
    # Campos detallados por KPI (opcionales — se rellenan según el KPI)
    dias_trabajados: Optional[int] = None
    # disponibilidad
    horas_disponibles: Optional[float] = None
    horas_parada: Optional[float] = None
    # eficiencia
    horas_operativas: Optional[float] = None
    capacidad_hora: Optional[int] = None
    produccion_real: Optional[int] = None
    produccion_teorica: Optional[float] = None
    # calidad
    produccion_buena: Optional[int] = None
    clase_b: Optional[int] = None
    desecho: Optional[int] = None
    produccion_total: Optional[int] = None
    # tasa_servicio (OTIF por OPK): OPs evaluadas y las que no cumplen
    total_ops: Optional[int] = None
    ops_atrasadas: Optional[int] = None
    # oee (componentes: valor lleva el OEE%)
    disponibilidad_pct: Optional[float] = None
    rendimiento_pct: Optional[float] = None
    calidad_pct: Optional[float] = None


class OpTasaServicioOut(BaseModel):
    op_docto: int
    item: Optional[str] = None
    referencia: Optional[str] = None      # ext1 (referencia/color)
    marca: Optional[str] = None
    pedidos: Optional[str] = None         # pedido(s) PK asociados
    clientes: Optional[str] = None
    maquina_id: Optional[int] = None      # máquina de formación
    maquina_nombre: Optional[str] = None
    fecha_creada: Optional[date] = None   # Fecha_docto de la OP en Siesa
    fecha_prometida: date
    fecha_completada: Optional[date] = None  # día en que llegó al 90 %
    fuente_fecha: Optional[str] = None    # registros | siesa | ultimo_registro | kos
    cantidad: int
    cant_consumida: int                   # entregado en Siesa
    pct_completado: float
    estado: EstadoOp
    cuenta: bool = True                   # entra en el denominador del OTIF
    dias_atraso: Optional[int] = None     # días de retraso (positivo = retrasado)


class IndicadorOut(BaseModel):
    kpi: str  # tasa_servicio | disponibilidad | eficiencia | calidad
    periodo: PeriodoIndicadorOut
    meta: Optional[float] = None
    valor_periodo: float
    por_semana: List[SemanaValorOut]
    por_maquina: List[MaquinaValorOut]
