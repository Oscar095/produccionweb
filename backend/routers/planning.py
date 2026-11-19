import os
import re
from datetime import datetime, timedelta
from typing import List, Optional
import httpx
from fastapi import APIRouter, Depends, Query, HTTPException
from sqlalchemy import cast, String, func
from sqlalchemy.orm import Session
from database import get_db
from auth import get_current_user, require_roles, require_permiso
from models.production import Maquina, OpNumero
from models.planning import Asignacion, ParadaProgramada, Usuario, KanbanPrioridad, KanbanCheck, RutaSiesa, TurnoProgramado
from schemas.planning import (
    AsignacionCreate, AsignacionUpdate, AsignacionOut,
    PrioridadBulkItem, SuspenderOrdenIn,
    ParadaProgramadaCreate, ParadaProgramadaOut,
    CapacidadMaquinaOut,
    KanbanColumnaOut, KanbanOrdenOut, KanbanBulkPrioridadIn,
    KanbanCheckOut, KanbanCheckToggleIn,
    OpAbiertaOut, CerrarMasivoIn, CerrarMasivoOut,
    SemanaTurnosIn, SemanaTurnosOut, MaquinaTurnosOut,
)
from services.planning_engine import get_capacidad_semana, get_feasibility
from services.working_hours import add_operative_hours

router = APIRouter(prefix="/api/planning", tags=["planning"])


def _calc_fecha_fin_plan(
    db: Session,
    op_docto: int,
    maquina_id: int,
    fecha_inicio_plan: datetime,
) -> datetime:
    """
    Calcula fecha_fin_plan a partir de la cantidad pendiente de la OP y la
    capacidad_hora de la máquina, sumando horas operativas (Lun-Vie 24h, sin
    sábados ni domingos). Si no hay datos suficientes para calcular, devuelve
    la misma fecha_inicio_plan (el caller debe decidir el fallback).
    """
    op = db.query(OpNumero).filter(OpNumero.docto == op_docto).first()
    maq = db.query(Maquina).filter(Maquina.Id == maquina_id).first()
    if not op or not maq or not maq.capacidad_hora:
        return fecha_inicio_plan
    pendiente = max((op.cantidad or 0) - (op.cant_consumida or 0), 0)
    if pendiente <= 0:
        return fecha_inicio_plan
    horas = pendiente / maq.capacidad_hora
    return add_operative_hours(fecha_inicio_plan, horas)


def _asignacion_to_out(a: Asignacion, db: Session) -> AsignacionOut:
    maq = db.query(Maquina).filter(Maquina.Id == a.maquina_id).first()
    op  = db.query(OpNumero).filter(OpNumero.docto == a.op_docto).first()
    cant = op.cantidad if op else None
    consumida = op.cant_consumida if op else None
    estado_op = None
    pct = None
    if op:
        c = cant or 0
        cons = consumida or 0
        estado_op = "Pendiente" if cons <= 0 else ("Completado" if cons >= c else "En proceso")
        pct = round(min(cons / c * 100, 100), 1) if c else 0.0
    horas = None
    if op and maq and op.cantidad and maq.capacidad_hora:
        horas = round(op.cantidad / maq.capacidad_hora, 2)
    return AsignacionOut(
        id=a.id,
        op_docto=a.op_docto,
        maquina_id=a.maquina_id,
        maquina_nombre=maq.nombre if maq else None,
        fecha_inicio_plan=a.fecha_inicio_plan,
        fecha_fin_plan=a.fecha_fin_plan,
        prioridad=a.prioridad,
        suspendida=a.suspendida,
        motivo_suspension=a.motivo_suspension,
        item=op.item if op else None,
        marca=op.marca if op else None,
        calibre=op.ext2 if op else None,
        fecha_entrega=op.f851_fecha_terminacion if op else None,
        cantidad=cant,
        cant_consumida=consumida,
        estado_op=estado_op,
        pct_completado=pct,
        horas_estimadas=horas,
    )


