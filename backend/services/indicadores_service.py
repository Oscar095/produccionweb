"""
Cálculos centralizados de los indicadores de planta:
OTIF por OPK (antes Tasa de Servicio), Disponibilidad, Eficiencia, Calidad y OEE (compuesto = D×R×Q).

Cada función recibe (db, inicio, fin, maquina_id=None) y devuelve el valor
global del período además del desglose por máquina.

Regla horaria de planta — Eficiencia y Disponibilidad comparten la MISMA base
por máquina (vía _actividad_por_maquina): SOLO los días que la máquina trabajó
según dbo.registro_produccion. Horas operativas de cada día trabajado:
  Lun     → HORAS_LUNES (18 h, producción arranca 06:00)
  Mar-Vie → 24 h/día
  Sáb     → HORAS_SABADO (8 h)
  Dom     → HORAS_DOMINGO_SI_TRABAJA (8 h) SOLO si la máquina registró producción

Las paradas de mantenimiento de Disponibilidad se acotan a esos días trabajados
(_horas_parada_en_dias). working_hours.operative_hours_between sigue en uso para
los cálculos de Gantt/planeación (L-V 24h). No se modifica.
"""
from __future__ import annotations

from calendar import monthrange
from dataclasses import dataclass
from datetime import datetime, timedelta, date
from typing import Optional, List, Tuple

from sqlalchemy import func, cast, String
from sqlalchemy.orm import Session
from sqlalchemy import Date as SADate

from models.production import OpNumero, RegistroProduccion, Maquina
from models.maintenance import SolicitudMantenimiento
from schemas.production import (
    MaquinaAvailabilityOut, MaquinaEficienciaOut, MaquinaCalidadOut,
    MaquinaOEEOut,
)
from services.working_hours import operative_hours_between

# Horario oficial de planta
HORA_INICIO_LUNES: int = 6        # producción arranca a las 06:00 los lunes
HORAS_LUNES: float = 24.0 - HORA_INICIO_LUNES   # = 18h
HORAS_SABADO: float = 8.0
HORAS_DOMINGO_SI_TRABAJA: float = 8.0

# Estados de dbo.solicitudes_mantenimiento (dbo.estados_solicitudes_mantenimiento)
ESTADO_EN_PROCESO: int = 1
ESTADO_SOLUCIONADO: int = 2
ESTADO_CANCELADO: int = 3


def _horas_operativas_dia(d: date, tuvo_registros: bool) -> float:
    """Lunes → 18h (06:00-24:00), Mar-Vie → 24h, Sáb → 8h, Dom → 8h si trabajó."""
    wd = d.weekday()
    if wd == 0:
        return HORAS_LUNES
    if wd <= 4:
        return 24.0
    if wd == 5:
        return HORAS_SABADO
    return HORAS_DOMINGO_SI_TRABAJA if tuvo_registros else 0.0


# ── helpers internos ────────────────────────────────────────

def _horas_parada_en_dias(
    fecha_ini: datetime, cierre: datetime, dias_validos: set[date]
) -> float:
    """
    Horas L-V de [fecha_ini, cierre) que caen en días presentes en `dias_validos`.
    Variante de operative_hours_between que además exige que la máquina haya
    trabajado ese día (día con registro de producción), para no descontar paradas
    de días que no entran en la base de disponibilidad.
    """
    if cierre <= fecha_ini:
        return 0.0
    total = 0.0
    cursor = fecha_ini
    while cursor < cierre:
        end_of_day = (cursor + timedelta(days=1)).replace(
            hour=0, minute=0, second=0, microsecond=0
        )
        chunk_end = min(cierre, end_of_day)
        d = cursor.date()
        if d.weekday() <= 4 and d in dias_validos:   # L-V y la máquina trabajó ese día
            total += (chunk_end - cursor).total_seconds() / 3600.0
        cursor = chunk_end
    return total


def _fin_del_dia(dt: datetime) -> datetime:
    """00:00 del día siguiente (fin exclusivo del día calendario de `dt`)."""
    return (dt + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)


def _filtrar_maquina(q, columna, maquina_id: Optional[int], maquina_ids=None):
    """
    Aplica el filtro de máquina a una query. `maquina_id` filtra una sola máquina;
    `maquina_ids` un conjunto (lo usa el filtro por ruta, que puede abarcar varias).
    Un conjunto vacío no debe devolver "todo", sino nada.
    """
    if maquina_id is not None:
        return q.filter(columna == maquina_id)
    if maquina_ids is not None:
        return q.filter(columna.in_(list(maquina_ids) or [-1]))
    return q


