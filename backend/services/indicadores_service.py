"""
Cálculos centralizados de los indicadores de planta:
Tasa de Servicio, Disponibilidad, Rendimiento (clave histórica «eficiencia»),
Calidad, OEE, Utilización y TEEP.

Disponibilidad, Rendimiento, Calidad y OEE se calculan sobre los hechos de
`services.oee_base` — ver allí la regla de turnos, el día productivo
(06:00 → 06:00), el tiempo planificado y las fórmulas. Resumen:

    OEE = D × R × Q = unidades buenas ÷ (capacidad × horas planificadas)
    Rendimiento = producción ÷ (capacidad × horas de marcha)

El Rendimiento se mide sobre el tiempo de marcha (planificado − paradas). Antes se
medía sobre el tiempo planificado y el OEE cobraba cada parada dos veces.

Los cuatro indicadores usan el mismo universo: máquinas con capacidad configurada
y estado distinto de «no disponible».
"""
from __future__ import annotations

from datetime import datetime, timedelta, date
from calendar import monthrange
from typing import Optional, List, Tuple

from sqlalchemy import func
from sqlalchemy.orm import Session

from models.production import OpNumero, RegistroProduccion, Maquina
from schemas.production import (
    MaquinaAvailabilityOut, MaquinaEficienciaOut, MaquinaCalidadOut,
    MaquinaOEEOut,
)
from services.oee_base import (
    BaseOEE, KpiSet, cargar_base, celdas, kpis, kpis_por_maquina, tiene_base,
    ESTADO_CANCELADO, ESTADO_EN_PROCESO, ESTADO_SOLUCIONADO,  # noqa: F401  (re-export)
)


# ── helpers ─────────────────────────────────────────────────

def _base(
    db: Session,
    inicio: datetime,
    fin: datetime,
    maquina_id: Optional[int] = None,
    maquina_ids=None,
) -> BaseOEE:
    return cargar_base(db, inicio, fin, maquina_id=maquina_id, maquina_ids=maquina_ids)


def _agregados(base: BaseOEE) -> tuple[KpiSet, dict[int, KpiSet]]:
    cs = celdas(base, lambda _d: "T")
    return kpis(cs), kpis_por_maquina(cs)


def _nombre(base: BaseOEE, mid: int) -> Optional[str]:
    info = base.maquinas.get(mid)
    return info.nombre if info else None


# ── Disponibilidad ──────────────────────────────────────────

def filas_disponibilidad(base: BaseOEE, por_maq: dict[int, KpiSet]) -> list[MaquinaAvailabilityOut]:
    out = [
        MaquinaAvailabilityOut(
            maquina_id=mid,
            maquina_nombre=_nombre(base, mid),
            dias_trabajados=k.dias_con_registro,
            horas_disponibles=round(k.horas_planificadas, 1),
            horas_parada=round(k.horas_parada, 1),
            horas_sin_reporte=round(k.horas_sin_reporte, 1),
            horas_parada_mant=round(k.horas_parada_mant, 1),
            horas_parada_cambio=round(k.horas_parada_cambio, 1),
            horas_parada_otra=round(k.horas_parada_otra, 1),
            horas_mant_planificado=round(k.horas_mant_planificado, 1),
            disponibilidad_pct=k.disponibilidad,
            disponibilidad_mant_pct=(
                k.disponibilidad_mant if tiene_base(k, "disponibilidad_mant") else None
            ),
        )
        for mid, k in por_maq.items() if tiene_base(k, "disponibilidad")
    ]
    out.sort(key=lambda x: x.disponibilidad_pct)
    return out