@router.get("/board")
def get_board(
    maquina_id: Optional[int] = None,
    db: Session = Depends(get_db),
    _=Depends(get_current_user),
):
    """Tablero Kanban por máquina. Agrupa las asignaciones activas por máquina,
    ordenadas por prioridad (y OpNumero.created_at como tiebreaker)."""
    # Subquery: one row per docto with its earliest created_at (op_numeros has
    # multiple rows per docto — producto real + componentes).
    op_created_sq = (
        db.query(
            OpNumero.docto.label("docto"),
            func.min(OpNumero.created_at).label("created_at"),
        )
        .group_by(OpNumero.docto)
        .subquery()
    )

    q = db.query(Asignacion).outerjoin(
        op_created_sq, op_created_sq.c.docto == Asignacion.op_docto
    ).filter(Asignacion.suspendida == False)  # noqa: E712
    if maquina_id:
        q = q.filter(Asignacion.maquina_id == maquina_id)

    asignaciones = q.order_by(
        Asignacion.maquina_id,
        Asignacion.prioridad,
        op_created_sq.c.created_at.asc(),
    ).all()

    board: dict = {}
    for a in asignaciones:
        key = str(a.maquina_id)
        if key not in board:
            maq = db.query(Maquina).filter(Maquina.Id == a.maquina_id).first()
            board[key] = {
                "maquina_id": a.maquina_id,
                "maquina_nombre": maq.nombre if maq else str(a.maquina_id),
                "capacidad_hora": maq.capacidad_hora if maq else 0,
                "ordenes": [],
            }
        out = _asignacion_to_out(a, db)
        if out.estado_op == "Completado":
            continue
        board[key]["ordenes"].append(out.model_dump())

    board = {k: v for k, v in board.items() if v["ordenes"]}
    return {"columnas": list(board.values())}


