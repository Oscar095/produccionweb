"""
Cierre automático de OPs.

Todos los días a CIERRE_AUTO_HORA (07:00, hora Colombia) cierra en Siesa las OPs
abiertas de producto terminado (renglón IN1430K.EX, las mismas del Cierre Masivo)
a las que les falta menos del CIERRE_AUTO_UMBRAL_PCT (10 %) de lo ordenado:

    pendiente = cantidad − cant_consumida  <  10 % × cantidad

Incluye las que ya produjeron todo o más. Si una OP tiene varios renglones de
producto, todos deben cumplir.

Pasos de cada corrida:
  1. Sincroniza las OPs con Siesa. Si no se puede, no cierra nada (no decide con
     datos viejos) y la corrida queda en error.
  2. Busca las OPs que cumplen la regla.
  3. Las cierra con cierre_ops.cerrar_en_siesa (mismo flujo del Cierre Masivo:
     si Siesa rechaza una, las demás se cierran igual).
  4. Guarda la corrida y el resultado de cada OP en planeacion.cierre_auto_corridas
     y planeacion.cierre_auto_ops.

Una sola vez al día, aunque haya varios workers o instancias, o la app corra
también en local contra la misma BD: un applock de SQL Server serializa las
corridas y, dentro del lock, se revisa en la tabla si la de hoy ya se hizo.
  - Si la app estaba apagada a la hora, corre en cuanto arranque ese mismo día
    (en Azure App Service conviene tener "Always On" activado).
  - Si la corrida termina en error sin cerrar nada (Siesa caído, etc.), se
    reintenta cada 15 min, hasta MAX_INTENTOS veces ese día.

CIERRE_AUTO_ACTIVO=0 apaga la corrida programada (la vista previa y el botón
"Ejecutar ahora" siguen disponibles).
"""
from __future__ import annotations

import asyncio
import logging
import os
from collections import defaultdict
from datetime import date, datetime, time as dtime, timedelta, timezone
from typing import Optional

from sqlalchemy import text
from sqlalchemy.orm import Session, selectinload

from database import SessionLocal, engine
from models.planning import CierreAutoCorrida, CierreAutoOp
from models.production import OpNumero, OpsLiveEstado
from services import cierre_ops, ops_live

log = logging.getLogger("cierre_auto")

TZ_CO = timezone(timedelta(hours=-5), "Colombia")   # sin horario de verano
LOCK_RESOURCE = "kos_cierre_auto"
REVISION_SEG = 15 * 60          # cada cuánto se revisa (y se reintenta) pasada la hora
MAX_INTENTOS = 4                # corridas programadas en error permitidas por día
CORRIDA_COLGADA_MIN = 30        # una corrida 'en_curso' más vieja se da por interrumpida
SYNC_RECIENTE_SEG = 180         # si la sync de la corrida se omitió, vale una OK así de reciente
UMBRAL_MAX_PCT = 50.0           # tope de seguridad ante un valor mal escrito en el .env
HISTORIAL = 15                  # corridas que se muestran en la app

PROGRAMADO, MANUAL = "programado", "manual"
EN_CURSO, OK, PARCIAL, ERROR = "en_curso", "ok", "parcial", "error"
ENVIADA, CERRADA, FALLIDA, SIN_CONFIRMAR = "enviada", "cerrada", "fallida", "sin_confirmar"


# ── configuración ──────────────────────────────────────────────

def activo() -> bool:
    return (os.getenv("CIERRE_AUTO_ACTIVO") or "1").strip().lower() not in ("0", "false", "no", "off")


def hora() -> dtime:
    """CIERRE_AUTO_HORA en hora Colombia: '07:00', '7:30' o '7'."""
    s = (os.getenv("CIERRE_AUTO_HORA") or "07:00").strip()
    try:
        partes = s.split(":")
        return dtime(int(partes[0]), int(partes[1]) if len(partes) > 1 else 0)
    except (ValueError, IndexError):
        log.warning("cierre_auto: CIERRE_AUTO_HORA=%r no es válida; se usa 07:00", s)
        return dtime(7, 0)


