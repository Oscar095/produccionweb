"""
Kanban por Máquina (Planeación → "Kanban por Máquina").

Una columna por máquina con ruta Siesa. Las OPs se programan a mano en cada
máquina (botón "+") y se guardan en planeacion.asignaciones: maquina_id,
op_docto y prioridad = orden de trabajo (1 = la siguiente). Cada máquina tiene
un nivel de prioridad (normal / alto / muy alto) en planeacion.maquina_prioridad:
si falta personal, los supervisores atienden primero las de nivel muy alto.

De cada OP se muestra el renglón que va por la ruta de la máquina
(ruta_op == nombre de la ruta). Una OP puede estar en varias máquinas de la misma
ruta a la vez: se reparte entre ellas según su capacidad (cada una hace
pendiente × su capacidad / capacidad total, así todas tardan pendiente / capacidad
total) y la OP termina cuando la última acaba su parte.

Parcial: de una OP larga se puede programar solo una parte (planeacion.op_parciales,
una fila por ruta y OP). La carga y la fecha de terminación se calculan con lo que
falta del parcial en vez de todo el pendiente. Lo producido del parcial se cuenta
desde que se puso (cant_consumida − consumida_inicial). Cumplido el parcial, la OP
sigue en la máquina pero al final de la lista y sin sumar carga, hasta que se le
ponga otro parcial o se quite (y vuelve a programarse todo lo que falta).

Impreso / troquelado: la OP se hace en impresión → troquelado → formación. Los dos
primeros son componentes de semiproceso (renglones 1410K: el polyboard impreso y la
hojilla). Cada tarjeta trae su avance (etapas): completo si el renglón está cumplido en
Siesa (o ya se entregó todo), parcial si ya tiene entregas.
"""
from collections import defaultdict
from datetime import datetime
from typing import Dict, List, Optional, Tuple

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import String, cast, func
from sqlalchemy.orm import Session

from auth import require_permiso
from database import get_db
from models.maintenance import EstadoMaquina
from models.planning import Asignacion, MaquinaPrioridad, OpParcial, RutaSiesa, Usuario
from models.production import CentroCostos, Maquina, OpNumero
from schemas.planning import (
    MaqColumnaOut, MaqComponenteOut, MaqDisponibleOut, MaqEtapaOut, MaqNivelIn, MaqOpDetalleOut,
    MaqOpOut, MaqOpsIn, MaqParcialIn,
)
from services.working_hours import add_operative_hours

router = APIRouter(prefix="/api/planning/kanban-maquinas", tags=["planning"])

NIVEL_ORDEN = {"muy_alto": 0, "alto": 1, "normal": 2}
NO_DISPONIBLE = "no disponible"   # estado de máquina que no se programa

puede_ver = require_permiso("planeacion", "puede_ver")
puede_editar = require_permiso("planeacion", "puede_editar")


# ── utilidades ─────────────────────────────────────────────────

def _txt(v) -> str:
    return str(v).strip() if v is not None else ""


def _pendiente(op: OpNumero) -> int:
    return max((op.cantidad or 0) - (op.cant_consumida or 0), 0)


def _pct(op: OpNumero) -> float:
    cant = op.cantidad or 0
    return round(min((op.cant_consumida or 0) / cant * 100, 100), 1) if cant else 0.0


def _fmt(n: int) -> str:
    return f"{n:,}".replace(",", ".")


def _parciales(db: Session, rutas_ids, doctos=None) -> Dict[Tuple[int, int], OpParcial]:
    """{(ruta, OP): parcial} de esas rutas (y OPs, si se indican)."""
    q = db.query(OpParcial).filter(OpParcial.rutas_siesa_id.in_(list(rutas_ids)))
    if doctos is not None:
        q = q.filter(OpParcial.op_docto.in_(list(doctos)))
    return {(p.rutas_siesa_id, p.op_docto): p for p in q}


def _plan(op: OpNumero, parcial: Optional[OpParcial]) -> Tuple[int, Optional[int], bool]:
    """Qué se programa de la OP: (unidades a producir, producidas del parcial, parcial
    cumplido). Sin parcial se programa todo el pendiente; con parcial, lo que le falta."""
    pend = _pendiente(op)
    if parcial is None:
        return pend, None, False
    hechas = max((op.cant_consumida or 0) - (parcial.consumida_inicial or 0), 0)
    falta = max(parcial.cantidad - hechas, 0)
    return min(falta, pend), min(hechas, parcial.cantidad), falta <= 0


