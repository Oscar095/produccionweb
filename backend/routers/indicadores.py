"""
Router unificado para los 4 indicadores de planta:
GET /api/indicadores/{kpi}?mes=YYYY-MM&maquina_id=<int|opcional>

kpi ∈ tasa-servicio | disponibilidad | eficiencia | calidad | oee
(tasa_servicio es el OTIF por OPK; se conserva la clave por compatibilidad con
metas, enlaces y el frontend)

Devuelve para el mes solicitado:
  - valor_periodo: KPI agregado del mes (filtrado por máquina si se indica)
  - por_semana: lista de semanas L-V del mes con el valor del KPI cada una
  - por_maquina: lista de máquinas con el valor del KPI del mes
  - meta: meta vigente desde planeacion.metas_kpi (si existe)
"""
from __future__ import annotations

from calendar import monthrange
from datetime import datetime, date
from typing import Optional

from fastapi import APIRouter, Depends, Query, HTTPException
from sqlalchemy.orm import Session

from database import get_db
from auth import get_current_user
from models.planning import MetaKPI
from schemas.indicadores import (
    IndicadorOut, PeriodoIndicadorOut, SemanaValorOut, MaquinaValorOut,
    OpTasaServicioOut,
)
from services.indicadores_service import (
    compute_tasa_servicio, compute_tasa_servicio_por_maquina,
    evaluar_otif, resumir_otif, sync_completaciones,
    compute_disponibilidad, compute_eficiencia, compute_calidad, compute_oee,
    iter_semanas_mes,
)

router = APIRouter(prefix="/api/indicadores", tags=["indicadores"])


_KPI_TO_META = {
    "tasa_servicio": "tasa_servicio",
    "disponibilidad": "disponibilidad",
    "eficiencia": "eficiencia",
    "calidad": "calidad",
    "oee": "oee",
}

_MESES_LARGO = [
    "", "Enero", "Febrero", "Marzo", "Abril", "Mayo", "Junio",
    "Julio", "Agosto", "Septiembre", "Octubre", "Noviembre", "Diciembre",
]

_MESES_CORTO = [
    "", "Ene", "Feb", "Mar", "Abr", "May", "Jun",
    "Jul", "Ago", "Sep", "Oct", "Nov", "Dic",
]


def _parse_mes(mes: Optional[str]) -> tuple[int, int]:
    """Parse 'YYYY-MM' or return current year/month."""
    if not mes:
        hoy = datetime.now()
        return hoy.year, hoy.month
    try:
        year_str, month_str = mes.split("-")
        year, month = int(year_str), int(month_str)
        if not (1 <= month <= 12):
            raise ValueError
        return year, month
    except (ValueError, AttributeError):
        raise HTTPException(status_code=400, detail="Parámetro 'mes' debe tener formato YYYY-MM")


def _meta_para(db: Session, kpi: str) -> Optional[float]:
    meta_key = _KPI_TO_META.get(kpi)
    if not meta_key:
        return None
    row = db.query(MetaKPI).filter(MetaKPI.kpi == meta_key).first()
    return float(row.valor) if row else None


def _bounds_mes(year: int, month: int, acotar_a_hoy: bool = True) -> tuple[datetime, datetime]:
    """
    Inicio del mes (00:00:00) y fin del mes.
    Con acotar_a_hoy=True (default): fin = min(último día, ahora) — para KPIs
    basados en horas operativas (disponibilidad, eficiencia, calidad).
    Con acotar_a_hoy=False: fin = último día 23:59:59 del mes completo — para
    tasa_servicio que cuenta OPs por fecha de entrega comprometida.
    """
    inicio = datetime(year, month, 1, 0, 0, 0)
    ultimo = monthrange(year, month)[1]
    fin_mes = datetime(year, month, ultimo, 23, 59, 59)
    if not acotar_a_hoy:
        return inicio, fin_mes
    fin = min(fin_mes, datetime.now())
    if fin < inicio:
        fin = inicio
    return inicio, fin


