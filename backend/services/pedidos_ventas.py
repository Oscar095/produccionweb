"""
Pedidos de venta de Siesa, para el Gantt: precio de cada OP (columna "Valor pendiente")
y pedidos activos con la producción casi lista (pestaña "Pedidos listos").

Fuente: consulta Connekta koscolombia_Pedidos_Ventas (env API_PEDIDOS_VENTAS). Un
renglón por línea de pedido: CO, Tipo Docto, Consec Docto, Item Ext, Descripción,
Marca y Calibre (códigos), Estado, cantidades pedida/remisionada/pendiente,
Precio Unitario Base, Valor Subtotal (pedida × precio), Valor Subtotal Pendiente
(pendiente × precio), Cliente, Vendedor…

No se guarda en la BD: se tiene en memoria y se refresca en segundo plano cuando
pasan PEDIDOS_VENTAS_TTL_SEG (600). La primera consulta espera a Siesa (≈2 s). Si
Siesa falla se sigue usando la última respuesta buena.

Cruce OP → renglón del pedido (la consulta de OPs no trae el código del ítem):
  1. El pedido de la OP (OpNumero.pedidos, "001-PK-00020838").
  2. Los renglones de ese pedido cuya descripción es el ítem de la OP (los anulados
     solo si no hay otros).
  3. Si tienen precios distintos: los de la marca de la OP (código → descripción,
     aprendido de las OPs que tienen ext1) y, si aún hay varios, los de la misma cantidad.
Un pedido puede repetir el ítem en varios renglones (entregas parciales): si el
precio es el mismo no hay ambigüedad.
"""
from __future__ import annotations

import logging
import os
import re
import threading
import time
import unicodedata
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Iterable, Optional

import httpx
from sqlalchemy.orm import Session

from models.production import OpNumero

log = logging.getLogger(__name__)

# Estados del cruce (el frontend los traduce)
OK = "ok"
SIN_PEDIDO = "sin_pedido"                    # la OP no tiene pedido en Siesa
SIN_DATOS = "sin_datos"                      # no se pudo consultar los pedidos
PEDIDO_NO_ENCONTRADO = "pedido_no_encontrado"  # el pedido no sale en la consulta
ITEM_NO_ENCONTRADO = "item_no_encontrado"    # el pedido no tiene el ítem de la OP
AMBIGUO = "ambiguo"                          # varios renglones del ítem con precios distintos

_REINTENTO_SEG = 60          # tras un fallo, no volver a consultar Siesa antes de esto
_TIMEOUT = httpx.Timeout(20.0, connect=10.0)
_RE_PEDIDO = re.compile(r"(\d{1,3})-([A-Za-z]{2})-(\d{1,10})")


@dataclass(frozen=True)
class _Renglon:
    pedido: str
    item_ext: Optional[int]      # ítem + marca + calibre (uno a uno)
    descripcion: str
    marca: str                   # código de la marca (K001…)
    precio: float
    cantidad: float              # pedida
    pendiente: float             # pedida − remisionada
    existencia: float            # en bodega, del ítem + marca + calibre
    valor_pendiente: float       # pendiente × precio (Valor Subtotal Pendiente)
    estado: str                  # como viene de Siesa: Aprobado, Retenido, Cumplido…
    fecha_entrega: Optional[datetime]
    cliente: Optional[str]
    vendedor: Optional[str]

    @property
    def anulado(self) -> bool:
        return _norm(self.estado) == "ANULADO"

    @property
    def activo(self) -> bool:
        """Falta despachar y el renglón no está cerrado (la cartera no importa)."""
        return self.pendiente > 0 and _norm(self.estado) not in ("CUMPLIDO", "ANULADO")


@dataclass(frozen=True)
class PrecioOp:
    precio: Optional[float]     # precio unitario del renglón del pedido (None si no se pudo)
    estado: str                 # OK | SIN_PEDIDO | SIN_DATOS | PEDIDO_NO_ENCONTRADO | …
    pedido: Optional[str] = None


# ── utilidades ─────────────────────────────────────────────────

def _ttl() -> int:
    try:
        return max(60, int((os.getenv("PEDIDOS_VENTAS_TTL_SEG") or "").strip() or 600))
    except ValueError:
        return 600


def _norm(v: Any) -> str:
    return " ".join(str(v or "").split()).upper()