def _asignaciones_op(db: Session, rutas_siesa_id: int, op_docto: int) -> List[Asignacion]:
    """Asignaciones activas de la OP en las máquinas de la ruta."""
    return (
        db.query(Asignacion)
        .join(Maquina, Maquina.Id == Asignacion.maquina_id)
        .filter(
            Maquina.rutas_siesa_id == rutas_siesa_id,
            Asignacion.op_docto == op_docto,
            Asignacion.suspendida == False,  # noqa: E712
        )
        .all()
    )


def _al_final(db: Session, asignaciones: List[Asignacion]) -> None:
    """Pasa esas asignaciones al final del orden de trabajo de su máquina (una OP con
    el parcial cumplido ya se ve al final; si vuelve a programarse, queda ahí)."""
    for a in asignaciones:
        ultima = db.query(func.max(Asignacion.prioridad)).filter(
            Asignacion.maquina_id == a.maquina_id, Asignacion.suspendida == False,  # noqa: E712
        ).scalar() or 0
        a.prioridad = ultima + 1


def _renglones_por_ruta(db: Session, rutas: set) -> Dict[str, Dict[int, OpNumero]]:
    """{ruta: {docto: renglón}} de las OPs abiertas (estados=1) que van por esas rutas.
    Si una OP tuviera dos renglones en la misma ruta, se toma el del producto (1430K)
    o, si no, el de más unidades pendientes."""
    nombres = {n for n in rutas if n}
    if not nombres:
        return {}
    filas = (
        db.query(OpNumero)
        .filter(cast(OpNumero.ruta_op, String(200)).in_(list(nombres)), OpNumero.estados == 1)
        .all()
    )

    def peso(op: OpNumero) -> tuple:
        return ("1430K" in _txt(op.tipo_inv).upper(), _pendiente(op))

    por_ruta: Dict[str, Dict[int, OpNumero]] = defaultdict(dict)
    for op in filas:
        ruta = _txt(op.ruta_op)
        actual = por_ruta[ruta].get(op.docto)
        if actual is None or peso(op) > peso(actual):
            por_ruta[ruta][op.docto] = op
    return por_ruta


def _etapa(op: OpNumero) -> Optional[str]:
    """Qué componente de semiproceso es el renglón. Siesa no lo marca: los dos son 1410K.
    Se ve por el ítem (POLYBOARD IMPRE… = impresión, HOJILLA… = troquelado) y, si el
    ítem no lo dice, por la ruta (IMPRESION POLYBOARD, TROQUELADO PUNCHING, TROQUELADORA ANILLOS)."""
    item, ruta = _txt(op.item).upper(), _txt(op.ruta_op).upper()
    if item.startswith("POLYBOARD"):
        return "impresion"
    if item.startswith("HOJ"):
        return "troquelado"
    if "IMPRES" in ruta:
        return "impresion"
    if "TROQUEL" in ruta:
        return "troquelado"
    return None


def _renglon_cumplido(op: OpNumero) -> bool:
    cant = op.cantidad or 0
    return (
        (op.estados is not None and op.estados != 1)
        or _txt(op.estado_siesa).lower() == "cumplido"
        or (cant > 0 and (op.cant_consumida or 0) >= cant)
    )


def _estado_renglon(op: OpNumero) -> str:
    if _renglon_cumplido(op):
        return "completo"
    return "parcial" if (op.cant_consumida or 0) > 0 else "pendiente"


def _etapas(db: Session, doctos) -> Dict[int, List[MaqEtapaOut]]:
    """{OP: [impresión, troquelado]}: si ya se imprimió / troqueló, según sus renglones de
    semiproceso. completo = el renglón está cumplido en Siesa (o se entregó todo);
    parcial = ya tiene entregas (bajó lo pendiente); pendiente = nada entregado."""
    doctos = list(doctos)
    acum: Dict[Tuple[int, str], dict] = {}
    for i in range(0, len(doctos), 1000):          # SQL Server: máx. 2100 parámetros
        filas = (
            db.query(OpNumero)
            .filter(OpNumero.docto.in_(doctos[i:i + 1000]), OpNumero.tipo_inv.like("IN1410K%"))
            .all()
        )
        for op in filas:
            etapa = _etapa(op)
            if etapa is None:
                continue
            a = acum.setdefault((op.docto, etapa), {"cant": 0, "ent": 0, "todos": True, "alguno": False})
            entregado = op.cant_consumida or 0
            cumplido = _renglon_cumplido(op)
            a["cant"] += op.cantidad or 0
            a["ent"] += entregado
            a["todos"] = a["todos"] and cumplido
            a["alguno"] = a["alguno"] or cumplido or entregado > 0

    por_op: Dict[int, List[MaqEtapaOut]] = defaultdict(list)
    for (docto, etapa), a in sorted(acum.items(), key=lambda kv: (kv[0][0], kv[0][1] != "impresion")):
        por_op[docto].append(MaqEtapaOut(
            etapa=etapa,
            estado="completo" if a["todos"] else "parcial" if a["alguno"] else "pendiente",
            cantidad=a["cant"],
            entregado=a["ent"],
        ))
    return por_op