def _maquina_ids_de_ruta(db: Session, ruta_id: Optional[int]):
    """Máquinas de una ruta. None = sin filtro de ruta."""
    if ruta_id is None:
        return None
    from models.production import Maquina
    return {
        mid for (mid,) in db.query(Maquina.Id)
        .filter(Maquina.rutas_siesa_id == ruta_id).all()
    }


def _compute_one(
    kpi_internal: str,
    db: Session,
    inicio: datetime,
    fin: datetime,
    maquina_id: Optional[int],
    maquina_ids=None,
) -> float:
    """Devuelve sólo el valor global del KPI en el período."""
    if kpi_internal == "tasa_servicio":
        valor, _, _ = compute_tasa_servicio(db, inicio, fin, maquina_id, maquina_ids)
        return valor
    if kpi_internal == "disponibilidad":
        valor, _, _, _ = compute_disponibilidad(db, inicio, fin, maquina_id, maquina_ids)
        return valor
    if kpi_internal == "eficiencia":
        valor, _, _, _ = compute_eficiencia(db, inicio, fin, maquina_id, maquina_ids)
        return valor
    if kpi_internal == "calidad":
        valor, _, _, _ = compute_calidad(db, inicio, fin, maquina_id, maquina_ids)
        return valor
    if kpi_internal == "oee":
        valor, _, _, _, _ = compute_oee(db, inicio, fin, maquina_id, maquina_ids)
        return valor
    raise HTTPException(status_code=400, detail=f"KPI no soportado: {kpi_internal}")


def _compute_por_maquina(
    kpi_internal: str,
    db: Session,
    inicio: datetime,
    fin: datetime,
    maquina_ids=None,
    ops_otif=None,
) -> list[MaquinaValorOut]:
    """
    Calcula el KPI por cada máquina y devuelve MaquinaValorOut con campos
    detallados según el KPI. Para tasa_servicio usa una query agrupada (sin N+1)
    e incluye pseudo-máquina 'Sin asignar' si hay OPs no asignadas.
    """
    if kpi_internal == "disponibilidad":
        _, lista, _, _ = compute_disponibilidad(db, inicio, fin, None, maquina_ids)
        return [
            MaquinaValorOut(
                maquina_id=m.maquina_id,
                maquina_nombre=m.maquina_nombre,
                valor=m.disponibilidad_pct,
                dias_trabajados=m.dias_trabajados,
                horas_disponibles=m.horas_disponibles,
                horas_parada=m.horas_parada,
            )
            for m in lista
        ]

    if kpi_internal == "eficiencia":
        _, lista, _, _ = compute_eficiencia(db, inicio, fin, None, maquina_ids)
        return [
            MaquinaValorOut(
                maquina_id=m.maquina_id,
                maquina_nombre=m.maquina_nombre,
                valor=m.eficiencia_pct,
                dias_trabajados=m.dias_trabajados,
                horas_operativas=m.horas_operativas,
                capacidad_hora=m.capacidad_hora,
                produccion_real=m.produccion_real,
                produccion_teorica=m.produccion_teorica,
            )
            for m in lista
        ]

    if kpi_internal == "calidad":
        _, lista, _, _ = compute_calidad(db, inicio, fin, None, maquina_ids)
        return [
            MaquinaValorOut(
                maquina_id=m.maquina_id,
                maquina_nombre=m.maquina_nombre,
                valor=m.calidad_pct,
                produccion_buena=m.produccion_buena,
                clase_b=m.clase_b,
                desecho=m.desecho,
                produccion_total=m.produccion_total,
            )
            for m in lista
        ]

    if kpi_internal == "oee":
        _, lista, _, _, _ = compute_oee(db, inicio, fin, None, maquina_ids)
        return [
            MaquinaValorOut(
                maquina_id=m.maquina_id,
                maquina_nombre=m.maquina_nombre,
                valor=m.oee_pct,
                disponibilidad_pct=m.disponibilidad_pct,
                rendimiento_pct=m.rendimiento_pct,
                calidad_pct=m.calidad_pct,
            )
            for m in lista
        ]

    if kpi_internal == "tasa_servicio":
        from models.production import Maquina

        # La máquina de cada OP se resuelve por ruta (la fila maquina_id=0 ya
        # viene incluida como "Sin asignar" desde el service).
        rows = compute_tasa_servicio_por_maquina(db, inicio, fin, ops_otif)
        if maquina_ids is not None:
            rows = [r for r in rows if r["maquina_id"] in maquina_ids]
        real_ids = [r["maquina_id"] for r in rows if r["maquina_id"] != 0]
        nombres = {
            m.Id: m.nombre
            for m in db.query(Maquina).filter(Maquina.Id.in_(real_ids)).all()
        } if real_ids else {}

        out: list[MaquinaValorOut] = []
        for r in rows:
            total = r["total"]
            atrasadas = r["atrasadas"]
            tasa = round((1 - atrasadas / total) * 100, 1) if total > 0 else 100.0
            mid = r["maquina_id"]
            out.append(MaquinaValorOut(
                maquina_id=mid,
                maquina_nombre="Sin asignar" if mid == 0 else nombres.get(mid),
                valor=tasa,
                total_ops=total,
                ops_atrasadas=atrasadas,
            ))

        out.sort(key=lambda x: x.valor)
        return out

    return []


