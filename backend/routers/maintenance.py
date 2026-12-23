from datetime import datetime
from typing import Optional, List
from fastapi import APIRouter, Depends, Query, HTTPException
from sqlalchemy.orm import Session, joinedload
from database import get_db
from auth import get_current_user, require_roles
from models.maintenance import (
    SolicitudMantenimiento, EstadoSolicitud, AsuntoMantenimiento,
    MotivoMantenimiento, BitacoraSolicitud, Existencia,
)
from models.production import Maquina, PersonalPlanta
from schemas.maintenance import (
    SolicitudMantenimientoOut, SolicitudMantenimientoCreate,
    SolicitudMantenimientoUpdate, BitacoraOut, BitacoraCreate, ExistenciaOut,
    BitacoraResumen,
)

router = APIRouter(prefix="/api/maintenance", tags=["maintenance"])


def _limpio(s: Optional[str]) -> Optional[str]:
    s = (s or "").strip()
    return s or None


def _mapa(db: Session, columna_id, columna_valor, ids) -> dict:
    """{id: valor} de un catálogo, en una sola consulta (solo los ids pedidos)."""
    ids = {i for i in ids if i is not None}
    if not ids:
        return {}
    return {i: _limpio(v) for i, v in db.query(columna_id, columna_valor).filter(columna_id.in_(ids)).all()}


def _to_out_many(tickets: List[SolicitudMantenimiento], db: Session) -> List[SolicitudMantenimientoOut]:
    """Tickets con nombres (máquina, estado, asunto, motivo, quién reportó, mecánico) y el
    resumen de su bitácora. Una consulta por catálogo, no una por ticket."""
    if not tickets:
        return []
    ids = [t.Id for t in tickets]
    entradas = (
        db.query(BitacoraSolicitud.row_ticket, BitacoraSolicitud.fecha, BitacoraSolicitud.bitacora,
                 BitacoraSolicitud.row_mecanico, BitacoraSolicitud.Tipo)
        .filter(BitacoraSolicitud.row_ticket.in_(ids))
        .all()
    )
    total: dict = {}
    ultima: dict = {}
    for e in entradas:
        total[e.row_ticket] = total.get(e.row_ticket, 0) + 1
        if e.row_ticket not in ultima or e.fecha > ultima[e.row_ticket].fecha:
            ultima[e.row_ticket] = e

    maquinas = _mapa(db, Maquina.Id, Maquina.nombre, (t.row_maquina for t in tickets))
    estados = _mapa(db, EstadoSolicitud.Id, EstadoSolicitud.estado_descripcion_solicitud, (t.row_estado for t in tickets))
    asuntos = _mapa(db, AsuntoMantenimiento.Id, AsuntoMantenimiento.asunto, (t.row_asunto for t in tickets))
    motivos = _mapa(db, MotivoMantenimiento.Id, MotivoMantenimiento.motivo, (t.row_motivo for t in tickets))
    personas = _mapa(
        db, PersonalPlanta.Id, PersonalPlanta.nombre_operario,
        [t.row_operario for t in tickets] + [t.row_mecanico for t in tickets] + [e.row_mecanico for e in ultima.values()],
    )

    salida = []
    for t in tickets:
        u = ultima.get(t.Id)
        salida.append(SolicitudMantenimientoOut(
            Id=t.Id,
            fecha=t.fecha,
            ticket=t.ticket,
            row_maquina=t.row_maquina,
            maquina_nombre=maquinas.get(t.row_maquina),
            row_estado=t.row_estado,
            estado_descripcion=estados.get(t.row_estado),
            descripcion_problema=_limpio(t.descripcion_problema),
            row_motivo=t.row_motivo,
            motivo=motivos.get(t.row_motivo),
            row_asunto=t.row_asunto,
            asunto=asuntos.get(t.row_asunto),
            row_operario=t.row_operario,
            operario_nombre=personas.get(t.row_operario),
            row_mecanico=t.row_mecanico,
            mecanico_nombre=personas.get(t.row_mecanico),
            fecha_solucion=t.fecha_solucion,
            bitacora_total=total.get(t.Id, 0),
            ultima_bitacora=BitacoraResumen(
                fecha=u.fecha,
                bitacora=_limpio(u.bitacora) or "",
                mecanico_nombre=personas.get(u.row_mecanico),
                Tipo=_limpio(u.Tipo),
            ) if u else None,
        ))
    return salida


def _to_out(t: SolicitudMantenimiento, db: Session) -> SolicitudMantenimientoOut:
    return _to_out_many([t], db)[0]


@router.get("/tickets", response_model=dict)
def list_tickets(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
    estado: Optional[int] = Query(default=None, description="1=En proceso, 2=Solucionado, 3=Cancelado"),
    maquina_id: Optional[int] = None,
    db: Session = Depends(get_db),
    _=Depends(get_current_user),
):
    q = db.query(SolicitudMantenimiento)
    if estado is not None:
        q = q.filter(SolicitudMantenimiento.row_estado == estado)
    if maquina_id:
        q = q.filter(SolicitudMantenimiento.row_maquina == maquina_id)

    total = q.count()
    tickets = q.order_by(SolicitudMantenimiento.fecha.desc()).offset((page - 1) * page_size).limit(page_size).all()
    items = _to_out_many(tickets, db)

    return {"total": total, "page": page, "page_size": page_size, "items": [i.model_dump() for i in items]}