def _maquina_y_ruta(db: Session, maquina_id: int) -> Tuple[Maquina, RutaSiesa]:
    fila = (
        db.query(Maquina, RutaSiesa)
        .join(RutaSiesa, RutaSiesa.id == Maquina.rutas_siesa_id)
        .filter(Maquina.Id == maquina_id)
        .first()
    )
    if not fila:
        raise HTTPException(status_code=404, detail="Máquina no encontrada o sin ruta Siesa asociada")
    return fila


def _grupo(tipo_inv) -> str:
    """Semiproceso (impresión, troquelado) si el centro de costos de la máquina es de
    inventario semielaborado (IN1410K); si no, producto terminado (IN1430K)."""
    return "semiproceso" if "1410" in _txt(tipo_inv).upper() else "terminado"


def _hermanas(db: Session, rutas_siesa_id: int) -> Dict[int, Maquina]:
    """Máquinas de la ruta que se pueden programar (las "No Disponible" no salen en el tablero)."""
    filas = (
        db.query(Maquina, EstadoMaquina.estado_descripcion)
        .outerjoin(EstadoMaquina, EstadoMaquina.Id == Maquina.estado)
        .filter(Maquina.rutas_siesa_id == rutas_siesa_id)
        .all()
    )
    return {m.Id: m for m, estado in filas if _txt(estado).lower() != NO_DISPONIBLE}


def _horas_parte(pendiente: int, cap: int, cap_total: int) -> Optional[float]:
    """Horas de una máquina para su parte de la OP. La parte es proporcional a su
    capacidad (pendiente × cap / cap_total), así que tarda pendiente / cap_total."""
    return round(pendiente / cap_total, 2) if cap and cap_total else None


def _recalcular_fin_plan(db: Session, rutas_siesa_id: int, renglones: Dict[int, OpNumero], doctos) -> None:
    """fecha_fin_plan de cada asignación de esas OPs en la ruta = su inicio + las horas
    de su parte (la OP, o lo que falta de su parcial, repartida entre las máquinas que la tienen)."""
    caps = {mid: m.capacidad_hora or 0 for mid, m in _hermanas(db, rutas_siesa_id).items()}
    filas = (
        db.query(Asignacion)
        .filter(
            Asignacion.maquina_id.in_(list(caps)),
            Asignacion.op_docto.in_(list(doctos)),
            Asignacion.suspendida == False,  # noqa: E712
        )
        .all()
    )
    por_op: Dict[int, List[Asignacion]] = defaultdict(list)
    for a in filas:
        por_op[a.op_docto].append(a)
    parciales = _parciales(db, [rutas_siesa_id], list(por_op)) if por_op else {}
    for docto, asigs in por_op.items():
        op = renglones.get(docto)
        if op is None:
            continue
        a_producir, _, _ = _plan(op, parciales.get((rutas_siesa_id, docto)))
        cap_total = sum(caps.get(a.maquina_id, 0) for a in asigs)
        for a in asigs:
            horas = _horas_parte(a_producir, caps.get(a.maquina_id, 0), cap_total)
            a.fecha_fin_plan = add_operative_hours(a.fecha_inicio_plan, horas) if horas else a.fecha_inicio_plan


# ── tablero ────────────────────────────────────────────────────