def _sem_estado(sem_ini: datetime, sem_fin: datetime) -> str:
    hoy = datetime.now()
    if sem_ini > hoy:
        return "futura"
    if sem_fin < hoy:
        return "pasada"
    return "en_curso"


@router.get("/tasa_servicio/ops", response_model=list[OpTasaServicioOut])
def get_ops_tasa_servicio(
    mes: Optional[str] = Query(default=None, description="Mes YYYY-MM. Default: mes actual."),
    ytd: bool = Query(default=False, description="Desde el 1 de enero del año del mes hasta hoy."),
    maquina_id: Optional[int] = Query(default=None),
    ruta_id: Optional[int] = Query(default=None),
    db: Session = Depends(get_db),
    _=Depends(get_current_user),
):
    """
    OPs con pedido PK y producto terminado comprometidas en el mes, con su estado
    de OTIF (ver `indicadores_service.evaluar_otif`). Incluye las que no entran al
    indicador (En plazo, Anulada, Sin fecha) con `cuenta = False`.
    Primero actualiza el libro planeacion.op_cierre (una de las fuentes de fecha).
    """
    from models.production import Maquina

    sync_completaciones(db)

    year, month = _parse_mes(mes)
    if ytd:   # mismo rango que el KPI acumulado
        inicio = datetime(year, 1, 1)
        fin = min(datetime(year, 12, 31, 23, 59, 59), datetime.now())
    else:
        inicio, fin = _bounds_mes(year, month, acotar_a_hoy=False)
    ops = evaluar_otif(db, inicio.date(), fin.date())
    if maquina_id is not None:
        ops = [o for o in ops if o.maquina_id == maquina_id]
    elif ruta_id is not None:
        de_ruta = _maquina_ids_de_ruta(db, ruta_id) or set()
        ops = [o for o in ops if o.maquina_id in de_ruta]
    if not ops:
        return []

    ids = {o.maquina_id for o in ops if o.maquina_id}
    nombres = (
        {m.Id: m.nombre for m in db.query(Maquina).filter(Maquina.Id.in_(ids)).all()}
        if ids else {}
    )
    return [
        OpTasaServicioOut(
            op_docto=o.docto,
            item=o.item,
            referencia=o.referencia,
            marca=o.marca,
            pedidos=o.pedidos,
            clientes=o.clientes,
            maquina_id=o.maquina_id or None,
            maquina_nombre=nombres.get(o.maquina_id),
            fecha_creada=o.fecha_creada,
            fecha_prometida=o.fecha_prometida,
            fecha_completada=o.fecha_cumplimiento,
            fuente_fecha=o.fuente_fecha,
            cantidad=o.cantidad,
            cant_consumida=o.entregado,
            pct_completado=o.pct,
            estado=o.estado,
            cuenta=o.cuenta,
            dias_atraso=o.dias_atraso,
        )
        for o in ops
    ]


