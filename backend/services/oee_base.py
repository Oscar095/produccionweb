"""
Base de tiempo y hechos del OEE: la ÚNICA fuente de Disponibilidad, Rendimiento,
Calidad, OEE, Utilización y TEEP.

`indicadores_service`, `analitica_service`, `/api/production/equipment-*` y las
herramientas de Koski IA leen estos hechos; ninguno calcula horas por su cuenta.

Turnos y día productivo
-----------------------
T1 06–14, T2 14–22, T3 22–06. El día productivo va de 06:00 a 06:00 del día
siguiente, así que el turno noche del viernes (que se reporta el sábado ≈05:00)
pertenece al viernes. Cada registro de producción pertenece al turno que contiene
su hora.

Tiempo planificado (turno a turno)
----------------------------------
* Semana programada — hay al menos una fila en `planeacion.turnos_programados`
  para esa semana (lunes a domingo): planificado = turnos programados ∪ turnos con
  producción. Un turno programado y ya cerrado sin producción cuenta sus horas no
  explicadas por tickets como parada «Sin reporte». Un turno programado en curso
  sin producción todavía no cuenta (la producción se reporta al final del turno),
  salvo las horas de un ticket ya abierto en él.
* Semana sin programar (respaldo): turnos con producción (8 h cada uno) más las
  horas de ticket que caen en turnos de la plantilla estándar sin producción. No
  se inventa «Sin reporte»: sin programación no se sabe si el turno iba a correr.
* El mantenimiento planificado (paradas programadas tipo preventivo y tickets con
  asunto preventivo o lubricación) se descuenta del tiempo planificado: no es una
  pérdida del OEE. Sólo en turnos sin producción: si la máquina produjo, el turno
  cuenta completo (hay tickets de mantenimiento que quedaron abiertos semanas).

Paradas
-------
Tickets de `dbo.solicitudes_mantenimiento` (sin cancelados) intersectados con los
turnos planificados. Cierre: `fecha_solucion`; abierto en proceso → hasta el
corte; cerrado sin fecha → fin de su día productivo. Ningún ticket aporta más de
`MAX_DIAS_TICKET` días, y se cargan los que empezaron hasta ese mismo margen antes
del período: así un mes calculado solo y el mismo mes dentro de un acumulado dan
exactamente lo mismo. Si dos tickets de una máquina se solapan, cada hora se
cuenta una vez (se atribuye al que empezó primero).

Capacidad
---------
El OEE usa la capacidad NOMINAL (velocidad de la máquina sin paradas), cargada en
`planeacion.capacidad_nominal` desde Configuración → Máquinas. `dbo.maquinas.capacidad_hora`
es un estándar que ya descuenta paradas: lo usan Planeación y el Gantt, y el OEE
sólo lo toma como respaldo mientras la máquina no tenga nominal (`capacidad_nominal=False`).

Tope de parada: en un turno con producción, la parada no puede superar
8 h − producción ÷ capacidad. Lo producido exige ese tiempo mínimo de marcha; un
ticket que deja menos quedó abierto después de que la máquina arrancó.

Fórmulas — sólo máquinas con capacidad configurada
--------------------------------------------------
    teórica          = capacidad × horas planificadas
    teórica marcha   = capacidad × (horas planificadas − horas de parada)
    Disponibilidad   = teórica marcha / teórica            (ponderada por capacidad)
    Rendimiento      = producción total / teórica marcha
    Calidad          = buenas / producción total
    OEE              = D × R × Q = buenas / teórica
    Utilización      = teórica / (capacidad × horas de plantilla)
    TEEP             = OEE × Utilización
Plantilla estándar (referencia de Utilización): lunes a viernes 3 turnos, sábado T1.

El Rendimiento se mide sobre el tiempo de marcha, no sobre el planificado: si se
midiera sobre el planificado ya incluiría las paradas y el OEE las cobraría dos
veces (una en Disponibilidad y otra dentro del Rendimiento).

Disponibilidad por causa
------------------------
Cada hora de parada lleva su causa según el asunto del ticket: mantenimiento
(correctivo), cambio de referencia u otro; más las horas «Sin reporte». La pérdida
de cada causa en puntos de Disponibilidad se pondera por capacidad igual que la
Disponibilidad, así que 100 − Σ puntos perdidos = Disponibilidad.

    Disponibilidad de mantenimiento = (demanda − parada de mantenimiento) / demanda
    demanda = horas planificadas − horas sin reporte

La demanda son las horas en que la máquina produjo o tuvo un ticket: un turno sin
personal ni ticket no se le cobra a mantenimiento, pero tampoco lo premia (una
máquina quieta no se daña).
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from typing import Callable, Iterable, Optional

from sqlalchemy import String, cast, func
from sqlalchemy.orm import Session

from models.maintenance import (
    AsuntoMantenimiento,
    EstadoMaquina,
    MotivoMantenimiento,
    SolicitudMantenimiento,
)
from models.production import CentroCostos, Maquina, RegistroProduccion

# ── Constantes ──────────────────────────────────────────────

# Estados de dbo.solicitudes_mantenimiento (dbo.estados_solicitudes_mantenimiento)
ESTADO_EN_PROCESO: int = 1
ESTADO_SOLUCIONADO: int = 2
ESTADO_CANCELADO: int = 3

HORA_INICIO_DIA: int = 6            # el día productivo arranca a las 06:00
HORAS_TURNO: float = 8.0
TURNOS: tuple[int, ...] = (1, 2, 3)
NOMBRE_TURNO = {1: "06–14", 2: "14–22", 3: "22–06"}
_INICIO_TURNO_H = {1: 6, 2: 14, 3: 22}

# Plantilla estándar por día de la semana (0 = lunes). Referencia de Utilización
# y, en semanas sin programar, los turnos en los que un ticket cuenta como parada.
PLANTILLA_ESTANDAR: dict[int, tuple[int, ...]] = {
    0: (1, 2, 3), 1: (1, 2, 3), 2: (1, 2, 3), 3: (1, 2, 3), 4: (1, 2, 3),
    5: (1,),
    6: (),
}

# Mantenimiento planificado: no es pérdida del OEE, se resta del tiempo planificado.
TIPOS_PARADA_PLANIFICADA = {"preventivo"}               # planeacion.paradas_programadas.tipo
_CLAVES_ASUNTO_PLANIFICADO = ("preventiv", "lubric")    # dbo.asuntos_mantenimiento.asunto

MAX_DIAS_TICKET: int = 31
ETIQUETA_SIN_REPORTE = "Sin reporte"

# Causa de una parada por ticket, según dbo.asuntos_mantenimiento.asunto
CAUSA_MANTENIMIENTO = "mantenimiento"
CAUSA_CAMBIO_REFERENCIA = "cambio_referencia"
CAUSA_OTRA = "otra"

_H = 3600.0


# ── Tiempo ──────────────────────────────────────────────────

def dia_productivo(ts: datetime) -> date:
    """Día productivo de un instante: 06:00 → 06:00 del día siguiente."""
    return (ts - timedelta(hours=HORA_INICIO_DIA)).date()


def turno_de(ts: datetime) -> int:
    h = ts.hour
    if 6 <= h < 14:
        return 1
    if 14 <= h < 22:
        return 2
    return 3


def inicio_dia_productivo(d: date) -> datetime:
    return datetime.combine(d, time(HORA_INICIO_DIA))


def ventana_turno(d: date, turno: int) -> tuple[datetime, datetime]:
    ini = datetime.combine(d, time()) + timedelta(hours=_INICIO_TURNO_H[turno])
    return ini, ini + timedelta(hours=HORAS_TURNO)


def lunes_de(d: date) -> date:
    return d - timedelta(days=d.weekday())


def rango_periodo(
    inicio: datetime, fin: datetime, ahora: Optional[datetime] = None
) -> tuple[date, date, datetime]:
    """
    (primer día productivo, último día productivo, corte).

    `inicio` llega como 00:00 del primer día. `fin` como 23:59:59 del último día o
    como «ahora» (mes en curso). El corte es el fin del último día productivo o el
    instante actual, lo que ocurra primero: un turno que no ha terminado no se
    cuenta hasta que tenga producción.
    """
    ahora = ahora or datetime.now()
    d_ini = inicio.date()
    d_fin = dia_productivo(fin)
    corte = min(inicio_dia_productivo(d_fin + timedelta(days=1)), ahora)
    return d_ini, d_fin, corte


def _dias(d_ini: date, d_fin: date) -> Iterable[date]:
    d = d_ini
    while d <= d_fin:
        yield d
        d += timedelta(days=1)


def _horas(a: datetime, b: datetime) -> float:
    return max(0.0, (b - a).total_seconds() / _H)


def _union(ivs: list[tuple[datetime, datetime]]) -> list[tuple[datetime, datetime]]:
    out: list[list[datetime]] = []
    for a, b in sorted(i for i in ivs if i[1] > i[0]):
        if out and a <= out[-1][1]:
            if b > out[-1][1]:
                out[-1][1] = b
        else:
            out.append([a, b])
    return [(a, b) for a, b in out]


def _restar(
    ivs: list[tuple[datetime, datetime]], quitar: list[tuple[datetime, datetime]]
) -> list[tuple[datetime, datetime]]:
    """ivs − quitar (quitar ya unido y ordenado)."""
    if not quitar:
        return ivs
    out: list[tuple[datetime, datetime]] = []
    for a, b in ivs:
        cur = a
        for qa, qb in quitar:
            if qb <= cur or qa >= b:
                continue
            if qa > cur:
                out.append((cur, qa))
            cur = max(cur, qb)
            if cur >= b:
                break
        if cur < b:
            out.append((cur, b))
    return out


def _repartir_en_turnos(
    a: datetime, b: datetime, d_ini: date, d_fin: date, corte: datetime
) -> Iterable[tuple[date, int, float]]:
    """(día productivo, turno, horas) de [a, b) acotado al período y al corte."""
    b = min(b, corte)
    if b <= a:
        return
    d = dia_productivo(a)
    t = turno_de(a)
    while True:
        ws, we = ventana_turno(d, t)
        if ws >= b:
            return
        if d > d_fin:
            return
        if d >= d_ini:
            h = _horas(max(a, ws), min(b, we))
            if h > 0:
                yield d, t, h
        if t == 3:
            d, t = d + timedelta(days=1), 1
        else:
            t += 1


# ── Estructuras ─────────────────────────────────────────────

@dataclass
class MaquinaInfo:
    maquina_id: int
    nombre: str
    capacidad_hora: int             # la que usa el OEE: nominal si existe, si no la estándar
    cuenta_capacidad: bool          # calcula_capacidad AND capacidad_hora > 0
    ruta_id: Optional[int] = None
    ruta_nombre: Optional[str] = None
    centro_id: Optional[int] = None
    centro_nombre: Optional[str] = None
    capacidad_estandar: int = 0     # dbo.maquinas.capacidad_hora (planeación; ya incluye paradas)
    capacidad_nominal: bool = False # True si capacidad_hora viene de planeacion.capacidad_nominal


@dataclass
class TicketIn:
    """Ticket con su cierre ya resuelto (entrada del cálculo puro)."""
    ticket_id: int
    maquina_id: int
    inicio: datetime
    cierre: datetime
    abierto: bool = False
    planificado: bool = False       # asunto preventivo / lubricación
    motivo_id: Optional[int] = None
    asunto_id: Optional[int] = None
    causa: str = CAUSA_MANTENIMIENTO


@dataclass
class HechoDia:
    """Un día productivo de una máquina. Grano mínimo del que cuelga todo lo demás."""
    maquina_id: int
    dia: date
    horas_plantilla: float = 0.0
    horas_planificadas: float = 0.0
    horas_parada: float = 0.0           # tickets + sin reporte, dentro de lo planificado
    horas_sin_reporte: float = 0.0
    # horas_parada por causa (suman horas_parada − horas_sin_reporte)
    horas_parada_mant: float = 0.0
    horas_parada_cambio: float = 0.0
    horas_parada_otra: float = 0.0
    horas_mant_planificado: float = 0.0
    turnos_planificados: int = 0
    turnos_con_registro: int = 0
    buena: int = 0
    clase_b: int = 0
    desecho_raw: int = 0
    n_registros: int = 0
    # turno → horas de marcha (planificadas − parada) de cada turno contado. Sólo
    # los turnos con producción tienen marcha > 0; base del Rendimiento por persona.
    horas_marcha_turno: dict[int, float] = field(default_factory=dict)

    @property
    def activo(self) -> bool:
        return self.horas_planificadas > 0 or self.n_registros > 0

    # Compatibilidad con código que hablaba de «horas operativas».
    @property
    def horas_operativas(self) -> float:
        return self.horas_planificadas


@dataclass
class ParadaEvento:
    """Ticket con las horas que efectivamente descuenta (dentro de lo planificado)."""
    ticket_id: int
    maquina_id: int
    motivo_id: Optional[int]
    asunto_id: Optional[int]
    inicio: datetime
    cierre: datetime
    horas: float
    abierto: bool
    por_dia: dict[date, float] = field(default_factory=dict)


@dataclass
class BaseOEE:
    inicio: date
    fin: date
    corte: datetime
    hechos: list[HechoDia]
    maquinas: dict[int, MaquinaInfo]
    paradas: list[ParadaEvento]
    sin_reporte: dict[tuple[int, date], float]      # (máquina, día) → horas
    motivos: dict[int, str] = field(default_factory=dict)
    asuntos: dict[int, str] = field(default_factory=dict)
    semanas_programadas: set[date] = field(default_factory=set)   # lunes


# ── Cálculo puro ────────────────────────────────────────────

def construir_hechos(
    maquinas: dict[int, MaquinaInfo],
    d_ini: date,
    d_fin: date,
    corte: datetime,
    registros: Iterable[tuple[int, datetime, int, int, int]],
    tickets: Iterable[TicketIn],
    mant_programado: Iterable[tuple[int, datetime, datetime]] = (),
    programados: set[tuple[int, date, int]] = frozenset(),
    semanas_programadas: set[date] = frozenset(),
) -> tuple[list[HechoDia], list[ParadaEvento], dict[tuple[int, date], float]]:
    """
    Sin acceso a base de datos: recibe todo cargado y devuelve
    (hechos por máquina y día productivo, eventos de parada, horas sin reporte).

    `registros`: (máquina, fecha, producción, clase_b, desecho).
    `programados`: (máquina, día productivo, turno) programados por Planeación.
    `semanas_programadas`: lunes de las semanas que Planeación programó.
    """
    # 1. Producción por (máquina, día, turno)
    prod: dict[tuple[int, date, int], list[int]] = {}
    for mid, ts, p, cb, de in registros:
        if mid not in maquinas or ts is None:
            continue
        d = dia_productivo(ts)
        if not (d_ini <= d <= d_fin):
            continue
        acc = prod.setdefault((mid, d, turno_de(ts)), [0, 0, 0, 0])
        acc[0] += int(p or 0)
        acc[1] += int(cb or 0)
        acc[2] += int(de or 0)
        acc[3] += 1

    # 2. Mantenimiento planificado (unión por máquina)
    pm_raw: dict[int, list[tuple[datetime, datetime]]] = defaultdict(list)
    for mid, a, b in mant_programado:
        if mid in maquinas:
            pm_raw[mid].append((a, min(b, corte)))
    tickets = sorted(
        (t for t in tickets if t.maquina_id in maquinas and t.cierre > t.inicio),
        key=lambda t: (t.inicio, t.ticket_id),
    )
    for t in tickets:
        if t.planificado:
            pm_raw[t.maquina_id].append((t.inicio, t.cierre))
    pm = {mid: _union(ivs) for mid, ivs in pm_raw.items()}

    # 3. Tickets no planificados: cada hora una sola vez y fuera del mantenimiento
    cubierto: dict[int, list[tuple[datetime, datetime]]] = defaultdict(list)
    tk_slot: dict[tuple[int, date, int], float] = defaultdict(float)
    tk_slot_ticket: dict[tuple[int, date, int], list[tuple[int, float]]] = defaultdict(list)
    no_planificados = [t for t in tickets if not t.planificado]
    causa_ticket = {t.ticket_id: t.causa for t in no_planificados}
    for t in no_planificados:
        ivs = _restar([(t.inicio, t.cierre)], pm.get(t.maquina_id, []))
        ivs = _restar(ivs, cubierto[t.maquina_id])
        if not ivs:
            continue
        cubierto[t.maquina_id] = _union(cubierto[t.maquina_id] + ivs)
        for a, b in ivs:
            for d, tu, h in _repartir_en_turnos(a, b, d_ini, d_fin, corte):
                tk_slot[(t.maquina_id, d, tu)] += h
                tk_slot_ticket[(t.maquina_id, d, tu)].append((t.ticket_id, h))

    pm_slot: dict[tuple[int, date, int], float] = defaultdict(float)
    for mid, ivs in pm.items():
        for a, b in ivs:
            for d, tu, h in _repartir_en_turnos(a, b, d_ini, d_fin, corte):
                pm_slot[(mid, d, tu)] += h

    # 4. Turno a turno
    hechos: list[HechoDia] = []
    sin_reporte: dict[tuple[int, date], float] = {}
    horas_ticket_dia: dict[int, dict[date, float]] = defaultdict(lambda: defaultdict(float))

    for mid in sorted(maquinas):
        for d in _dias(d_ini, d_fin):
            semana_prog = lunes_de(d) in semanas_programadas
            plantilla = PLANTILLA_ESTANDAR[d.weekday()]
            hd = HechoDia(maquina_id=mid, dia=d)
            for tu in TURNOS:
                k = (mid, d, tu)
                p = prod.get(k)
                if p is not None:
                    hd.buena += p[0]
                    hd.clase_b += p[1]
                    hd.desecho_raw += p[2]
                    hd.n_registros += p[3]

                ws, we = ventana_turno(d, tu)
                if ws >= corte:
                    continue
                dur = _horas(ws, min(we, corte))
                cerrado = we <= corte
                if tu in plantilla:
                    hd.horas_plantilla += dur

                con_reg = p is not None
                # El mantenimiento planificado sólo descuenta tiempo en turnos SIN
                # producción. Si la máquina produjo, el dato de producción manda: en
                # ene–mar 2026 hay tickets de lubricación abiertos 75 días mientras
                # la máquina producía, y restarlos dejaba OEE > 100 %.
                mant_h = 0.0 if con_reg else min(pm_slot.get(k, 0.0), dur)
                disponible = max(0.0, dur - mant_h)
                tk_bruto = min(tk_slot.get(k, 0.0), disponible)
                tk_h = tk_bruto
                # Tope físico: lo producido exige al menos producción ÷ capacidad horas
                # de marcha. Un ticket que deja menos tiempo quedó abierto después de
                # que la máquina volvió a arrancar; el exceso vuelve a marcha.
                info = maquinas[mid]
                if con_reg and tk_h > 0 and info.cuenta_capacidad:
                    minimo_marcha = (p[0] + p[1] + p[2]) / info.capacidad_hora
                    tk_h = min(tk_h, max(0.0, disponible - minimo_marcha))
                sin_rep = 0.0
                # Se informa aunque el turno no se planifique: es tiempo que la
                # plantilla (o la programación) tenía y se usó en mantener.
                if mant_h > 0 and (tu in plantilla or k in programados):
                    hd.horas_mant_planificado += mant_h

                if semana_prog:
                    programado = k in programados
                    if not (programado or con_reg):
                        continue
                    plan_h = disponible
                    if programado and not con_reg:
                        if cerrado:
                            sin_rep = max(0.0, plan_h - tk_h)
                        elif tk_h > 0:
                            # Turno en curso: la producción se reporta al final, así
                            # que sólo cuenta lo que ya se sabe (la avería en curso).
                            plan_h = tk_h
                        else:
                            continue
                elif con_reg:
                    plan_h = disponible
                elif tu in plantilla and tk_h > 0:
                    plan_h = tk_h            # sólo las horas de la avería
                else:
                    continue

                hd.horas_planificadas += plan_h
                hd.horas_parada += tk_h + sin_rep
                hd.horas_sin_reporte += sin_rep
                hd.horas_marcha_turno[tu] = max(0.0, plan_h - tk_h - sin_rep)
                hd.turnos_planificados += 1
                hd.turnos_con_registro += 1 if con_reg else 0
                if sin_rep > 0:
                    sin_reporte[(mid, d)] = sin_reporte.get((mid, d), 0.0) + sin_rep
                factor = (tk_h / tk_bruto) if tk_bruto > 0 else 0.0
                for tid, h in tk_slot_ticket.get(k, ()):
                    horas_ticket_dia[tid][d] += h * factor
                    causa = causa_ticket.get(tid, CAUSA_MANTENIMIENTO)
                    if causa == CAUSA_CAMBIO_REFERENCIA:
                        hd.horas_parada_cambio += h * factor
                    elif causa == CAUSA_OTRA:
                        hd.horas_parada_otra += h * factor
                    else:
                        hd.horas_parada_mant += h * factor

            if hd.activo or hd.horas_plantilla > 0:
                hechos.append(hd)

    paradas = [
        ParadaEvento(
            ticket_id=t.ticket_id,
            maquina_id=t.maquina_id,
            motivo_id=t.motivo_id,
            asunto_id=t.asunto_id,
            inicio=t.inicio,
            cierre=t.cierre,
            horas=sum(horas_ticket_dia[t.ticket_id].values()),
            abierto=t.abierto,
            por_dia=dict(horas_ticket_dia[t.ticket_id]),
        )
        for t in no_planificados
    ]
    return hechos, paradas, sin_reporte


# ── Carga desde la base ─────────────────────────────────────

def _cerrar_ticket(
    f_ini: datetime, f_sol: Optional[datetime], estado: Optional[int], corte: datetime
) -> tuple[Optional[datetime], bool]:
    if estado == ESTADO_CANCELADO:
        return None, False
    tope = f_ini + timedelta(days=MAX_DIAS_TICKET)
    if f_sol is not None:
        return min(f_sol, corte, tope), False
    if estado == ESTADO_EN_PROCESO:
        return min(corte, tope), True
    # Cerrado sin fecha de solución (dato incompleto de AppSheet): fin de su día productivo.
    return min(inicio_dia_productivo(dia_productivo(f_ini) + timedelta(days=1)), corte), False


def _es_asunto_planificado(nombre: Optional[str]) -> bool:
    n = (nombre or "").strip().lower()
    return any(c in n for c in _CLAVES_ASUNTO_PLANIFICADO)


def causa_de_asunto(nombre: Optional[str]) -> str:
    """Causa de la parada según el asunto del ticket (los planificados no llegan aquí)."""
    n = (nombre or "").strip().lower()
    if "cambio" in n:
        return CAUSA_CAMBIO_REFERENCIA
    if "manten" in n:
        return CAUSA_MANTENIMIENTO
    return CAUSA_OTRA


def _cargar_programacion(
    db: Session, d_ini: date, d_fin: date
) -> tuple[set[tuple[int, date, int]], set[date]]:
    """Turnos programados del período y semanas (lunes) con programación."""
    from models.planning import TurnoProgramado

    rows = (
        db.query(TurnoProgramado.maquina_id, TurnoProgramado.fecha, TurnoProgramado.turno)
        .filter(
            TurnoProgramado.fecha >= lunes_de(d_ini),
            TurnoProgramado.fecha <= lunes_de(d_fin) + timedelta(days=6),
        )
        .all()
    )
    programados: set[tuple[int, date, int]] = set()
    semanas: set[date] = set()
    for mid, f, tu in rows:
        f = f if isinstance(f, date) and not isinstance(f, datetime) else f.date()
        semanas.add(lunes_de(f))
        if d_ini <= f <= d_fin:
            programados.add((mid, f, int(tu)))
    return programados, semanas


def _catalogo_maquinas(
    db: Session,
    ids: set[int],
    maquina_id: Optional[int] = None,
    maquina_ids=None,
    ruta_id: Optional[int] = None,
) -> dict[int, MaquinaInfo]:
    """Máquinas del universo, sin las de estado «no disponible»."""
    if not ids:
        return {}
    q = (
        db.query(Maquina)
        .join(EstadoMaquina, EstadoMaquina.Id == Maquina.estado)
        .filter(
            Maquina.Id.in_(ids),
            func.lower(cast(EstadoMaquina.estado_descripcion, String(200))) != "no disponible",
        )
    )
    if maquina_id is not None:
        q = q.filter(Maquina.Id == maquina_id)
    elif maquina_ids is not None:
        q = q.filter(Maquina.Id.in_(list(maquina_ids) or [-1]))
    if ruta_id is not None:
        q = q.filter(Maquina.rutas_siesa_id == ruta_id)
    maquinas = q.all()
    if not maquinas:
        return {}

    from models.planning import RutaSiesa

    ruta_ids = {m.rutas_siesa_id for m in maquinas if m.rutas_siesa_id is not None}
    rutas = (
        {r.id: r.nombre_ruta for r in db.query(RutaSiesa).filter(RutaSiesa.id.in_(ruta_ids)).all()}
        if ruta_ids else {}
    )
    centro_ids = {m.centro_costos_id for m in maquinas if m.centro_costos_id is not None}
    centros = (
        {c.Id: c.centro for c in db.query(CentroCostos).filter(CentroCostos.Id.in_(centro_ids)).all()}
        if centro_ids else {}
    )
    nominales = capacidades_nominales(db, [m.Id for m in maquinas])
    out: dict[int, MaquinaInfo] = {}
    for m in maquinas:
        estandar = m.capacidad_hora or 0
        nominal = nominales.get(m.Id)
        cap = nominal if nominal else estandar
        out[m.Id] = MaquinaInfo(
            maquina_id=m.Id,
            nombre=m.nombre,
            capacidad_hora=cap,
            cuenta_capacidad=bool(getattr(m, "calcula_capacidad", True)) and cap > 0,
            ruta_id=m.rutas_siesa_id,
            ruta_nombre=rutas.get(m.rutas_siesa_id),
            centro_id=m.centro_costos_id,
            centro_nombre=centros.get(m.centro_costos_id),
            capacidad_estandar=estandar,
            capacidad_nominal=bool(nominal),
        )
    return out


def capacidades_nominales(db: Session, ids: Optional[list[int]] = None) -> dict[int, int]:
    """maquina_id → capacidad nominal (und/h) cargada en planeacion.capacidad_nominal."""
    from models.planning import CapacidadNominal

    q = db.query(CapacidadNominal.maquina_id, CapacidadNominal.capacidad_nominal_hora)
    if ids is not None:
        if not ids:
            return {}
        q = q.filter(CapacidadNominal.maquina_id.in_(ids))
    return {mid: int(c) for mid, c in q.all() if c and c > 0}


def cargar_base(
    db: Session,
    inicio: datetime,
    fin: datetime,
    maquina_id: Optional[int] = None,
    maquina_ids=None,
    ruta_id: Optional[int] = None,
    ahora: Optional[datetime] = None,
) -> BaseOEE:
    """
    Carga todo lo necesario para [inicio, fin] (en días productivos) y construye
    los hechos. `maquina_id` filtra una máquina; `maquina_ids` un conjunto (filtro
    por ruta resuelto por el llamador); `ruta_id` filtra por ruta directamente.
    """
    d_ini, d_fin, corte = rango_periodo(inicio, fin, ahora)
    if d_fin < d_ini or corte <= inicio_dia_productivo(d_ini):
        return BaseOEE(d_ini, d_fin, corte, [], {}, [], {})

    ts_ini = inicio_dia_productivo(d_ini)
    ts_fin = min(inicio_dia_productivo(d_fin + timedelta(days=1)), corte)

    def _filtro(q, col):
        if maquina_id is not None:
            return q.filter(col == maquina_id)
        if maquina_ids is not None:
            return q.filter(col.in_(list(maquina_ids) or [-1]))
        return q

    # Producción
    qr = db.query(
        RegistroProduccion.maquina,
        RegistroProduccion.fecha,
        RegistroProduccion.produccion,
        RegistroProduccion.clase_b,
        RegistroProduccion.desecho,
    ).filter(RegistroProduccion.fecha >= ts_ini, RegistroProduccion.fecha < ts_fin)
    registros = _filtro(qr, RegistroProduccion.maquina).all()

    # Tickets: los que empezaron hasta MAX_DIAS_TICKET antes y pueden tocar el período
    qt = db.query(
        SolicitudMantenimiento.Id,
        SolicitudMantenimiento.row_maquina,
        SolicitudMantenimiento.fecha,
        SolicitudMantenimiento.fecha_solucion,
        SolicitudMantenimiento.row_estado,
        SolicitudMantenimiento.row_motivo,
        SolicitudMantenimiento.row_asunto,
    ).filter(
        SolicitudMantenimiento.fecha >= ts_ini - timedelta(days=MAX_DIAS_TICKET),
        SolicitudMantenimiento.fecha < ts_fin,
    )
    filas_tk = _filtro(qt, SolicitudMantenimiento.row_maquina).all()

    asuntos = {a.Id: (a.asunto or "").strip() for a in db.query(AsuntoMantenimiento).all()}
    motivos = {m.Id: (m.motivo or "").strip() for m in db.query(MotivoMantenimiento).all()}
    asunto_planificado = {aid for aid, n in asuntos.items() if _es_asunto_planificado(n)}

    tickets: list[TicketIn] = []
    for tid, mid, f_ini, f_sol, estado, motivo, asunto in filas_tk:
        if mid is None or f_ini is None:
            continue
        cierre, abierto = _cerrar_ticket(f_ini, f_sol, estado, corte)
        if cierre is None or cierre <= f_ini or cierre <= ts_ini:
            continue
        tickets.append(TicketIn(
            ticket_id=tid, maquina_id=mid, inicio=f_ini, cierre=cierre, abierto=abierto,
            planificado=asunto in asunto_planificado, motivo_id=motivo, asunto_id=asunto,
            causa=causa_de_asunto(asuntos.get(asunto)),
        ))

    # Mantenimiento programado en el portal
    from models.planning import ParadaProgramada

    qp = db.query(ParadaProgramada.maquina_id, ParadaProgramada.inicio, ParadaProgramada.fin).filter(
        ParadaProgramada.inicio < ts_fin,
        ParadaProgramada.fin > ts_ini,
        func.lower(ParadaProgramada.tipo).in_(list(TIPOS_PARADA_PLANIFICADA)),
    )
    mant = [(mid, a, b) for mid, a, b in _filtro(qp, ParadaProgramada.maquina_id).all()]

    programados, semanas = _cargar_programacion(db, d_ini, d_fin)

    ids = {r[0] for r in registros if r[0] is not None}
    ids |= {t.maquina_id for t in tickets if t.cierre > ts_ini}
    ids |= {mid for mid, _d, _t in programados}
    maquinas = _catalogo_maquinas(db, ids, maquina_id, maquina_ids, ruta_id)

    hechos, paradas, sin_rep = construir_hechos(
        maquinas, d_ini, d_fin, corte, registros, tickets, mant,
        {p for p in programados if p[0] in maquinas}, semanas,
    )
    return BaseOEE(
        inicio=d_ini, fin=d_fin, corte=corte, hechos=hechos, maquinas=maquinas,
        paradas=paradas, sin_reporte=sin_rep, motivos=motivos, asuntos=asuntos,
        semanas_programadas=semanas,
    )


# ── Agregación ──────────────────────────────────────────────

@dataclass
class Celda:
    """Agregado a nivel (máquina, bucket)."""
    maquina_id: int
    bucket: str
    horas_plantilla: float = 0.0
    horas_planificadas: float = 0.0
    horas_parada: float = 0.0
    horas_sin_reporte: float = 0.0
    horas_parada_mant: float = 0.0
    horas_parada_cambio: float = 0.0
    horas_parada_otra: float = 0.0
    horas_mant_planificado: float = 0.0
    buena: int = 0
    clase_b: int = 0
    desecho_raw: int = 0
    n_registros: int = 0
    dias: int = 0                       # días con tiempo planificado o producción
    dias_con_registro: int = 0
    capacidad_hora: int = 0
    cuenta_capacidad: bool = False

    @property
    def activa(self) -> bool:
        return self.horas_planificadas > 0 or self.n_registros > 0

    @property
    def horas_marcha(self) -> float:
        return max(0.0, self.horas_planificadas - self.horas_parada)

    @property
    def produccion_total(self) -> int:
        return self.buena + self.clase_b + self.desecho_raw

    @property
    def produccion_teorica(self) -> float:
        return self.capacidad_hora * self.horas_planificadas if self.cuenta_capacidad else 0.0

    @property
    def produccion_teorica_marcha(self) -> float:
        return self.capacidad_hora * self.horas_marcha if self.cuenta_capacidad else 0.0

    @property
    def teorica_plantilla(self) -> float:
        return self.capacidad_hora * self.horas_plantilla if self.cuenta_capacidad else 0.0

    def teorica_de(self, horas: float) -> float:
        """Horas de esta celda pasadas a unidades teóricas (ponderación por capacidad)."""
        return self.capacidad_hora * horas if self.cuenta_capacidad else 0.0

    @property
    def produccion_real_cap(self) -> int:
        return self.produccion_total if self.cuenta_capacidad else 0

    @property
    def horas_operativas(self) -> float:
        return self.horas_planificadas


def celdas(
    base: BaseOEE,
    bucket_fn: Callable[[date], str],
    hechos: Optional[Iterable[HechoDia]] = None,
) -> list[Celda]:
    """Agrega los hechos diarios al nivel (máquina, bucket)."""
    acc: dict[tuple[int, str], Celda] = {}
    for h in (hechos if hechos is not None else base.hechos):
        info = base.maquinas.get(h.maquina_id)
        if info is None:
            continue
        b = bucket_fn(h.dia)
        c = acc.get((h.maquina_id, b))
        if c is None:
            c = Celda(
                maquina_id=h.maquina_id, bucket=b,
                capacidad_hora=info.capacidad_hora, cuenta_capacidad=info.cuenta_capacidad,
            )
            acc[(h.maquina_id, b)] = c
        c.horas_plantilla += h.horas_plantilla
        c.horas_planificadas += h.horas_planificadas
        c.horas_parada += h.horas_parada
        c.horas_sin_reporte += h.horas_sin_reporte
        c.horas_parada_mant += h.horas_parada_mant
        c.horas_parada_cambio += h.horas_parada_cambio
        c.horas_parada_otra += h.horas_parada_otra
        c.horas_mant_planificado += h.horas_mant_planificado
        c.buena += h.buena
        c.clase_b += h.clase_b
        c.desecho_raw += h.desecho_raw
        c.n_registros += h.n_registros
        if h.activo:
            c.dias += 1
        if h.n_registros > 0:
            c.dias_con_registro += 1
    return list(acc.values())


@dataclass
class KpiSet:
    """KPIs de un conjunto de celdas y sus bases. Nunca promedia porcentajes."""
    disponibilidad: float = 0.0
    eficiencia: float = 0.0             # Rendimiento (la clave conserva el nombre histórico)
    calidad: float = 0.0
    oee: float = 0.0
    utilizacion: float = 0.0
    teep: float = 0.0
    horas_plantilla: float = 0.0
    horas_planificadas: float = 0.0
    horas_parada: float = 0.0
    horas_sin_reporte: float = 0.0
    horas_parada_mant: float = 0.0
    horas_parada_cambio: float = 0.0
    horas_parada_otra: float = 0.0
    horas_mant_planificado: float = 0.0
    horas_marcha: float = 0.0
    buena: int = 0
    clase_b: int = 0
    desecho_raw: int = 0
    desecho_und: int = 0
    produccion_total: int = 0           # denominador de Calidad
    produccion_real: int = 0            # numerador de Rendimiento
    produccion_teorica: float = 0.0     # capacidad × horas planificadas
    produccion_teorica_marcha: float = 0.0
    teorica_plantilla: float = 0.0
    # Pérdida de Disponibilidad por causa, en unidades teóricas (capacidad × horas)
    teorica_perdida_mant: float = 0.0
    teorica_perdida_cambio: float = 0.0
    teorica_perdida_otra: float = 0.0
    teorica_perdida_sin_reporte: float = 0.0
    teorica_demanda: float = 0.0        # capacidad × (planificadas − sin reporte)
    # ...y en puntos de Disponibilidad: 100 − Σ puntos = disponibilidad
    puntos_mant: float = 0.0
    puntos_cambio: float = 0.0
    puntos_otra: float = 0.0
    puntos_sin_reporte: float = 0.0
    disponibilidad_mant: float = 0.0    # sólo paradas de mantenimiento, sobre la demanda
    n_maquinas: int = 0
    n_registros: int = 0
    dias: int = 0
    dias_con_registro: int = 0
    # Volúmenes de toda la planta (incluye máquinas sin capacidad configurada)
    vol_buena: int = 0
    vol_clase_b: int = 0
    vol_desecho: int = 0
    vol_registros: int = 0
    vol_maquinas: int = 0

    @property
    def horas_operativas(self) -> float:
        return self.horas_planificadas

    def valor(self, kpi: str) -> float:
        return {
            "disponibilidad": self.disponibilidad,
            "disponibilidad_mant": self.disponibilidad_mant,
            "eficiencia": self.eficiencia,
            "rendimiento": self.eficiencia,
            "calidad": self.calidad,
            "oee": self.oee,
            "utilizacion": self.utilizacion,
            "teep": self.teep,
        }.get(kpi, 0.0)


def _pct(num: float, den: float) -> float:
    return round(num / den * 100, 1) if den > 0 else 0.0


def kpis(cs: Iterable[Celda]) -> KpiSet:
    """
    Suma numeradores y denominadores y calcula los KPIs. Sólo las máquinas con
    capacidad configurada entran a los indicadores (universo único); las demás
    suman únicamente a los volúmenes de planta.
    """
    r = KpiSet()
    maquinas: set[int] = set()
    todas: set[int] = set()
    for c in cs:
        if not c.activa:
            continue
        todas.add(c.maquina_id)
        r.vol_buena += c.buena
        r.vol_clase_b += c.clase_b
        r.vol_desecho += c.desecho_raw
        r.vol_registros += c.n_registros
        if not c.cuenta_capacidad:
            continue
        maquinas.add(c.maquina_id)
        r.horas_plantilla += c.horas_plantilla
        r.horas_planificadas += c.horas_planificadas
        r.horas_parada += c.horas_parada
        r.horas_sin_reporte += c.horas_sin_reporte
        r.horas_parada_mant += c.horas_parada_mant
        r.horas_parada_cambio += c.horas_parada_cambio
        r.horas_parada_otra += c.horas_parada_otra
        r.teorica_perdida_mant += c.teorica_de(c.horas_parada_mant)
        r.teorica_perdida_cambio += c.teorica_de(c.horas_parada_cambio)
        r.teorica_perdida_otra += c.teorica_de(c.horas_parada_otra)
        r.teorica_perdida_sin_reporte += c.teorica_de(c.horas_sin_reporte)
        r.teorica_demanda += c.teorica_de(max(0.0, c.horas_planificadas - c.horas_sin_reporte))
        r.horas_mant_planificado += c.horas_mant_planificado
        r.horas_marcha += c.horas_marcha
        r.buena += c.buena
        r.clase_b += c.clase_b
        r.desecho_raw += c.desecho_raw
        r.produccion_real += c.produccion_real_cap
        r.produccion_teorica += c.produccion_teorica
        r.produccion_teorica_marcha += c.produccion_teorica_marcha
        r.teorica_plantilla += c.teorica_plantilla
        r.n_registros += c.n_registros
        r.dias += c.dias
        r.dias_con_registro += c.dias_con_registro
    r.n_maquinas = len(maquinas)
    r.vol_maquinas = len(todas)
    r.desecho_und = r.desecho_raw
    r.produccion_total = r.buena + r.clase_b + r.desecho_und

    r.disponibilidad = _pct(r.produccion_teorica_marcha, r.produccion_teorica)
    r.puntos_mant = _pct(r.teorica_perdida_mant, r.produccion_teorica)
    r.puntos_cambio = _pct(r.teorica_perdida_cambio, r.produccion_teorica)
    r.puntos_otra = _pct(r.teorica_perdida_otra, r.produccion_teorica)
    r.puntos_sin_reporte = _pct(r.teorica_perdida_sin_reporte, r.produccion_teorica)
    r.disponibilidad_mant = _pct(r.teorica_demanda - r.teorica_perdida_mant, r.teorica_demanda)
    r.eficiencia = _pct(r.produccion_real, r.produccion_teorica_marcha)
    r.calidad = _pct(r.buena, r.produccion_total)
    r.oee = _pct(r.buena, r.produccion_teorica)
    r.utilizacion = _pct(r.produccion_teorica, r.teorica_plantilla)
    r.teep = _pct(r.buena, r.teorica_plantilla)
    return r


def kpis_por_maquina(cs: Iterable[Celda]) -> dict[int, KpiSet]:
    por_maq: dict[int, list[Celda]] = {}
    for c in cs:
        por_maq.setdefault(c.maquina_id, []).append(c)
    return {mid: kpis(lst) for mid, lst in por_maq.items()}


def kpis_por_bucket(cs: Iterable[Celda]) -> dict[str, KpiSet]:
    por_b: dict[str, list[Celda]] = {}
    for c in cs:
        por_b.setdefault(c.bucket, []).append(c)
    return {b: kpis(lst) for b, lst in por_b.items()}


def tiene_base(k: KpiSet, kpi: str) -> bool:
    """¿El KPI significa algo para este conjunto? (sin base → se omite, no se pinta 0)."""
    if kpi == "disponibilidad":
        return k.produccion_teorica > 0
    if kpi == "disponibilidad_mant":
        return k.teorica_demanda > 0
    if kpi in ("eficiencia", "rendimiento"):
        return k.produccion_teorica_marcha > 0
    if kpi == "calidad":
        return k.produccion_total > 0
    if kpi == "oee":
        return k.produccion_teorica > 0
    if kpi in ("utilizacion", "teep"):
        return k.teorica_plantilla > 0
    return False


def kpis_rango(base: BaseOEE, desde: date, hasta: date) -> KpiSet:
    """KPIs de planta de un sub-rango de días productivos."""
    hs = [h for h in base.hechos if desde <= h.dia <= hasta]
    return kpis(celdas(base, lambda _d: "T", hs))


def kpis_maquina_rango(base: BaseOEE, desde: date, hasta: date) -> dict[int, KpiSet]:
    hs = [h for h in base.hechos if desde <= h.dia <= hasta]
    return kpis_por_maquina(celdas(base, lambda _d: "T", hs))