def _col(nombre: str) -> str:
    """'Descripción' → 'descripcion', 'Precio Unitario Base' → 'precio_unitario_base'."""
    s = unicodedata.normalize("NFKD", str(nombre)).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "_", s.lower()).strip("_")


def _num(v: Any) -> Optional[float]:
    if v is None or v == "":
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _txt(v: Any) -> Optional[str]:
    s = " ".join(str(v).split()) if v is not None else ""
    return s or None


def _fecha(v: Any) -> Optional[datetime]:
    try:
        return datetime.fromisoformat(str(v).strip()[:19]) if v else None
    except ValueError:
        return None


def clave_pedido(co: Any, tipo: Any, consec: Any) -> Optional[str]:
    """('001', 'PK ', 20838) → '001-PK-00020838', el formato de OpNumero.pedidos."""
    try:
        return f"{str(co).strip().zfill(3)}-{str(tipo).strip().upper()}-{int(float(consec)):08d}"
    except (TypeError, ValueError):
        return None


def pedidos_de(texto: Optional[str]) -> list[str]:
    """Claves de los pedidos que trae OpNumero.pedidos (normalmente uno)."""
    claves = (clave_pedido(co, tipo, n) for co, tipo, n in _RE_PEDIDO.findall(texto or ""))
    return list(dict.fromkeys(c for c in claves if c))


# ── Siesa ──────────────────────────────────────────────────────

def fetch_pedidos() -> list[dict]:
    """Todas las filas de la consulta de pedidos (≈2300 filas, ~2 s)."""
    url = (os.getenv("API_PEDIDOS_VENTAS") or "").strip()
    key = (os.getenv("ConniKey") or os.getenv("CONNI_KEY") or "").strip()
    token = (os.getenv("ConniToken") or os.getenv("CONNI_TOKEN") or "").strip()
    if not url or not key or not token:
        raise RuntimeError("API_PEDIDOS_VENTAS, ConniKey o ConniToken no configurados")
    with httpx.Client(timeout=_TIMEOUT) as client:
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


def _indexar(filas: list[dict]) -> dict[str, list[_Renglon]]:
    indice: dict[str, list[_Renglon]] = defaultdict(list)
    for fila in filas:
        r = {_col(k): v for k, v in fila.items()}
        pedido = clave_pedido(r.get("co"), r.get("tipo_docto"), r.get("consec_docto"))
        precio = _num(r.get("precio_unitario_base"))
        if not pedido or precio is None:
            continue
        item_ext = _num(r.get("item_ext"))
        indice[pedido].append(_Renglon(
            pedido=pedido,
            item_ext=int(item_ext) if item_ext is not None else None,
            descripcion=_norm(r.get("descripcion")),
            marca=_norm(r.get("marca")),
            precio=precio,
            cantidad=_num(r.get("cantidad_pedida")) or 0.0,
            pendiente=_num(r.get("cantidad_pendiente")) or 0.0,
            existencia=_num(r.get("existencia_actual_bodega")) or 0.0,
            valor_pendiente=_num(r.get("valor_subtotal_pendiente")) or 0.0,
            estado=_txt(r.get("estado")) or "",
            fecha_entrega=_fecha(r.get("fecha_entrega")),
            cliente=_txt(r.get("cliente")),
            vendedor=_txt(r.get("vendedor")),
        ))
    return dict(indice)


# ── caché en memoria ───────────────────────────────────────────

_NUNCA = float("-inf")       # time.monotonic() puede ser pequeño recién encendido el equipo
_estado: dict[str, Any] = {"indice": None, "cargado": _NUNCA, "intento": _NUNCA, "error": None,
                           "refrescando": False, "cargado_en": None}
_lock_estado = threading.Lock()
_lock_carga = threading.Lock()


def _refrescar(llamado: float) -> None:
    with _lock_carga:
        with _lock_estado:
            # Otro hilo ya lo intentó mientras se esperaba el candado.
            if _estado["intento"] >= llamado:
                _estado["refrescando"] = False
                return
        try:
            indice = _indexar(fetch_pedidos())
        except Exception as e:  # noqa: BLE001 — Siesa caído no debe tumbar el Gantt
            log.warning("[pedidos_ventas] no se pudo consultar Siesa: %s", e)
            with _lock_estado:
                _estado.update(intento=time.monotonic(), error=str(e)[:300], refrescando=False)
            return
        ahora = time.monotonic()
        with _lock_estado:
            _estado.update(indice=indice, cargado=ahora, intento=ahora, error=None, refrescando=False,
                           cargado_en=datetime.now(timezone.utc).replace(microsecond=0))