@router.get("/kanban")
def get_kanban(
    db: Session = Depends(get_db),
    _=Depends(get_current_user),
):
    """
    Tablero Kanban por Ruta SIESA.
    Una columna por ruta; las OPs se asocian por nombre de ruta.
    Máquinas en estado "No Disponible" se excluyen.
    La columna usa la máquina de menor Id como representante para el sistema de prioridades.
    """
    from models.maintenance import EstadoMaquina
    from collections import defaultdict
    from sqlalchemy import func as sqlfunc

    maquinas = (
        db.query(Maquina)
        .join(EstadoMaquina, EstadoMaquina.Id == Maquina.estado)
        .filter(
            Maquina.rutas_siesa_id.isnot(None),
            sqlfunc.lower(cast(EstadoMaquina.estado_descripcion, String(200))) != 'no disponible',
        )
        .all()
    )
    if not maquinas:
        return {"columnas": []}

    # Group machines by rutas_siesa_id
    grupos: dict[int, list[Maquina]] = defaultdict(list)
    for m in maquinas:
        grupos[m.rutas_siesa_id].append(m)

    ruta_ids = list(grupos.keys())
    rutas = db.query(RutaSiesa).filter(RutaSiesa.id.in_(ruta_ids)).all()
    id_to_ruta = {r.id: r for r in rutas}

    # Sort route groups by RutaSiesa.orden ASC
    ruta_ids_sorted = sorted(
        ruta_ids,
        key=lambda rid: (id_to_ruta[rid].orden if rid in id_to_ruta and id_to_ruta[rid].orden is not None else 9999),
    )

    nombres_ruta = [id_to_ruta[rid].nombre_ruta for rid in ruta_ids_sorted if rid in id_to_ruta and id_to_ruta[rid].nombre_ruta]

    if not nombres_ruta:
        ops = []
    else:
        ops = (
            db.query(OpNumero)
            .filter(
                cast(OpNumero.ruta_op, String(200)).in_(nombres_ruta),
                OpNumero.estados == 1,
            )
            .all()
        )

    ops_by_ruta_nombre: dict[str, list[OpNumero]] = {}
    for op in ops:
        key = str(op.ruta_op) if op.ruta_op is not None else ""
        ops_by_ruta_nombre.setdefault(key, []).append(op)

    # Build priority map using representative machine (lowest Id) per route
    all_maq_ids = [m.Id for m in maquinas]
    op_doctos = [op.docto for op in ops]
    prio_map: dict[tuple[int, int], int] = {}
    if all_maq_ids and op_doctos:
        prios = (
            db.query(KanbanPrioridad)
            .filter(
                KanbanPrioridad.maquina_id.in_(all_maq_ids),
                KanbanPrioridad.op_docto.in_(op_doctos),
            )
            .all()
        )
        prio_map = {(p.maquina_id, p.op_docto): p.prioridad for p in prios}

    check_map: dict[int, KanbanCheck] = {}
    if op_doctos:
        checks = db.query(KanbanCheck).filter(KanbanCheck.op_docto.in_(op_doctos)).all()
        check_map = {c.op_docto: c for c in checks}

    columnas = []
    for ruta_id in ruta_ids_sorted:
        ruta_obj = id_to_ruta.get(ruta_id)
        if not ruta_obj:
            continue

        grupo_maquinas = sorted(grupos[ruta_id], key=lambda m: m.Id)
        representative = grupo_maquinas[0]
        rep_id = representative.Id
        capacidad_total = sum(m.capacidad_hora or 0 for m in grupo_maquinas)
        nombre_ruta = ruta_obj.nombre_ruta or str(ruta_id)
        maquinas_nombres = sorted([m.nombre for m in grupo_maquinas if m.nombre])

        ops_ruta = ops_by_ruta_nombre.get(nombre_ruta, [])

        def _sort_key(op: OpNumero, _rep_id: int = rep_id):
            prio = prio_map.get((_rep_id, op.docto))
            return (
                0 if prio is not None else 1,
                prio if prio is not None else 0,
                op.f851_fecha_terminacion or datetime.max,
            )

        ops_sorted = sorted(ops_ruta, key=_sort_key)

        cursor = datetime.utcnow()
        ordenes = []
        for op in ops_sorted:
            cant = op.cantidad or 0
            cons = op.cant_consumida or 0
            estado_op = "Pendiente" if cons <= 0 else ("Completado" if cons >= cant else "En proceso")
            pct = round(min(cons / cant * 100, 100), 1) if cant else 0.0
            horas = round(op.cantidad / representative.capacidad_hora, 2) if op.cantidad and representative.capacidad_hora else None
            chk = check_map.get(op.docto)
            checks_out = KanbanCheckOut(
                impresion=chk.impresion if chk else False,
                troquelado=chk.troquelado if chk else False,
                formacion=chk.formacion if chk else False,
                bodega=chk.bodega if chk else False,
            )

            fecha_estimada = None
            if op.cantidad and representative.capacidad_hora:
                horas_calc = 0.0
                if not checks_out.impresion:  horas_calc += 48.0
                if not checks_out.troquelado: horas_calc += 48.0
                if not checks_out.formacion:  horas_calc += op.cantidad / representative.capacidad_hora
                if not checks_out.bodega:     horas_calc += 24.0
                fin_natural = add_operative_hours(cursor, horas_calc)
                f851 = op.f851_fecha_terminacion
                bumped = False
                if f851 is not None and fin_natural < f851:
                    fin_natural = f851
                    bumped = True
                fecha_estimada = fin_natural
                cursor = fin_natural
                f851_str = f851.date().isoformat() if f851 else "None"
                print(f"[KANBAN] ruta={nombre_ruta[:20]:<20} op={op.docto} horas={horas_calc:6.1f} fin={fin_natural.date()} f851={f851_str} bumped={bumped}")

            ordenes.append(KanbanOrdenOut(
                op_docto=op.docto,
                item=op.item,
                marca=op.marca,
                calibre=op.ext1,
                cantidad=op.cantidad,
                cant_consumida=op.cant_consumida,
                estado_op=estado_op,
                pct_completado=pct,
                horas_estimadas=horas,
                fecha_entrega=op.f851_fecha_terminacion,
                fecha_entrega_estimada=fecha_estimada,
                created_at=op.created_at,
                prioridad=prio_map.get((rep_id, op.docto)),
                checks=checks_out,
            ).model_dump())

        columnas.append(KanbanColumnaOut(
            maquina_id=rep_id,
            maquina_nombre=nombre_ruta,
            capacidad_hora=capacidad_total,
            rutas_siesa=nombre_ruta,
            maquinas_en_ruta=maquinas_nombres,
            ordenes=ordenes,
        ).model_dump())

    return {"columnas": columnas}


@router.delete("/kanban/prioridades/{maquina_id}")
def reset_kanban_prioridades(
    maquina_id: int,
    db: Session = Depends(get_db),
    _=Depends(require_roles("Administrador", "Supervisor")),
):
    """Elimina todas las prioridades manuales de una máquina, volviendo al
    orden default (por fecha de terminación ASC)."""
    eliminadas = (
        db.query(KanbanPrioridad)
        .filter(KanbanPrioridad.maquina_id == maquina_id)
        .delete(synchronize_session=False)
    )
    db.commit()
    return {"ok": True, "eliminadas": eliminadas}


@router.patch("/kanban/prioridades")
def bulk_kanban_prioridades(
    body: KanbanBulkPrioridadIn,
    db: Session = Depends(get_db),
    _=Depends(require_roles("Administrador", "Supervisor")),
):
    """Upsert bulk de prioridades manuales del Kanban por máquina."""
    actualizadas = 0
    for item in body.items:
        row = (
            db.query(KanbanPrioridad)
            .filter(
                KanbanPrioridad.maquina_id == body.maquina_id,
                KanbanPrioridad.op_docto == item.op_docto,
            )
            .first()
        )
        if row:
            row.prioridad = item.prioridad
        else:
            db.add(KanbanPrioridad(
                maquina_id=body.maquina_id,
                op_docto=item.op_docto,
                prioridad=item.prioridad,
            ))
        actualizadas += 1
    db.commit()
    return {"ok": True, "actualizadas": actualizadas}