def _horas_parada_por_maquina(
    db: Session,
    inicio: datetime,
    fin: datetime,
    maquina_id: Optional[int] = None,
    dias_validos: Optional[dict[int, set[date]]] = None,
    maquina_ids=None,
) -> dict[int, float]:
    """
    Horas hábiles (L-V) de parada por máquina dentro de [inicio, fin]. Cuenta
    sólo tickets cuyo inicio cae en el período (regla D; se descartan los arrastrados).

    Cierre por ticket (evita que datos incompletos de AppSheet inflen la parada):
      - Cancelado (estado 3): se descarta — no es una parada real.
      - fecha_solucion presente: se usa (acotada a `fin`).
      - Sin fecha_solucion + En proceso (estado 1): sigue abierto → se cuenta hasta `fin`.
      - Sin fecha_solucion + cerrado sin fecha (Solucionado u otro): se cierra al FIN
        DEL DÍA de inicio, no se estira hasta fin de mes.

    Si se pasa `dias_validos` (fechas trabajadas por máquina), las paradas se
    acotan a esos días — así numerador y denominador de disponibilidad comparten
    la misma base de días.
    """
    q = db.query(
        SolicitudMantenimiento.row_maquina,
        SolicitudMantenimiento.fecha,
        SolicitudMantenimiento.fecha_solucion,
        SolicitudMantenimiento.row_estado,
    ).filter(
        SolicitudMantenimiento.fecha >= inicio,
        SolicitudMantenimiento.fecha <= fin,
    )
    q = _filtrar_maquina(q, SolicitudMantenimiento.row_maquina, maquina_id, maquina_ids)

    out: dict[int, float] = {}
    for row_maquina, fecha_ini, fecha_fin, row_estado in q.all():
        if row_maquina is None or fecha_ini is None:
            continue
        if row_estado == ESTADO_CANCELADO:
            continue
        if fecha_fin is not None:
            cierre = min(fecha_fin, fin)
        elif row_estado == ESTADO_EN_PROCESO:
            cierre = fin                                    # genuinamente abierto
        else:
            cierre = min(_fin_del_dia(fecha_ini), fin)      # cerrado sin fecha → fin del día
        if cierre <= fecha_ini:
            continue
        if dias_validos is not None:
            horas = _horas_parada_en_dias(
                fecha_ini, cierre, dias_validos.get(row_maquina, set())
            )
        else:
            horas = operative_hours_between(fecha_ini, cierre)
        out[row_maquina] = out.get(row_maquina, 0.0) + horas
    return out


def _actividad_por_maquina(
    db: Session,
    inicio: datetime,
    fin: datetime,
    maquina_id: Optional[int] = None,
    maquina_ids=None,
) -> dict[int, tuple[int, float, set[date]]]:
    """
    Por cada máquina con registros en el período devuelve
    (días, horas_operativas, fechas_trabajadas).
    Días: conteo de días-calendario distintos con producción (incluye S/D si trabajó).
    Horas: suma aplicando _horas_operativas_dia — L-V 24h, Sáb 8h, Dom 8h si trabajó.
    Fechas: conjunto de días-calendario con producción (base común para Eficiencia y
    Disponibilidad, y para acotar las paradas a los días que la máquina trabajó).
    """
    q = db.query(
        RegistroProduccion.maquina,
        cast(RegistroProduccion.fecha, SADate).label("fecha_dia"),
    ).filter(
        RegistroProduccion.fecha >= inicio,
        RegistroProduccion.fecha <= fin,
    )
    q = _filtrar_maquina(q, RegistroProduccion.maquina, maquina_id, maquina_ids)

    horas: dict[int, float] = {}
    fechas: dict[int, set[date]] = {}
    for mid, fecha_dia in q.distinct().all():
        if mid is None or fecha_dia is None:
            continue
        d = fecha_dia if isinstance(fecha_dia, date) else fecha_dia.date()
        fechas.setdefault(mid, set()).add(d)
        horas[mid] = horas.get(mid, 0.0) + _horas_operativas_dia(d, True)

    return {mid: (len(fechas[mid]), horas[mid], fechas[mid]) for mid in fechas}