def compute_disponibilidad(
    db: Session,
    inicio: datetime,
    fin: datetime,
    maquina_id: Optional[int] = None,
    maquina_ids=None,
) -> Tuple[float, List[MaquinaAvailabilityOut], float, float]:
    """
    Disponibilidad = (horas planificadas − horas de parada) ÷ horas planificadas.
    Por máquina en horas; el global se pondera por capacidad para que
    D × R × Q cuadre con el OEE de planta.

    Las horas de parada incluyen los tickets dentro de los turnos planificados y,
    en semanas programadas, los turnos programados sin reporte. El mantenimiento
    planificado no es parada: se descuenta del tiempo planificado.

    Devuelve (valor_global_pct, por_maquina, horas_planificadas, horas_parada).
    """
    base = _base(db, inicio, fin, maquina_id, maquina_ids)
    total, por_maq = _agregados(base)
    return (
        total.disponibilidad,
        filas_disponibilidad(base, por_maq),
        total.horas_planificadas,
        total.horas_parada,
    )


# ── Rendimiento (clave «eficiencia») ────────────────────────

def filas_rendimiento(base: BaseOEE, por_maq: dict[int, KpiSet]) -> list[MaquinaEficienciaOut]:
    out = []
    for mid, k in por_maq.items():
        if not tiene_base(k, "eficiencia"):
            continue
        info = base.maquinas[mid]
        out.append(MaquinaEficienciaOut(
            maquina_id=mid,
            maquina_nombre=info.nombre,
            dias_trabajados=k.dias_con_registro,
            horas_operativas=round(k.horas_planificadas, 1),
            horas_marcha=round(k.horas_marcha, 1),
            capacidad_hora=info.capacidad_hora,
            capacidad_nominal=info.capacidad_nominal,
            produccion_real=k.produccion_real,
            produccion_teorica=round(k.produccion_teorica_marcha, 1),
            eficiencia_pct=k.eficiencia,
        ))
    out.sort(key=lambda x: x.eficiencia_pct)
    return out


def compute_eficiencia(
    db: Session,
    inicio: datetime,
    fin: datetime,
    maquina_id: Optional[int] = None,
    maquina_ids=None,
) -> Tuple[float, List[MaquinaEficienciaOut], int, float]:
    """
    Rendimiento = producción real ÷ (capacidad_hora × horas de marcha).
    producción real = SUM(produccion + clase_b + desecho).
    horas de marcha = horas planificadas − horas de parada.

    Un valor > 100 % significa que la máquina produjo por encima de su estándar en
    el tiempo que figuraba en marcha: o la capacidad configurada es baja o los
    tickets duran más que la parada real. No se recorta para no esconderlo.

    Devuelve (valor_global_pct, por_maquina, produccion_real, produccion_teorica_marcha).
    """
    base = _base(db, inicio, fin, maquina_id, maquina_ids)
    total, por_maq = _agregados(base)
    return (
        total.eficiencia,
        filas_rendimiento(base, por_maq),
        total.produccion_real,
        total.produccion_teorica_marcha,
    )


# ── Calidad ─────────────────────────────────────────────────

def filas_calidad(base: BaseOEE, por_maq: dict[int, KpiSet]) -> list[MaquinaCalidadOut]:
    out = [
        MaquinaCalidadOut(
            maquina_id=mid,
            maquina_nombre=_nombre(base, mid),
            produccion_buena=k.buena,
            clase_b=k.clase_b,
            desecho=k.desecho_und,
            produccion_total=k.produccion_total,
            calidad_pct=k.calidad,
        )
        for mid, k in por_maq.items() if tiene_base(k, "calidad")
    ]
    out.sort(key=lambda x: x.calidad_pct)
    return out


def compute_calidad(
    db: Session,
    inicio: datetime,
    fin: datetime,
    maquina_id: Optional[int] = None,
    maquina_ids=None,
) -> Tuple[float, List[MaquinaCalidadOut], int, int]:
    """
    Calidad = SUM(produccion) ÷ SUM(produccion + clase_b + desecho).

    Todo se trata como unidades: el desecho se suma tal como se reporta (decisión
    2026-08: en planta no se reporta en una sola unidad de medida). Mismo universo
    que el OEE: sólo máquinas con capacidad configurada.

    Devuelve (valor_global_pct, por_maquina, buena_total, produccion_total).
    """
    base = _base(db, inicio, fin, maquina_id, maquina_ids)
    total, por_maq = _agregados(base)
    return total.calidad, filas_calidad(base, por_maq), total.buena, total.produccion_total