@router.get("", response_model=List[MaqColumnaOut])
def get_kanban_maquinas(db: Session = Depends(get_db), _=Depends(puede_ver)):
    """Una columna por máquina con ruta: nivel de prioridad, OPs programadas en
    orden de trabajo, carga en horas y cuántas OPs de su ruta faltan por programar.
    Orden: semiproceso (impresión, troquelado) antes que producto terminado; dentro
    de cada grupo, disponibles primero, luego muy alto → alto → normal, luego orden de la ruta."""
    maquinas = (
        db.query(Maquina, RutaSiesa, EstadoMaquina.estado_descripcion, CentroCostos.tipo_inv)
        .join(RutaSiesa, RutaSiesa.id == Maquina.rutas_siesa_id)
        .outerjoin(EstadoMaquina, EstadoMaquina.Id == Maquina.estado)
        .outerjoin(CentroCostos, CentroCostos.Id == Maquina.centro_costos_id)
        .all()
    )
    # Las máquinas "No Disponible" no se programan: no salen en el tablero (sus OPs
    # cuentan como sin máquina). Las "En Mantenimiento" sí salen, atenuadas.
    maquinas = [f for f in maquinas if _txt(f[2]).lower() != NO_DISPONIBLE]
    if not maquinas:
        return []

    ids = [m.Id for m, _, _, _ in maquinas]
    ruta_de = {m.Id: _txt(r.nombre_ruta) for m, r, _, _ in maquinas}
    renglones = _renglones_por_ruta(db, set(ruta_de.values()))

    niveles = {
        p.maquina_id: p
        for p in db.query(MaquinaPrioridad).filter(MaquinaPrioridad.maquina_id.in_(ids))
    }
    autores_ids = {p.actualizado_por for p in niveles.values() if p.actualizado_por}
    autores = (
        {u.id: u.nombre for u in db.query(Usuario).filter(Usuario.id.in_(autores_ids))}
        if autores_ids else {}
    )

    asignaciones = (
        db.query(Asignacion)
        .filter(Asignacion.maquina_id.in_(ids), Asignacion.suspendida == False)  # noqa: E712
        .order_by(Asignacion.prioridad, Asignacion.id)
        .all()
    )
    por_maquina: Dict[int, List[Asignacion]] = defaultdict(list)
    maquinas_de_op: Dict[Tuple[str, int], List[int]] = defaultdict(list)   # (ruta, OP) -> máquinas
    for a in asignaciones:
        ruta = ruta_de.get(a.maquina_id, "")
        if a.op_docto in renglones.get(ruta, {}):       # las OPs ya cerradas no se muestran
            por_maquina[a.maquina_id].append(a)
            maquinas_de_op[(ruta, a.op_docto)].append(a.maquina_id)
    programadas: Dict[str, set] = defaultdict(set)     # ruta -> OPs con máquina
    for ruta, docto in maquinas_de_op:
        programadas[ruta].add(docto)

    cap_de = {m.Id: m.capacidad_hora or 0 for m, _, _, _ in maquinas}
    nombre_de = {m.Id: _txt(m.nombre) or str(m.Id) for m, _, _, _ in maquinas}
    parciales = _parciales(db, {r.id for _, r, _, _ in maquinas})

    # 1) Cola de cada máquina: horas de su parte de cada OP (o de lo que falta de su
    #    parcial) y cuándo la termina. Las de parcial cumplido van al final sin sumar carga.
    ahora = datetime.utcnow()
    colas: Dict[int, list] = {}
    carga_de: Dict[int, float] = {}
    fin_partes: Dict[Tuple[str, int], List[datetime]] = defaultdict(list)
    for m, r, _, _ in maquinas:
        ruta = ruta_de[m.Id]
        cap = cap_de[m.Id]
        cursor, carga, cola, al_final = ahora, 0.0, [], []
        for a in por_maquina[m.Id]:
            op = renglones[ruta][a.op_docto]
            parcial = parciales.get((r.id, a.op_docto))
            a_producir, _, cumplido = plan = _plan(op, parcial)
            con = maquinas_de_op[(ruta, a.op_docto)]
            cap_total = sum(cap_de[x] for x in con)
            if cumplido:
                al_final.append((a, op, parcial, plan, 0, None, None, con, cap_total))
                continue
            parte = round(a_producir * cap / cap_total) if cap_total else a_producir
            horas = _horas_parte(a_producir, cap, cap_total)
            fin = None
            if horas is not None:
                if horas > 0:
                    cursor = add_operative_hours(cursor, horas)
                    carga += horas
                fin = cursor
                fin_partes[(ruta, a.op_docto)].append(fin)
            cola.append((a, op, parcial, plan, parte, horas, fin, con, cap_total))
        colas[m.Id] = cola + al_final
        carga_de[m.Id] = carga

    # 2) Tarjetas: la OP termina cuando la última máquina acaba su parte.
    etapas = _etapas(db, {docto for _, docto in maquinas_de_op})
    columnas: List[MaqColumnaOut] = []
    for m, r, estado, tipo_inv in maquinas:
        ruta = ruta_de[m.Id]
        cap = cap_de[m.Id]
        ops: List[MaqOpOut] = []
        for orden, (a, op, parcial, plan, parte, horas, fin, con, cap_total) in enumerate(colas[m.Id], 1):
            a_producir, producido, cumplido = plan
            pend = _pendiente(op)
            fines = fin_partes.get((ruta, a.op_docto))
            fin_op = max(fines) if fines else None
            entrega = op.f851_fecha_terminacion
            ops.append(MaqOpOut(
                op_docto=a.op_docto,
                orden=orden,
                item=op.item,
                marca=op.marca,
                calibre=_txt(op.ext2) or None,
                clientes=op.clientes,
                cantidad=op.cantidad,
                cant_consumida=op.cant_consumida,
                pendiente=pend,
                parcial=parcial.cantidad if parcial else None,
                parcial_producido=producido,
                parcial_cumplido=cumplido,
                a_producir=a_producir,
                pendiente_maquina=parte,
                participacion=round(cap / cap_total * 100, 1) if cap_total else 100.0,
                compartida_con=[nombre_de[x] for x in con if x != m.Id],
                pct_completado=_pct(op),
                horas=horas,
                fecha_entrega=entrega,
                fin_maquina=fin,
                fin_estimado=fin_op,
                llega_tarde=bool(fin_op and entrega and a_producir > 0 and fin_op.date() > entrega.date()),
                completada=pend <= 0 and (op.cantidad or 0) > 0,
                etapas=etapas.get(a.op_docto, []),
            ))
        carga = carga_de[m.Id]

        sin_programar = sum(
            1 for d, op in renglones.get(ruta, {}).items()
            if _pendiente(op) > 0 and d not in programadas[ruta]
        )
        nivel = niveles.get(m.Id)
        estado_txt = _txt(estado) or None
        columnas.append(MaqColumnaOut(
            maquina_id=m.Id,
            maquina_nombre=_txt(m.nombre) or str(m.Id),
            ruta_id=r.id,
            ruta_nombre=ruta or str(r.id),
            capacidad_hora=cap,
            grupo=_grupo(tipo_inv),
            estado=estado_txt,
            disponible=estado_txt is None or estado_txt.lower() == "disponible",
            nivel=nivel.nivel if nivel and nivel.nivel in NIVEL_ORDEN else "normal",
            nivel_por=autores.get(nivel.actualizado_por) if nivel else None,
            nivel_at=nivel.actualizado_at if nivel else None,
            carga_horas=round(carga, 1),
            sin_programar=sin_programar,
            ops=ops,
        ))

    orden_ruta = {r.id: (r.orden if r.orden is not None else 9999) for _, r, _, _ in maquinas}
    columnas.sort(key=lambda c: (
        c.grupo != "semiproceso", not c.disponible, NIVEL_ORDEN[c.nivel],
        orden_ruta.get(c.ruta_id, 9999), c.ruta_nombre.lower(), c.maquina_nombre.lower(),
    ))
    return columnas