def umbral_pct() -> float:
    try:
        v = float((os.getenv("CIERRE_AUTO_UMBRAL_PCT") or "10").strip())
    except ValueError:
        v = 10.0
    return min(max(v, 0.0), UMBRAL_MAX_PCT)


def ahora_co() -> datetime:
    return datetime.now(TZ_CO)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None, microsecond=0)


def _a_utc(dt: Optional[datetime]) -> Optional[datetime]:
    return dt.replace(tzinfo=timezone.utc) if dt else None


# ── regla ──────────────────────────────────────────────────────

def _cumple(cantidad: Optional[int], consumida: Optional[int], umbral: float) -> bool:
    if not cantidad or cantidad <= 0:
        return False
    return (cantidad - (consumida or 0)) < cantidad * umbral / 100


def candidatas(db: Session, umbral: Optional[float] = None) -> list[dict]:
    """OPs abiertas de producto terminado con pendiente < umbral % de la cantidad."""
    u = umbral_pct() if umbral is None else umbral
    filas = (
        db.query(
            OpNumero.docto, OpNumero.item, OpNumero.marca, OpNumero.ruta_op,
            OpNumero.cantidad, OpNumero.cant_consumida, OpNumero.f851_fecha_terminacion,
        )
        .filter(OpNumero.estados == 1, cierre_ops.es_producto())
        .all()
    )
    por_op: dict[int, list] = defaultdict(list)
    for f in filas:
        por_op[f.docto].append(f)

    salida = []
    for docto, renglones in por_op.items():
        if not all(_cumple(r.cantidad, r.cant_consumida, u) for r in renglones):
            continue
        cant = sum(r.cantidad for r in renglones)
        cons = sum(r.cant_consumida or 0 for r in renglones)
        pend = max(cant - cons, 0)
        r0 = renglones[0]
        salida.append({
            "docto": docto,
            "item": r0.item,
            "marca": r0.marca,
            "ruta_op": r0.ruta_op,
            "f851_fecha_terminacion": r0.f851_fecha_terminacion,
            "cantidad": cant,
            "cant_consumida": cons,
            "pendiente": pend,
            "pct_pendiente": round(pend / cant * 100, 1),
            "pct_avance": round(cons / cant * 100, 1),
        })
    salida.sort(key=lambda c: c["docto"])
    return salida


# ── corrida ────────────────────────────────────────────────────

def _pendiente_hoy(db: Session, dia: date) -> bool:
    """¿Falta la corrida programada de `dia`?"""
    corridas = (
        db.query(CierreAutoCorrida.estado, CierreAutoCorrida.inicio)
        .filter(CierreAutoCorrida.dia == dia, CierreAutoCorrida.disparador == PROGRAMADO)
        .all()
    )
    colgada = _utcnow() - timedelta(minutes=CORRIDA_COLGADA_MIN)
    for estado, inicio in corridas:
        if estado in (OK, PARCIAL):
            return False
        if estado == EN_CURSO and inicio > colgada:
            return False
    return len(corridas) < MAX_INTENTOS


def ejecutar(disparador: str, usuario_id: Optional[int] = None) -> Optional[dict]:
    """
    Corre el cierre automático. 'programado' no hace nada si la de hoy ya se hizo.
    Devuelve la corrida, o None si otra está en curso (o la programada ya no toca).
    """
    with engine.connect() as lock_conn:
        r = lock_conn.execute(
            text(
                "SET NOCOUNT ON; DECLARE @r int; "
                "EXEC @r = sp_getapplock @Resource = :res, @LockMode = 'Exclusive', "
                "@LockOwner = 'Transaction', @LockTimeout = 0; SELECT @r"
            ),
            {"res": LOCK_RESOURCE},
        ).scalar()
        if r is None or r < 0:
            lock_conn.rollback()
            return None
        try:
            if disparador == PROGRAMADO:
                with SessionLocal() as db:
                    if not _pendiente_hoy(db, ahora_co().date()):
                        return None
            return _correr(disparador, usuario_id)
        finally:
            lock_conn.rollback()   # libera el applock


