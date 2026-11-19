"""
Router unificado para los indicadores de planta:
GET /api/indicadores/{kpi}?mes=YYYY-MM&maquina_id=<int|opcional>

kpi ∈ tasa-servicio | disponibilidad | eficiencia (Rendimiento) | calidad | oee

Disponibilidad, Rendimiento, Calidad y OEE salen de services/oee_base.py: base
de tiempo por turnos y día productivo 06:00 → 06:00.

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
    OpTasaServicioOut, CausaDisponibilidadOut, DesgloseDisponibilidadOut,
)
from services.indicadores_service import (
    compute_tasa_servicio, compute_tasa_servicio_por_maquina,
    ops_del_periodo, resolver_maquina_por_op,
    sync_completaciones,
    filas_disponibilidad, filas_rendimiento, filas_calidad, lista_oee,
    iter_semanas_mes,
)
from services.oee_base import (
    BaseOEE, KpiSet, cargar_base, celdas, dia_productivo, kpis_por_maquina, kpis_rango,
    lunes_de, tiene_base, ETIQUETA_SIN_REPORTE,
)

router = APIRouter(prefix="/api/indicadores", tags=["indicadores"])


_KPI_TO_META = {
    "tasa_servicio": "tasa_servicio",
    "disponibilidad": "disponibilidad",
    "disponibilidad_mant": "disponibilidad_mant",
    "eficiencia": "eficiencia",
    "calidad": "calidad",
    "oee": "oee",
}


def _desglose_disponibilidad(db: Session, k: KpiSet) -> DesgloseDisponibilidadOut:
    """Puntos de Disponibilidad perdidos por causa + Disponibilidad de mantenimiento."""
    causas = [
        CausaDisponibilidadOut(causa="mantenimiento", label="Mantenimiento",
                               horas=round(k.horas_parada_mant, 1), puntos=k.puntos_mant),
        CausaDisponibilidadOut(causa="cambio_referencia", label="Cambio de referencia",
                               horas=round(k.horas_parada_cambio, 1), puntos=k.puntos_cambio),
        CausaDisponibilidadOut(causa="sin_reporte", label=ETIQUETA_SIN_REPORTE,
                               horas=round(k.horas_sin_reporte, 1), puntos=k.puntos_sin_reporte),
    ]
    if k.horas_parada_otra > 0:
        causas.append(CausaDisponibilidadOut(causa="otra", label="Otras",
                                             horas=round(k.horas_parada_otra, 1), puntos=k.puntos_otra))
    return DesgloseDisponibilidadOut(
        horas_planificadas=round(k.horas_planificadas, 1),
        horas_parada=round(k.horas_parada, 1),
        causas=causas,
        disponibilidad_mant=k.disponibilidad_mant if tiene_base(k, "disponibilidad_mant") else None,
        horas_demanda=round(max(0.0, k.horas_planificadas - k.horas_sin_reporte), 1),
        meta_mant=_meta_para(db, "disponibilidad_mant"),
    )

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


def _tasa_servicio(
    db: Session,
    inicio: datetime,
    fin: datetime,
    maquina_id: Optional[int],
    maquina_ids=None,
) -> float:
    valor, _, _ = compute_tasa_servicio(db, inicio, fin, maquina_id, maquina_ids)
    return valor


def _valor_rango(kpi: str, base: BaseOEE, desde: datetime, hasta: datetime) -> float:
    """
    KPI de un sub-rango tomado de una base ya cargada. Los hechos son por día
    productivo, así que filtrar la base del mes da lo mismo que cargar sólo la
    semana (ver oee_base.MAX_DIAS_TICKET) — y evita una carga por semana.
    """
    return kpis_rango(base, desde.date(), dia_productivo(hasta)).valor(kpi)


def _por_maquina_desde_base(kpi_internal: str, base: BaseOEE) -> list[MaquinaValorOut]:
    """Fila por máquina con los campos de detalle del KPI, desde una base cargada."""
    por_maq = kpis_por_maquina(celdas(base, lambda _d: "T"))

    if kpi_internal == "disponibilidad":
        return [
            MaquinaValorOut(
                maquina_id=m.maquina_id,
                maquina_nombre=m.maquina_nombre,
                valor=m.disponibilidad_pct,
                dias_trabajados=m.dias_trabajados,
                horas_disponibles=m.horas_disponibles,
                horas_parada=m.horas_parada,
                horas_sin_reporte=m.horas_sin_reporte,
                horas_parada_mant=m.horas_parada_mant,
                horas_parada_cambio=m.horas_parada_cambio,
                horas_parada_otra=m.horas_parada_otra,
                disponibilidad_mant_pct=m.disponibilidad_mant_pct,
            )
            for m in filas_disponibilidad(base, por_maq)
        ]

    if kpi_internal == "eficiencia":
        return [
            MaquinaValorOut(
                maquina_id=m.maquina_id,
                maquina_nombre=m.maquina_nombre,
                valor=m.eficiencia_pct,
                dias_trabajados=m.dias_trabajados,
                horas_operativas=m.horas_operativas,
                horas_marcha=m.horas_marcha,
                capacidad_hora=m.capacidad_hora,
                capacidad_nominal=m.capacidad_nominal,
                produccion_real=m.produccion_real,
                produccion_teorica=m.produccion_teorica,
            )
            for m in filas_rendimiento(base, por_maq)
        ]

    if kpi_internal == "calidad":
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
            for m in filas_calidad(base, por_maq)
        ]

    if kpi_internal == "oee":
        return [
            MaquinaValorOut(
                maquina_id=m.maquina_id,
                maquina_nombre=m.maquina_nombre,
                valor=m.oee_pct,
                disponibilidad_pct=m.disponibilidad_pct,
                rendimiento_pct=m.rendimiento_pct,
                calidad_pct=m.calidad_pct,
                utilizacion_pct=m.utilizacion_pct,
            )
            for m in lista_oee(base, por_maq)
        ]
    return []


def _tasa_por_maquina(
    db: Session,
    inicio: datetime,
    fin: datetime,
    maquina_ids=None,
) -> list[MaquinaValorOut]:
    """
    Tasa de servicio por máquina con una query agrupada (sin N+1). Incluye la
    pseudo-máquina 'Sin asignar' si hay OPs sin máquina resoluble.
    """
    from models.production import Maquina

    # La máquina de cada OP se resuelve por ruta (la fila maquina_id=0 ya
    # viene incluida como "Sin asignar" desde el service).
    rows = compute_tasa_servicio_por_maquina(db, inicio, fin)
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
    db: Session = Depends(get_db),
    _=Depends(get_current_user),
):
    """
    Lista todas las OPs del mes con su estado de cumplimiento.
    Primero sincroniza completaciones recientes en planeacion.op_cierre.
    """
    from models.production import OpNumero, Maquina, RegistroProduccion
    from models.planning import OpCierre
    from sqlalchemy import func

    sync_completaciones(db)

    year, month = _parse_mes(mes)
    inicio, fin = _bounds_mes(year, month, acotar_a_hoy=False)
    inicio_d = inicio.date()
    fin_d = fin.date()
    hoy_d = date.today()

    ops, huerfanos = ops_del_periodo(db, inicio_d, fin_d)
    ops.sort(key=lambda o: o.f851_fecha_terminacion or date.min)
    if not ops and not huerfanos:
        return []

    doctos = [op.docto for op in ops]

    # Cierres registrados (para estado histórico de completadas)
    cierres = {
        c.op_docto: c
        for c in db.query(OpCierre).filter(OpCierre.op_docto.in_(doctos)).all()
    } if doctos else {}

    # ── Última fecha de registro de producción por OP (para fecha_completada) ──
    prod_rows = (
        db.query(
            RegistroProduccion.numero_op,
            func.max(RegistroProduccion.fecha).label("ultima_fecha"),
        )
        .filter(RegistroProduccion.numero_op.in_(doctos))
        .group_by(RegistroProduccion.numero_op)
        .all()
    )
    op_ultima_fecha: dict[int, date] = {}          # op_docto -> última fecha registro
    for num_op, ultima_f in prod_rows:
        if ultima_f is not None:
            op_ultima_fecha[num_op] = ultima_f.date() if hasattr(ultima_f, 'date') else ultima_f

    # ── Máquina por OP: ruta como base, la producción real prevalece ──
    maq_por_op = resolver_maquina_por_op(db, ops, [c.op_docto for c in huerfanos])
    all_maq_ids = set(maq_por_op.values())
    maquinas: dict[int, Maquina] = (
        {m.Id: m for m in db.query(Maquina).filter(Maquina.Id.in_(all_maq_ids)).all()}
        if all_maq_ids else {}
    )

    result: list[OpTasaServicioOut] = []
    for op in ops:
        fp = op.f851_fecha_terminacion
        fecha_prom: date = fp.date() if hasattr(fp, 'date') else fp
        cant = op.cantidad or 0
        consumida = op.cant_consumida or 0
        pct = round(min(consumida / cant * 100, 100), 1) if cant else 0.0

        # Máquina: ruta (base) con prevalencia de producción real
        maq_id = maq_por_op.get(op.docto)
        maq = maquinas.get(maq_id) if maq_id else None

        # Estado y fecha de completación
        cierre = cierres.get(op.docto)
        ultima_f_prod = op_ultima_fecha.get(op.docto)

        if cierre:
            estado: str = "Completada tarde" if cierre.fue_tarde else "A tiempo"
            dias_atraso = (cierre.fecha_completada - fecha_prom).days if cierre.fue_tarde else None
            fecha_completada = cierre.fecha_completada
        elif consumida >= cant and cant > 0:
            estado = "Completada"
            dias_atraso = None
            fecha_completada = ultima_f_prod
        elif fecha_prom < hoy_d:
            estado = "Atrasada"
            dias_atraso = (hoy_d - fecha_prom).days
            fecha_completada = None
        else:
            estado = "En plazo"
            dias_atraso = None
            fecha_completada = None

        result.append(OpTasaServicioOut(
            op_docto=op.docto,
            item=op.item,
            referencia=op.ext1,
            marca=op.marca,
            maquina_id=maq_id,
            maquina_nombre=maq.nombre if maq else None,
            fecha_prometida=fecha_prom,
            fecha_completada=fecha_completada,
            cantidad=cant,
            cant_consumida=consumida,
            pct_completado=pct,
            estado=estado,
            dias_atraso=dias_atraso,
        ))

    # OPs purgadas de SIESA de las que KOS conserva el cierre. Sin esto la tabla
    # aparecería vacía en meses ya purgados aunque el KPI cuente sus atrasos.
    for c in sorted(huerfanos, key=lambda x: x.fecha_prometida):
        maq_id = maq_por_op.get(c.op_docto)
        maq = maquinas.get(maq_id) if maq_id else None
        cant = c.cantidad or 0
        consumida = c.cant_consumida or 0
        result.append(OpTasaServicioOut(
            op_docto=c.op_docto,
            item=None,
            referencia=None,
            marca=None,
            maquina_id=maq_id,
            maquina_nombre=maq.nombre if maq else None,
            fecha_prometida=c.fecha_prometida,
            fecha_completada=c.fecha_completada,
            cantidad=cant,
            cant_consumida=consumida,
            pct_completado=round(min(consumida / cant * 100, 100), 1) if cant else 0.0,
            estado="Completada tarde" if c.fue_tarde else "A tiempo",
            dias_atraso=(c.fecha_completada - c.fecha_prometida).days if c.fue_tarde else None,
        ))

    return result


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
    es_tasa = kpi_norm == "tasa_servicio"

    if ytd:
        inicio = datetime(year, 1, 1, 0, 0, 0)
        fin = min(datetime(year, 12, 31, 23, 59, 59), hoy)
        mes_label = f"Acumulado {year}"
    else:
        # tasa_servicio usa el mes completo; los demás acotan a hoy
        inicio, fin = _bounds_mes(year, month, acotar_a_hoy=not es_tasa)
        mes_label = f"{_MESES_LARGO[month]} {year}"

    # Una carga para todo el período: semanas/meses, valor y Utilización salen de
    # filtrar sus hechos. La tabla por máquina no se filtra por máquina (para poder
    # comparar), así que con filtro de máquina necesita su propia carga.
    base_sel = base_todas = None
    if not es_tasa:
        base_sel = cargar_base(db, inicio, fin, maquina_id=maquina_id, maquina_ids=maquina_ids)
        base_todas = (
            base_sel if maquina_id is None
            else cargar_base(db, inicio, fin, maquina_ids=maquina_ids)
        )

    def _valor(desde: datetime, hasta: datetime) -> float:
        if es_tasa:
            return _tasa_servicio(db, desde, hasta, maquina_id, maquina_ids)
        return _valor_rango(kpi_norm, base_sel, desde, hasta)

    if ytd:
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
        for sem_ini, sem_fin, label in iter_semanas_mes(year, month):
            estado = _sem_estado(sem_ini, sem_fin)
            if es_tasa:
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

    utilizacion = teep = None
    semanas_prog = semanas_total = None
    desglose = None
    if es_tasa:
        valor_periodo = _tasa_servicio(db, inicio, fin, maquina_id, maquina_ids)
        por_maquina = _tasa_por_maquina(db, inicio, fin, maquina_ids)
    else:
        total = kpis_rango(base_sel, base_sel.inicio, base_sel.fin)
        valor_periodo = total.valor(kpi_norm)
        if kpi_norm == "oee":
            utilizacion, teep = total.utilizacion, total.teep
        if kpi_norm == "disponibilidad":
            desglose = _desglose_disponibilidad(db, total)
        semanas = {lunes_de(h.dia) for h in base_sel.hechos if h.horas_plantilla > 0}
        semanas_total = len(semanas)
        semanas_prog = len(semanas & base_sel.semanas_programadas)
        # Por máquina: no se filtra por maquina_id (para poder comparar todas), pero
        # sí por ruta — si el usuario acotó a una ruta, el listado debe acotarse igual.
        por_maquina = _por_maquina_desde_base(kpi_norm, base_todas)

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
        utilizacion=utilizacion,
        teep=teep,
        semanas_programadas=semanas_prog,
        semanas_periodo=semanas_total,
        desglose=desglose,
    )
