"""
Indicadores de producción — /api/analitica/produccion

Producción diaria (por turno), por máquina, acumulados y análisis por persona
(operario y líder de turno).

Volúmenes
---------
`dbo.registro_produccion` tal como se reporta (el desecho también en unidades),
en el universo de máquinas del OEE: estado distinto de «no disponible». Cada
registro pertenece al día productivo (06:00 → 06:00) y al turno que contienen su
hora, igual que en `oee_base`. Los totales de planta suman máquinas de productos
distintos: sirven como volumen, no para comparar personas.

Rendimiento por persona
-----------------------
Comparar personas por unidades no sirve: una 4 OZ hace 5.300 und/h y una 32 OZ
1.000. El Rendimiento de una persona es el de los turnos-máquina en que reportó:

    Rendimiento = producción ÷ Σ (capacidad × horas de marcha atribuidas)

Las horas de marcha de cada turno-máquina salen de `oee_base` (planificadas −
paradas). Si en un turno-máquina reportaron varias personas, se reparten en
proporción a lo que reportó cada una, así que la suma de todas las personas da el
Rendimiento de planta. Un operario que atiende dos máquinas a la vez carga con
las horas de las dos.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Optional

from sqlalchemy.orm import Session

from models.production import PersonalPlanta, RegistroProduccion
from schemas.analitica import (
    ComparativoProduccionOut,
    MaquinaProduccionOut,
    PeriodoOut,
    PersonaProduccionOut,
    ProcesoProduccionOut,
    ProduccionOut,
    ProyeccionProduccionOut,
    PuntoProduccionOut,
    TotalesProduccionOut,
    TurnoProduccionOut,
)
from services.oee_base import (
    NOMBRE_TURNO,
    PLANTILLA_ESTANDAR,
    TURNOS,
    _catalogo_maquinas,
    cargar_base,
    celdas,
    dia_productivo,
    inicio_dia_productivo,
    kpis,
    kpis_por_maquina,
    tiene_base,
    turno_de,
    ventana_turno,
)

_DIAS = ["Lun", "Mar", "Mié", "Jue", "Vie", "Sáb", "Dom"]
_MESES = ["", "Ene", "Feb", "Mar", "Abr", "May", "Jun", "Jul", "Ago", "Sep", "Oct", "Nov", "Dic"]
_MESES_LARGO = ["", "Enero", "Febrero", "Marzo", "Abril", "Mayo", "Junio", "Julio",
                "Agosto", "Septiembre", "Octubre", "Noviembre", "Diciembre"]


@dataclass
class _Acum:
    buenas: int = 0
    clase_b: int = 0
    desecho: int = 0
    prod_cap: float = 0.0           # producción total en máquinas con capacidad (numerador R)
    teo_marcha: float = 0.0         # Σ capacidad × horas de marcha atribuidas
    horas_marcha: float = 0.0
    turnos: set = field(default_factory=set)        # (día, turno)
    turnos_maq: set = field(default_factory=set)    # (día, turno, máquina)
    maquinas: set = field(default_factory=set)
    personas: set = field(default_factory=set)      # líderes: operarios a cargo
    dias: set = field(default_factory=set)

    @property
    def total(self) -> int:
        return self.buenas + self.clase_b + self.desecho

    def calidad(self) -> Optional[float]:
        return round(self.buenas / self.total * 100, 1) if self.total > 0 else None

    def rendimiento(self) -> Optional[float]:
        return round(self.prod_cap / self.teo_marcha * 100, 1) if self.teo_marcha > 0 else None


def _nombre(n: Optional[str]) -> str:
    return " ".join((n or "").split()).title() or "Sin nombre"


def _horas_plantilla(d_ini: date, d_fin: date, corte: datetime) -> float:
    """Horas de la plantilla estándar (L-V 3 turnos, sábado T1) hasta el corte."""
    total = 0.0
    d = d_ini
    while d <= d_fin:
        for tu in PLANTILLA_ESTANDAR[d.weekday()]:
            ws, we = ventana_turno(d, tu)
            if ws < corte:
                total += (min(we, corte) - ws).total_seconds() / 3600.0
        d += timedelta(days=1)
    return total


def _mover_meses(dt: datetime, n: int) -> datetime:
    """Mismo día y hora n meses antes/después (el día se recorta a fin de mes)."""
    total = dt.year * 12 + (dt.month - 1) + n
    y, m = total // 12, total % 12 + 1
    ultimo = (date(y + (m // 12), m % 12 + 1, 1) - timedelta(days=1)).day
    return dt.replace(year=y, month=m, day=min(dt.day, ultimo))


def _buenas_por_dia(
    db: Session,
    desde: datetime,
    hasta: datetime,
    maquina_id: Optional[int],
    maquina_ids: Optional[set[int]],
    ruta_id: Optional[int],
) -> dict[date, int]:
    """Buenas por día productivo en [desde, hasta), en el mismo universo de máquinas."""
    q = db.query(RegistroProduccion.maquina, RegistroProduccion.fecha, RegistroProduccion.produccion).filter(
        RegistroProduccion.fecha >= desde, RegistroProduccion.fecha < hasta,
    )
    if maquina_id is not None:
        q = q.filter(RegistroProduccion.maquina == maquina_id)
    filas = q.all()
    ids = {m for m, _f, _p in filas if m is not None}
    validas = set(_catalogo_maquinas(db, ids, maquina_id, maquina_ids, ruta_id)) if ids else set()
    out: dict[date, int] = defaultdict(int)
    for m, f, p in filas:
        if m in validas and f is not None:
            out[dia_productivo(f)] += int(p or 0)
    return out


def analisis_produccion(
    db: Session,
    inicio: datetime,
    fin: datetime,
    fin_serie: date,
    ytd: bool,
    label: str,
    maquina_id: Optional[int] = None,
    ruta_id: Optional[int] = None,
    maquina_ids: Optional[set[int]] = None,
    ahora: Optional[datetime] = None,
) -> ProduccionOut:
    """
    `inicio`–`fin`: período con datos (fin acotado a hoy). `fin_serie`: último día
    que muestra la serie (fin de mes o de año), para ver los días que faltan.
    """
    base = cargar_base(db, inicio, fin, maquina_id=maquina_id, maquina_ids=maquina_ids,
                       ruta_id=ruta_id, ahora=ahora)
    d_ini, d_fin, corte = base.inicio, base.fin, base.corte

    # Registros con persona, en el universo de la base
    regs = []
    if base.maquinas:
        ts_ini = inicio_dia_productivo(d_ini)
        ts_fin = min(inicio_dia_productivo(d_fin + timedelta(days=1)), corte)
        regs = (
            db.query(
                RegistroProduccion.maquina, RegistroProduccion.fecha, RegistroProduccion.produccion,
                RegistroProduccion.clase_b, RegistroProduccion.desecho,
                RegistroProduccion.operario, RegistroProduccion.lider_turno,
            )
            .filter(
                RegistroProduccion.fecha >= ts_ini, RegistroProduccion.fecha < ts_fin,
                RegistroProduccion.maquina.in_(list(base.maquinas)),
            )
            .all()
        )

    # Horas de marcha por turno-máquina y reparto entre quienes reportaron
    marcha: dict[tuple[int, date, int], float] = {}
    for h in base.hechos:
        for tu, hm in h.horas_marcha_turno.items():
            if hm > 0:
                marcha[(h.maquina_id, h.dia, tu)] = hm
    slot_und: dict[tuple, int] = defaultdict(int)
    slot_n: dict[tuple, int] = defaultdict(int)
    filas = []
    for m, f, p, cb, de, op, lid in regs:
        if f is None:
            continue
        d, tu = dia_productivo(f), turno_de(f)
        p, cb, de = int(p or 0), int(cb or 0), int(de or 0)
        filas.append((m, d, tu, p, cb, de, op, lid))
        slot_und[(m, d, tu)] += p + cb + de
        slot_n[(m, d, tu)] += 1

    planta = _Acum()
    por_dia: dict[date, _Acum] = defaultdict(_Acum)
    por_dia_turno: dict[tuple[date, int], int] = defaultdict(int)
    por_turno: dict[int, _Acum] = defaultdict(_Acum)
    por_maq: dict[int, _Acum] = defaultdict(_Acum)
    por_centro: dict[Optional[int], _Acum] = defaultdict(_Acum)
    por_op: dict[int, _Acum] = defaultdict(_Acum)
    por_lid: dict[int, _Acum] = defaultdict(_Acum)

    for m, d, tu, p, cb, de, op, lid in filas:
        info = base.maquinas[m]
        k = (m, d, tu)
        und = p + cb + de
        share = und / slot_und[k] if slot_und[k] > 0 else 1.0 / slot_n[k]
        hm = marcha.get(k, 0.0) * share if info.cuenta_capacidad else 0.0
        destinos = [planta, por_dia[d], por_turno[tu], por_maq[m], por_centro[info.centro_id]]
        if op is not None:
            destinos.append(por_op[op])
        if lid is not None:
            destinos.append(por_lid[lid])
            if op is not None:
                por_lid[lid].personas.add(op)
        for a in destinos:
            a.buenas += p
            a.clase_b += cb
            a.desecho += de
            if info.cuenta_capacidad:
                a.prod_cap += und
                a.teo_marcha += info.capacidad_hora * hm
                a.horas_marcha += hm
            a.turnos.add((d, tu))
            a.turnos_maq.add(k)
            a.maquinas.add(m)
            a.dias.add(d)
        por_dia_turno[(d, tu)] += p

    # ── Totales (el Rendimiento de planta y por máquina, el mismo de oee_base) ──
    cs = celdas(base, lambda _d: "T")
    k_planta = kpis(cs)
    k_maq = kpis_por_maquina(cs)
    dias_prod = {d: a.buenas for d, a in por_dia.items()}
    mejor = max(dias_prod.items(), key=lambda kv: kv[1]) if dias_prod else None
    totales = TotalesProduccionOut(
        buenas=planta.buenas, clase_b=planta.clase_b, desecho=planta.desecho, total=planta.total,
        calidad_pct=planta.calidad(),
        rendimiento_pct=k_planta.eficiencia if tiene_base(k_planta, "eficiencia") else None,
        dias_con_produccion=len(por_dia),
        promedio_dia=round(planta.buenas / len(por_dia), 0) if por_dia else None,
        mejor_dia=mejor[0].isoformat() if mejor else None,
        mejor_dia_buenas=mejor[1] if mejor else None,
        n_maquinas=len(planta.maquinas),
        n_operarios=len(por_op),
        n_lideres=len(por_lid),
        n_registros=len(filas),
    )

    # ── Comparativo al mismo corte + serie del período anterior ──
    fin_dia_actual = inicio_dia_productivo(fin_serie + timedelta(days=1))
    en_curso = corte < fin_dia_actual
    if ytd:
        prev_ini = inicio_dia_productivo(date(d_ini.year - 1, 1, 1))
        prev_corte = _mover_meses(corte, -12)
        prev_fin_serie = inicio_dia_productivo(date(d_ini.year, 1, 1))
        comp_label = f"{d_ini.year - 1} a la misma fecha"
    else:
        prev_ini = _mover_meses(inicio_dia_productivo(d_ini), -1)
        prev_fin_serie = inicio_dia_productivo(d_ini)
        prev_corte = _mover_meses(corte, -1) if en_curso else prev_fin_serie
        mes_prev = prev_ini.month
        comp_label = (
            f"{_MESES_LARGO[mes_prev]} {prev_ini.year} al mismo corte" if en_curso
            else f"{_MESES_LARGO[mes_prev]} {prev_ini.year}"
        )
    prev_dias = _buenas_por_dia(db, prev_ini, prev_fin_serie, maquina_id, maquina_ids, ruta_id)
    prev_corte_dia = dia_productivo(prev_corte) if prev_corte > prev_ini else None
    # Al mismo corte: días completos antes del día del corte + la parte del día del corte
    if en_curso and prev_corte_dia is not None:
        prev_buenas = sum(v for d, v in prev_dias.items() if d < prev_corte_dia)
        parcial = _buenas_por_dia(db, inicio_dia_productivo(prev_corte_dia), prev_corte,
                                  maquina_id, maquina_ids, ruta_id)
        prev_buenas += sum(parcial.values())
    else:
        prev_buenas = sum(prev_dias.values())
    comparativo = None
    if prev_dias or planta.buenas:
        comparativo = ComparativoProduccionOut(
            label=comp_label, buenas=prev_buenas,
            variacion_pct=round((planta.buenas - prev_buenas) / prev_buenas * 100, 1) if prev_buenas > 0 else None,
        )

    # ── Proyección al cierre (sólo mes en curso, por horas de plantilla) ──
    proyeccion = None
    if not ytd and en_curso:
        transcurridas = _horas_plantilla(d_ini, fin_serie, corte)
        periodo_h = _horas_plantilla(d_ini, fin_serie, datetime.max)
        if transcurridas > 0:
            proyeccion = ProyeccionProduccionOut(
                buenas=round(planta.buenas * periodo_h / transcurridas),
                horas_plantilla_transcurridas=round(transcurridas, 1),
                horas_plantilla_periodo=round(periodo_h, 1),
            )

    # ── Serie: días del mes o meses del año ──
    serie: list[PuntoProduccionOut] = []
    if ytd:
        acum = acum_prev = 0
        prev_mes: dict[int, int] = defaultdict(int)
        for d, v in prev_dias.items():
            if d.year == d_ini.year - 1:
                prev_mes[d.month] += v
        for mes in range(1, 13):
            ds = [d for d in por_dia if d.month == mes]
            a = [por_dia[d] for d in ds]
            buenas = sum(x.buenas for x in a)
            acum += buenas
            acum_prev += prev_mes.get(mes, 0)
            futuro = date(d_ini.year, mes, 1) > d_fin
            serie.append(PuntoProduccionOut(
                clave=f"{d_ini.year}-{mes:02d}", label=_MESES[mes], buenas=buenas,
                t1=sum(por_dia_turno.get((d, 1), 0) for d in ds),
                t2=sum(por_dia_turno.get((d, 2), 0) for d in ds),
                t3=sum(por_dia_turno.get((d, 3), 0) for d in ds),
                clase_b=sum(x.clase_b for x in a), desecho=sum(x.desecho for x in a),
                acumulado=acum, acumulado_anterior=acum_prev if prev_mes else None, futuro=futuro,
            ))
    else:
        prev_por_n: dict[int, int] = defaultdict(int)
        for d, v in prev_dias.items():
            prev_por_n[d.day] += v
        acum = acum_prev = 0
        d = d_ini
        while d <= fin_serie:
            a = por_dia.get(d, _Acum())
            acum += a.buenas
            acum_prev += prev_por_n.get(d.day, 0)
            serie.append(PuntoProduccionOut(
                clave=d.isoformat(), label=f"{_DIAS[d.weekday()]} {d.day}", buenas=a.buenas,
                t1=por_dia_turno.get((d, 1), 0), t2=por_dia_turno.get((d, 2), 0),
                t3=por_dia_turno.get((d, 3), 0),
                clase_b=a.clase_b, desecho=a.desecho, acumulado=acum,
                acumulado_anterior=acum_prev if prev_dias else None,
                futuro=inicio_dia_productivo(d) >= corte,
            ))
            d += timedelta(days=1)

    # ── Por turno ──
    turnos_out = [
        TurnoProduccionOut(
            turno=tu, label=f"T{tu} · {NOMBRE_TURNO[tu]}",
            buenas=por_turno[tu].buenas, total=por_turno[tu].total,
            calidad_pct=por_turno[tu].calidad(), rendimiento_pct=por_turno[tu].rendimiento(),
            turnos=len(por_turno[tu].turnos_maq),
        )
        for tu in TURNOS
    ]

    # ── Por proceso (centro de costos) ──
    nombre_centro = {i.centro_id: i.centro_nombre for i in base.maquinas.values()}
    proc_out = sorted(
        (
            ProcesoProduccionOut(
                centro_id=cid, nombre=(nombre_centro.get(cid) or "Sin centro").strip(),
                buenas=a.buenas, total=a.total,
                participacion_pct=round(a.buenas / planta.buenas * 100, 1) if planta.buenas else 0.0,
                maquinas=len(a.maquinas), turnos=len(a.turnos_maq),
                calidad_pct=a.calidad(), rendimiento_pct=a.rendimiento(),
            )
            for cid, a in por_centro.items()
        ),
        key=lambda x: x.buenas, reverse=True,
    )

    # ── Por máquina ──
    maq_out = []
    for mid, a in por_maq.items():
        info = base.maquinas[mid]
        km = k_maq.get(mid)
        maq_out.append(MaquinaProduccionOut(
            maquina_id=mid, nombre=info.nombre,
            buenas=a.buenas, clase_b=a.clase_b, desecho=a.desecho, total=a.total,
            participacion_pct=round(a.buenas / planta.buenas * 100, 1) if planta.buenas else 0.0,
            dias=len(a.dias), turnos=len(a.turnos_maq),
            buenas_por_turno=round(a.buenas / len(a.turnos_maq), 0) if a.turnos_maq else None,
            calidad_pct=a.calidad(),
            rendimiento_pct=km.eficiencia if km and tiene_base(km, "eficiencia") else None,
            capacidad_hora=info.capacidad_hora if info.cuenta_capacidad else None,
        ))
    maq_out.sort(key=lambda x: x.buenas, reverse=True)

    # ── Por persona ──
    ids = set(por_op) | set(por_lid)
    nombres = (
        {p.Id: _nombre(p.nombre_operario)
         for p in db.query(PersonalPlanta.Id, PersonalPlanta.nombre_operario)
         .filter(PersonalPlanta.Id.in_(list(ids))).all()}
        if ids else {}
    )

    def _persona(pid: int, a: _Acum, lider: bool) -> PersonaProduccionOut:
        n_t = len(a.turnos)
        return PersonaProduccionOut(
            persona_id=pid, nombre=nombres.get(pid, f"#{pid}"),
            turnos=n_t, maquinas=len(a.maquinas),
            maquinas_por_turno=round(len(a.turnos_maq) / n_t, 1) if n_t else 0.0,
            operarios=len(a.personas) if lider else None,
            buenas=a.buenas, clase_b=a.clase_b, desecho=a.desecho, total=a.total,
            buenas_por_turno=round(a.buenas / n_t, 0) if n_t else 0.0,
            calidad_pct=a.calidad(), rendimiento_pct=a.rendimiento(),
            horas_marcha=round(a.horas_marcha, 1),
        )

    operarios = sorted((_persona(pid, a, False) for pid, a in por_op.items()), key=lambda x: x.buenas, reverse=True)
    lideres = sorted((_persona(pid, a, True) for pid, a in por_lid.items()), key=lambda x: x.buenas, reverse=True)

    return ProduccionOut(
        periodo=PeriodoOut(inicio=d_ini, fin=fin_serie, label=label),
        granularidad="mes" if ytd else "dia",
        corte=corte.isoformat(timespec="minutes"),
        totales=totales,
        comparativo=comparativo,
        proyeccion=proyeccion,
        serie=serie,
        por_turno=turnos_out,
        por_proceso=proc_out,
        por_maquina=maq_out,
        operarios=operarios,
        lideres=lideres,
    )