def _nombres_maquinas(db: Session, ids: list[int]) -> dict[int, str]:
    if not ids:
        return {}
    return {
        m.Id: m.nombre
        for m in db.query(Maquina.Id, Maquina.nombre).filter(Maquina.Id.in_(ids)).all()
    }


def _maquinas_universo(
    db: Session,
    inicio: datetime,
    fin: datetime,
    maquina_id: Optional[int] = None,
    maquina_ids=None,
) -> list[Maquina]:
    """
    Universo de máquinas a evaluar: las que tuvieron actividad (registros de
    producción o tickets de mantenimiento) dentro de [inicio, fin]. Esto evita
    que máquinas inactivas/obsoletas inflen el global con 100% disp. + 0% efic.
    Si se pasa maquina_id, devuelve esa máquina sin importar actividad.
    """
    if maquina_id is not None:
        return db.query(Maquina).filter(Maquina.Id == maquina_id).all()

    q_prod = db.query(RegistroProduccion.maquina).filter(
        RegistroProduccion.fecha >= inicio, RegistroProduccion.fecha <= fin
    )
    q_par = db.query(SolicitudMantenimiento.row_maquina).filter(
        SolicitudMantenimiento.fecha >= inicio, SolicitudMantenimiento.fecha <= fin
    )
    q_prod = _filtrar_maquina(q_prod, RegistroProduccion.maquina, None, maquina_ids)
    q_par = _filtrar_maquina(q_par, SolicitudMantenimiento.row_maquina, None, maquina_ids)

    ids_prod = {mid for (mid,) in q_prod.distinct().all() if mid is not None}
    ids_paradas = {mid for (mid,) in q_par.distinct().all() if mid is not None}
    ids = ids_prod | ids_paradas
    if not ids:
        return []
    from models.maintenance import EstadoMaquina
    return (
        db.query(Maquina)
        .join(EstadoMaquina, EstadoMaquina.Id == Maquina.estado)
        .filter(
            Maquina.Id.in_(ids),
            func.lower(cast(EstadoMaquina.estado_descripcion, String(200))) != 'no disponible',
        )
        .all()
    )


# ── Disponibilidad ──────────────────────────────────────────

def compute_disponibilidad(
    db: Session,
    inicio: datetime,
    fin: datetime,
    maquina_id: Optional[int] = None,
    maquina_ids=None,
) -> Tuple[float, List[MaquinaAvailabilityOut], float, float]:
    """
    Disponibilidad = (horas_operativas − horas_parada) / horas_operativas, por máquina.

    Base = SOLO los días que la máquina trabajó según el reporte de producción
    (la MISMA base que Eficiencia, vía _actividad_por_maquina): L-V 18/24h, Sáb 8h,
    Dom 8h si trabajó. Las paradas de mantenimiento se acotan a esos mismos días, de
    modo que numerador y denominador comparten la base de días.

    Una máquina sin producción en el período no tiene base y se omite (queda alineada
    con el universo de Eficiencia/Calidad). Limitación: un paro en un día con 0
    producción no se refleja aquí — para esos outages de día completo el instrumento
    es el Pareto de paradas, no este KPI.

    Devuelve (valor_global_pct, por_maquina, horas_disp_total, horas_parada_total).
    """
    actividad = _actividad_por_maquina(db, inicio, fin, maquina_id, maquina_ids)
    dias_validos = {mid: info[2] for mid, info in actividad.items()}
    paradas = _horas_parada_por_maquina(db, inicio, fin, maquina_id, dias_validos, maquina_ids)
    maquinas = _maquinas_universo(db, inicio, fin, maquina_id, maquina_ids)

    por_maquina: list[MaquinaAvailabilityOut] = []
    horas_disp_total = 0.0
    horas_parada_total = 0.0

    for m in maquinas:
        info = actividad.get(m.Id)
        if not info:
            continue
        dias_m, horas_op, _ = info
        if horas_op <= 0:
            continue
        horas_parada = min(paradas.get(m.Id, 0.0), horas_op)
        disp_pct = round(max(0.0, (horas_op - horas_parada) / horas_op) * 100, 1)
        por_maquina.append(MaquinaAvailabilityOut(
            maquina_id=m.Id,
            maquina_nombre=m.nombre,
            dias_trabajados=dias_m,
            horas_disponibles=round(horas_op, 1),
            horas_parada=round(horas_parada, 1),
            disponibilidad_pct=disp_pct,
        ))
        horas_disp_total += horas_op
        horas_parada_total += horas_parada

    por_maquina.sort(key=lambda x: x.disponibilidad_pct)
    valor_global = (
        round((horas_disp_total - horas_parada_total) / horas_disp_total * 100, 1)
        if horas_disp_total > 0 else 0.0
    )
    return valor_global, por_maquina, horas_disp_total, horas_parada_total


