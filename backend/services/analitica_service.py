"""
Capa de agregación para la analítica avanzada de indicadores.

Una pasada por los hechos (`services.oee_base.cargar_base`: unas pocas queries
para todo el rango) produce una tabla diaria por (máquina, día productivo), y a
partir de ella se agrega en Python a cualquier bucket (día/semana/mes) y cualquier
dimensión (máquina/ruta/centro/marca).

Consistencia con los indicadores publicados
-------------------------------------------
Los hechos, las celdas y los KPIs vienen de `oee_base`, el mismo módulo que usa
`indicadores_service`. Por construcción, un mes calculado aquí dentro de un rango
largo y el mismo mes en `/api/indicadores/{kpi}` dan el mismo número: los tickets
se cargan con el mismo margen y ninguno aporta más de `MAX_DIAS_TICKET` días.

  * El rollup suma numeradores y denominadores; NUNCA promedia porcentajes.
  * Base de tiempo por turnos y día productivo 06:00 → 06:00 (ver oee_base).
  * Rendimiento sobre tiempo de marcha; OEE = buenas ÷ teórica planificada.
  * Universo único: máquinas con capacidad configurada y estado distinto de
    «no disponible». Las demás sólo suman a los volúmenes de planta.

NOTA sobre `desecho`
--------------------
`dbo.registro_produccion.desecho` se trata como UNIDADES en todo el sistema
(decisión 2026-08: en planta el reporte no está estandarizado en una sola unidad).
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Callable, Iterable, Optional

from sqlalchemy.orm import Session

from models.production import Maquina
from services.indicadores_service import ops_del_periodo, resolver_maquina_por_op
from services.oee_base import (  # noqa: F401  (re-exportados para routers/analitica)
    BaseOEE,
    Celda,
    ETIQUETA_SIN_REPORTE,
    HechoDia,
    KpiSet,
    MaquinaInfo,
    ParadaEvento,
    cargar_base,
    celdas,
    kpis,
    kpis_por_bucket,
    kpis_por_maquina,
    tiene_base,
)

_MESES_CORTO = [
    "", "Ene", "Feb", "Mar", "Abr", "May", "Jun",
    "Jul", "Ago", "Sep", "Oct", "Nov", "Dic",
]

# Nombre histórico del bundle de hechos.
HechosBundle = BaseOEE


@dataclass
class HechoOp:
    """Una OP comprometida en el rango — base de la Tasa de Servicio."""
    docto: int
    maquina_id: int                 # 0 = "Sin asignar"
    fecha_prometida: date
    cantidad: int
    cant_consumida: int
    atrasada: bool
    item: Optional[str] = None
    marca: Optional[str] = None


def build_hechos(
    db: Session,
    inicio: datetime,
    fin: datetime,
    maquina_id: Optional[int] = None,
    ruta_id: Optional[int] = None,
) -> BaseOEE:
    """Tabla de hechos diaria de [inicio, fin]; de ella cuelgan todos los cortes."""
    return cargar_base(db, inicio, fin, maquina_id=maquina_id, ruta_id=ruta_id)


def maquina_ids_de_ruta(db: Session, ruta_id: int) -> set[int]:
    """Ids de máquinas de una ruta, independientemente de si tuvieron producción."""
    return {
        mid for (mid,) in db.query(Maquina.Id)
        .filter(Maquina.rutas_siesa_id == ruta_id).all()
    }


def build_hechos_ops(
    db: Session,
    inicio: datetime,
    fin: datetime,
    maquina_ids: Optional[set[int]] = None,
) -> list[HechoOp]:
    """
    OPs comprometidas en [inicio, fin] con su máquina resuelta por ruta
    (la producción real prevalece), replicando
    `indicadores_service.compute_tasa_servicio_por_maquina`.

    Atrasada = incompleta vencida  OR  completada tarde (planeacion.op_cierre).

    `maquina_ids` acota el resultado a un conjunto de máquinas ya resuelto por el
    llamador (filtro de máquina o de ruta). Se pasa como conjunto y no como
    ruta_id porque una OP puede pertenecer a una ruta cuya máquina no registró
    producción en el período, y aun así debe contar para la Tasa de Servicio.
    """
    from models.planning import OpCierre

    inicio_d = inicio.date() if isinstance(inicio, datetime) else inicio
    fin_d = fin.date() if isinstance(fin, datetime) else fin
    hoy = date.today()

    ops, huerfanos = ops_del_periodo(db, inicio_d, fin_d)
    if not ops and not huerfanos:
        return []

    maq_por_op = resolver_maquina_por_op(db, ops, [c.op_docto for c in huerfanos])
    doctos = [op.docto for op in ops]
    tarde = {
        c.op_docto
        for c in db.query(OpCierre).filter(
            OpCierre.op_docto.in_(doctos),
            OpCierre.fecha_prometida >= inicio_d,
            OpCierre.fecha_prometida <= fin_d,
            OpCierre.fue_tarde == True,  # noqa: E712
        ).all()
    } if doctos else set()

    out: list[HechoOp] = []
    for op in ops:
        mid = maq_por_op.get(op.docto, 0) or 0
        if maquina_ids is not None and mid not in maquina_ids:
            continue

        fp = op.f851_fecha_terminacion
        fecha_prom = fp.date() if hasattr(fp, "date") else fp
        cant = op.cantidad or 0
        consumida = op.cant_consumida or 0
        incompleta_vencida = (
            fecha_prom is not None and fecha_prom < hoy and consumida < cant
        )
        out.append(HechoOp(
            docto=op.docto,
            maquina_id=mid,
            fecha_prometida=fecha_prom,
            cantidad=cant,
            cant_consumida=consumida,
            atrasada=bool(incompleta_vencida or op.docto in tarde),
            item=op.item,
            marca=op.marca,
        ))

    # Cierres huérfanos: la OP ya no está en SIESA pero KOS conserva su entrega.
    for c in huerfanos:
        mid = maq_por_op.get(c.op_docto, 0) or 0
        if maquina_ids is not None and mid not in maquina_ids:
            continue
        out.append(HechoOp(
            docto=c.op_docto,
            maquina_id=mid,
            fecha_prometida=c.fecha_prometida,
            cantidad=c.cantidad or 0,
            cant_consumida=c.cant_consumida or 0,
            atrasada=bool(c.fue_tarde),
        ))
    return out


# ── Buckets temporales ──────────────────────────────────────

@dataclass
class Bucket:
    clave: str
    label: str
    inicio: date
    fin: date


def clave_mes(d: date) -> str:
    return f"{d.year}-{d.month:02d}"


def clave_semana(d: date) -> str:
    y, w, _ = d.isocalendar()
    return f"{y}-W{w:02d}"


def buckets_mes(inicio: date, fin: date) -> list[Bucket]:
    out: list[Bucket] = []
    cursor = date(inicio.year, inicio.month, 1)
    while cursor <= fin:
        if cursor.month == 12:
            siguiente = date(cursor.year + 1, 1, 1)
        else:
            siguiente = date(cursor.year, cursor.month + 1, 1)
        out.append(Bucket(
            clave=clave_mes(cursor),
            label=f"{_MESES_CORTO[cursor.month]} {str(cursor.year)[2:]}",
            inicio=max(cursor, inicio),
            fin=min(siguiente - timedelta(days=1), fin),
        ))
        cursor = siguiente
    return out


def buckets_semana(inicio: date, fin: date) -> list[Bucket]:
    out: list[Bucket] = []
    lunes = inicio - timedelta(days=inicio.weekday())
    while lunes <= fin:
        viernes = lunes + timedelta(days=4)
        ini = max(lunes, inicio)
        f = min(viernes, fin)
        out.append(Bucket(
            clave=clave_semana(lunes),
            label=f"S{lunes.isocalendar()[1]} {ini.day:02d}{_MESES_CORTO[ini.month][:3]}",
            inicio=ini,
            fin=f,
        ))
        lunes += timedelta(days=7)
    return out


# ── Tasa de Servicio ────────────────────────────────────────

def kpi_tasa_servicio(ops: Iterable[HechoOp]) -> tuple[float, int, int]:
    """(valor_pct, total, atrasadas) — misma fórmula que compute_tasa_servicio."""
    total = 0
    atrasadas = 0
    for op in ops:
        total += 1
        if op.atrasada:
            atrasadas += 1
    valor = round((1 - atrasadas / total) * 100, 1) if total > 0 else 100.0
    return valor, total, atrasadas


def tasa_por_bucket(
    ops: Iterable[HechoOp], bucket_fn: Callable[[date], str] = clave_mes
) -> dict[str, tuple[float, int, int]]:
    por_b: dict[str, list[HechoOp]] = {}
    for op in ops:
        if op.fecha_prometida is None:
            continue
        por_b.setdefault(bucket_fn(op.fecha_prometida), []).append(op)
    return {b: kpi_tasa_servicio(lst) for b, lst in por_b.items()}


def tasa_por_maquina(ops: Iterable[HechoOp]) -> dict[int, tuple[float, int, int]]:
    por_m: dict[int, list[HechoOp]] = {}
    for op in ops:
        por_m.setdefault(op.maquina_id, []).append(op)
    return {mid: kpi_tasa_servicio(lst) for mid, lst in por_m.items()}


# ── Estadística descriptiva ─────────────────────────────────

def _percentil(ordenados: list[float], p: float) -> float:
    """Percentil por interpolación lineal (mismo método que koski_ia_tools)."""
    if not ordenados:
        return 0.0
    if len(ordenados) == 1:
        return ordenados[0]
    k = (len(ordenados) - 1) * p
    lo = int(k)
    hi = min(lo + 1, len(ordenados) - 1)
    if lo == hi:
        return ordenados[lo]
    return ordenados[lo] + (ordenados[hi] - ordenados[lo]) * (k - lo)


def descriptiva(valores: list[float]) -> dict:
    """media, mediana, desviación, CV, min/max y p10/p50/p90 de una serie."""
    if not valores:
        return {
            "n": 0, "media": 0.0, "mediana": 0.0, "desv_std": 0.0, "cv": 0.0,
            "minimo": 0.0, "maximo": 0.0, "p10": 0.0, "p50": 0.0, "p90": 0.0,
        }
    n = len(valores)
    orden = sorted(valores)
    media = sum(valores) / n
    var = sum((v - media) ** 2 for v in valores) / n
    desv = var ** 0.5
    return {
        "n": n,
        "media": round(media, 2),
        "mediana": round(_percentil(orden, 0.5), 2),
        "desv_std": round(desv, 2),
        "cv": round(desv / media, 3) if media else 0.0,
        "minimo": round(orden[0], 2),
        "maximo": round(orden[-1], 2),
        "p10": round(_percentil(orden, 0.10), 2),
        "p50": round(_percentil(orden, 0.50), 2),
        "p90": round(_percentil(orden, 0.90), 2),
    }


def pendiente(valores: list[float]) -> float:
    """
    Pendiente de la recta de mínimos cuadrados: puntos de KPI ganados o perdidos
    por período. Es lo que convierte "78%" en "78% y bajando".
    """
    n = len(valores)
    if n < 2:
        return 0.0
    media_x = (n - 1) / 2
    media_y = sum(valores) / n
    num = sum((i - media_x) * (v - media_y) for i, v in enumerate(valores))
    den = sum((i - media_x) ** 2 for i in range(n))
    return round(num / den, 3) if den else 0.0


def media_movil(valores: list[Optional[float]], ventana: int = 3) -> list[Optional[float]]:
    """Media móvil simple; None hasta que hay ventana completa."""
    out: list[Optional[float]] = []
    for i in range(len(valores)):
        if i + 1 < ventana:
            out.append(None)
            continue
        trozo = [v for v in valores[i + 1 - ventana:i + 1] if v is not None]
        out.append(round(sum(trozo) / len(trozo), 1) if trozo else None)
    return out