def _correr(disparador: str, usuario_id: Optional[int]) -> dict:
    u = umbral_pct()
    with SessionLocal() as db:
        corrida = CierreAutoCorrida(
            dia=ahora_co().date(), disparador=disparador, usuario_id=usuario_id,
            inicio=_utcnow(), estado=EN_CURSO, umbral_pct=u,
            candidatas=0, cerradas=0, fallidas=0, sin_confirmar=0,
        )
        db.add(corrida)
        db.commit()
        corrida_id = corrida.id
        log.info("cierre_auto: corrida %s (%s) iniciada, umbral %.1f %%", corrida_id, disparador, u)
        try:
            _pasos(db, corrida, u)
        except Exception as e:  # noqa: BLE001 — queda registrado en la corrida
            if isinstance(e, RuntimeError):   # Siesa caído / sin configurar: esperado, sin traceback
                log.warning("cierre_auto: corrida %s falló: %s", corrida_id, e)
            else:
                log.exception("cierre_auto: corrida %s falló", corrida_id)
            db.rollback()
            try:
                c = db.get(CierreAutoCorrida, corrida_id)
                c.estado = ERROR
                c.error = (str(e) if isinstance(e, RuntimeError) else f"{type(e).__name__}: {e}")[:1000]
                c.fin = _utcnow()
                db.commit()
            except Exception:  # noqa: BLE001
                log.exception("cierre_auto: no se pudo registrar el error de la corrida %s", corrida_id)
                db.rollback()

    with SessionLocal() as db:
        c = (
            db.query(CierreAutoCorrida)
            .options(selectinload(CierreAutoCorrida.ops), selectinload(CierreAutoCorrida.usuario))
            .filter(CierreAutoCorrida.id == corrida_id)
            .one()
        )
        out = corrida_out(c)
    log.info(
        "cierre_auto: corrida %s %s — %s candidatas, %s cerradas, %s fallidas, %s sin confirmar",
        corrida_id, out["estado"], out["candidatas"], out["cerradas"], out["fallidas"], out["sin_confirmar"],
    )
    return out


def _sync_ok_reciente(db: Session) -> bool:
    e = db.get(OpsLiveEstado, 1, populate_existing=True)
    return bool(e and e.ok and e.ultima_sync_ok
                and (_utcnow() - e.ultima_sync_ok).total_seconds() < SYNC_RECIENTE_SEG)


def _pasos(db: Session, corrida: CierreAutoCorrida, u: float) -> None:
    cierre_ops.config_cierre()   # sin API de cierre no tiene sentido seguir

    # 1. Datos frescos de Siesa.
    sync = ops_live.sincronizar("cierre_auto", esperar=True)
    if sync.get("ok") is not True and not _sync_ok_reciente(db):
        motivo = sync.get("error") or sync.get("omitido") or "sin respuesta"
        raise RuntimeError(f"No se pudieron actualizar las OPs desde Siesa ({motivo}); no se cerró ninguna.")

    # 2. OPs que cumplen la regla (quedan registradas antes de enviarlas).
    cands = candidatas(db, u)
    corrida.candidatas = len(cands)
    for c in cands:
        db.add(CierreAutoOp(
            corrida_id=corrida.id, op_docto=c["docto"],
            item=(c["item"] or "")[:300] or None, marca=(c["marca"] or "")[:200] or None,
            cantidad=c["cantidad"], cant_consumida=c["cant_consumida"],
            pct_pendiente=c["pct_pendiente"], resultado=ENVIADA,
        ))
    db.commit()
    if not cands:
        corrida.estado = OK
        corrida.fin = _utcnow()
        db.commit()
        return

    # 3. Cierre en Siesa (sincroniza y confirma al final).
    r = cierre_ops.cerrar_en_siesa([c["docto"] for c in cands], disparador="cierre_auto")
    # Sin la sincronización final no se sabe si quedaron cerradas: 'sin_confirmar'.
    confirmado = (r.get("sync") or {}).get("ok") is True
    sin_confirmar = set(r["sin_confirmar"])
    conteo = {CERRADA: 0, FALLIDA: 0, SIN_CONFIRMAR: 0}
    for op in db.query(CierreAutoOp).filter(CierreAutoOp.corrida_id == corrida.id):
        if op.op_docto in r["fallidas"]:
            op.resultado, op.error = FALLIDA, (r["fallidas"][op.op_docto] or "")[:1000]
        elif op.op_docto in sin_confirmar or not confirmado:
            op.resultado = SIN_CONFIRMAR
        else:
            op.resultado = CERRADA
        conteo[op.resultado] += 1

    corrida.cerradas = conteo[CERRADA]
    corrida.fallidas = conteo[FALLIDA]
    corrida.sin_confirmar = conteo[SIN_CONFIRMAR]
    if corrida.fallidas == 0 and corrida.sin_confirmar == 0:
        corrida.estado = OK
    elif corrida.cerradas == 0 and corrida.sin_confirmar == 0:
        corrida.estado = ERROR          # Siesa no cerró ninguna: se reintenta más tarde
        corrida.error = "Siesa rechazó todas las OPs."
    else:
        corrida.estado = PARCIAL
    corrida.fin = _utcnow()
    db.commit()


