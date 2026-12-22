"""
OPs en línea — fuente única: API Siesa Connekta.

planeacion.op_numeros_live (modelo OpNumero, que usa toda la app) se arma solo
con la consulta Connekta koscolombia_OrdenesProduccion (env API_OPS_PRODUCCION).
Ya no se lee dbo.op_numeros (ETL con ~15 min de retraso y tope de 2000 filas).

Cada renglón de la API (docto + tipo_inv + ítem) es una fila: estado,
cantidades, fechas, ruta_op, pedidos y clientes salen de Siesa.

Reglas:
  - Un renglón que ya estaba en la tabla conserva su Id, y también los datos
    maestros que la API no trae (ext1, ext2, lote, und_medida, id_item, bodega,
    cod_barras). Si la consulta agrega esas columnas, se toman de ahí.
  - Una OP que deja de salir en la API (se cerró o anuló en Siesa) se conserva
    como historial: estados=3, estado_siesa='Cerrado', fuente='historial',
    durante OPS_LIVE_RETENCION_DIAS (365) contados desde su fecha de cumplimiento
    o terminación. Así los registros de producción e indicadores siguen
    encontrando el ítem y la marca de OPs viejas.
  - Un renglón que desaparece de una OP que sigue en la API se elimina.
  - Si Siesa devuelve de golpe menos de la mitad de las OPs, la respuesta se
    toma como sospechosa: no se aplica hasta que la siguiente la confirme.
  - Si Siesa falla, la tabla queda como estaba y el estado registra el error.

Cuándo sincroniza:
  - Al arrancar, y luego cada OPS_LIVE_INTERVALO_SEG (60) mientras alguien use
    la app (se pausa tras OPS_LIVE_INACTIVIDAD_SEG=900 sin requests a /api).
  - Justo después de cerrar OPs desde la app (routers/planning.py).
  - A demanda con POST /api/production/ops-live/sync.

Con varios workers, un applock de SQL Server evita sincronizaciones simultáneas.
"""
from __future__ import annotations

import asyncio
import logging
import os
import re
import threading
import time
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any, Iterable, Optional

import httpx
from sqlalchemy import delete, insert, select, text
from sqlalchemy.orm import Session

from database import SessionLocal
from models.production import OpNumero, OpsLiveEstado

log = logging.getLogger("ops_live")

ID_SINTETICO_BASE = 1_000_000_000      # Ids de renglones nuevos (los heredados de dbo son menores)
LOCK_RESOURCE = "kos_ops_live_sync"
ESTADOS_CERRADOS = {"CUMPLIDO", "ANULADO", "CERRADO"}
FUENTE_API = "siesa"
FUENTE_HIST = "historial"              # OP que ya no sale en la API
ESTADO_FUERA_API = "Cerrado"
PROPORCION_SOSPECHOSA = 0.5            # menos de esta fracción de OPs que la vez anterior

_TABLA = OpNumero.__table__
COLS = [c.name for c in _TABLA.columns]

# Datos maestros opcionales: si la consulta trae alguna de estas columnas
# (sin distinguir mayúsculas), se usa; si no, se conserva el valor anterior.
_CAMPOS_OPCIONALES: dict[str, tuple[str, ...]] = {
    "ext1": ("ext1", "id_ext1", "id_ext1_detalle", "id_extension1"),
    # ext2 = calibre (K010, K012…); también se acepta la descripción si la consulta la trae
    "ext2": ("ext2", "id_ext2", "id_ext2_detalle", "id_extension2",
             "calibre", "desc_normal_detalle_ext2", "desc_ext2"),
    "lote": ("lote", "id_lote"),
    "und_medida": ("und_medida", "unidad_medida", "id_unidad_medida"),
    "id_item": ("id_item",),
    # bodega en la tabla es el rowid de Siesa (5, 2, 26…), igual que v851_rowid_bodega
    "bodega": ("bodega", "id_bodega", "rowid_bodega"),
    "cod_barras": ("cod_barras", "codigo_barras", "id_barras_principal"),
}
_CAMPOS_INT = {"id_item", "bodega"}


# ── configuración ──────────────────────────────────────────────

def _env_int(nombre: str, defecto: int) -> int:
    try:
        return int((os.getenv(nombre) or "").strip() or defecto)
    except ValueError:
        return defecto


def intervalo_seg() -> int:
    return max(15, _env_int("OPS_LIVE_INTERVALO_SEG", 60))


def inactividad_seg() -> int:
    return max(60, _env_int("OPS_LIVE_INACTIVIDAD_SEG", 900))