@router.get("/{kpi}", response_model=IndicadorOut)
def get_indicador(
    kpi: str,
    mes: Optional[str] = Query(default=None, description="Mes en formato YYYY-MM. Default: mes actual."),
    maquina_id: Optional[int] = Query(default=None, description="Filtrar valor_periodo y por_semana por una máquina."),
    ruta_id: Optional[int] = Query(default=None, description="Filtrar por ruta SIESA (todas sus máquinas)."),
    ytd: bool = Query(default=False, description="Si True, calcula desde el 1 de enero del año hasta hoy con desglose mensual."),
    db: Session = Depends(get_db),
    _=Depends(get_current_user),
):
    # Aceptar guion o guión bajo
    kpi_norm = kpi.replace("-", "_").lower()
    if kpi_norm not in {"tasa_servicio", "disponibilidad", "eficiencia", "calidad", "oee"}:
        raise HTTPException(status_code=404, detail=f"KPI '{kpi}' no encontrado")

    # El filtro de máquina es más específico que el de ruta: si vienen los dos,
    # manda la máquina.
    maquina_ids = _maquina_ids_de_ruta(db, ruta_id) if maquina_id is None else None

    year, month = _parse_mes(mes)

    hoy = datetime.now()
    por_semana: list[SemanaValorOut] = []

    if ytd:
        inicio = datetime(year, 1, 1, 0, 0, 0)
        fin = min(datetime(year, 12, 31, 23, 59, 59), hoy)
    elif kpi_norm == "tasa_servicio":
        # el OTIF usa el mes completo (cuenta OPs por fecha comprometida); los demás acotan a hoy
        inicio, fin = _bounds_mes(year, month, acotar_a_hoy=False)
    else:
        inicio, fin = _bounds_mes(year, month, acotar_a_hoy=True)

    # OTIF: se evalúa el período una sola vez y de esa lista salen las semanas
    # (o meses), el valor del período y el desglose por máquina.
    ops_otif = evaluar_otif(db, inicio.date(), fin.date()) if kpi_norm == "tasa_servicio" else None

    def _valor(ini: datetime, fin_: datetime) -> float:
        if ops_otif is not None:
            return resumir_otif(ops_otif, maquina_id, maquina_ids, ini.date(), fin_.date())[0]
        return _compute_one(kpi_norm, db, ini, fin_, maquina_id, maquina_ids)

    if ytd:
        mes_label = f"Acumulado {year}"
        for m in range(1, 13):
            m_ini = datetime(year, m, 1, 0, 0, 0)
            if m_ini > hoy:
                break
            m_fin = min(datetime(year, m, monthrange(year, m)[1], 23, 59, 59), hoy)
            por_semana.append(SemanaValorOut(
                semana_label=_MESES_CORTO[m],
                inicio=m_ini.date(),
                fin=m_fin.date(),
                valor=_valor(m_ini, m_fin),
            ))
    else:
        mes_label = f"{_MESES_LARGO[month]} {year}"
        for sem_ini, sem_fin, label in iter_semanas_mes(year, month):
            estado = _sem_estado(sem_ini, sem_fin)
            if kpi_norm == "tasa_servicio":
                valor = _valor(sem_ini, sem_fin)
            else:
                sem_fin_efectivo = min(sem_fin, hoy)
                if sem_fin_efectivo < sem_ini:
                    continue
                valor = _valor(sem_ini, sem_fin_efectivo)
            por_semana.append(SemanaValorOut(
                semana_label=label,
                inicio=sem_ini.date(),
                fin=sem_fin.date(),
                valor=valor,
                estado=estado,
            ))

    valor_periodo = _valor(inicio, fin)

    # Por máquina: no se filtra por maquina_id (para poder comparar todas), pero
    # sí por ruta — si el usuario acotó a una ruta, el listado debe acotarse igual.
    por_maquina = _compute_por_maquina(kpi_norm, db, inicio, fin, maquina_ids, ops_otif)

    return IndicadorOut(
        kpi=kpi_norm,
        periodo=PeriodoIndicadorOut(
            inicio=inicio.date(),
            fin=fin.date(),
            mes_label=mes_label,
        ),
        meta=_meta_para(db, kpi_norm),
        valor_periodo=valor_periodo,
        por_semana=por_semana,
        por_maquina=por_maquina,
    )