_KANBAN_CHECK_FIELDS = {"impresion", "troquelado", "formacion", "bodega"}


@router.patch("/kanban/checks")
def toggle_kanban_check(
    body: KanbanCheckToggleIn,
    db: Session = Depends(get_db),
    _=Depends(get_current_user),
):
    """Toggle (encender/apagar) un check de etapa productiva en una OP."""
    if body.field not in _KANBAN_CHECK_FIELDS:
        raise HTTPException(400, f"field debe ser uno de {sorted(_KANBAN_CHECK_FIELDS)}")

    row = db.query(KanbanCheck).filter(KanbanCheck.op_docto == body.op_docto).first()
    if not row:
        row = KanbanCheck(op_docto=body.op_docto)
        db.add(row)
        db.flush()

    nuevo = not bool(getattr(row, body.field))
    setattr(row, body.field, nuevo)
    db.commit()
    db.refresh(row)
    return {
        "op_docto": row.op_docto,
        "checks": KanbanCheckOut(
            impresion=row.impresion,
            troquelado=row.troquelado,
            formacion=row.formacion,
            bodega=row.bodega,
        ).model_dump(),
    }


@router.post("/asignaciones", response_model=AsignacionOut)
def crear_asignacion(
    body: AsignacionCreate,
    db: Session = Depends(get_db),
    current_user: Usuario = Depends(require_roles("Administrador", "Supervisor")),
):
    payload = body.model_dump()
    # If client sent the schema default (100), push the new assignment to the
    # end of the machine column so existing priorities aren't overwritten.
    if payload.get("prioridad") == 100:
        max_p = db.query(func.max(Asignacion.prioridad)).filter(
            Asignacion.maquina_id == payload["maquina_id"]
        ).scalar() or 0
        payload["prioridad"] = max_p + 1
    # Recalcular fecha_fin_plan según capacidad de la máquina y unidades
    # pendientes de la OP, contando solo horas Lun-Vie.
    payload["fecha_fin_plan"] = _calc_fecha_fin_plan(
        db,
        op_docto=payload["op_docto"],
        maquina_id=payload["maquina_id"],
        fecha_inicio_plan=payload["fecha_inicio_plan"],
    )
    a = Asignacion(**payload)
    db.add(a)
    db.commit()
    db.refresh(a)
    return _asignacion_to_out(a, db)


@router.patch("/asignaciones/{asig_id}", response_model=AsignacionOut)
def update_asignacion(
    asig_id: int,
    body: AsignacionUpdate,
    db: Session = Depends(get_db),
    _=Depends(require_roles("Administrador", "Supervisor")),
):
    a = db.query(Asignacion).filter(Asignacion.id == asig_id).first()
    if not a:
        raise HTTPException(status_code=404, detail="Asignación no encontrada")
    changes = body.model_dump(exclude_none=True)
    for k, v in changes.items():
        setattr(a, k, v)
    # Si cambió maquina_id o fecha_inicio_plan, recalcular fecha_fin_plan
    # automáticamente (ignorando cualquier fecha_fin_plan enviada por el cliente).
    if "maquina_id" in changes or "fecha_inicio_plan" in changes:
        a.fecha_fin_plan = _calc_fecha_fin_plan(
            db,
            op_docto=a.op_docto,
            maquina_id=a.maquina_id,
            fecha_inicio_plan=a.fecha_inicio_plan,
        )
    db.commit()
    db.refresh(a)
    return _asignacion_to_out(a, db)


@router.patch("/prioridades")
def bulk_prioridades(
    items: List[PrioridadBulkItem],
    db: Session = Depends(get_db),
    _=Depends(require_roles("Administrador", "Supervisor")),
):
    """Actualiza prioridades en bulk (resultado de drag & drop)."""
    for item in items:
        a = db.query(Asignacion).filter(Asignacion.id == item.asignacion_id).first()
        if a:
            a.prioridad = item.prioridad
    db.commit()
    return {"ok": True, "actualizadas": len(items)}