def retencion_dias() -> int:
    return max(30, _env_int("OPS_LIVE_RETENCION_DIAS", 365))


def _credenciales() -> tuple[str, str, str]:
    url = (os.getenv("API_OPS_PRODUCCION") or "").strip()
    key = (os.getenv("ConniKey") or os.getenv("CONNI_KEY") or "").strip()
    token = (os.getenv("ConniToken") or os.getenv("CONNI_TOKEN") or "").strip()
    return url, key, token


# ── utilidades ─────────────────────────────────────────────────

def _utcnow() -> datetime:
    """UTC naive, truncado a segundos (DATETIME de SQL Server no guarda microsegundos exactos)."""
    return datetime.now(timezone.utc).replace(tzinfo=None, microsecond=0)


def _norm(v: Any) -> str:
    return " ".join(str(v or "").split()).upper()


def _txt(v: Any) -> Optional[str]:
    s = str(v).strip() if v is not None else ""
    return s or None


def _to_int(v: Any) -> Optional[int]:
    """Trunca igual que el ETL (19.29 → 19)."""
    if v is None or v == "":
        return None
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return None


def _parse_docto(op_numero: Any) -> Optional[int]:
    """'OPK-00018231' → 18231."""
    m = re.search(r"(\d+)\s*$", str(op_numero or ""))
    return int(m.group(1)) if m else None


def _parse_fecha(v: Any) -> Optional[datetime]:
    """Siesa devuelve 'dd/mm/yyyy' (a veces con hora). Devuelve datetime a medianoche."""
    s = str(v or "").strip()
    if not s:
        return None
    try:
        return datetime.strptime(s[:10], "%d/%m/%Y")
    except ValueError:
        pass
    try:
        d = datetime.fromisoformat(s[:19])
        return datetime(d.year, d.month, d.day)
    except ValueError:
        return None


def _estados(estado_siesa: Any) -> int:
    """1 = abierta (Aprobado, Comprometido...), 3 = cerrada (Cumplido, Anulado, Cerrado)."""
    return 3 if _norm(estado_siesa) in ESTADOS_CERRADOS else 1


def _clave(docto: Any, tipo_inv: Any, item: Any) -> tuple:
    return (docto, _norm(tipo_inv), _norm(item))


def _chunks(seq: list, n: int) -> Iterable[list]:
    for i in range(0, len(seq), n):
        yield seq[i:i + n]


# ── Siesa ──────────────────────────────────────────────────────

def fetch_siesa() -> list[dict]:
    """Trae todas las filas de la consulta Connekta de OPs (≈2300 filas, ~3 s)."""
    url, key, token = _credenciales()
    if not url or not key or not token:
        raise RuntimeError("API_OPS_PRODUCCION, ConniKey o ConniToken no configurados en .env")
    with httpx.Client(timeout=httpx.Timeout(60.0, connect=10.0)) as client:
        resp = client.get(url, headers={"ConniKey": key, "ConniToken": token})
    try:
        payload = resp.json()
    except ValueError:
        raise RuntimeError(f"Siesa respondió HTTP {resp.status_code} sin JSON")
    codigo = payload.get("codigo") if isinstance(payload, dict) else None
    if resp.status_code >= 400 or codigo not in (None, 0, "0"):
        detalle = payload.get("detalle") or payload.get("mensaje") if isinstance(payload, dict) else payload
        raise RuntimeError(f"Siesa respondió HTTP {resp.status_code}: {str(detalle)[:300]}")
    detalle = payload.get("detalle")
    filas = detalle.get("Table") if isinstance(detalle, dict) else detalle
    if not isinstance(filas, list):
        raise RuntimeError("Respuesta de Siesa sin detalle.Table")
    return filas


# ── construcción de filas (función pura, sin BD) ───────────────

def _campos_presentes(api_rows: list[dict]) -> dict[str, str]:
    """{campo_local: nombre_columna_api} para los datos maestros que trae la consulta."""
    nombres = {k.lower(): k for a in api_rows[:50] for k in a.keys()}
    presentes = {}
    for campo, alias in _CAMPOS_OPCIONALES.items():
        for a in alias:
            if a in nombres:
                presentes[campo] = nombres[a]
                break
    return presentes


def _orden_renglon(a: dict) -> tuple:
    """Producto (1430K) primero; luego un orden estable para repartir claves repetidas."""
    tipo = _norm(a.get("Id_tipo_inv_serv"))
    return (
        0 if "1430K" in tipo else 1, tipo, _norm(a.get("Desc_item")),
        str(a.get("Cant_ordenada")), str(a.get("Cant_planeada")), str(a.get("Fecha_terminacion")),
    )


