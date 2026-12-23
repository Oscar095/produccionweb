"""
Indicadores de producción (Indicadores → Producción).

Fuente: `dbo.registro_produccion` tal como se reporta. `produccion` son las
unidades buenas; clase B y desecho también van en unidades (misma convención que
Calidad). Total = buenas + clase B + desecho.

Turno = el que contiene la hora del registro: T1 06–14, T2 14–22, T3 22–06. La
producción se reporta al final del turno (picos ~13 h, ~21 h y ~05 h), así que
la hora del registro cae dentro de su turno. Día = fecha calendario del registro,
igual que en los demás indicadores.

Grupo de la máquina: semiproceso si el tipo_inv de su centro de costos contiene
1410 (impresión, troquelado), si no producto terminado (formación). Sumar los dos
mezcla unidades de productos distintos; por eso se puede acotar por grupo.

Eficiencia (pensada para operarios): producción real / producción teórica de las
máquinas que atendió, turno por turno. Cada (turno, máquina) con registros aporta
`capacidad_hora × 8 h`; si en ese turno y máquina registró más de un operario, las
8 h se reparten por partes iguales entre ellos. Una operaria suele atender varias
máquinas a la vez (hasta 6 por turno), y cada una suma su base. Producción real =
buenas + clase B + desecho, como en Eficiencia del OEE, y se excluyen igual las
máquinas sin capacidad (`calcula_capacidad = False` o `capacidad_hora <= 0`).
Diferencia con el OEE: allí la base de la máquina es el día de planta (L 18 h,
M-V 24 h…) aunque no se hayan cubierto los tres turnos; aquí sólo cuentan los
turnos en los que hubo producción, porque un turno sin personal no es del
operario. Las paradas tampoco se descuentan (igual que en el OEE).

El T3 (22–06) se identifica por el día en que empieza: un registro a las 05 h es
del turno que arrancó la noche anterior. El día del registro (dimensión "día")
sigue siendo la fecha calendario.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Iterable, Optional

from sqlalchemy.orm import Session

from models.production import CentroCostos, Maquina, PersonalPlanta, RegistroProduccion

TURNOS = {1: "T1 · 06–14", 2: "T2 · 14–22", 3: "T3 · 22–06"}
HORAS_TURNO = 8.0
DIMENSIONES = ("maquina", "operario", "lider", "turno", "ruta", "dia", "semana", "mes")
GRUPOS = ("terminado", "semiproceso")

_DIAS = ["Lun", "Mar", "Mié", "Jue", "Vie", "Sáb", "Dom"]
_MESES = ["", "Ene", "Feb", "Mar", "Abr", "May", "Jun", "Jul", "Ago", "Sep", "Oct", "Nov", "Dic"]


def turno_de(ts: datetime) -> int:
    h = ts.hour
    if 6 <= h < 14:
        return 1
    if 14 <= h < 22:
        return 2
    return 3


def dia_del_turno(ts: datetime) -> date:
    """Día en que empezó el turno del registro: antes de las 06 h es el T3 de la noche anterior."""
    return (ts - timedelta(days=1)).date() if ts.hour < 6 else ts.date()


@dataclass
class Registro:
    dia: date
    turno: int
    maquina_id: int
    operario_id: Optional[int]
    lider_id: Optional[int]
    buena: int
    clase_b: int
    desecho: int
    dia_turno: Optional[date] = None
    # Eficiencia: parte del registro en la base de su (turno, máquina). 0 si la
    # máquina no cuenta capacidad.
    real_cap: int = 0               # buenas + clase B + desecho
    horas_maquina: float = 0.0
    teorica: float = 0.0            # capacidad_hora × horas_maquina

    @property
    def turno_id(self) -> tuple[date, int]:
        return (self.dia_turno or self.dia, self.turno)


@dataclass
class Catalogo:
    maquinas: dict[int, tuple[str, Optional[int], str]] = field(default_factory=dict)  # id -> (nombre, ruta, grupo)
    capacidad: dict[int, int] = field(default_factory=dict)   # und/h; 0 = no cuenta para eficiencia
    rutas: dict[int, str] = field(default_factory=dict)
    personas: dict[int, str] = field(default_factory=dict)


def _grupo(tipo_inv: Optional[str]) -> str:
    return "semiproceso" if "1410" in (tipo_inv or "") else "terminado"


def cargar(
    db: Session,
    desde: datetime,
    hasta: datetime,
    maquina_ids: Optional[set[int]] = None,
    grupo: Optional[str] = None,
) -> tuple[list[Registro], Catalogo]:
    """Registros de producción de [desde, hasta] acotados a máquinas y grupo."""
    from models.planning import RutaSiesa

    cat = Catalogo()
    centros = {c.Id: c.tipo_inv for c in db.query(CentroCostos.Id, CentroCostos.tipo_inv).all()}
    for m in db.query(Maquina).all():
        cat.maquinas[m.Id] = (m.nombre, m.rutas_siesa_id, _grupo(centros.get(m.centro_costos_id)))
        cap = m.capacidad_hora or 0
        cat.capacidad[m.Id] = cap if (bool(getattr(m, "calcula_capacidad", True)) and cap > 0) else 0
    cat.rutas = {r.id: r.nombre_ruta for r in db.query(RutaSiesa.id, RutaSiesa.nombre_ruta).all()}

    q = db.query(
        RegistroProduccion.fecha,
        RegistroProduccion.maquina,
        RegistroProduccion.operario,
        RegistroProduccion.lider_turno,
        RegistroProduccion.produccion,
        RegistroProduccion.clase_b,
        RegistroProduccion.desecho,
    ).filter(RegistroProduccion.fecha >= desde, RegistroProduccion.fecha <= hasta)
    if maquina_ids is not None:
        q = q.filter(RegistroProduccion.maquina.in_(list(maquina_ids) or [-1]))

    regs: list[Registro] = []
    for fecha, mid, op, lider, prod, cb, des in q.all():
        if fecha is None or mid is None:
            continue
        if grupo and cat.maquinas.get(mid, ("", None, "terminado"))[2] != grupo:
            continue
        regs.append(Registro(
            dia=fecha.date(), turno=turno_de(fecha), maquina_id=mid,
            operario_id=op, lider_id=lider,
            buena=int(prod or 0), clase_b=int(cb or 0), desecho=int(des or 0),
            dia_turno=dia_del_turno(fecha),
        ))
    _repartir_base(regs, cat)

    ids ={r.operario_id for r in regs if r.operario_id} | {r.lider_id for r in regs if r.lider_id}
    if ids:
        cat.personas = {
            p.Id: (p.nombre_operario or "").strip()
            for p in db.query(PersonalPlanta.Id, PersonalPlanta.nombre_operario)
            .filter(PersonalPlanta.Id.in_(list(ids))).all()
        }
    return regs, cat


def _repartir_base(regs: list[Registro], cat: Catalogo) -> None:
    """
    Reparte la base de eficiencia (capacidad × 8 h por turno y máquina) entre
    los registros: por partes iguales entre los operarios de esa celda y, dentro
    de un operario, entre sus registros. Así cualquier agrupación (operario,
    máquina, turno, día…) suma la base correcta sin contar dos veces una celda.
    """
    operarios: dict[tuple, set] = defaultdict(set)
    n_regs: Counter = Counter()
    for r in regs:
        celda = (*r.turno_id, r.maquina_id)
        operarios[celda].add(r.operario_id)
        n_regs[(celda, r.operario_id)] += 1
    for r in regs:
        cap = cat.capacidad.get(r.maquina_id, 0)
        if cap <= 0:
            continue
        celda = (*r.turno_id, r.maquina_id)
        r.horas_maquina = HORAS_TURNO / len(operarios[celda]) / n_regs[(celda, r.operario_id)]
        r.teorica = cap * r.horas_maquina
        r.real_cap = r.buena + r.clase_b + r.desecho


def _clave(r: Registro, dim: str, cat: Catalogo) -> tuple[str, str]:
    """(clave, etiqueta) del registro en la dimensión."""
    if dim == "maquina":
        return str(r.maquina_id), cat.maquinas.get(r.maquina_id, (f"#{r.maquina_id}",))[0]
    if dim in ("operario", "lider"):
        pid = r.operario_id if dim == "operario" else r.lider_id
        if not pid:
            return "0", "Sin registrar"
        return str(pid), cat.personas.get(pid) or f"#{pid}"
    if dim == "turno":
        return str(r.turno), TURNOS[r.turno]
    if dim == "ruta":
        rid = cat.maquinas.get(r.maquina_id, ("", None, ""))[1]
        return str(rid or 0), cat.rutas.get(rid, "Sin ruta") if rid else "Sin ruta"
    if dim == "dia":
        d = r.dia
        return d.isoformat(), f"{_DIAS[d.weekday()]} {d.day:02d} {_MESES[d.month]}"
    if dim == "semana":
        y, w, _ = r.dia.isocalendar()
        return f"{y}-W{w:02d}", f"Sem {w}"
    if dim == "mes":
        return f"{r.dia.year}-{r.dia.month:02d}", f"{_MESES[r.dia.month]} {str(r.dia.year)[2:]}"
    raise ValueError(f"dimensión no soportada: {dim}")


@dataclass
class Acumulado:
    clave: str
    etiqueta: str
    buena: int = 0
    clase_b: int = 0
    desecho: int = 0
    registros: int = 0
    turnos: set = field(default_factory=set)      # (día de inicio del turno, turno)
    dias: set = field(default_factory=set)
    maquinas: set = field(default_factory=set)
    desde: Optional[date] = None
    hasta: Optional[date] = None
    real_cap: int = 0
    horas_maquina: float = 0.0
    teorica: float = 0.0

    def sumar(self, r: Registro) -> None:
        self.buena += r.buena
        self.clase_b += r.clase_b
        self.desecho += r.desecho
        self.registros += 1
        self.real_cap += r.real_cap
        self.horas_maquina += r.horas_maquina
        self.teorica += r.teorica
        self.turnos.add(r.turno_id)
        self.dias.add(r.dia)
        self.maquinas.add(r.maquina_id)
        self.desde = min(self.desde or r.dia, r.dia)
        self.hasta = max(self.hasta or r.dia, r.dia)

    @property
    def total(self) -> int:
        return self.buena + self.clase_b + self.desecho

    def fila(self, total_buena: int) -> dict:
        t = self.total
        etiqueta = self.etiqueta
        if self.clave[4:6] == "-W" and self.desde and self.hasta:   # semana: con sus días
            etiqueta = (f"{etiqueta} ({self.desde.day:02d}–{self.hasta.day:02d} "
                        f"{_MESES[self.hasta.month]})")
        return {
            "clave": self.clave,
            "etiqueta": etiqueta,
            "buena": self.buena,
            "clase_b": self.clase_b,
            "desecho": self.desecho,
            "total": t,
            "pct_calidad": round(self.buena / t * 100, 1) if t else None,
            "registros": self.registros,
            "turnos": len(self.turnos),
            "dias": len(self.dias),
            "maquinas": len(self.maquinas),
            "prom_turno": round(self.buena / len(self.turnos)) if self.turnos else None,
            "pct_participacion": round(self.buena / total_buena * 100, 1) if total_buena else 0.0,
            "eficiencia": round(self.real_cap / self.teorica * 100, 1) if self.teorica > 0 else None,
            "produccion_real": self.real_cap,
            "produccion_teorica": round(self.teorica),
            "horas_maquina": round(self.horas_maquina, 1),
        }


_ORDEN_TIEMPO = ("dia", "semana", "mes", "turno")


def agrupar(regs: Iterable[Registro], dim: str, cat: Catalogo) -> tuple[list[dict], dict]:
    """Filas por la dimensión (ordenadas) y la fila de totales."""
    grupos: dict[str, Acumulado] = {}
    total = Acumulado(clave="total", etiqueta="Total")
    for r in regs:
        clave, etiqueta = _clave(r, dim, cat)
        a = grupos.get(clave)
        if a is None:
            a = grupos[clave] = Acumulado(clave=clave, etiqueta=etiqueta)
        a.sumar(r)
        total.sumar(r)

    if dim in _ORDEN_TIEMPO:
        orden = sorted(grupos.values(), key=lambda a: a.clave)
    else:
        orden = sorted(grupos.values(), key=lambda a: (-a.buena, a.etiqueta.lower()))
    filas = [a.fila(total.buena) for a in orden]
    return filas, total.fila(total.buena)


def filtrar(regs: list[Registro], dim: str, clave: str, cat: Catalogo) -> list[Registro]:
    """Registros cuya clave en `dim` es `clave` (para desglosar una fila)."""
    return [r for r in regs if _clave(r, dim, cat)[0] == clave]