# ── Eficiencia (Rendimiento) ────────────────────────────────

def compute_eficiencia(
    db: Session,
    inicio: datetime,
    fin: datetime,
    maquina_id: Optional[int] = None,
    maquina_ids=None,
) -> Tuple[float, List[MaquinaEficienciaOut], int, float]:
    """
    Eficiencia = producción real / producción teórica.
    producción real    = SUM(produccion + clase_b + desecho)
    producción teórica = capacidad_hora × horas_operativas

    horas_operativas: L-V → 24h, Sáb → 8h, Dom → 8h si registró producción.
    Base = solo días con registros (no penaliza máquinas inactivas parte del mes).
    Paradas NO se descuentan (ya afectan Disponibilidad en el OEE).
    Máquinas con calcula_capacidad=False se excluyen.
    """
    actividad = _actividad_por_maquina(db, inicio, fin, maquina_id, maquina_ids)
    maquinas = _maquinas_universo(db, inicio, fin, maquina_id, maquina_ids)

    q = db.query(
        RegistroProduccion.maquina,
        func.sum(
            func.coalesce(RegistroProduccion.produccion, 0)
            + func.coalesce(RegistroProduccion.clase_b, 0)
            + func.coalesce(RegistroProduccion.desecho, 0)
        ),
    ).filter(RegistroProduccion.fecha >= inicio, RegistroProduccion.fecha <= fin)
    q = _filtrar_maquina(q, RegistroProduccion.maquina, maquina_id, maquina_ids)
    prod_por_maquina = dict(q.group_by(RegistroProduccion.maquina).all())

    por_maquina: list[MaquinaEficienciaOut] = []
    produccion_real_total = 0
    produccion_teorica_total = 0.0

    for m in maquinas:
        if not bool(getattr(m, "calcula_capacidad", True)):
            continue
        cap = m.capacidad_hora or 0
        if cap <= 0:
            continue
        info = actividad.get(m.Id)
        if not info:
            continue
        dias_m, horas_operativas, _ = info
        if horas_operativas <= 0:
            continue
        prod_teorica = cap * horas_operativas
        prod_real = int(prod_por_maquina.get(m.Id, 0) or 0)
        ef_pct = round(prod_real / prod_teorica * 100, 1) if prod_teorica > 0 else 0.0
        por_maquina.append(MaquinaEficienciaOut(
            maquina_id=m.Id,
            maquina_nombre=m.nombre,
            dias_trabajados=dias_m,
            horas_operativas=round(horas_operativas, 1),
            capacidad_hora=cap,
            produccion_real=prod_real,
            produccion_teorica=round(prod_teorica, 1),
            eficiencia_pct=ef_pct,
        ))
        produccion_real_total += prod_real
        produccion_teorica_total += prod_teorica

    por_maquina.sort(key=lambda x: x.eficiencia_pct)
    valor_global = (
        round(produccion_real_total / produccion_teorica_total * 100, 1)
        if produccion_teorica_total > 0 else 0.0
    )
    return valor_global, por_maquina, produccion_real_total, produccion_teorica_total


# ── Calidad ─────────────────────────────────────────────────