def _aplicar_siesa(fila: dict, a: dict) -> None:
    est = _txt(a.get("Estado"))
    fila["estado_siesa"] = est
    fila["estados"] = _estados(est) if est else 1
    fila["cantidad"] = _to_int(a.get("Cant_ordenada"))
    fila["cant_consumida"] = _to_int(a.get("Cant_completa"))
    fila["f851_fecha_terminacion"] = _parse_fecha(a.get("Fecha_terminacion"))
    fila["fecha_cumplida"] = _parse_fecha(a.get("Fecha_cumplida"))
    fila["pedidos"] = _txt(a.get("Pedidos_relacionados"))
    fila["clientes"] = _txt(a.get("Clientes"))


def construir_filas(
    api_rows: list[dict],
    actuales: list[dict],
    ahora: datetime,
    dias_retencion: int,
) -> list[dict]:
    """Devuelve las filas que debe tener planeacion.op_numeros_live."""
    previas: dict[tuple, list[dict]] = defaultdict(list)
    for p in sorted(actuales, key=lambda r: r["Id"]):
        previas[_clave(p["docto"], p.get("tipo_inv"), p.get("item"))].append(p)

    por_docto: dict[int, list[dict]] = defaultdict(list)
    for a in api_rows:
        d = _parse_docto(a.get("OP_Numero"))
        if d is None or not _txt(a.get("Desc_item")):
            continue
        por_docto[d].append(a)

    presentes = _campos_presentes(api_rows)
    salida: list[dict] = []
    sin_id: list[dict] = []

    for d in sorted(por_docto):
        for a in sorted(por_docto[d], key=_orden_renglon):
            k = _clave(d, a.get("Id_tipo_inv_serv"), a.get("Desc_item"))
            prev = previas[k].pop(0) if previas.get(k) else None
            fila = {c: None for c in COLS}
            if prev:
                fila["Id"] = prev["Id"]
                for campo in _CAMPOS_OPCIONALES:
                    fila[campo] = prev.get(campo)
            for campo, columna in presentes.items():
                v = a.get(columna)
                fila[campo] = _to_int(v) if campo in _CAMPOS_INT else _txt(v)
            fila.update(
                # created_at ordena asignaciones del tablero: fecha del documento de la OP.
                created_at=_parse_fecha(a.get("Fecha_docto")) or (prev or {}).get("created_at") or ahora,
                item=_txt(a.get("Desc_item")),
                marca=_txt(a.get("Desc_normal_detalle_ext1")),
                docto=d,
                tipo_inv=_txt(a.get("Id_tipo_inv_serv")),
                ruta_op=_txt(a.get("ruta_op")),
                fuente=FUENTE_API,
                ruta_inferida=False,
            )
            _aplicar_siesa(fila, a)
            salida.append(fila)
            if fila["Id"] is None:
                sin_id.append(fila)

    # ── OPs que ya no salen en la API → historial ──
    limite = ahora - timedelta(days=dias_retencion)
    for restantes in previas.values():
        for p in restantes:
            if p["docto"] in por_docto:
                continue  # renglón quitado de una OP que sigue en Siesa
            ref = p.get("fecha_cumplida") or p.get("f851_fecha_terminacion") or p.get("created_at")
            if ref is not None and ref < limite:
                continue
            fila = {c: p.get(c) for c in COLS}
            if fila.get("fuente") != FUENTE_HIST:
                fila["fuente"] = FUENTE_HIST
                fila["estados"] = 3
                fila["ruta_inferida"] = False
                if _estados(fila.get("estado_siesa")) != 3:
                    fila["estado_siesa"] = ESTADO_FUERA_API
            salida.append(fila)

    # ── Ids para renglones nuevos: docto*100 + n, sin chocar con ninguno existente ──
    tomados = {f["Id"] for f in salida if f["Id"] is not None} | {p["Id"] for p in actuales}
    for fila in sin_id:
        fid = ID_SINTETICO_BASE + fila["docto"] * 100
        while fid in tomados:
            fid += 1
        fila["Id"] = fid
        tomados.add(fid)

    return salida


# ── sincronización ─────────────────────────────────────────────

_lock = threading.Lock()
_sospecha: dict[str, Optional[int]] = {"ops": None}