# ── OEE ─────────────────────────────────────────────────────

def compute_oee_completo(
    db: Session,
    inicio: datetime,
    fin: datetime,
    maquina_id: Optional[int] = None,
    maquina_ids=None,
) -> tuple[KpiSet, dict[int, KpiSet], BaseOEE]:
    """KpiSet de planta, KpiSet por máquina y la base, en una sola carga."""
    base = _base(db, inicio, fin, maquina_id, maquina_ids)
    total, por_maq = _agregados(base)
    return total, por_maq, base


def lista_oee(base: BaseOEE, por_maq: dict[int, KpiSet]) -> list[MaquinaOEEOut]:
    out = [
        MaquinaOEEOut(
            maquina_id=mid,
            maquina_nombre=_nombre(base, mid),
            disponibilidad_pct=k.disponibilidad,
            rendimiento_pct=k.eficiencia if tiene_base(k, "eficiencia") else None,
            calidad_pct=k.calidad if tiene_base(k, "calidad") else None,
            oee_pct=k.oee,
            utilizacion_pct=k.utilizacion if tiene_base(k, "utilizacion") else None,
            teep_pct=k.teep if tiene_base(k, "teep") else None,
        )
        for mid, k in por_maq.items() if tiene_base(k, "oee")
    ]
    out.sort(key=lambda x: x.oee_pct)
    return out


def compute_oee(
    db: Session,
    inicio: datetime,
    fin: datetime,
    maquina_id: Optional[int] = None,
    maquina_ids=None,
) -> Tuple[float, List[MaquinaOEEOut], float, float, float]:
    """
    OEE = Disponibilidad × Rendimiento × Calidad = buenas ÷ teórica planificada.

    Global y por máquina salen de la misma fórmula, en una sola carga de datos. Es
    el mismo número que exponen /api/production/equipment-oee, /api/analitica y
    Koski IA.

    Devuelve (oee_global_pct, por_maquina, disp_global, rend_global, cal_global).
    """
    total, por_maq, base = compute_oee_completo(db, inicio, fin, maquina_id, maquina_ids)
    return total.oee, lista_oee(base, por_maq), total.disponibilidad, total.eficiencia, total.calidad


# ── Tasa de Servicio ────────────────────────────────────────

def sync_completaciones(db: Session) -> None:
    """
    Detecta OPs (tipo 1430K.ex) que pasaron a completas (cant_consumida >= cantidad)
    del año en curso y no están en planeacion.op_cierre. Las inserta usando la fecha
    del último registro de producción como fecha_completada (más precisa que hoy).
    """
    from models.planning import OpCierre
    hoy = date.today()
    anio_inicio = date(hoy.year, 1, 1)

    registradas = db.query(OpCierre.op_docto).subquery()
    nuevas = (
        db.query(OpNumero)
        .filter(
            OpNumero.tipo_inv.like('%1430K.ex%'),
            OpNumero.f851_fecha_terminacion >= anio_inicio,
            OpNumero.cant_consumida >= OpNumero.cantidad,
            ~OpNumero.docto.in_(registradas),
        )
        .all()
    )
    if not nuevas:
        return

    # Fecha del último registro de producción por OP (más precisa que hoy)
    doctos_nuevos = [op.docto for op in nuevas]
    last_prod_rows = (
        db.query(RegistroProduccion.numero_op, func.max(RegistroProduccion.fecha))
        .filter(RegistroProduccion.numero_op.in_(doctos_nuevos))
        .group_by(RegistroProduccion.numero_op)
        .all()
    )
    last_prod_date: dict[int, date] = {}
    for num_op, max_fecha in last_prod_rows:
        if max_fecha is not None:
            d = max_fecha.date() if hasattr(max_fecha, 'date') else max_fecha
            last_prod_date[num_op] = d

    for op in nuevas:
        fp = op.f851_fecha_terminacion
        fecha_prom = fp.date() if hasattr(fp, 'date') else fp
        fecha_compl = last_prod_date.get(op.docto, hoy)
        db.add(OpCierre(
            op_docto=op.docto,
            fecha_prometida=fecha_prom,
            fecha_completada=fecha_compl,
            fue_tarde=fecha_compl > fecha_prom,
            cantidad=op.cantidad,
            cant_consumida=op.cant_consumida,
        ))
    db.commit()


