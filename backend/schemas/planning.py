from datetime import date, datetime
from typing import Any, List, Literal, Optional
from pydantic import BaseModel, Field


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


# ── Cierre automático diario ───────────────────────────────────

class CierreAutoCandidataOut(BaseModel):
    """OP abierta que hoy cumple la regla (pendiente < umbral % de la cantidad)."""
    docto: int
    item: Optional[str] = None
    marca: Optional[str] = None
    ruta_op: Optional[str] = None
    f851_fecha_terminacion: Optional[datetime] = None
    cantidad: int
    cant_consumida: int
    pendiente: int
    pct_pendiente: float
    pct_avance: float


class CierreAutoOpOut(BaseModel):
    op_docto: int
    item: Optional[str] = None
    marca: Optional[str] = None
    cantidad: Optional[int] = None
    cant_consumida: Optional[int] = None
    pct_pendiente: Optional[float] = None
    resultado: str                # enviada | cerrada | fallida | sin_confirmar
    error: Optional[str] = None


class CierreAutoCorridaOut(BaseModel):
    id: int
    dia: date
    disparador: str               # programado | manual
    usuario: Optional[str] = None
    inicio: datetime
    fin: Optional[datetime] = None
    estado: str                   # en_curso | ok | parcial | error
    umbral_pct: float
    candidatas: int
    cerradas: int
    fallidas: int
    sin_confirmar: int
    error: Optional[str] = None
    ops: List[CierreAutoOpOut] = []


class CierreAutoEstadoOut(BaseModel):
    activo: bool
    hora: str                     # HH:MM, hora Colombia
    umbral_pct: float
    proxima_ejecucion: Optional[datetime] = None
    candidatas: List[CierreAutoCandidataOut] = []
    corridas: List[CierreAutoCorridaOut] = []


# ── Kanban por Máquina ─────────────────────────────────────────

NivelPrioridad = Literal["normal", "alto", "muy_alto"]


class MaqEtapaOut(BaseModel):
    """Avance de un componente de semiproceso de la OP (su renglón 1410K en Siesa):
    impresión = el polyboard impreso, troquelado = la hojilla."""
    etapa: Literal["impresion", "troquelado"]
    estado: Literal["completo", "parcial", "pendiente"]   # completo = cumplido en Siesa o todo entregado
    cantidad: int = 0                          # ordenado del componente
    entregado: int = 0                         # entregado hasta ahora (cant_consumida)


class MaqComponenteOut(BaseModel):
    """Un componente de la OP (un renglón en Siesa): impresión, troquelado o formación."""
    etapa: Optional[Literal["impresion", "troquelado", "formacion"]] = None
    item: Optional[str] = None
    tipo_inv: Optional[str] = None
    ruta: Optional[str] = None
    estado_siesa: Optional[str] = None         # Aprobado | Comprometido | Cumplido | Cerrado
    estado: Literal["completo", "parcial", "pendiente"] = "pendiente"
    cantidad: int = 0
    entregado: int = 0
    pendiente: int = 0
    fecha_terminacion: Optional[datetime] = None   # fecha de terminación del renglón en Siesa
    fecha_cumplida: Optional[datetime] = None


class MaqOpDetalleOut(BaseModel):
    """Detalle de una OP (botón de información de la tarjeta)."""
    op_docto: int
    pedidos: Optional[str] = None              # pedido(s) PK relacionados
    clientes: Optional[str] = None
    marca: Optional[str] = None
    calibre: Optional[str] = None              # ext2 (código, p. ej. K012); None si Siesa no lo envía
    fecha_docto: Optional[datetime] = None     # fecha de la OP en Siesa
    fecha_entrega: Optional[datetime] = None   # terminación del producto terminado
    en_siesa: bool = True                      # False: ya no sale en la API (cerrada)
    componentes: List[MaqComponenteOut] = []   # en orden: impresión, troquelado, formación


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
    pendiente: int = 0                         # pendiente de toda la OP
    # Parcial: en vez de toda la OP se programan solo `parcial` unidades más.
    parcial: Optional[int] = None              # cantidad del parcial (None = toda la OP)
    parcial_producido: Optional[int] = None    # producidas desde que se puso el parcial
    parcial_cumplido: bool = False             # ya se produjo: va al final y no suma carga
    a_producir: int = 0                        # lo que se programa: lo que falta del parcial o el pendiente
    # Una OP puede estar en varias máquinas de la ruta: se reparte según su capacidad.
    pendiente_maquina: int = 0                 # la parte de esta máquina de a_producir
    participacion: float = 100.0               # % de la OP que hace esta máquina
    compartida_con: List[str] = []             # otras máquinas que hacen la misma OP
    pct_completado: float = 0.0
    horas: Optional[float] = None              # horas de esta máquina para su parte
    fecha_entrega: Optional[datetime] = None   # f851_fecha_terminacion
    fin_maquina: Optional[datetime] = None     # cuándo termina esta máquina su parte
    fin_estimado: Optional[datetime] = None    # cuándo termina la OP (la última máquina), Lun–Vie 24 h
    llega_tarde: bool = False                  # fin_estimado después de la fecha de entrega
    completada: bool = False                   # ya produjo lo ordenado (falta cerrarla en Siesa)
    etapas: List[MaqEtapaOut] = []             # impresión y troquelado de la OP: ¿ya se hicieron?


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
    horas: Optional[float] = None              # en esta máquina; si ya está en otras, ya repartida
    fecha_entrega: Optional[datetime] = None
    created_at: Optional[datetime] = None
    programada_en_ids: List[int] = []          # otras máquinas de la ruta donde ya está
    programada_en: Optional[str] = None        # sus nombres ("7 OZ 2 + 7 OZ 3")


class MaqOpsIn(BaseModel):
    op_doctos: List[int]


class MaqNivelIn(BaseModel):
    nivel: NivelPrioridad


class MaqParcialIn(BaseModel):
    cantidad: int = Field(..., gt=0)           # unidades del parcial, contadas desde que se pone