@router.get("/op/{op_docto}", response_model=MaqOpDetalleOut)
def detalle_op(op_docto: int, db: Session = Depends(get_db), _=Depends(puede_ver)):
    """Detalle de la OP para el botón de información de la tarjeta: pedido (PK), cliente
    y cada componente (impresión → troquelado → formación) con su estado y fechas en Siesa.
    El vendedor no se muestra: la consulta de Siesa (API_OPS_PRODUCCION) no lo trae."""
    filas = db.query(OpNumero).filter(OpNumero.docto == op_docto).order_by(OpNumero.Id).all()
    if not filas:
        raise HTTPException(status_code=404, detail=f"No se encontró la OP {op_docto}")

    def etapa_de(op: OpNumero) -> Optional[str]:
        tipo = _txt(op.tipo_inv).upper()
        if "1430K" in tipo:
            return "formacion"
        return _etapa(op) if "1410K" in tipo else None

    orden = {"impresion": 0, "troquelado": 1, "formacion": 2}
    componentes = sorted(
        (
            MaqComponenteOut(
                etapa=etapa_de(op),
                item=op.item,
                tipo_inv=op.tipo_inv,
                ruta=_txt(op.ruta_op) or None,
                estado_siesa=op.estado_siesa,
                estado=_estado_renglon(op),
                cantidad=op.cantidad or 0,
                entregado=op.cant_consumida or 0,
                pendiente=_pendiente(op),
                fecha_terminacion=op.f851_fecha_terminacion,
                fecha_cumplida=op.fecha_cumplida,
            )
            for op in filas
        ),
        key=lambda c: orden.get(c.etapa, 9),
    )
    # Pedido, cliente, marca y entrega vienen en el renglón del producto terminado.
    producto = next((op for op in filas if "1430K" in _txt(op.tipo_inv).upper()), filas[0])

    def dato(campo: str):
        v = getattr(producto, campo)
        return v if v else next((getattr(op, campo) for op in filas if getattr(op, campo)), None)

    # Calibre = ext2 (código de Siesa, p. ej. K012). La consulta de OPs no lo trae: solo lo
    # tienen las OPs heredadas de dbo.op_numeros o si la consulta agrega la columna.
    calibre = next((c for c in (_txt(op.ext2) for op in (producto, *filas)) if c), None)

    return MaqOpDetalleOut(
        op_docto=op_docto,
        pedidos=dato("pedidos"),
        clientes=dato("clientes"),
        marca=dato("marca"),
        calibre=calibre,
        fecha_docto=min((op.created_at for op in filas if op.created_at), default=None),
        fecha_entrega=producto.f851_fecha_terminacion,
        en_siesa=any(_txt(op.fuente) != "historial" for op in filas),
        componentes=componentes,
    )