def ops_del_periodo(db: Session, inicio_d: date, fin_d: date) -> tuple[list, list]:
    """
    Universo de OPs comprometidas en [inicio_d, fin_d], en dos partes:
    `(vivas, cierres_huerfanos)`.

    SIESA purga de `dbo.op_numeros` las OPs viejas: a día de hoy sólo quedan las
    de los últimos meses. `planeacion.op_cierre` es el libro que KOS lleva
    precisamente para que esas entregas no se evaporen, y conserva su fecha
    comprometida, su cantidad y si llegaron tarde.

    Contar el numerador desde el libro y el denominador sólo desde las OPs vivas
    es lo que hacía que meses ya purgados publicaran 100% de Tasa de Servicio
    teniendo decenas de entregas tarde — y que un mes a medio purgar diera un
    porcentaje negativo. El universo correcto es la unión de ambas fuentes.
    """
    from models.planning import OpCierre

    vivas = (
        db.query(OpNumero)
        .filter(
            OpNumero.tipo_inv.like('%1430K.ex%'),
            OpNumero.f851_fecha_terminacion >= inicio_d,
            OpNumero.f851_fecha_terminacion <= fin_d,
        )
        .all()
    )
    doctos_vivos = {op.docto for op in vivas}

    cierres = (
        db.query(OpCierre)
        .filter(
            OpCierre.fecha_prometida >= inicio_d,
            OpCierre.fecha_prometida <= fin_d,
        )
        .all()
    )
    huerfanos = [c for c in cierres if c.op_docto not in doctos_vivos]
    return vivas, huerfanos


def compute_tasa_servicio(
    db: Session,
    inicio: datetime,
    fin: datetime,
    maquina_id: Optional[int] = None,
    maquina_ids=None,
) -> Tuple[float, int, int]:
    """
    Tasa de Servicio = (1 - atrasadas / total) × 100.

    Total     = OPs vivas comprometidas en el período ∪ cierres registrados por
                KOS cuya OP ya no existe en SIESA (ver `ops_del_periodo`).
    Atrasadas = incompletas vencidas + completadas tarde (planeacion.op_cierre).

    Con filtro de máquina la atribución se hace con `resolver_maquina_por_op` —
    la MISMA que usa `compute_tasa_servicio_por_maquina`, para que el KPI no
    cambie según por dónde se entre. (Antes el filtro por máquina se hacía con un
    JOIN contra `asignaciones`, que atribuía distinto y además duplicaba las OPs
    con más de una asignación.)
    """
    from models.planning import OpCierre
    hoy = datetime.now().date()
    inicio_d = inicio.date() if isinstance(inicio, datetime) else inicio
    fin_d = fin.date() if isinstance(fin, datetime) else fin

    vivas, huerfanos = ops_del_periodo(db, inicio_d, fin_d)
    if not vivas and not huerfanos:
        return 100.0, 0, 0

    filtrado = maquina_id is not None or maquina_ids is not None
    permitidas = (
        ({maquina_id} if maquina_id is not None else set(maquina_ids or []))
        if filtrado else None
    )
    maq_por_op = (
        resolver_maquina_por_op(db, vivas, [c.op_docto for c in huerfanos])
        if filtrado else {}
    )

    doctos = [op.docto for op in vivas]
    tarde_doctos = {
        c.op_docto
        for c in db.query(OpCierre).filter(
            OpCierre.op_docto.in_(doctos),
            OpCierre.fecha_prometida >= inicio_d,
            OpCierre.fecha_prometida <= fin_d,
            OpCierre.fue_tarde == True,  # noqa: E712
        ).all()
    } if doctos else set()

    total = 0
    atrasadas = 0

    for op in vivas:
        if permitidas is not None and (maq_por_op.get(op.docto, 0) or 0) not in permitidas:
            continue
        total += 1
        fp = op.f851_fecha_terminacion
        fecha_prom = fp.date() if hasattr(fp, "date") else fp
        incompleta_vencida = (
            fecha_prom is not None
            and fecha_prom < hoy
            and (op.cant_consumida or 0) < (op.cantidad or 0)
        )
        if incompleta_vencida or op.docto in tarde_doctos:
            atrasadas += 1

    for c in huerfanos:
        if permitidas is not None and (maq_por_op.get(c.op_docto, 0) or 0) not in permitidas:
            continue
        total += 1
        if c.fue_tarde:
            atrasadas += 1

    tasa = round((1 - atrasadas / total) * 100, 1) if total > 0 else 100.0
    return tasa, total, atrasadas