def compute_calidad(
    db: Session,
    inicio: datetime,
    fin: datetime,
    maquina_id: Optional[int] = None,
    maquina_ids=None,
) -> Tuple[float, List[MaquinaCalidadOut], int, int]:
    """
    Calidad = SUM(produccion) / SUM(produccion + clase_b + desecho).

    TODO SE TRATA COMO UNIDADES. Hasta 2026-08 el desecho se asumía en Kg y se
    convertía a unidades multiplicando por 125 (1 und ≈ 8 gr), lo que hundía el
    indicador muy por debajo de la realidad porque en la práctica las operarias
    no reportan en una sola unidad de medida. Mientras no se estandarice el
    reporte en planta, `desecho` se suma crudo igual que `produccion` y
    `clase_b`.

    Efecto lateral bueno: Eficiencia ya sumaba el desecho crudo, así que ahora
    los dos indicadores comparten por fin la misma convención.
    """
    q = db.query(
        RegistroProduccion.maquina,
        func.sum(func.coalesce(RegistroProduccion.produccion, 0)),
        func.sum(func.coalesce(RegistroProduccion.clase_b, 0)),
        func.sum(func.coalesce(RegistroProduccion.desecho, 0)),
    ).filter(RegistroProduccion.fecha >= inicio, RegistroProduccion.fecha <= fin)
    q = _filtrar_maquina(q, RegistroProduccion.maquina, maquina_id, maquina_ids)
    rows = q.group_by(RegistroProduccion.maquina).all()

    ids = [r[0] for r in rows if r[0] is not None]
    nombres = _nombres_maquinas(db, ids)

    # Exclude "No Disponible" machines
    disponibles: set[int] = set(ids)
    if ids:
        from models.maintenance import EstadoMaquina
        disponibles = {
            row[0] for row in (
                db.query(Maquina.Id)
                .join(EstadoMaquina, EstadoMaquina.Id == Maquina.estado)
                .filter(
                    Maquina.Id.in_(ids),
                    func.lower(cast(EstadoMaquina.estado_descripcion, String(200))) != 'no disponible',
                )
                .all()
            )
        }

    por_maquina: list[MaquinaCalidadOut] = []
    buena_total = 0
    produccion_total = 0
    for mid, buena, clase_b, desecho in rows:
        if mid is None:
            continue
        if mid not in disponibles:
            continue
        buena = int(buena or 0)
        clase_b = int(clase_b or 0)
        # Sin conversión: el desecho se cuenta en unidades, igual que el resto.
        desecho_und = int(desecho or 0)
        total = buena + clase_b + desecho_und
        if total <= 0:
            continue
        calidad_pct = round(buena / total * 100, 1)
        por_maquina.append(MaquinaCalidadOut(
            maquina_id=mid,
            maquina_nombre=nombres.get(mid),
            produccion_buena=buena,
            clase_b=clase_b,
            desecho=desecho_und,
            produccion_total=total,
            calidad_pct=calidad_pct,
        ))
        buena_total += buena
        produccion_total += total

    por_maquina.sort(key=lambda x: x.calidad_pct)
    valor_global = (
        round(buena_total / produccion_total * 100, 1)
        if produccion_total > 0 else 0.0
    )
    return valor_global, por_maquina, buena_total, produccion_total


# ── OEE (Disponibilidad × Rendimiento × Calidad) ────────────

def compute_oee(
    db: Session,
    inicio: datetime,
    fin: datetime,
    maquina_id: Optional[int] = None,
    maquina_ids=None,
) -> Tuple[float, List[MaquinaOEEOut], float, float, float]:
    """
    OEE = Disponibilidad × Rendimiento (Eficiencia) × Calidad.

    - Global del período = producto de los tres globales de planta. Es idéntico al
      que expone /api/production/equipment-oee (Dashboard), para no tener dos números
      de OEE distintos en el sistema.
    - Por máquina = producto de los tres pilares, SOLO para máquinas presentes en los
      tres (intersección). Una máquina sin base en cualquiera de los pilares
      (sin producción, sin capacidad, "No Disponible") se omite del OEE por máquina.

    Devuelve (oee_global_pct, por_maquina, disp_global, rend_global, cal_global).
    """
    d_glob, d_list, _, _ = compute_disponibilidad(db, inicio, fin, maquina_id, maquina_ids)
    r_glob, r_list, _, _ = compute_eficiencia(db, inicio, fin, maquina_id, maquina_ids)
    q_glob, q_list, _, _ = compute_calidad(db, inicio, fin, maquina_id, maquina_ids)

    valor_global = round((d_glob / 100.0) * (r_glob / 100.0) * (q_glob / 100.0) * 100, 1)

    d_map = {m.maquina_id: m for m in d_list}
    r_map = {m.maquina_id: m for m in r_list}
    q_map = {m.maquina_id: m for m in q_list}
    comunes = set(d_map) & set(r_map) & set(q_map)

    por_maquina: list[MaquinaOEEOut] = []
    for mid in comunes:
        d = d_map[mid].disponibilidad_pct
        r = r_map[mid].eficiencia_pct
        q = q_map[mid].calidad_pct
        oee_pct = round((d / 100.0) * (r / 100.0) * (q / 100.0) * 100, 1)
        por_maquina.append(MaquinaOEEOut(
            maquina_id=mid,
            maquina_nombre=d_map[mid].maquina_nombre,
            disponibilidad_pct=d,
            rendimiento_pct=r,
            calidad_pct=q,
            oee_pct=oee_pct,
        ))

    por_maquina.sort(key=lambda x: x.oee_pct)
    return valor_global, por_maquina, d_glob, r_glob, q_glob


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