def _validar_respuesta(api_rows: list[dict], actuales: list[dict]) -> None:
    """Evita marcar como cerradas cientos de OPs por una respuesta incompleta de Siesa."""
    antes = len({r["docto"] for r in actuales if r.get("fuente") != FUENTE_HIST})
    ahora = len({_parse_docto(a.get("OP_Numero")) for a in api_rows} - {None})
    if antes and ahora < antes * PROPORCION_SOSPECHOSA:
        anterior, _sospecha["ops"] = _sospecha["ops"], ahora
        if anterior is None or abs(anterior - ahora) > max(5, ahora * 0.05):
            raise RuntimeError(
                f"Siesa devolvió {ahora} OPs (antes {antes}); se aplica solo si la próxima respuesta lo confirma"
            )
    _sospecha["ops"] = None


_SQL_INSERT = (
    f"INSERT INTO {_TABLA.schema}.{_TABLA.name} ({', '.join('[' + c + ']' for c in COLS)}) "
    f"VALUES ({', '.join('?' for _ in COLS)})"
)


def _insertar_rapido(db: Session, filas: list[dict]) -> None:
    """
    Inserta con pyodbc fast_executemany sobre la misma conexión/transacción de la
    sesión (~2 s para 2000 filas en vez de ~12 s).
    """
    params = [tuple(f.get(c) for c in COLS) for f in filas]
    cursor = db.connection().connection.dbapi_connection.cursor()
    try:
        cursor.fast_executemany = True
        cursor.executemany(_SQL_INSERT, params)
    except AttributeError:
        # Driver sin fast_executemany: inserción multi-fila estándar.
        por_sentencia = max(1, 2000 // len(COLS))   # SQL Server: máx. 2100 parámetros
        for chunk in _chunks(filas, por_sentencia):
            db.execute(insert(_TABLA).values(chunk))
    finally:
        cursor.close()


def _sync_reciente(seg: float) -> bool:
    with SessionLocal() as db:
        e = db.get(OpsLiveEstado, 1)
        return bool(e and e.ultima_sync and (_utcnow() - e.ultima_sync).total_seconds() < seg)


def sincronizar(disparador: str = "auto", esperar: bool = False, si_mas_viejo_que: float = 0) -> dict:
    """
    Reconstruye planeacion.op_numeros_live desde Siesa. Devuelve un resumen.
    esperar=True espera a que termine una sincronización en curso (cierre de OPs, botón).
    """
    adquirido = _lock.acquire(timeout=45) if esperar else _lock.acquire(blocking=False)
    if not adquirido:
        return {"ok": None, "omitido": "sincronización en curso"}
    try:
        if si_mas_viejo_que and _sync_reciente(si_mas_viejo_que):
            return {"ok": None, "omitido": "sincronizado hace instantes"}
        return _sincronizar(disparador, esperar)
    except Exception as e:  # noqa: BLE001 — se registra en el estado y se sigue
        if isinstance(e, (RuntimeError, httpx.HTTPError)):
            log.warning("ops_live: sincronización falló: %s", e)   # Siesa caída o respuesta sospechosa
        else:
            log.exception("ops_live: sincronización falló")
        _guardar_error(f"{type(e).__name__}: {e}", disparador)
        return {"ok": False, "error": str(e)}
    finally:
        _lock.release()


def _sincronizar(disparador: str, esperar: bool) -> dict:
    t0 = time.monotonic()
    ahora = _utcnow()
    api_rows = fetch_siesa()   # si falla, la tabla queda como estaba

    with SessionLocal() as db:
        # Lock entre procesos/workers: se libera con el commit/rollback.
        r = db.execute(
            text(
                "SET NOCOUNT ON; DECLARE @r int; "
                "EXEC @r = sp_getapplock @Resource = :res, @LockMode = 'Exclusive', "
                "@LockOwner = 'Transaction', @LockTimeout = :espera; SELECT @r"
            ),
            {"res": LOCK_RESOURCE, "espera": 30000 if esperar else 0},
        ).scalar()
        if r is None or r < 0:
            db.rollback()
            return {"ok": None, "omitido": "otro proceso está sincronizando"}

        actuales_lista = [dict(row) for row in db.execute(select(_TABLA)).mappings()]
        _validar_respuesta(api_rows, actuales_lista)
        actuales = {row["Id"]: row for row in actuales_lista}

        deseadas = {f["Id"]: f for f in construir_filas(api_rows, actuales_lista, ahora, retencion_dias())}

        def _tupla(f: dict) -> tuple:
            return tuple(f.get(c) for c in COLS)

        cambiadas = {i for i in deseadas.keys() & actuales.keys() if _tupla(deseadas[i]) != _tupla(actuales[i])}
        borrar = sorted((actuales.keys() - deseadas.keys()) | cambiadas)
        insertar = [deseadas[i] for i in sorted((deseadas.keys() - actuales.keys()) | cambiadas)]

        for chunk in _chunks(borrar, 1000):
            db.execute(delete(_TABLA).where(_TABLA.c.Id.in_(chunk)))
        if insertar:
            _insertar_rapido(db, insertar)

        estado = db.get(OpsLiveEstado, 1, populate_existing=True)
        if estado is None:
            estado = OpsLiveEstado(id=1)
            db.add(estado)
        cambios = len(set(borrar) | {f["Id"] for f in insertar})
        fin = _utcnow()
        estado.ultima_sync = fin
        estado.ultima_sync_ok = fin
        if cambios or estado.ultimo_cambio is None:
            estado.ultimo_cambio = fin
        estado.ok = True
        estado.error = None
        estado.disparador = disparador
        estado.filas = len(deseadas)
        estado.ops = len({f["docto"] for f in deseadas.values()})
        estado.filas_siesa = len(api_rows)
        estado.filas_sql = None   # ya no se lee dbo.op_numeros
        estado.cambios = cambios
        estado.duracion_ms = int((time.monotonic() - t0) * 1000)
        db.commit()

        resumen = {
            "ok": True, "error": None, "disparador": disparador,
            "filas": estado.filas, "ops": estado.ops, "cambios": cambios,
            "historial": sum(1 for f in deseadas.values() if f.get("fuente") == FUENTE_HIST),
            "duracion_ms": estado.duracion_ms,
        }
    if cambios:
        log.info("ops_live: %s", resumen)
    return resumen


def _guardar_error(error: str, disparador: str) -> None:
    try:
        with SessionLocal() as db:
            estado = db.get(OpsLiveEstado, 1) or OpsLiveEstado(id=1)
            estado.ultima_sync = _utcnow()
            estado.ok = False
            estado.error = error[:1000]
            estado.disparador = disparador
            db.merge(estado)
            db.commit()
    except Exception:  # noqa: BLE001
        log.exception("ops_live: no se pudo guardar el error de sincronización")


def estado_actual(db: Session) -> dict:
    e = db.get(OpsLiveEstado, 1)

    def _iso(dt: Optional[datetime]) -> Optional[datetime]:
        return dt.replace(tzinfo=timezone.utc) if dt else None

    ahora = _utcnow()
    return {
        "ok": e.ok if e else None,
        "error": e.error if e else None,
        "disparador": e.disparador if e else None,
        "ultima_sync": _iso(e.ultima_sync) if e else None,
        "ultima_sync_ok": _iso(e.ultima_sync_ok) if e else None,
        "ultimo_cambio": _iso(e.ultimo_cambio) if e else None,
        "segundos_desde_sync_ok": int((ahora - e.ultima_sync_ok).total_seconds()) if e and e.ultima_sync_ok else None,
        "filas": e.filas if e else None,
        "ops": e.ops if e else None,
        "filas_siesa": e.filas_siesa if e else None,
        "filas_sql": e.filas_sql if e else None,
        "cambios": e.cambios if e else None,
        "duracion_ms": e.duracion_ms if e else None,
        "intervalo_seg": intervalo_seg(),
    }


# ── bucle en segundo plano ─────────────────────────────────────

_ultima_actividad: float = 0.0
_despertar: Optional[asyncio.Event] = None
_loop: Optional[asyncio.AbstractEventLoop] = None


def marcar_actividad() -> None:
    """Lo llama el middleware en cada request a /api. Si la app estaba inactiva, despierta el bucle."""
    global _ultima_actividad
    ahora = time.monotonic()
    estaba_inactiva = ahora - _ultima_actividad > inactividad_seg()
    _ultima_actividad = ahora
    if estaba_inactiva and _despertar is not None and _loop is not None:
        _loop.call_soon_threadsafe(_despertar.set)


async def bucle_sincronizacion() -> None:
    global _despertar, _loop
    _despertar = asyncio.Event()
    _loop = asyncio.get_running_loop()
    primera = True
    while True:
        intervalo = intervalo_seg()
        try:
            activa = primera or (time.monotonic() - _ultima_actividad) < inactividad_seg()
            if activa and not await asyncio.to_thread(_sync_reciente, intervalo * 0.8):
                await asyncio.to_thread(sincronizar, "arranque" if primera else "auto")
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001
            log.exception("ops_live: error en el bucle de sincronización")
        primera = False
        _despertar.clear()
        try:
            await asyncio.wait_for(_despertar.wait(), timeout=intervalo)
        except asyncio.TimeoutError:
            pass