def indice() -> Optional[dict[str, list[_Renglon]]]:
    """Renglones por pedido. Vencido: se devuelve el que hay y se refresca en segundo
    plano. Sin datos todavía: se consulta Siesa ahora. None si no hay forma de tenerlo."""
    ahora = time.monotonic()
    with _lock_estado:
        actual = _estado["indice"]
        if actual is not None and ahora - _estado["cargado"] < _ttl():
            return actual
        reciente = ahora - _estado["intento"] < _REINTENTO_SEG
        if actual is not None:
            if not _estado["refrescando"] and not reciente:
                _estado["refrescando"] = True
                threading.Thread(target=_refrescar, args=(ahora,), name="pedidos-ventas", daemon=True).start()
            return actual
        if reciente:
            return None
    _refrescar(ahora)
    return _estado["indice"]


# ── cruce con las OPs ──────────────────────────────────────────

def _precio_unico(renglones: list[_Renglon]) -> Optional[float]:
    if not renglones or len({round(r.precio, 4) for r in renglones}) != 1:
        return None
    return renglones[0].precio


def _marcas(db: Session) -> dict[str, set[str]]:
    """Código de marca (ext1, K001) → descripciones (BLANCO), de las OPs que traen ambos."""
    mapa: dict[str, set[str]] = defaultdict(set)
    filas = db.query(OpNumero.ext1, OpNumero.marca).filter(OpNumero.ext1.isnot(None), OpNumero.marca.isnot(None))
    for ext1, marca in filas:
        mapa[_norm(ext1)].add(_norm(marca))
    return mapa


def precios_por_op(db: Session, ops: Iterable[OpNumero]) -> dict[int, PrecioOp]:
    """{OpNumero.Id: PrecioOp} para renglones de producto terminado."""
    ops = list(ops)
    if not ops:
        return {}
    idx = indice()
    marcas: Optional[dict[str, set[str]]] = None
    resultado: dict[int, PrecioOp] = {}

    for op in ops:
        pedidos = pedidos_de(op.pedidos)
        if not pedidos:
            resultado[op.Id] = PrecioOp(None, SIN_PEDIDO)
            continue
        pedido = ", ".join(pedidos)
        if idx is None:
            resultado[op.Id] = PrecioOp(None, SIN_DATOS, pedido)
            continue
        renglones = [r for p in pedidos for r in idx.get(p, [])]
        if not renglones:
            resultado[op.Id] = PrecioOp(None, PEDIDO_NO_ENCONTRADO, pedido)
            continue
        item = _norm(op.item)
        candidatos = [r for r in renglones if r.descripcion == item]
        if not candidatos:
            resultado[op.Id] = PrecioOp(None, ITEM_NO_ENCONTRADO, pedido)
            continue
        candidatos = [r for r in candidatos if not r.anulado] or candidatos

        precio = _precio_unico(candidatos)
        if precio is None:
            if marcas is None:
                marcas = _marcas(db)
            marca = _norm(op.marca)
            por_marca = [r for r in candidatos if marca in marcas.get(r.marca, ())] or candidatos
            precio = _precio_unico(por_marca)
            if precio is None:
                precio = _precio_unico([r for r in por_marca if op.cantidad and r.cantidad == op.cantidad])
        resultado[op.Id] = PrecioOp(precio, OK if precio is not None else AMBIGUO, pedido)
    return resultado


# ── pedidos listos para despachar ──────────────────────────────

def _nombre_marca(codigo: str, mapa: dict[str, set[str]]) -> str:
    nombres = mapa.get(codigo) or set()
    return next(iter(nombres)) if len(nombres) == 1 else codigo