@router.get("/tickets/activos", response_model=List[SolicitudMantenimientoOut])
def tickets_activos(db: Session = Depends(get_db), _=Depends(get_current_user)):
    """Tickets abiertos = máquinas paradas ahora mismo."""
    tickets = db.query(SolicitudMantenimiento).filter(
        SolicitudMantenimiento.row_estado == 1
    ).order_by(SolicitudMantenimiento.fecha.asc()).all()   # la parada más larga primero
    return _to_out_many(tickets, db)


@router.get("/tickets/{ticket_id}", response_model=SolicitudMantenimientoOut)
def get_ticket(ticket_id: int, db: Session = Depends(get_db), _=Depends(get_current_user)):
    t = db.query(SolicitudMantenimiento).filter(SolicitudMantenimiento.Id == ticket_id).first()
    if not t:
        raise HTTPException(status_code=404, detail="Ticket no encontrado")
    return _to_out(t, db)


@router.post("/tickets", response_model=SolicitudMantenimientoOut)
def create_ticket(
    body: SolicitudMantenimientoCreate,
    db: Session = Depends(get_db),
    _=Depends(require_roles("Administrador", "Supervisor")),
):
    data = body.model_dump()
    data.pop("ticket", None)
    t = SolicitudMantenimiento(**data, created_at=datetime.now())
    db.add(t)
    db.commit()
    db.refresh(t)
    t.ticket = f"tk{t.Id}"
    db.commit()
    db.refresh(t)
    return _to_out(t, db)


@router.patch("/tickets/{ticket_id}", response_model=SolicitudMantenimientoOut)
def update_ticket(
    ticket_id: int,
    body: SolicitudMantenimientoUpdate,
    db: Session = Depends(get_db),
    _=Depends(require_roles("Administrador", "Supervisor")),
):
    t = db.query(SolicitudMantenimiento).filter(SolicitudMantenimiento.Id == ticket_id).first()
    if not t:
        raise HTTPException(status_code=404, detail="Ticket no encontrado")
    for k, v in body.model_dump(exclude_none=True).items():
        setattr(t, k, v)
    db.commit()
    db.refresh(t)
    return _to_out(t, db)


@router.get("/tickets/{ticket_id}/bitacora", response_model=List[BitacoraOut])
def get_bitacora(ticket_id: int, db: Session = Depends(get_db), _=Depends(get_current_user)):
    entries = db.query(BitacoraSolicitud).filter(
        BitacoraSolicitud.row_ticket == ticket_id
    ).order_by(BitacoraSolicitud.fecha.asc()).all()
    return _bitacora_out(entries, db)


def _bitacora_out(entries: List[BitacoraSolicitud], db: Session) -> List[BitacoraOut]:
    """Entradas con el nombre del mecánico y del repuesto. En AppSheet, id_repuesto apunta a
    existencias.Id_item (no a existencias.Id); si no aparece, queda solo el código."""
    personas = _mapa(db, PersonalPlanta.Id, PersonalPlanta.nombre_operario, (e.row_mecanico for e in entries))
    repuestos = _mapa(db, Existencia.Id_item, Existencia.item, (e.id_repuesto for e in entries))
    return [
        BitacoraOut(
            Id=e.Id,
            fecha=e.fecha,
            bitacora=_limpio(e.bitacora) or "",
            observaciones=_limpio(e.observaciones),
            id_repuesto=e.id_repuesto,
            repuesto_nombre=repuestos.get(e.id_repuesto),
            cantidad=e.cantidad,
            Tipo=_limpio(e.Tipo),
            row_mecanico=e.row_mecanico,
            mecanico_nombre=personas.get(e.row_mecanico),
        )
        for e in entries
    ]


@router.post("/tickets/{ticket_id}/bitacora", response_model=BitacoraOut)
def create_bitacora(
    ticket_id: int,
    body: BitacoraCreate,
    db: Session = Depends(get_db),
    _=Depends(require_roles("Administrador", "Supervisor")),
):
    t = db.query(SolicitudMantenimiento).filter(SolicitudMantenimiento.Id == ticket_id).first()
    if not t:
        raise HTTPException(status_code=404, detail="Ticket no encontrado")

    entry = BitacoraSolicitud(
        created_at=datetime.now(),
        fecha=body.fecha,
        row_mecanico=body.row_mecanico,
        bitacora=body.bitacora,
        observaciones=body.observaciones,
        id_repuesto=body.id_repuesto,
        cantidad=body.cantidad,
        Tipo=body.Tipo,
        row_ticket=ticket_id,
    )
    db.add(entry)
    db.commit()
    db.refresh(entry)
    return _bitacora_out([entry], db)[0]


@router.get("/repuestos", response_model=List[ExistenciaOut])
def search_repuestos(
    q: Optional[str] = Query(default=None, description="Texto a buscar en nombre del ítem"),
    limit: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
    _=Depends(get_current_user),
):
    query = db.query(Existencia)
    if q:
        query = query.filter(Existencia.item.like(f"%{q}%"))
    return query.order_by(Existencia.Id).limit(limit).all()


@router.get("/catalogos")
def get_catalogos(db: Session = Depends(get_db), _=Depends(get_current_user)):
    """Devuelve asuntos, motivos y estados en un solo call para poblar selectores."""
    asuntos = db.query(AsuntoMantenimiento).order_by(AsuntoMantenimiento.Id).all()
    motivos = db.query(MotivoMantenimiento).order_by(MotivoMantenimiento.Id).all()
    estados = db.query(EstadoSolicitud).all()
    return {
        "asuntos": [{"Id": a.Id, "asunto": a.asunto} for a in asuntos],
        "motivos": [{"Id": m.Id, "motivo": m.motivo} for m in motivos],
        "estados": [{"Id": e.Id, "estado": e.estado_descripcion_solicitud} for e in estados],
    }
