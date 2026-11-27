from datetime import datetime
from typing import List, Optional
from pydantic import BaseModel, Field, field_validator


class CentroCostosOut(BaseModel):
    id: int
    centro: str

    model_config = {"from_attributes": True}


class EstadoMaquinaOut(BaseModel):
    id: int
    estado_descripcion: str

    model_config = {"from_attributes": True}


class RutaSiesaOut(BaseModel):
    id: int
    nombre_ruta: str
    descripcion: Optional[str] = None
    orden: int = 0
    activo: bool
    codigo_siesa: Optional[str] = None
    sincronizado_at: Optional[datetime] = None

    model_config = {"from_attributes": True}

    @field_validator("orden", mode="before")
    @classmethod
    def _orden_default(cls, v):
        return 0 if v is None else v


class RutaSyncIn(BaseModel):
    # False = solo vista previa (no escribe nada). True = aplica los cambios.
    aplicar: bool = False
    # Si True, las rutas nuevas se crean activas (aparecen en Gantt y en el selector
    # de máquinas). Por defecto entran inactivas para no alterar el Gantt.
    activar_nuevas: bool = False


class RutaSyncItem(BaseModel):
    id: Optional[int] = None          # None para rutas nuevas en vista previa
    codigo_siesa: str
    nombre_ruta: str
    nombre_anterior: Optional[str] = None
    activo: Optional[bool] = None
    cambios: List[str] = []


class RutaSyncOut(BaseModel):
    aplicado: bool
    total_siesa: int
    nuevas: List[RutaSyncItem]
    actualizadas: List[RutaSyncItem]
    desactivadas: List[RutaSyncItem]
    conflictos: List[RutaSyncItem]
    vinculadas: int                   # existentes que solo se enlazaron a su código Siesa
    sin_cambios: int


class RutaSiesaCreate(BaseModel):
    nombre_ruta: str
    descripcion: Optional[str] = None
    orden: Optional[int] = 0


class RutaSiesaUpdate(BaseModel):
    nombre_ruta: Optional[str] = None
    descripcion: Optional[str] = None
    orden: Optional[int] = None
    activo: Optional[bool] = None


class MaquinaCreate(BaseModel):
    nombre: str
    capacidad_hora: int
    centro_costos_id: int
    estado_id: int
    rutas_siesa_id: Optional[int] = None
    calcula_capacidad: bool = True


class MaquinaUpdate(BaseModel):
    nombre: Optional[str] = None
    capacidad_hora: Optional[int] = None
    centro_costos_id: Optional[int] = None
    estado_id: Optional[int] = None
    rutas_siesa_id: Optional[int] = None
    calcula_capacidad: Optional[bool] = None


class MaquinaOut(BaseModel):
    id: int
    nombre: str
    capacidad_hora: int
    centro_costos_id: int
    centro_costos: Optional[str] = None
    estado_id: int
    estado_descripcion: Optional[str] = None
    rutas_siesa_id: Optional[int] = None
    rutas_siesa_nombre: Optional[str] = None
    calcula_capacidad: bool = True

    model_config = {"from_attributes": True}


class MetaKPIOut(BaseModel):
    id: int
    kpi: str
    label: str
    valor: float

    model_config = {"from_attributes": True}


class MetaKPIUpdate(BaseModel):
    valor: float = Field(ge=0, le=100, description="Meta KPI en porcentaje (0–100)")