def pedidos_listos(db: Session, minimo: float = 0.8) -> dict:
    """Pedidos activos (sin importar si la cartera los tiene retenidos) que ya tienen
    hecho al menos `minimo` de lo que les falta despachar: proyección de venta lista.

    Por pedido se agrupan sus renglones por ítem (descripción). De cada ítem con OP
    (renglón de producto terminado de una OP de ese pedido y ese ítem, abierta o cerrada):
      listo = lo hecho que no se ha despachado, hasta lo pendiente: el mayor entre
              (unidades terminadas de sus OPs − unidades ya despachadas del ítem) y la
              existencia en bodega del ítem + marca según Siesa.
    El avance del pedido es Σ listo ÷ Σ pendiente de sus ítems con OP. Los ítems sin OP
    se muestran aparte y no cuentan en el avance ni en el valor."""
    idx = indice()
    if idx is None:
        return {"minimo": minimo, "pedidos": [], "actualizado": None,
                "error": _estado["error"] or "No se pudo consultar los pedidos en Siesa"}

    ops_de: dict[tuple[str, str], list[OpNumero]] = defaultdict(list)
    for op in db.query(OpNumero).filter(OpNumero.tipo_inv.like("IN1430K%"), OpNumero.pedidos.isnot(None)):
        for pedido in pedidos_de(op.pedidos):
            ops_de[(pedido, _norm(op.item))].append(op)

    mapa_marcas: Optional[dict[str, set[str]]] = None
    salida: list[dict] = []
    for pedido, renglones in idx.items():
        por_item: dict[str, list[_Renglon]] = defaultdict(list)
        for r in renglones:
            if not r.anulado:
                por_item[r.descripcion].append(r)

        items: list[dict] = []
        pendiente_op = listo_op = valor_pendiente = valor_listo = valor_sin_op = 0.0
        for descripcion, rs in por_item.items():
            activos = [r for r in rs if r.activo]
            if not activos:
                continue
            ops = ops_de.get((pedido, descripcion), [])
            cantidad_op = sum(op.cantidad or 0 for op in ops)
            producido = sum(min(op.cant_consumida or 0, op.cantidad or 0) for op in ops)
            pendiente = sum(r.pendiente for r in activos)
            despachado = sum(max(r.cantidad - r.pendiente, 0) for r in rs)
            # La existencia es del ítem + marca: una vez aunque se repita en varios renglones.
            existencia = sum({(r.item_ext, r.marca): r.existencia for r in activos}.values())
            v_pendiente = sum(r.valor_pendiente for r in activos)
            precio = v_pendiente / pendiente if pendiente else 0.0

            listo = None
            if cantidad_op > 0:
                listo = min(max(producido - despachado, existencia, 0), pendiente)
                pendiente_op += pendiente
                listo_op += listo
                valor_pendiente += v_pendiente
                valor_listo += listo * precio
            else:
                valor_sin_op += v_pendiente

            marcas = sorted({" ".join(op.marca.split()) for op in ops if op.marca})
            if not marcas:
                if mapa_marcas is None:
                    mapa_marcas = _marcas(db)
                marcas = sorted({_nombre_marca(r.marca, mapa_marcas) for r in activos if r.marca})
            items.append({
                "item": descripcion,
                "marcas": marcas,
                "ops": sorted({op.docto for op in ops}),
                "cantidad_op": cantidad_op,
                "producido": producido,
                "despachado": despachado,
                "pendiente": pendiente,
                "existencia": existencia,
                "listo": listo,
                "avance": listo / pendiente if listo is not None and pendiente else None,
                "valor_pendiente": v_pendiente,
                "valor_listo": listo * precio if listo is not None else None,
                "fecha_entrega": min((r.fecha_entrega for r in activos if r.fecha_entrega), default=None),
            })

        if pendiente_op <= 0 or listo_op / pendiente_op < minimo:
            continue
        activos = [r for rs in por_item.values() for r in rs if r.activo]
        items.sort(key=lambda i: (i["listo"] is None, -(i["valor_listo"] or i["valor_pendiente"])))
        salida.append({
            "pedido": pedido,
            "cliente": next((r.cliente for r in activos if r.cliente), None),
            "vendedor": next((r.vendedor for r in activos if r.vendedor), None),
            "fecha_entrega": min((r.fecha_entrega for r in activos if r.fecha_entrega), default=None),
            # Estado de sus renglones pendientes (Aprobado, Retenido…): solo para filtrar.
            "estados": sorted({r.estado for r in activos if r.estado}),
            "avance": listo_op / pendiente_op,
            "valor_listo": valor_listo,
            "valor_pendiente": valor_pendiente,
            "valor_sin_op": valor_sin_op,
            "items": items,
        })

    salida.sort(key=lambda p: -p["valor_listo"])
    return {"minimo": minimo, "pedidos": salida, "actualizado": _estado["cargado_en"], "error": None}