@router.post("/asignaciones/reordenar-por-fecha/{maquina_id}")
def reordenar_por_fecha(
    maquina_id: int,
    db: Session = Depends(get_db),
    _=Depends(require_roles("Administrador", "Supervisor")),
):
    """Reordena todas las asignaciones de una máquina por OpNumero.created_at ASC,
    reescribiendo las prioridades 1, 2, 3, ..."""
    op_created_sq = (
        db.query(
            OpNumero.docto.label("docto"),
            func.min(OpNumero.created_at).label("created_at"),
        )
        .group_by(OpNumero.docto)
        .subquery()
    )
    rows = (
        db.query(Asignacion)
          .outerjoin(op_created_sq, op_created_sq.c.docto == Asignacion.op_docto)
          .filter(Asignacion.maquina_id == maquina_id)
          .order_by(op_created_sq.c.created_at.asc(), Asignacion.created_at.asc())
          .all()
    )
    for i, a in enumerate(rows, start=1):
        a.prioridad = i
    db.commit()
    return {"ok": True, "actualizadas": len(rows)}


@router.patch("/asignaciones/{asig_id}/suspender")
def suspender_orden(
    asig_id: int,
    body: SuspenderOrdenIn,
    db: Session = Depends(get_db),
    _=Depends(require_roles("Administrador", "Supervisor")),
):
    a = db.query(Asignacion).filter(Asignacion.id == asig_id).first()
    if not a:
        raise HTTPException(status_code=404, detail="Asignación no encontrada")
    a.suspendida = True
    a.motivo_suspension = body.motivo
    db.commit()
    return {"ok": True}


@router.patch("/asignaciones/{asig_id}/reactivar")
def reactivar_orden(
    asig_id: int,
    db: Session = Depends(get_db),
    _=Depends(require_roles("Administrador", "Supervisor")),
):
    a = db.query(Asignacion).filter(Asignacion.id == asig_id).first()
    if not a:
        raise HTTPException(status_code=404, detail="Asignación no encontrada")
    a.suspendida = False
    a.motivo_suspension = None
    db.commit()
    return {"ok": True}


@router.get("/capacidad", response_model=List[CapacidadMaquinaOut])
def capacidad_semana(
    semana: Optional[datetime] = Query(default=None),
    db: Session = Depends(get_db),
    _=Depends(get_current_user),
):
    if semana is None:
        hoy = datetime.utcnow().date()
        lunes = hoy - timedelta(days=hoy.weekday())
        semana = datetime.combine(lunes, datetime.min.time())
    return get_capacidad_semana(db, semana)


@router.get("/feasibility/{maquina_id}")
def feasibility(
    maquina_id: int,
    semana: Optional[datetime] = Query(default=None),
    db: Session = Depends(get_db),
    _=Depends(get_current_user),
):
    if semana is None:
        hoy = datetime.utcnow().date()
        lunes = hoy - timedelta(days=hoy.weekday())
        semana = datetime.combine(lunes, datetime.min.time())
    return get_feasibility(db, maquina_id, semana)


@router.get("/timeline")
def get_timeline(
    db: Session = Depends(get_db),
    _=Depends(get_current_user),
):
    """Proyección de entregas: parte de dbo.op_numeros (OPs activas con f851_fecha_terminacion)
    y superpone la asignación (máquina) cuando existe.
    Solo muestra el producto real (tipo_inv='1430K.ex') de cada OP; los otros 2 son componentes en proceso."""
    hoy = datetime.utcnow().date()

    all_ops = db.query(OpNumero).filter(
        OpNumero.f851_fecha_terminacion.isnot(None),
        OpNumero.estados == 1,
    ).all()

    # Para cada docto, preferir la fila con tipo_inv='1430K.ex' (producto real); fallback a cualquiera.
    ops_by_docto: dict[int, OpNumero] = {}
    for op in all_ops:
        existing = ops_by_docto.get(op.docto)
        is_real_product = op.tipo_inv and op.tipo_inv.lower() == "1430K.ex"
        existing_is_real = existing and existing.tipo_inv and existing.tipo_inv.lower() == "1430K.ex"
        if existing is None or (is_real_product and not existing_is_real):
            ops_by_docto[op.docto] = op

    ops = list(ops_by_docto.values())

    # Overlay: asignación activa más reciente por OP para mostrar máquina
    asigs = (
        db.query(Asignacion)
        .filter(Asignacion.suspendida == False)  # noqa: E712 — SQL Server: = 0, not IS 0
        .all()
    )
    asig_map: dict[int, Asignacion] = {}
    for a in asigs:
        prev = asig_map.get(a.op_docto)
        if not prev or (a.updated_at and prev.updated_at and a.updated_at > prev.updated_at):
            asig_map[a.op_docto] = a

    maquinas = {m.Id: m for m in db.query(Maquina).all()}

    result = []
    for op in ops:
        cant = op.cantidad or 0
        consumida = op.cant_consumida or 0
        if cant > 0 and consumida >= cant:
            continue
        fp = op.f851_fecha_terminacion
        delivery = fp.date() if hasattr(fp, 'date') else fp
        dias = (delivery - hoy).days
        estado = "Pendiente" if consumida <= 0 else "En proceso"
        pct = round(min(consumida / cant * 100, 100), 1) if cant else 0.0

        a = asig_map.get(op.docto)
        maq = maquinas.get(a.maquina_id) if a else None

        result.append({
            "asignacion_id": a.id if a else None,
            "op_docto": op.docto,
            "item": op.item,
            "marca": op.marca,
            "calibre": op.ext2,
            "maquina_nombre": maq.nombre if maq else None,
            "maquina_id": a.maquina_id if a else None,
            "delivery_date": delivery.isoformat(),
            "hoy": hoy.isoformat(),
            "dias_restantes": dias,
            "estado_op": estado,
            "pct_completado": pct,
            "cantidad": cant,
            "cant_consumida": consumida,
            "atrasada": dias < 0,
            "por_vencer": 0 <= dias <= 5,
        })

    result.sort(key=lambda r: r["delivery_date"])
    return result