# ── Resolución de máquina por OP (ruta como base, producción real prevalece) ──

def _maquina_id_por_ruta(db: Session) -> dict[str, tuple[int, str]]:
    """
    nombre_ruta.strip() -> (maquina_id, maquina_nombre).
    Una máquina representativa por ruta: se prefiere estado disponible y,
    a igualdad, el de menor Id.
    """
    from models.planning import RutaSiesa
    from models.maintenance import EstadoMaquina

    rutas = {r.id: r.nombre_ruta for r in db.query(RutaSiesa).all()}
    estados = {
        e.Id: (e.estado_descripcion or "").strip().lower()
        for e in db.query(EstadoMaquina).all()
    }
    maquinas = db.query(Maquina).filter(Maquina.rutas_siesa_id.isnot(None)).all()
    # Orden: disponibles primero, luego menor Id → la "primera" por ruta es la elegida.
    maquinas.sort(key=lambda m: (estados.get(m.estado, "") == "no disponible", m.Id))

    out: dict[str, tuple[int, str]] = {}
    for m in maquinas:
        nombre_ruta = rutas.get(m.rutas_siesa_id)
        if not nombre_ruta:
            continue
        key = nombre_ruta.strip()
        if key and key not in out:
            out[key] = (m.Id, m.nombre)
    return out


def resolver_maquina_por_op(
    db: Session, ops: list, doctos_extra: Optional[list[int]] = None
) -> dict[int, int]:
    """
    op_docto -> maquina_id.
    Base: máquina de la ruta del OP
    (OpNumero.ruta_op -> RutaSiesa.nombre_ruta -> Maquina.rutas_siesa_id).
    La máquina con mayor producción real registrada prevalece sobre la base de ruta.

    `doctos_extra` son OPs que ya no existen en dbo.op_numeros (SIESA las purga)
    pero de las que KOS conserva el cierre. Sin fila de OP no hay ruta, así que
    se resuelven sólo por producción registrada.
    """
    ruta_map = _maquina_id_por_ruta(db)

    res: dict[int, int] = {}
    for op in ops:
        hit = ruta_map.get((op.ruta_op or "").strip())
        if hit:
            res[op.docto] = hit[0]

    doctos = [op.docto for op in ops] + list(doctos_extra or [])
    if doctos:
        prod_rows = (
            db.query(
                RegistroProduccion.numero_op,
                RegistroProduccion.maquina,
                func.sum(RegistroProduccion.produccion).label("total_prod"),
            )
            .filter(RegistroProduccion.numero_op.in_(doctos))
            .group_by(RegistroProduccion.numero_op, RegistroProduccion.maquina)
            .all()
        )
        best: dict[int, tuple[int, int]] = {}   # op_docto -> (maquina_id, max_prod)
        for num_op, maq_id, total_prod in prod_rows:
            tp = int(total_prod or 0)
            if num_op not in best or tp > best[num_op][1]:
                best[num_op] = (maq_id, tp)
        for num_op, (maq_id, _) in best.items():
            res[num_op] = maq_id

    return res


# ── Tasa de Servicio por máquina (resuelta por ruta, sin N+1) ──

