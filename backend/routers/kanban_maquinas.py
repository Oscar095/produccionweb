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
from models.planning import Asignacion, MaquinaPrioridad, RutaSiesa, Usuario
from models.production import CentroCostos, Maquina, OpNumero
from schemas.planning import (
    MaqColumnaOut, MaqDisponibleOut, MaqNivelIn, MaqOpOut, MaqOpsIn,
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
    de su parte (la OP repartida entre las máquinas que la tienen)."""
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
    for docto, asigs in por_op.items():
        op = renglones.get(docto)
        if op is None:
            continue
        cap_total = sum(caps.get(a.maquina_id, 0) for a in asigs)
        for a in asigs:
            horas = _horas_parte(_pendiente(op), caps.get(a.maquina_id, 0), cap_total)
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

    # 1) Cola de cada máquina: horas de su parte de cada OP y cuándo la termina.
    ahora = datetime.utcnow()
    colas: Dict[int, list] = {}
    carga_de: Dict[int, float] = {}
    fin_partes: Dict[Tuple[str, int], List[datetime]] = defaultdict(list)
    for m, _, _, _ in maquinas:
        ruta = ruta_de[m.Id]
        cap = cap_de[m.Id]
        cursor, carga, cola = ahora, 0.0, []
        for a in por_maquina[m.Id]:
            op = renglones[ruta][a.op_docto]
            pend = _pendiente(op)
            con = maquinas_de_op[(ruta, a.op_docto)]
            cap_total = sum(cap_de[x] for x in con)
            parte = round(pend * cap / cap_total) if cap_total else pend
            horas = _horas_parte(pend, cap, cap_total)
            fin = None
            if horas is not None:
                if horas > 0:
                    cursor = add_operative_hours(cursor, horas)
                    carga += horas
                fin = cursor
                fin_partes[(ruta, a.op_docto)].append(fin)
            cola.append((a, op, pend, parte, horas, fin, con, cap_total))
        colas[m.Id] = cola
        carga_de[m.Id] = carga

    # 2) Tarjetas: la OP termina cuando la última máquina acaba su parte.
    columnas: List[MaqColumnaOut] = []
    for m, r, estado, tipo_inv in maquinas:
        ruta = ruta_de[m.Id]
        cap = cap_de[m.Id]
        ops: List[MaqOpOut] = []
        for orden, (a, op, pend, parte, horas, fin, con, cap_total) in enumerate(colas[m.Id], 1):
            fines = fin_partes.get((ruta, a.op_docto))
            fin_op = max(fines) if fines else None
            entrega = op.f851_fecha_terminacion
            ops.append(MaqOpOut(
                op_docto=a.op_docto,
                orden=orden,
                item=op.item,
                marca=op.marca,
                calibre=op.ext1,
                clientes=op.clientes,
                cantidad=op.cantidad,
                cant_consumida=op.cant_consumida,
                pendiente=pend,
                pendiente_maquina=parte,
                participacion=round(cap / cap_total * 100, 1) if cap_total else 100.0,
                compartida_con=[nombre_de[x] for x in con if x != m.Id],
                pct_completado=_pct(op),
                horas=horas,
                fecha_entrega=entrega,
                fin_maquina=fin,
                fin_estimado=fin_op,
                llega_tarde=bool(fin_op and entrega and pend > 0 and fin_op.date() > entrega.date()),
                completada=pend <= 0 and (op.cantidad or 0) > 0,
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
    salida = []
    for docto, op in renglones.items():
        pend = _pendiente(op)
        if docto in en_esta or pend <= 0:
            continue
        otras = en_otras.get(docto, [])
        cap_total = cap + sum(hermanas[x].capacidad_hora or 0 for x in otras)
        salida.append(MaqDisponibleOut(
            op_docto=docto,
            item=op.item,
            marca=op.marca,
            clientes=op.clientes,
            cantidad=op.cantidad,
            pendiente=pend,
            horas=_horas_parte(pend, cap, cap_total),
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
    estaba repartida, las demás máquinas de la ruta se quedan con su parte."""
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
    db.commit()
    return {"ok": True, "quitadas": quitadas}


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