@router.get("/paradas", response_model=List[ParadaProgramadaOut])
def list_paradas(db: Session = Depends(get_db), _=Depends(get_current_user)):
    paradas = db.query(ParadaProgramada).all()
    result = []
    for p in paradas:
        maq = db.query(Maquina).filter(Maquina.Id == p.maquina_id).first()
        result.append(ParadaProgramadaOut(
            id=p.id, maquina_id=p.maquina_id,
            maquina_nombre=maq.nombre if maq else None,
            inicio=p.inicio, fin=p.fin, motivo=p.motivo, tipo=p.tipo,
        ))
    return result


@router.post("/paradas", response_model=ParadaProgramadaOut)
def create_parada(
    body: ParadaProgramadaCreate,
    db: Session = Depends(get_db),
    current_user: Usuario = Depends(require_roles("Administrador", "Supervisor")),
):
    p = ParadaProgramada(**body.model_dump(), created_by=current_user.id)
    db.add(p)
    db.commit()
    db.refresh(p)
    maq = db.query(Maquina).filter(Maquina.Id == p.maquina_id).first()
    return ParadaProgramadaOut(
        id=p.id, maquina_id=p.maquina_id,
        maquina_nombre=maq.nombre if maq else None,
        inicio=p.inicio, fin=p.fin, motivo=p.motivo, tipo=p.tipo,
    )


@router.get("/ops-abiertas", response_model=List[OpAbiertaOut])
def list_ops_abiertas(
    db: Session = Depends(get_db),
    _=Depends(require_permiso("cerrar_op", "puede_ver")),
):
    """Listado plano de OPs activas (estados==1), de mas antigua a mas nueva."""
    # SQL Server no soporta NULLS LAST nativamente; usamos COALESCE con una
    # fecha lejana para empujar los NULL al final. Default: por fecha de
    # terminacion ASC (el cliente puede reordenar otras columnas).
    rows = (
        db.query(OpNumero)
        .filter(
            OpNumero.estados == 1,
            func.lower(cast(OpNumero.tipo_inv, String(50))) == "in1430k.ex",
        )
        .order_by(
            func.coalesce(OpNumero.f851_fecha_terminacion, datetime.max).asc(),
            OpNumero.docto.asc(),
        )
        .all()
    )
    return [
        OpAbiertaOut(
            docto=r.docto,
            item=r.item,
            marca=r.marca,
            cantidad=r.cantidad,
            cant_consumida=r.cant_consumida,
            ruta_op=r.ruta_op,
            f851_fecha_terminacion=r.f851_fecha_terminacion,
            created_at=r.created_at,
        )
        for r in rows
    ]