# ── OTIF por OPK (antes "Tasa de Servicio") ─────────────────
#
# Universo: OPs con renglón de producto terminado (tipo_inv IN1430K) y pedido PK
# asociado (`pedidos` contiene "PK"), cuya fecha comprometida
# (f851_fecha_terminacion del renglón PT) cae en el período. Los semiprocesos
# (IN1410K) y las OPs para inventario (sin PK) no cuentan.
#
#   In Full = entregado en Siesa (cant_consumida) >= UMBRAL_OTIF × cantidad
#   On Time = el día en que llegó a ese 90 % <= fecha comprometida
#   OTIF    = OPs a tiempo y completas / OPs evaluadas × 100
#
# Día en que llegó al 90 %, de la fuente más precisa a la menos:
#   1. registros de producción en máquinas de producto terminado (formación):
#      el registro con el que la producción acumulada alcanza el 90 %;
#   2. fecha_cumplida de Siesa (suele caer 0-1 días después del cruce);
#   3. último registro de producción en formación (los registros no suman el 90 %);
#   4. planeacion.op_cierre (libro de KOS: día en que vio la OP al 100 %).
#
# Estados — los cuatro primeros entran al denominador, los demás no:
#   A tiempo   llegó al 90 % a más tardar la fecha comprometida      → cumple
#   Tarde      llegó al 90 % después de la fecha comprometida        → no cumple
#   Incompleta cerrada en Siesa con entrega parcial (< 90 %)         → no cumple
#   Atrasada   abierta, vencida y por debajo del 90 %                → no cumple
#   En plazo   abierta, sin vencer y por debajo del 90 % (aún no se evalúa)
#   Anulada    cerrada en Siesa sin ninguna entrega (pedido cancelado o anulada)
#   Sin fecha  llegó al 90 % pero no hay fecha para saber si fue a tiempo

UMBRAL_OTIF: float = 0.90

OTIF_A_TIEMPO = "A tiempo"
OTIF_TARDE = "Tarde"
OTIF_INCOMPLETA = "Incompleta"
OTIF_ATRASADA = "Atrasada"
OTIF_EN_PLAZO = "En plazo"
OTIF_ANULADA = "Anulada"
OTIF_SIN_FECHA = "Sin fecha"
OTIF_EVALUADOS = {OTIF_A_TIEMPO, OTIF_TARDE, OTIF_INCOMPLETA, OTIF_ATRASADA}


@dataclass
class OpOtif:
    docto: int
    fecha_prometida: date
    cantidad: int
    entregado: int
    abierta: bool
    estado: str = OTIF_EN_PLAZO
    fecha_creada: Optional[date] = None          # Fecha_docto de la OP en Siesa
    fecha_cumplimiento: Optional[date] = None    # día en que llegó al 90 %
    fuente_fecha: Optional[str] = None           # registros | siesa | ultimo_registro | kos
    dias_atraso: Optional[int] = None
    maquina_id: int = 0                          # 0 = sin máquina de formación
    item: Optional[str] = None
    marca: Optional[str] = None
    referencia: Optional[str] = None
    pedidos: Optional[str] = None
    clientes: Optional[str] = None

    @property
    def cuenta(self) -> bool:
        """Entra en el denominador del OTIF."""
        return self.estado in OTIF_EVALUADOS

    @property
    def cumple(self) -> bool:
        return self.estado == OTIF_A_TIEMPO

    @property
    def pct(self) -> float:
        return round(min(self.entregado / self.cantidad * 100, 100.0), 1) if self.cantidad else 0.0


def _como_fecha(v) -> Optional[date]:
    if v is None:
        return None
    return v.date() if isinstance(v, datetime) else v