def compute_tasa_servicio_por_maquina(
    db: Session,
    inicio: datetime,
    fin: datetime,
) -> list[dict]:
    """
    Devuelve lista [{maquina_id, total, atrasadas}] agrupada por máquina,
    resolviendo la máquina de cada OP por su ruta (la producción real prevalece).
    Las OPs sin máquina resoluble se agrupan en maquina_id = 0 ("Sin asignar").
    Cada OP cuenta para exactamente una máquina, así que la suma por máquina
    cuadra con el total mensual.
    Atrasadas = incompletas vencidas + completadas tarde (planeacion.op_cierre).

    El universo incluye los cierres huérfanos (OPs purgadas de SIESA) — ver
    `ops_del_periodo`.
    """
    from models.planning import OpCierre

    hoy = datetime.now().date()
    inicio_d = inicio.date() if isinstance(inicio, datetime) else inicio
    fin_d = fin.date() if isinstance(fin, datetime) else fin

    ops, huerfanos = ops_del_periodo(db, inicio_d, fin_d)
    if not ops and not huerfanos:
        return []

    maq_por_op = resolver_maquina_por_op(db, ops, [c.op_docto for c in huerfanos])

    doctos = [op.docto for op in ops]
    tarde_doctos = {
        c.op_docto
        for c in db.query(OpCierre).filter(
            OpCierre.op_docto.in_(doctos),
            OpCierre.fecha_prometida >= inicio_d,
            OpCierre.fecha_prometida <= fin_d,
            OpCierre.fue_tarde == True,  # noqa: E712
        ).all()
    } if doctos else set()

    agg: dict[int, dict] = {}   # maquina_id (0 = sin asignar) -> {total, atrasadas}
    for op in ops:
        mid = maq_por_op.get(op.docto, 0) or 0
        bucket = agg.setdefault(mid, {"total": 0, "atrasadas": 0})
        bucket["total"] += 1

        fp = op.f851_fecha_terminacion
        fecha_prom = fp.date() if hasattr(fp, "date") else fp
        incompleta_vencida = (
            fecha_prom is not None
            and fecha_prom < hoy
            and (op.cant_consumida or 0) < (op.cantidad or 0)
        )
        if incompleta_vencida or op.docto in tarde_doctos:
            bucket["atrasadas"] += 1

    for c in huerfanos:
        mid = maq_por_op.get(c.op_docto, 0) or 0
        bucket = agg.setdefault(mid, {"total": 0, "atrasadas": 0})
        bucket["total"] += 1
        if c.fue_tarde:
            bucket["atrasadas"] += 1

    return [
        {"maquina_id": mid, "total": v["total"], "atrasadas": v["atrasadas"]}
        for mid, v in agg.items()
        if v["total"] > 0
    ]


# ── Iteración por semana del mes ────────────────────────────

def iter_semanas_mes(year: int, month: int) -> list[tuple[datetime, datetime, str]]:
    """
    Devuelve tuplas (inicio_lunes, fin_viernes, label) que cubren el mes en
    semanas L-V. Las semanas que se solapan parcialmente con el mes se
    recortan al inicio/fin del mes.
    """
    primer_dia = date(year, month, 1)
    ultimo_dia = date(year, month, monthrange(year, month)[1])

    # Lunes de la semana del primer día
    lunes = primer_dia - timedelta(days=primer_dia.weekday())

    out: list[tuple[datetime, datetime, str]] = []
    while lunes <= ultimo_dia:
        viernes = lunes + timedelta(days=4)
        ini = max(lunes, primer_dia)
        fin = min(viernes, ultimo_dia)
        ini_dt = datetime(ini.year, ini.month, ini.day, 0, 0, 0)
        fin_dt = datetime(fin.year, fin.month, fin.day, 23, 59, 59)
        # Etiqueta tipo "Sem 21 (18-22 May)"
        sem_num = lunes.isocalendar()[1]
        meses_corto = ["", "Ene", "Feb", "Mar", "Abr", "May", "Jun",
                       "Jul", "Ago", "Sep", "Oct", "Nov", "Dic"]
        label = f"Sem {sem_num} ({ini.day:02d}-{fin.day:02d} {meses_corto[ini.month]})"
        out.append((ini_dt, fin_dt, label))
        lunes = lunes + timedelta(days=7)
    return out