@router.get("/{maquina_id}/disponibles", response_model=List[MaqDisponibleOut])
def ops_disponibles(maquina_id: int, db: Session = Depends(get_db), _=Depends(puede_editar)):
    """OPs abiertas con unidades pendientes en la ruta de la máquina que no están
    programadas en ella. Si ya están en otras máquinas de la ruta, se indica cuáles:
    agregarlas aquí reparte la OP entre todas (las horas ya vienen repartidas).
    Primero las que no tienen máquina, por fecha de entrega."""
    maquina, ruta_obj = _maquina_y_ruta(db, maquina_id)
    ruta = _txt(ruta_obj.nombre_ruta)
    renglones = _renglones_por_ruta(db, {ruta}).get(ruta, {})
    if not renglones:
        return []

    hermanas = _hermanas(db, maquina.rutas_siesa_id)
    en_esta, en_otras = set(), defaultdict(list)
    for a in (
        db.query(Asignacion)
        .filter(
            Asignacion.maquina_id.in_(list(hermanas)),
            Asignacion.op_docto.in_(list(renglones)),
            Asignacion.suspendida == False,  # noqa: E712
        )
        .order_by(Asignacion.id)
    ):
        if a.maquina_id == maquina_id:
            en_esta.add(a.op_docto)
        elif a.maquina_id not in en_otras[a.op_docto]:
            en_otras[a.op_docto].append(a.maquina_id)

    cap = maquina.capacidad_hora or 0
    parciales = _parciales(db, [ruta_obj.id], list(renglones))
    salida = []
    for docto, op in renglones.items():
        pend = _pendiente(op)
        if docto in en_esta or pend <= 0:
            continue
        # Si la OP ya tiene un parcial en curso en la ruta, se programa lo que falta de él.
        a_producir, _, cumplido = _plan(op, parciales.get((ruta_obj.id, docto)))
        otras = en_otras.get(docto, [])
        cap_total = cap + sum(hermanas[x].capacidad_hora or 0 for x in otras)
        salida.append(MaqDisponibleOut(
            op_docto=docto,
            item=op.item,
            marca=op.marca,
            clientes=op.clientes,
            cantidad=op.cantidad,
            pendiente=pend,
            horas=_horas_parte(pend if cumplido else a_producir, cap, cap_total),
            fecha_entrega=op.f851_fecha_terminacion,
            created_at=op.created_at,
            programada_en_ids=otras,
            programada_en=" + ".join(_txt(hermanas[x].nombre) for x in otras) or None,
        ))
    salida.sort(key=lambda o: (bool(o.programada_en_ids), o.fecha_entrega or datetime.max, o.op_docto))
    return salida