def _registros_formacion(db: Session, doctos: list[int]) -> dict[int, list[tuple[datetime, int, int]]]:
    """docto -> [(fecha, produccion, maquina)] en máquinas de producto terminado, por fecha."""
    from models.production import CentroCostos

    out: dict[int, list[tuple[datetime, int, int]]] = {}
    for i in range(0, len(doctos), 1000):
        rows = (
            db.query(
                RegistroProduccion.numero_op,
                RegistroProduccion.fecha,
                RegistroProduccion.produccion,
                RegistroProduccion.maquina,
            )
            .join(Maquina, Maquina.Id == RegistroProduccion.maquina)
            .join(CentroCostos, CentroCostos.Id == Maquina.centro_costos_id)
            .filter(
                RegistroProduccion.numero_op.in_(doctos[i:i + 1000]),
                cast(CentroCostos.tipo_inv, String(50)).like("%1430%"),
            )
            .order_by(RegistroProduccion.numero_op, RegistroProduccion.fecha)
            .all()
        )
        for num_op, fecha, prod, maq in rows:
            if fecha is not None:
                out.setdefault(num_op, []).append((fecha, int(prod or 0), maq))
    return out


def evaluar_otif(
    db: Session, inicio_d: date, fin_d: date, hoy: Optional[date] = None
) -> list[OpOtif]:
    """
    Evalúa el OTIF de cada OP con pedido PK y producto terminado comprometida en
    [inicio_d, fin_d]. Fuente única del KPI, del desglose por semana y máquina,
    del listado de OPs y de la analítica.

    La máquina de cada OP es una de formación: la de su ruta, y si hay
    producción registrada, la máquina de formación que más produjo. Las de
    semiproceso (impresión, troquelado) no se tienen en cuenta.
    """
    from models.planning import OpCierre

    hoy = hoy or date.today()
    filas = (
        db.query(OpNumero)
        .filter(
            OpNumero.tipo_inv.like("%1430K.ex%"),
            OpNumero.pedidos.like("%PK%"),
            OpNumero.f851_fecha_terminacion >= inicio_d,
            OpNumero.f851_fecha_terminacion <= datetime(fin_d.year, fin_d.month, fin_d.day, 23, 59, 59),
        )
        .order_by(OpNumero.docto, OpNumero.Id)
        .all()
    )
    por_op: dict[int, list] = {}
    for f in filas:
        por_op.setdefault(f.docto, []).append(f)
    if not por_op:
        return []

    doctos = list(por_op)
    registros = _registros_formacion(db, doctos)
    cierres_kos = {
        d: f
        for d, f in db.query(OpCierre.op_docto, OpCierre.fecha_completada)
        .filter(OpCierre.op_docto.in_(doctos)).all()
    }
    ruta_map = _maquina_id_por_ruta(db)

    out: list[OpOtif] = []
    for docto, rs in por_op.items():
        cantidad = sum(r.cantidad or 0 for r in rs)
        if cantidad <= 0:
            continue
        base = rs[0]
        op = OpOtif(
            docto=docto,
            fecha_prometida=max(_como_fecha(r.f851_fecha_terminacion) for r in rs),
            cantidad=cantidad,
            entregado=sum(r.cant_consumida or 0 for r in rs),
            abierta=any(r.estados == 1 for r in rs),
            item=base.item,
            marca=base.marca,
            referencia=base.ext1,
            pedidos=base.pedidos,
            clientes=base.clientes,
            fecha_creada=_como_fecha(base.created_at),
        )

        # Máquina: ruta de formación como base; prevalece la que más produjo.
        hit = ruta_map.get((base.ruta_op or "").strip())
        if hit:
            op.maquina_id = hit[0]
        regs = registros.get(docto, [])
        if regs:
            por_maq: dict[int, int] = {}
            for _f, p, m in regs:
                por_maq[m] = por_maq.get(m, 0) + p
            op.maquina_id = max(por_maq.items(), key=lambda kv: kv[1])[0]

        meta = UMBRAL_OTIF * cantidad
        if op.entregado >= meta:
            acum = 0
            for f, p, _m in regs:
                acum += p
                if acum >= meta:
                    op.fecha_cumplimiento, op.fuente_fecha = f.date(), "registros"
                    break
            if op.fecha_cumplimiento is None:
                fc = max((_como_fecha(r.fecha_cumplida) for r in rs if r.fecha_cumplida), default=None)
                if fc:
                    op.fecha_cumplimiento, op.fuente_fecha = fc, "siesa"
                elif regs:
                    op.fecha_cumplimiento, op.fuente_fecha = regs[-1][0].date(), "ultimo_registro"
                elif docto in cierres_kos:
                    op.fecha_cumplimiento, op.fuente_fecha = cierres_kos[docto], "kos"

            if op.fecha_cumplimiento is not None:
                tarde = op.fecha_cumplimiento > op.fecha_prometida
                op.estado = OTIF_TARDE if tarde else OTIF_A_TIEMPO
                if tarde:
                    op.dias_atraso = (op.fecha_cumplimiento - op.fecha_prometida).days
            else:
                # Ya está completa y aún no vence: a tiempo, se sepa o no el día exacto.
                op.estado = OTIF_A_TIEMPO if op.fecha_prometida >= hoy else OTIF_SIN_FECHA
        elif not op.abierta:
            op.estado = OTIF_ANULADA if op.entregado <= 0 else OTIF_INCOMPLETA
        elif op.fecha_prometida < hoy:
            op.estado = OTIF_ATRASADA
            op.dias_atraso = (hoy - op.fecha_prometida).days
        else:
            op.estado = OTIF_EN_PLAZO
        out.append(op)

    out.sort(key=lambda o: (o.fecha_prometida, o.docto))
    return out


