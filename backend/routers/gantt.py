from datetime import datetime, timedelta
from typing import List, Optional
from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session
from database import get_db
from auth import get_current_user, require_permiso, tiene_permiso
from services import pedidos_ventas
from services.gantt_service import get_gantt_data, get_capacidades_data
from schemas.gantt import GanttDataOut, CapacidadesDataOut, PedidosListosOut

router = APIRouter(prefix="/api/gantt", tags=["gantt"])


@router.get("", response_model=GanttDataOut)
def gantt(
    desde: datetime = Query(default=None, description="Fecha inicio (ISO). Default: lunes de la semana actual"),
    hasta: datetime = Query(default=None, description="Fecha fin (ISO). Default: domingo de la semana actual"),
    centros: Optional[str] = Query(default=None, description="IDs de máquinas separados por coma"),
    valores: bool = Query(default=True, description="Valor pendiente de cada OP según su pedido (solo con permiso valores_pedidos; la TV lo pide en false)"),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    if desde is None:
        hoy = datetime.utcnow().date()
        lunes = hoy - timedelta(days=hoy.weekday())
        desde = datetime.combine(lunes, datetime.min.time())
    if hasta is None:
        hasta = desde + timedelta(days=6, hours=23, minutes=59)

    maquina_ids = None
    if centros:
        try:
            maquina_ids = [int(x.strip()) for x in centros.split(",") if x.strip()]
        except ValueError:
            maquina_ids = None

    ver_valores = valores and tiene_permiso(db, current_user, "valores_pedidos")
    return get_gantt_data(db, desde, hasta, maquina_ids, incluir_valores=ver_valores)


@router.get("/pedidos-listos", response_model=PedidosListosOut)
def pedidos_listos(
    minimo: float = Query(default=80, ge=1, le=100, description="Avance mínimo de la producción, en %"),
    db: Session = Depends(get_db),
    _=Depends(require_permiso("valores_pedidos")),
):
    """Pedidos activos, sin importar si la cartera los tiene retenidos o aprobados, que ya
    tienen hecho (producido sin despachar o en bodega) al menos `minimo`% de lo que les
    falta despachar, con su valor. Proyección de venta lista; no mira la cartera."""
    return pedidos_ventas.pedidos_listos(db, minimo / 100)


@router.get("/capacidades", response_model=CapacidadesDataOut)
def capacidades(
    desde: datetime = Query(..., description="Fecha inicio (ISO)"),
    hasta: datetime = Query(..., description="Fecha fin (ISO)"),
    db: Session = Depends(get_db),
    _=Depends(get_current_user),
):
    """
    Ocupación por máquina en el período: unidades producidas (produccion + clase_b)
    vs. capacidad teórica (capacidad_hora × horas operativas Lun-Vie).
    Incluye tendencia mensual de los últimos 12 meses.
    """
    return get_capacidades_data(db, desde, hasta)