@router.post("/{maquina_id}/ops")
def agregar_ops(
    maquina_id: int,
    body: MaqOpsIn,
    db: Session = Depends(get_db),
    _=Depends(puede_editar),
):
    """Programa OPs al final del orden de trabajo de la máquina. Si alguna ya está en
    otras máquinas de la misma ruta, queda en todas y se reparte según su capacidad."""
    maquina, ruta_obj = _maquina_y_ruta(db, maquina_id)
    ruta = _txt(ruta_obj.nombre_ruta)
    doctos = list(dict.fromkeys(body.op_doctos))
    if not doctos:
        raise HTTPException(status_code=400, detail="No se enviaron OPs")

    renglones = _renglones_por_ruta(db, {ruta}).get(ruta, {})
    fuera = [d for d in doctos if d not in renglones]
    if fuera:
        raise HTTPException(
            status_code=400,
            detail=f"Estas OPs no están abiertas en la ruta {ruta}: {', '.join(map(str, fuera))}",
        )

    ya_aqui = set()
    for a in db.query(Asignacion).filter(
        Asignacion.maquina_id == maquina_id, Asignacion.op_docto.in_(doctos),
    ):
        if a.suspendida:
            db.delete(a)          # se vuelve a programar desde cero
        else:
            ya_aqui.add(a.op_docto)

    ultima = db.query(func.max(Asignacion.prioridad)).filter(
        Asignacion.maquina_id == maquina_id, Asignacion.suspendida == False,  # noqa: E712
    ).scalar() or 0
    ahora = datetime.utcnow()
    agregadas = 0
    for d in doctos:
        if d in ya_aqui:
            continue
        ultima += 1
        db.add(Asignacion(
            op_docto=d,
            maquina_id=maquina_id,
            fecha_inicio_plan=ahora,
            fecha_fin_plan=ahora,         # se calcula abajo con el reparto
            prioridad=ultima,
        ))
        agregadas += 1
    db.flush()
    _recalcular_fin_plan(db, maquina.rutas_siesa_id, renglones, doctos)

    hermanas = _hermanas(db, maquina.rutas_siesa_id)
    repartidas = {
        a.op_docto
        for a in db.query(Asignacion).filter(
            Asignacion.maquina_id.in_([x for x in hermanas if x != maquina_id]),
            Asignacion.op_docto.in_(doctos),
            Asignacion.suspendida == False,  # noqa: E712
        )
    }
    db.commit()
    return {"ok": True, "agregadas": agregadas, "repartidas": len(repartidas)}


@router.delete("/{maquina_id}/ops/{op_docto}")
def quitar_op(
    maquina_id: int,
    op_docto: int,
    db: Session = Depends(get_db),
    _=Depends(puede_editar),
):
    """Saca la OP de la programación de la máquina (la OP sigue abierta en Siesa). Si
    estaba repartida, las demás máquinas de la ruta se quedan con su parte. Si ya no
    queda en ninguna máquina de la ruta, se borra también su parcial."""
    quitadas = (
        db.query(Asignacion)
        .filter(Asignacion.maquina_id == maquina_id, Asignacion.op_docto == op_docto)
        .delete(synchronize_session=False)
    )
    fila = db.query(Maquina.rutas_siesa_id, RutaSiesa.nombre_ruta).join(
        RutaSiesa, RutaSiesa.id == Maquina.rutas_siesa_id,
    ).filter(Maquina.Id == maquina_id).first()
    if fila:
        ruta = _txt(fila.nombre_ruta)
        renglones = _renglones_por_ruta(db, {ruta}).get(ruta, {})
        _recalcular_fin_plan(db, fila.rutas_siesa_id, renglones, [op_docto])
        if not _asignaciones_op(db, fila.rutas_siesa_id, op_docto):
            db.query(OpParcial).filter(
                OpParcial.rutas_siesa_id == fila.rutas_siesa_id, OpParcial.op_docto == op_docto,
            ).delete(synchronize_session=False)
    db.commit()
    return {"ok": True, "quitadas": quitadas}


