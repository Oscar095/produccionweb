"""
Capa de agregación para la analítica avanzada de indicadores.

Motivación
----------
`routers/indicadores.py` recalcula cada KPI desde cero por cada semana/mes que
necesita pintar. Para un OEE en modo YTD eso son ~12 × 3 `compute_*`, cada uno
con varias queries contra Azure SQL. Una tendencia de 12 meses construida sobre
ese patrón sería inusable.

Aquí se hace lo contrario: UNA pasada por los hechos (3-5 queries para todo el
rango) que produce una tabla de hechos diaria en memoria, y a partir de ella se
agrega en Python a cualquier bucket (día/semana/mes) y cualquier dimensión
(máquina/ruta/centro/marca).

Consistencia con los indicadores publicados
-------------------------------------------
Las vistas nuevas DEBEN reproducir exactamente los números de
`indicadores_service.compute_*`. Para eso:

  * El rollup suma numeradores y denominadores; NUNCA promedia porcentajes.
  * Las horas operativas usan la misma regla de planta
    (`indicadores_service._horas_operativas_dia`): L 18h, M-V 24h, S 8h,
    D 8h sólo si la máquina registró producción.
  * La base es sólo los días que la máquina trabajó, igual que
    `_actividad_por_maquina`.
  * Las paradas se recortan a esos mismos días L-V y se prorratean por día, con
    la misma lógica de cierre de ticket que `_horas_parada_por_maquina`.
  * El clamp `min(horas_parada, horas_operativas)` se aplica a nivel
    (máquina, bucket) — el mismo nivel al que hoy se aplica (máquina, período).
  * Se excluyen las máquinas cuyo estado es 'no disponible', y de Eficiencia
    además las que tienen `calcula_capacidad = False` o `capacidad_hora <= 0`.

NOTA DELIBERADA sobre `desecho`
-------------------------------
`dbo.registro_produccion.desecho` se interpreta de dos formas distintas en el
sistema y ESO SE MANTIENE A PROPÓSITO para que estas vistas reconcilien con los
tabs existentes:

  * Eficiencia  → lo suma CRUDO como unidades
    (`indicadores_service.compute_eficiencia`).
  * Calidad     → lo trata como Kg y lo convierte a unidades ×125
    (1 und ≈ 8 gr, `indicadores_service.compute_calidad`).

Por eso `HechoDia` guarda `desecho_raw` sin transformar y cada KPI aplica su
propia convención en el momento de calcular. No es un bug de esta capa.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Callable, Iterable, Optional

from sqlalchemy import String, cast, func
from sqlalchemy import Date as SADate
from sqlalchemy.orm import Session

from models.maintenance import (
    AsuntoMantenimiento,
    EstadoMaquina,
    MotivoMantenimiento,
    SolicitudMantenimiento,
)
from models.production import CentroCostos, Maquina, OpNumero, RegistroProduccion
from services.indicadores_service import (
    ESTADO_CANCELADO,
    ESTADO_EN_PROCESO,
    GRAMOS_POR_UNIDAD_DESECHO,
    _fin_del_dia,
    _horas_operativas_dia,
    ops_del_periodo,
    resolver_maquina_por_op,
)

_MESES_CORTO = [
    "", "Ene", "Feb", "Mar", "Abr", "May", "Jun",
    "Jul", "Ago", "Sep", "Oct", "Nov", "Dic",
]


# ── Estructuras ─────────────────────────────────────────────

@dataclass
class MaquinaInfo:
    maquina_id: int
    nombre: str
    capacidad_hora: int
    cuenta_capacidad: bool          # calcula_capacidad AND capacidad_hora > 0
    ruta_id: Optional[int] = None
    ruta_nombre: Optional[str] = None
    centro_id: Optional[int] = None
    centro_nombre: Optional[str] = None


@dataclass
class HechoDia:
    """Un día de una máquina. Grano mínimo del que cuelga todo lo demás."""
    maquina_id: int
    dia: date
    horas_operativas: float
    horas_parada: float             # prorrateadas desde los tickets, sin clamp aún
    buena: int
    clase_b: int
    desecho_raw: int                # tal cual está en la columna — ver nota de cabecera
    n_registros: int


@dataclass
class ParadaEvento:
    """Ticket de mantenimiento con sus horas ya recortadas a días trabajados."""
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
class HechosBundle:
    inicio: datetime
    fin: datetime
    hechos: list[HechoDia]
    maquinas: dict[int, MaquinaInfo]
    paradas: list[ParadaEvento]
    motivos: dict[int, str]
    asuntos: dict[int, str]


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


@dataclass
class Celda:
    """
    Agregado a nivel (máquina, bucket). Es el nivel en el que se aplica el clamp
    de paradas, replicando cómo `compute_disponibilidad` lo aplica por
    (máquina, período).
    """
    maquina_id: int
    bucket: str
    horas_operativas: float = 0.0
    horas_parada_bruta: float = 0.0
    buena: int = 0
    clase_b: int = 0
    desecho_raw: int = 0
    n_registros: int = 0
    dias: int = 0
    capacidad_hora: int = 0
    cuenta_capacidad: bool = False

    @property
    def horas_parada(self) -> float:
        """Clamp a las horas operativas — una máquina no puede parar más de lo que abre."""
        return min(self.horas_parada_bruta, self.horas_operativas)

    @property
    def produccion_teorica(self) -> float:
        return self.capacidad_hora * self.horas_operativas if self.cuenta_capacidad else 0.0

    @property
    def produccion_real_cap(self) -> int:
        """Numerador de Eficiencia: desecho CRUDO, y sólo máquinas que cuentan capacidad."""
        if not self.cuenta_capacidad:
            return 0
        return self.buena + self.clase_b + self.desecho_raw


@dataclass
class KpiSet:
    """Los cuatro KPIs de producción más sus bases, para un conjunto de celdas."""
    disponibilidad: float = 0.0
    eficiencia: float = 0.0
    calidad: float = 0.0
    oee: float = 0.0
    horas_operativas: float = 0.0
    horas_parada: float = 0.0
    buena: int = 0
    clase_b: int = 0
    desecho_raw: int = 0
    desecho_und: int = 0
    produccion_total: int = 0       # denominador de calidad
    produccion_real: int = 0        # numerador de eficiencia
    produccion_teorica: float = 0.0
    n_maquinas: int = 0
    n_registros: int = 0
    dias: int = 0

    def valor(self, kpi: str) -> float:
        return {
            "disponibilidad": self.disponibilidad,
            "eficiencia": self.eficiencia,
            "calidad": self.calidad,
            "oee": self.oee,
        }.get(kpi, 0.0)


# ── Construcción de los hechos ──────────────────────────────

def _parada_por_dia(
    fecha_ini: datetime, cierre: datetime, dias_validos: set[date]
) -> dict[date, float]:
    """
    Prorratea [fecha_ini, cierre) por día calendario, contando sólo los días L-V
    en los que la máquina efectivamente trabajó.

    Es la versión "por día" de `indicadores_service._horas_parada_en_dias`, que
    devuelve un único total. Misma condición día a día, de modo que la suma de
    este dict es idéntica al total que calcula aquella función.
    """
    if cierre <= fecha_ini:
        return {}
    out: dict[date, float] = {}
    cursor = fecha_ini
    while cursor < cierre:
        end_of_day = (cursor + timedelta(days=1)).replace(
            hour=0, minute=0, second=0, microsecond=0
        )
        chunk_end = min(cierre, end_of_day)
        d = cursor.date()
        if d.weekday() <= 4 and d in dias_validos:
            out[d] = out.get(d, 0.0) + (chunk_end - cursor).total_seconds() / 3600.0
        cursor = chunk_end
    return out


def _catalogo_maquinas(
    db: Session,
    ids: set[int],
    maquina_id: Optional[int] = None,
    ruta_id: Optional[int] = None,
) -> dict[int, MaquinaInfo]:
    """
    Máquinas del universo, excluyendo las de estado 'no disponible' — mismo
    criterio que `indicadores_service._maquinas_universo`.
    """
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
        {
            c.Id: c.centro
            for c in db.query(CentroCostos).filter(CentroCostos.Id.in_(centro_ids)).all()
        }
        if centro_ids else {}
    )

    out: dict[int, MaquinaInfo] = {}
    for m in maquinas:
        cap = m.capacidad_hora or 0
        out[m.Id] = MaquinaInfo(
            maquina_id=m.Id,
            nombre=m.nombre,
            capacidad_hora=cap,
            cuenta_capacidad=bool(getattr(m, "calcula_capacidad", True)) and cap > 0,
            ruta_id=m.rutas_siesa_id,
            ruta_nombre=rutas.get(m.rutas_siesa_id),
            centro_id=m.centro_costos_id,
            centro_nombre=centros.get(m.centro_costos_id),
        )
    return out


def build_hechos(
    db: Session,
    inicio: datetime,
    fin: datetime,
    maquina_id: Optional[int] = None,
    ruta_id: Optional[int] = None,
) -> HechosBundle:
    """
    Construye la tabla de hechos diaria de [inicio, fin] en 5 queries:
      1. producción agrupada por (máquina, día)
      2. catálogo de máquinas (+ rutas, + centros: 2 queries pequeñas de lookup)
      3. tickets de mantenimiento del rango
      4. catálogo de motivos/asuntos

    Devuelve un bundle del que cuelgan todos los cortes posteriores.
    """
    # ── 1. Producción por (máquina, día) ──
    q = db.query(
        RegistroProduccion.maquina,
        cast(RegistroProduccion.fecha, SADate).label("dia"),
        func.sum(func.coalesce(RegistroProduccion.produccion, 0)),
        func.sum(func.coalesce(RegistroProduccion.clase_b, 0)),
        func.sum(func.coalesce(RegistroProduccion.desecho, 0)),
        func.count(RegistroProduccion.Id),
    ).filter(
        RegistroProduccion.fecha >= inicio,
        RegistroProduccion.fecha <= fin,
    )
    if maquina_id is not None:
        q = q.filter(RegistroProduccion.maquina == maquina_id)
    rows = q.group_by(
        RegistroProduccion.maquina, cast(RegistroProduccion.fecha, SADate)
    ).all()

    ids_prod = {r[0] for r in rows if r[0] is not None}
    maquinas = _catalogo_maquinas(db, ids_prod, maquina_id, ruta_id)

    hechos: list[HechoDia] = []
    dias_validos: dict[int, set[date]] = {}
    for mid, dia, buena, clase_b, desecho, n_reg in rows:
        if mid is None or dia is None or mid not in maquinas:
            continue
        d = dia if isinstance(dia, date) else dia.date()
        dias_validos.setdefault(mid, set()).add(d)
        hechos.append(HechoDia(
            maquina_id=mid,
            dia=d,
            # `tuvo_registros=True` siempre: por definición este día tiene producción.
            horas_operativas=_horas_operativas_dia(d, True),
            horas_parada=0.0,
            buena=int(buena or 0),
            clase_b=int(clase_b or 0),
            desecho_raw=int(desecho or 0),
            n_registros=int(n_reg or 0),
        ))

    # ── 2. Paradas de mantenimiento, prorrateadas por día ──
    paradas, parada_por_maq_dia = _build_paradas(
        db, inicio, fin, set(maquinas), dias_validos
    )
    for h in hechos:
        h.horas_parada = parada_por_maq_dia.get((h.maquina_id, h.dia), 0.0)

    motivos = {m.Id: (m.motivo or "").strip() for m in db.query(MotivoMantenimiento).all()}
    asuntos = {a.Id: (a.asunto or "").strip() for a in db.query(AsuntoMantenimiento).all()}

    return HechosBundle(
        inicio=inicio,
        fin=fin,
        hechos=hechos,
        maquinas=maquinas,
        paradas=paradas,
        motivos=motivos,
        asuntos=asuntos,
    )


def _build_paradas(
    db: Session,
    inicio: datetime,
    fin: datetime,
    maquina_ids: set[int],
    dias_validos: dict[int, set[date]],
) -> tuple[list[ParadaEvento], dict[tuple[int, date], float]]:
    """
    Tickets de mantenimiento iniciados en el rango, con las mismas reglas de
    cierre que `indicadores_service._horas_parada_por_maquina`:
      - Cancelado           → se descarta, no es una parada real.
      - Con fecha_solucion  → se usa, acotada a `fin`.
      - Sin fecha + abierto → cuenta hasta `fin`.
      - Sin fecha + cerrado → se cierra al fin del día de inicio (dato incompleto
                              de AppSheet; no se estira hasta fin de mes).
    """
    q = db.query(
        SolicitudMantenimiento.Id,
        SolicitudMantenimiento.row_maquina,
        SolicitudMantenimiento.fecha,
        SolicitudMantenimiento.fecha_solucion,
        SolicitudMantenimiento.row_estado,
        SolicitudMantenimiento.row_motivo,
        SolicitudMantenimiento.row_asunto,
    ).filter(
        SolicitudMantenimiento.fecha >= inicio,
        SolicitudMantenimiento.fecha <= fin,
    )

    eventos: list[ParadaEvento] = []
    por_maq_dia: dict[tuple[int, date], float] = {}

    for tid, mid, f_ini, f_fin, estado, motivo, asunto in q.all():
        if mid is None or f_ini is None or mid not in maquina_ids:
            continue
        if estado == ESTADO_CANCELADO:
            continue

        abierto = False
        if f_fin is not None:
            cierre = min(f_fin, fin)
        elif estado == ESTADO_EN_PROCESO:
            cierre = fin
            abierto = True
        else:
            cierre = min(_fin_del_dia(f_ini), fin)
        if cierre <= f_ini:
            continue

        por_dia = _parada_por_dia(f_ini, cierre, dias_validos.get(mid, set()))
        horas = sum(por_dia.values())
        for d, h in por_dia.items():
            por_maq_dia[(mid, d)] = por_maq_dia.get((mid, d), 0.0) + h

        eventos.append(ParadaEvento(
            ticket_id=tid,
            maquina_id=mid,
            motivo_id=motivo,
            asunto_id=asunto,
            inicio=f_ini,
            cierre=cierre,
            horas=horas,
            abierto=abierto,
            por_dia=por_dia,
        ))

    return eventos, por_maq_dia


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


# ── Rollup ──────────────────────────────────────────────────

def celdas(
    bundle: HechosBundle,
    bucket_fn: Callable[[date], str] = clave_mes,
    hechos: Optional[Iterable[HechoDia]] = None,
) -> list[Celda]:
    """Agrega los hechos diarios al nivel (máquina, bucket)."""
    acc: dict[tuple[int, str], Celda] = {}
    for h in (hechos if hechos is not None else bundle.hechos):
        info = bundle.maquinas.get(h.maquina_id)
        if info is None:
            continue
        b = bucket_fn(h.dia)
        c = acc.get((h.maquina_id, b))
        if c is None:
            c = Celda(
                maquina_id=h.maquina_id,
                bucket=b,
                capacidad_hora=info.capacidad_hora,
                cuenta_capacidad=info.cuenta_capacidad,
            )
            acc[(h.maquina_id, b)] = c
        c.horas_operativas += h.horas_operativas
        c.horas_parada_bruta += h.horas_parada
        c.buena += h.buena
        c.clase_b += h.clase_b
        c.desecho_raw += h.desecho_raw
        c.n_registros += h.n_registros
        c.dias += 1
    return list(acc.values())


def kpis(cs: Iterable[Celda]) -> KpiSet:
    """
    Suma numeradores y denominadores de un conjunto de celdas y calcula los
    cuatro KPIs. Nunca promedia porcentajes.
    """
    r = KpiSet()
    maquinas: set[int] = set()
    for c in cs:
        maquinas.add(c.maquina_id)
        r.horas_operativas += c.horas_operativas
        r.horas_parada += c.horas_parada
        r.buena += c.buena
        r.clase_b += c.clase_b
        r.desecho_raw += c.desecho_raw
        r.produccion_real += c.produccion_real_cap
        r.produccion_teorica += c.produccion_teorica
        r.n_registros += c.n_registros
        r.dias += c.dias
    r.n_maquinas = len(maquinas)

    # Calidad: desecho en Kg → unidades, convertido UNA vez sobre el total del
    # bucket (convertir por día y sumar acumularía error de redondeo).
    r.desecho_und = round(r.desecho_raw * 1000.0 / GRAMOS_POR_UNIDAD_DESECHO)
    r.produccion_total = r.buena + r.clase_b + r.desecho_und

    if r.horas_operativas > 0:
        r.disponibilidad = round(
            max(0.0, (r.horas_operativas - r.horas_parada) / r.horas_operativas) * 100, 1
        )
    if r.produccion_teorica > 0:
        r.eficiencia = round(r.produccion_real / r.produccion_teorica * 100, 1)
    if r.produccion_total > 0:
        r.calidad = round(r.buena / r.produccion_total * 100, 1)

    r.oee = round(
        (r.disponibilidad / 100.0) * (r.eficiencia / 100.0) * (r.calidad / 100.0) * 100, 1
    )
    return r


def kpis_por_maquina(cs: Iterable[Celda]) -> dict[int, KpiSet]:
    """KPIs de cada máquina dentro del conjunto de celdas dado."""
    por_maq: dict[int, list[Celda]] = {}
    for c in cs:
        por_maq.setdefault(c.maquina_id, []).append(c)
    return {mid: kpis(lst) for mid, lst in por_maq.items()}


def kpis_por_bucket(cs: Iterable[Celda]) -> dict[str, KpiSet]:
    """KPIs de cada bucket temporal."""
    por_b: dict[str, list[Celda]] = {}
    for c in cs:
        por_b.setdefault(c.bucket, []).append(c)
    return {b: kpis(lst) for b, lst in por_b.items()}


def tiene_base(k: KpiSet, kpi: str) -> bool:
    """
    ¿La máquina tiene base suficiente para que este KPI signifique algo?
    Replica las exclusiones de los `compute_*`: sin horas no hay disponibilidad,
    sin capacidad no hay eficiencia, sin producción no hay calidad, y el OEE por
    máquina sólo existe en la intersección de los tres.
    """
    if kpi == "disponibilidad":
        return k.horas_operativas > 0
    if kpi == "eficiencia":
        return k.produccion_teorica > 0
    if kpi == "calidad":
        return k.produccion_total > 0
    if kpi == "oee":
        return k.horas_operativas > 0 and k.produccion_teorica > 0 and k.produccion_total > 0
    return False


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