def compute_tasa_servicio(
    db: Session,
    inicio: datetime,
    fin: datetime,
    maquina_id: Optional[int] = None,
    maquina_ids=None,
) -> Tuple[float, int, int]:
    """
    OTIF por OPK del período (ver `evaluar_otif`). Devuelve
    (otif_pct, ops_evaluadas, ops_que_no_cumplen). Sin OPs evaluadas devuelve 100.

    Con filtro de máquina se usa la misma atribución que el desglose por máquina,
    para que el KPI no cambie según por dónde se entre.
    """
    inicio_d = inicio.date() if isinstance(inicio, datetime) else inicio
    fin_d = fin.date() if isinstance(fin, datetime) else fin
    return resumir_otif(evaluar_otif(db, inicio_d, fin_d), maquina_id, maquina_ids)


def resumir_otif(
    ops: list[OpOtif],
    maquina_id: Optional[int] = None,
    maquina_ids=None,
    desde: Optional[date] = None,
    hasta: Optional[date] = None,
) -> Tuple[float, int, int]:
    """
    (otif_pct, evaluadas, no_cumplen) de una lista ya evaluada, opcionalmente
    acotada a una máquina / conjunto de máquinas y a un rango de fecha
    comprometida. Permite evaluar el mes una sola vez y sacar de ahí las semanas.
    """
    permitidas = {maquina_id} if maquina_id is not None else (
        set(maquina_ids) if maquina_ids is not None else None
    )
    total = no_cumplen = 0
    for o in ops:
        if not o.cuenta:
            continue
        if permitidas is not None and o.maquina_id not in permitidas:
            continue
        if (desde and o.fecha_prometida < desde) or (hasta and o.fecha_prometida > hasta):
            continue
        total += 1
        if not o.cumple:
            no_cumplen += 1
    valor = round((total - no_cumplen) / total * 100, 1) if total else 100.0
    return valor, total, no_cumplen


# ── Máquina de la ruta ──────────────────────────────────────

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


# ── OTIF por máquina ────────────────────────────────────────

def compute_tasa_servicio_por_maquina(
    db: Session,
    inicio: datetime,
    fin: datetime,
    ops: Optional[list[OpOtif]] = None,
) -> list[dict]:
    """
    [{maquina_id, total, atrasadas}] con las OPs evaluadas de OTIF agrupadas por
    su máquina de formación (`maquina_id` 0 = "Sin asignar"). Cada OP cuenta para
    una sola máquina, así que la suma por máquina cuadra con el total del mes.
    `atrasadas` = OPs evaluadas que no cumplen (tarde, incompletas o atrasadas).
    `ops` = lista ya evaluada del mismo período, para no volver a consultar.
    """
    if ops is None:
        inicio_d = inicio.date() if isinstance(inicio, datetime) else inicio
        fin_d = fin.date() if isinstance(fin, datetime) else fin
        ops = evaluar_otif(db, inicio_d, fin_d)

    agg: dict[int, dict] = {}
    for o in ops:
        if not o.cuenta:
            continue
        b = agg.setdefault(o.maquina_id, {"total": 0, "atrasadas": 0})
        b["total"] += 1
        if not o.cumple:
            b["atrasadas"] += 1
    return [{"maquina_id": mid, **v} for mid, v in agg.items()]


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