@router.put("/{maquina_id}/ops/{op_docto}/parcial")
def poner_parcial(
    maquina_id: int,
    op_docto: int,
    body: MaqParcialIn,
    db: Session = Depends(get_db),
    usuario: Usuario = Depends(puede_editar),
):
    """Programa solo un parcial de la OP: `cantidad` unidades más, contadas desde
    ahora. Vale para todas las máquinas de la ruta que tienen la OP (se reparte igual
    que la OP). Si ya hay un parcial en curso, cambia su cantidad y conserva lo que ya
    se produjo de él. La carga y la fecha de terminación salen de lo que falta del parcial."""
    maquina, ruta_obj = _maquina_y_ruta(db, maquina_id)
    ruta = _txt(ruta_obj.nombre_ruta)
    asigs = _asignaciones_op(db, ruta_obj.id, op_docto)
    if not any(a.maquina_id == maquina_id for a in asigs):
        raise HTTPException(status_code=404, detail=f"La OP {op_docto} no está programada en esta máquina")
    renglones = _renglones_por_ruta(db, {ruta}).get(ruta, {})
    op = renglones.get(op_docto)
    if op is None:
        raise HTTPException(status_code=400, detail=f"La OP {op_docto} ya no está abierta en la ruta {ruta}")
    pend = _pendiente(op)
    if pend <= 0:
        raise HTTPException(status_code=400, detail="La OP ya produjo todo lo ordenado: no queda nada para un parcial")

    p = db.get(OpParcial, (ruta_obj.id, op_docto))
    _, producido, cumplido = _plan(op, p)
    en_curso = p is not None and not cumplido
    maximo = pend + (producido or 0) if en_curso else pend
    if body.cantidad > maximo:
        detalle = " (lo que le falta a la OP más lo ya producido del parcial)" if en_curso and producido else ", lo que le falta a la OP"
        raise HTTPException(status_code=400, detail=f"El parcial no puede pasar de {_fmt(maximo)} unidades{detalle}")

    if cumplido:
        _al_final(db, asigs)        # vuelve a programarse al final, donde ya se veía
    if p is None:
        p = OpParcial(rutas_siesa_id=ruta_obj.id, op_docto=op_docto)
        db.add(p)
    if not en_curso:                # parcial nuevo: se cuenta desde lo que la OP lleva hoy
        p.consumida_inicial = op.cant_consumida or 0
    p.cantidad = body.cantidad
    p.actualizado_por = usuario.id
    p.actualizado_at = datetime.utcnow()
    db.flush()
    _recalcular_fin_plan(db, maquina.rutas_siesa_id, renglones, [op_docto])
    db.commit()
    return {"ok": True, "op_docto": op_docto, "cantidad": body.cantidad}


@router.delete("/{maquina_id}/ops/{op_docto}/parcial")
def quitar_parcial(
    maquina_id: int,
    op_docto: int,
    db: Session = Depends(get_db),
    _=Depends(puede_editar),
):
    """Quita el parcial: se vuelve a programar todo lo que le falta a la OP, en todas
    las máquinas de la ruta que la tienen."""
    maquina, ruta_obj = _maquina_y_ruta(db, maquina_id)
    p = db.get(OpParcial, (ruta_obj.id, op_docto))
    if p is None:
        return {"ok": True, "quitado": False}
    ruta = _txt(ruta_obj.nombre_ruta)
    renglones = _renglones_por_ruta(db, {ruta}).get(ruta, {})
    op = renglones.get(op_docto)
    if op is not None and _plan(op, p)[2]:
        _al_final(db, _asignaciones_op(db, ruta_obj.id, op_docto))
    db.delete(p)
    db.flush()
    _recalcular_fin_plan(db, maquina.rutas_siesa_id, renglones, [op_docto])
    db.commit()
    return {"ok": True, "quitado": True}


@router.put("/{maquina_id}/orden")
def ordenar_ops(
    maquina_id: int,
    body: MaqOpsIn,
    db: Session = Depends(get_db),
    _=Depends(puede_editar),
):
    """Guarda el orden de trabajo (resultado de arrastrar y soltar). Las OPs de la
    máquina que no vienen en la lista (p. ej. ya cerradas) quedan al final."""
    asignaciones = (
        db.query(Asignacion)
        .filter(Asignacion.maquina_id == maquina_id, Asignacion.suspendida == False)  # noqa: E712
        .order_by(Asignacion.prioridad, Asignacion.id)
        .all()
    )
    posicion = {d: i for i, d in enumerate(dict.fromkeys(body.op_doctos))}
    asignaciones.sort(key=lambda a: (posicion.get(a.op_docto, len(posicion)), a.prioridad, a.id))
    for i, a in enumerate(asignaciones, 1):
        a.prioridad = i
    db.commit()
    return {"ok": True, "ordenadas": len(asignaciones)}


@router.put("/{maquina_id}/nivel")
def cambiar_nivel(
    maquina_id: int,
    body: MaqNivelIn,
    db: Session = Depends(get_db),
    usuario: Usuario = Depends(puede_editar),
):
    """Nivel de prioridad de la máquina: normal, alto o muy alto."""
    _maquina_y_ruta(db, maquina_id)
    fila = db.get(MaquinaPrioridad, maquina_id)
    if fila:
        fila.nivel = body.nivel
        fila.actualizado_por = usuario.id
        fila.actualizado_at = datetime.utcnow()
    else:
        db.add(MaquinaPrioridad(
            maquina_id=maquina_id, nivel=body.nivel,
            actualizado_por=usuario.id, actualizado_at=datetime.utcnow(),
        ))
    db.commit()
    return {"ok": True, "maquina_id": maquina_id, "nivel": body.nivel}