@router.post("/cerrar-op/{op_docto}")
def cerrar_op(
    op_docto: int,
    _=Depends(require_permiso("cerrar_op", "puede_ver")),
):
    """Llama al API externo de Siesa para dar por cumplida una OP."""
    url = os.getenv("API_CERRAR_OPS", "").strip()
    # Acepta ambas variantes (ConniKey/ConniToken como están en .env, o las legacy CONNI_KEY/CONNI_TOKEN)
    conni_key = (os.getenv("ConniKey") or os.getenv("CONNI_KEY") or "").strip()
    conni_token = (os.getenv("ConniToken") or os.getenv("CONNI_TOKEN") or "").strip()

    if not url or not conni_key or not conni_token:
        raise HTTPException(
            status_code=500,
            detail="API_CERRAR_OPS, ConniKey o ConniToken no configurados en .env",
        )

    headers = {
        "ConniKey": conni_key,
        "ConniToken": conni_token,
        "Content-Type": "application/json",
    }
    body = {"Documentos": [{"f850_consec_docto": str(op_docto)}]}

    try:
        with httpx.Client(timeout=60.0) as client:
            resp = client.post(url, headers=headers, json=body)
    except httpx.HTTPError as e:
        raise HTTPException(status_code=502, detail=f"Error al contactar Siesa: {e}")

    try:
        payload = resp.json()
    except ValueError:
        payload = {"raw": resp.text}

    if resp.status_code >= 400:
        raise HTTPException(
            status_code=resp.status_code,
            detail={"mensaje": "Siesa rechazó la solicitud", "respuesta": payload},
        )

    return {"ok": True, "op_docto": op_docto, "respuesta": payload}


@router.post("/cerrar-ops-masivo", response_model=CerrarMasivoOut)
def cerrar_ops_masivo(
    body: CerrarMasivoIn,
    _=Depends(require_permiso("cerrar_op", "puede_ver")),
):
    """Cierra multiples OPs en una sola llamada al API externo de Siesa."""
    if not body.op_doctos:
        raise HTTPException(status_code=400, detail="Lista de OPs vacia")

    url = os.getenv("API_CERRAR_OPS", "").strip()
    conni_key   = (os.getenv("ConniKey")   or os.getenv("CONNI_KEY")   or "").strip()
    conni_token = (os.getenv("ConniToken") or os.getenv("CONNI_TOKEN") or "").strip()
    if not url or not conni_key or not conni_token:
        raise HTTPException(
            status_code=500,
            detail="API_CERRAR_OPS, ConniKey o ConniToken no configurados en .env",
        )

    headers = {
        "ConniKey": conni_key,
        "ConniToken": conni_token,
        "Content-Type": "application/json",
    }
    docs = [{"f850_consec_docto": str(d)} for d in body.op_doctos]
    payload_req = {"Documentos": docs}

    try:
        with httpx.Client(timeout=120.0) as client:
            resp = client.post(url, headers=headers, json=payload_req)
    except httpx.HTTPError as e:
        raise HTTPException(status_code=502, detail=f"Error al contactar Siesa: {e}")

    try:
        respuesta = resp.json()
    except ValueError:
        respuesta = {"raw": resp.text}

    if resp.status_code >= 400:
        raise HTTPException(
            status_code=resp.status_code,
            detail={"mensaje": "Siesa rechazo la solicitud", "respuesta": respuesta},
        )

    return CerrarMasivoOut(ok=True, enviados=len(body.op_doctos), respuesta=respuesta)


@router.delete("/paradas/{parada_id}")
def delete_parada(
    parada_id: int,
    db: Session = Depends(get_db),
    _=Depends(require_roles("Administrador", "Supervisor")),
):
    p = db.query(ParadaProgramada).filter(ParadaProgramada.id == parada_id).first()
    if not p:
        raise HTTPException(status_code=404, detail="Parada no encontrada")
    db.delete(p)
    db.commit()
    return {"ok": True}


# ── Programación de turnos (base de tiempo del OEE) ─────────
#
# Planeación programa cada semana qué turnos corre cada máquina. Es la base del
# tiempo planificado de Disponibilidad, Rendimiento, OEE, Utilización y TEEP
# (services/oee_base.py). Una semana sin ninguna fila se calcula con turnos
# deducidos de la producción y los tickets.

def _maquinas_programables(db: Session) -> list:
    """Máquinas que entran al OEE: con capacidad y estado distinto de 'no disponible'."""
    from models.maintenance import EstadoMaquina
    from models.production import CentroCostos

    filas = (
        db.query(Maquina, CentroCostos.centro)
        .join(EstadoMaquina, EstadoMaquina.Id == Maquina.estado)
        .outerjoin(CentroCostos, CentroCostos.Id == Maquina.centro_costos_id)
        .filter(
            func.lower(cast(EstadoMaquina.estado_descripcion, String(200))) != "no disponible",
            Maquina.calcula_capacidad == True,  # noqa: E712
            Maquina.capacidad_hora > 0,
        )
        .all()
    )
    def _natural(texto: str) -> list:
        # "7 OZ 3" antes que "12 OZ 3"
        return [int(p) if p.isdigit() else p for p in re.split(r"(\d+)", (texto or "").strip().lower())]

    filas.sort(key=lambda f: ((f[1] or "~").strip().lower(), _natural(f[0].nombre)))
    return filas