# ── consulta para la app ───────────────────────────────────────

def corrida_out(c: CierreAutoCorrida) -> dict:
    return {
        "id": c.id,
        "dia": c.dia,
        "disparador": c.disparador,
        "usuario": c.usuario.nombre if c.usuario else None,
        "inicio": _a_utc(c.inicio),
        "fin": _a_utc(c.fin),
        "estado": c.estado,
        "umbral_pct": c.umbral_pct,
        "candidatas": c.candidatas,
        "cerradas": c.cerradas,
        "fallidas": c.fallidas,
        "sin_confirmar": c.sin_confirmar,
        "error": c.error,
        "ops": [
            {
                "op_docto": o.op_docto, "item": o.item, "marca": o.marca,
                "cantidad": o.cantidad, "cant_consumida": o.cant_consumida,
                "pct_pendiente": o.pct_pendiente, "resultado": o.resultado, "error": o.error,
            }
            for o in c.ops
        ],
    }


def estado(db: Session) -> dict:
    ahora = ahora_co()
    h = hora()
    hoy_pendiente = _pendiente_hoy(db, ahora.date())
    dia_prox = ahora.date() if hoy_pendiente else ahora.date() + timedelta(days=1)
    corridas = (
        db.query(CierreAutoCorrida)
        .options(selectinload(CierreAutoCorrida.ops), selectinload(CierreAutoCorrida.usuario))
        .order_by(CierreAutoCorrida.id.desc())
        .limit(HISTORIAL)
        .all()
    )
    return {
        "activo": activo(),
        "hora": h.strftime("%H:%M"),
        "umbral_pct": umbral_pct(),
        "proxima_ejecucion": datetime.combine(dia_prox, h, TZ_CO) if activo() else None,
        "candidatas": candidatas(db),
        "corridas": [corrida_out(c) for c in corridas],
    }


# ── bucle en segundo plano ─────────────────────────────────────

_dia_hecho: Optional[date] = None


def revisar() -> None:
    """Corre la programada si ya pasó la hora y la de hoy falta."""
    global _dia_hecho
    ahora = ahora_co()
    if ahora.time() < hora() or _dia_hecho == ahora.date():
        return
    with SessionLocal() as db:
        if not _pendiente_hoy(db, ahora.date()):
            _dia_hecho = ahora.date()
            return
    ejecutar(PROGRAMADO)


def _segundos_a_revision() -> float:
    ahora = ahora_co()
    objetivo = datetime.combine(ahora.date(), hora(), TZ_CO)
    if ahora < objetivo:
        return max(1.0, min((objetivo - ahora).total_seconds(), REVISION_SEG))
    return REVISION_SEG


async def bucle_cierre_auto() -> None:
    while True:
        try:
            if activo():
                await asyncio.to_thread(revisar)
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001
            log.exception("cierre_auto: error en el bucle")
        await asyncio.sleep(_segundos_a_revision())
