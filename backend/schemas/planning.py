from datetime import datetime
from typing import Any, List, Literal, Optional
from pydantic import BaseModel


class AsignacionCreate(BaseModel):
    op_docto: int
    maquina_id: int
    fecha_inicio_plan: datetime
    fecha_fin_plan: datetime
    prioridad: int = 100


class AsignacionUpdate(BaseModel):
    maquina_id: Optional[int] = None
    fecha_inicio_plan: Optional[datetime] = None
    fecha_fin_plan: Optional[datetime] = None
    prioridad: Optional[int] = None
    suspendida: Optional[bool] = None
    motivo_suspension: Optional[str] = None


class AsignacionOut(BaseModel):
    id: int
    op_docto: int
    maquina_id: int
    maquina_nombre: Optional[str] = None
    fecha_inicio_plan: datetime
    fecha_fin_plan: datetime
    prioridad: int
    suspendida: bool
    motivo_suspension: Optional[str] = None
    # datos de la orden
    item: Optional[str] = None
    marca: Optional[str] = None
    calibre: Optional[str] = None
    fecha_entrega: Optional[datetime] = None
    cantidad: Optional[int] = None
    cant_consumida: Optional[int] = None
    estado_op: Optional[str] = None
    pct_completado: Optional[float] = None
    # horas estimadas = cantidad / capacidad_hora
    horas_estimadas: Optional[float] = None

    model_config = {"from_attributes": True}


class PrioridadBulkItem(BaseModel):
    asignacion_id: int
    prioridad: int


class SuspenderOrdenIn(BaseModel):
    motivo: str


class ParadaProgramadaCreate(BaseModel):
    maquina_id: int
    inicio: datetime
    fin: datetime
    motivo: str
    tipo: str = "preventivo"


class ParadaProgramadaOut(BaseModel):
    id: int
    maquina_id: int
    maquina_nombre: Optional[str] = None
    inicio: datetime
    fin: datetime
    motivo: str
    tipo: str

    model_config = {"from_attributes": True}


class CapacidadMaquinaOut(BaseModel):
    maquina_id: int
    maquina_nombre: str
    capacidad_hora: int
    horas_disponibles_semana: float    # turno 8h × 5 días = 40h menos paradas
    horas_asignadas: float
    horas_paradas: float
    sobrecargada: bool


class KanbanCheckOut(BaseModel):
    impresion: bool = False
    troquelado: bool = False
    formacion: bool = False
    bodega: bool = False


class KanbanCheckToggleIn(BaseModel):
    op_docto: int
    field: str  # impresion | troquelado | formacion | bodega


class KanbanOrdenOut(BaseModel):
    op_docto: int
    item: Optional[str] = None
    marca: Optional[str] = None
    calibre: Optional[str] = None
    cantidad: Optional[int] = None
    cant_consumida: Optional[int] = None
    estado_op: Optional[str] = None
    pct_completado: Optional[float] = None
    horas_estimadas: Optional[float] = None
    fecha_entrega: Optional[datetime] = None
    fecha_entrega_estimada: Optional[datetime] = None
    created_at: Optional[datetime] = None
    prioridad: Optional[int] = None
    checks: KanbanCheckOut = KanbanCheckOut()


class KanbanColumnaOut(BaseModel):
    maquina_id: int
    maquina_nombre: str
    capacidad_hora: int
    rutas_siesa: Optional[str] = None
    maquinas_en_ruta: List[str] = []
    ordenes: List[KanbanOrdenOut]


class KanbanPrioridadItem(BaseModel):
    op_docto: int
    prioridad: int


class KanbanBulkPrioridadIn(BaseModel):
    maquina_id: int
    items: List[KanbanPrioridadItem]


class OpAbiertaOut(BaseModel):
    docto: int
    item: Optional[str] = None
    marca: Optional[str] = None
    cantidad: Optional[int] = None
    cant_consumida: Optional[int] = None
    ruta_op: Optional[str] = None
    f851_fecha_terminacion: Optional[datetime] = None
    created_at: Optional[datetime] = None

    model_config = {"from_attributes": True}


class CerrarMasivoIn(BaseModel):
    op_doctos: List[int]


class CierreFallidoOut(BaseModel):
    docto: int
    error: str                    # mensaje de Siesa para esa OP


class CerrarMasivoOut(BaseModel):
    ok: bool                      # True si todas quedaron cerradas
    enviados: int
    cerradas: List[int] = []
    fallidas: List[CierreFallidoOut] = []   # Siesa las rechazó (siguen abiertas)
    sin_confirmar: List[int] = []           # Siesa las aceptó, pero aún aparecen abiertas
    respuesta: Optional[Any] = None         # respuesta de Siesa al lote (si lo aceptó completo)
    sync: Optional[dict] = None   # resultado de refrescar las OPs en línea tras el cierre


# ── Kanban por Máquina ─────────────────────────────────────────

NivelPrioridad = Literal["normal", "alto", "muy_alto"]


class MaqOpOut(BaseModel):
    """OP programada en una máquina (el renglón de la OP que va por la ruta de la máquina)."""
    op_docto: int
    orden: int                                 # 1 = la siguiente a trabajar
    item: Optional[str] = None
    marca: Optional[str] = None
    calibre: Optional[str] = None
    clientes: Optional[str] = None
    cantidad: Optional[int] = None
    cant_consumida: Optional[int] = None
    pendiente: int = 0
    pct_completado: float = 0.0
    horas: Optional[float] = None              # pendiente / capacidad de la máquina
    fecha_entrega: Optional[datetime] = None   # f851_fecha_terminacion
    fin_estimado: Optional[datetime] = None    # si se trabaja en este orden (Lun–Vie 24 h)
    llega_tarde: bool = False                  # fin_estimado después de la fecha de entrega
    completada: bool = False                   # ya produjo lo ordenado (falta cerrarla en Siesa)


class MaqColumnaOut(BaseModel):
    maquina_id: int
    maquina_nombre: str
    ruta_id: int
    ruta_nombre: str
    capacidad_hora: int
    # semiproceso = impresión y troquelado (centro de costos de inventario 1410K);
    # terminado = formación de producto terminado (1430K).
    grupo: Literal["semiproceso", "terminado"] = "terminado"
    estado: Optional[str] = None
    disponible: bool = True
    nivel: NivelPrioridad = "normal"
    nivel_por: Optional[str] = None
    nivel_at: Optional[datetime] = None
    carga_horas: float = 0.0
    sin_programar: int = 0                     # OPs abiertas de la ruta sin máquina asignada
    ops: List[MaqOpOut] = []


class MaqDisponibleOut(BaseModel):
    """OP de la ruta de la máquina que se puede agregar a su programación."""
    op_docto: int
    item: Optional[str] = None
    marca: Optional[str] = None
    clientes: Optional[str] = None
    cantidad: Optional[int] = None
    pendiente: int = 0
    horas: Optional[float] = None
    fecha_entrega: Optional[datetime] = None
    created_at: Optional[datetime] = None
    programada_en_id: Optional[int] = None     # otra máquina de la misma ruta donde ya está
    programada_en: Optional[str] = None


class MaqOpsIn(BaseModel):
    op_doctos: List[int]


class MaqNivelIn(BaseModel):
    nivel: NivelPrioridad