def _semana_turnos(db: Session, lunes) -> SemanaTurnosOut:
    from models.production import RegistroProduccion
    from services.oee_base import dia_productivo, inicio_dia_productivo, turno_de

    dias = [lunes + timedelta(days=i) for i in range(7)]
    prog_rows = (
        db.query(TurnoProgramado.maquina_id, TurnoProgramado.fecha, TurnoProgramado.turno)
        .filter(TurnoProgramado.fecha >= dias[0], TurnoProgramado.fecha <= dias[-1])
        .all()
    )
    programados: dict[int, dict[str, set[int]]] = {}
    for mid, f, t in prog_rows:
        programados.setdefault(mid, {}).setdefault(f.isoformat(), set()).add(int(t))

    registros = (
        db.query(RegistroProduccion.maquina, RegistroProduccion.fecha)
        .filter(
            RegistroProduccion.fecha >= inicio_dia_productivo(dias[0]),
            RegistroProduccion.fecha < inicio_dia_productivo(dias[-1] + timedelta(days=1)),
        )
        .all()
    )
    con_registro: dict[int, dict[str, set[int]]] = {}
    for mid, ts in registros:
        if mid is None or ts is None:
            continue
        con_registro.setdefault(mid, {}).setdefault(dia_productivo(ts).isoformat(), set()).add(turno_de(ts))

    maquinas = [
        MaquinaTurnosOut(
            maquina_id=m.Id,
            maquina_nombre=m.nombre,
            centro=centro,
            capacidad_hora=m.capacidad_hora or 0,
            programados={k: sorted(v) for k, v in programados.get(m.Id, {}).items()},
            con_registro={k: sorted(v) for k, v in con_registro.get(m.Id, {}).items()},
        )
        for m, centro in _maquinas_programables(db)
    ]
    return SemanaTurnosOut(
        semana_inicio=dias[0],
        dias=dias,
        programada=bool(prog_rows),
        total_turnos=len(prog_rows),
        maquinas=maquinas,
    )


def _lunes(d) -> "date":
    return d - timedelta(days=d.weekday())


@router.get("/turnos", response_model=SemanaTurnosOut)
def get_turnos_semana(
    semana: Optional[str] = Query(default=None, description="Cualquier día de la semana (YYYY-MM-DD). Default: semana actual."),
    db: Session = Depends(get_db),
    _=Depends(get_current_user),
):
    """Turnos programados de la semana por máquina, junto con los turnos que sí reportaron producción."""
    try:
        base = datetime.fromisoformat(semana).date() if semana else datetime.now().date()
    except ValueError:
        raise HTTPException(status_code=400, detail="Parámetro 'semana' debe tener formato YYYY-MM-DD")
    return _semana_turnos(db, _lunes(base))


@router.put("/turnos", response_model=SemanaTurnosOut)
def guardar_turnos_semana(
    body: SemanaTurnosIn,
    db: Session = Depends(get_db),
    current_user: Usuario = Depends(require_permiso("planeacion", "puede_editar")),
):
    """
    Reemplaza la programación completa de la semana. Enviar la lista vacía deja la
    semana sin programar (el OEE vuelve a deducir los turnos de la producción).
    """
    lunes = _lunes(body.semana_inicio)
    domingo = lunes + timedelta(days=6)

    validas = {m.Id for m, _c in _maquinas_programables(db)}
    nuevos: set[tuple[int, "date", int]] = set()
    for t in body.turnos:
        if not (lunes <= t.fecha <= domingo):
            raise HTTPException(status_code=400, detail=f"La fecha {t.fecha} no pertenece a la semana del {lunes}")
        if t.maquina_id not in validas:
            raise HTTPException(status_code=400, detail=f"La máquina {t.maquina_id} no es programable (sin capacidad o no disponible)")
        nuevos.add((t.maquina_id, t.fecha, t.turno))

    db.query(TurnoProgramado).filter(
        TurnoProgramado.fecha >= lunes, TurnoProgramado.fecha <= domingo,
    ).delete(synchronize_session=False)
    for mid, f, tu in sorted(nuevos):
        db.add(TurnoProgramado(maquina_id=mid, fecha=f, turno=tu, created_by=current_user.id))
    db.commit()
    return _semana_turnos(db, lunes)
