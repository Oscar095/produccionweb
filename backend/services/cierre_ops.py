"""
Cierre de OPs en Siesa (API Connekta "importar", env API_CERRAR_OPS).

Lo usan el Cierre Masivo de la app (routers/planning.py) y el cierre automático
diario (services/cierre_auto.py).
"""
from __future__ import annotations

import os
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Dict, List, Tuple

import httpx
from sqlalchemy import String, cast, func

from database import SessionLocal
from models.production import OpNumero

CIERRE_HILOS = 4   # envíos individuales simultáneos a Siesa cuando rechaza el lote
TIPO_INV_PRODUCTO = "in1430k.ex"   # renglón de producto terminado de la OP


class CierreNoConfigurado(RuntimeError):
    """Faltan API_CERRAR_OPS, ConniKey o ConniToken en el entorno."""


def config_cierre() -> Tuple[str, dict]:
    """(url, headers) del API de cierre. Acepta ConniKey/ConniToken o CONNI_KEY/CONNI_TOKEN."""
    url = os.getenv("API_CERRAR_OPS", "").strip()
    conni_key = (os.getenv("ConniKey") or os.getenv("CONNI_KEY") or "").strip()
    conni_token = (os.getenv("ConniToken") or os.getenv("CONNI_TOKEN") or "").strip()
    if not url or not conni_key or not conni_token:
        raise CierreNoConfigurado("API_CERRAR_OPS, ConniKey o ConniToken no configurados en .env")
    return url, {
        "ConniKey": conni_key,
        "ConniToken": conni_token,
        "Content-Type": "application/json",
    }


def es_producto():
    """Filtro SQL: renglón de producto terminado (el que se ve en Cierre Masivo)."""
    return func.lower(cast(OpNumero.tipo_inv, String(50))) == TIPO_INV_PRODUCTO


def sync_tras_cierre(disparador: str = "cierre") -> dict:
    """Refresca las OPs en línea desde Siesa para que la OP cerrada desaparezca ya,
    sin esperar al siguiente ciclo. Un fallo aquí no invalida el cierre."""
    from services import ops_live
    try:
        return ops_live.sincronizar(disparador, esperar=True)
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": str(e)}


def mensaje_siesa(payload: Any) -> str:
    """Texto legible del error que devuelve Siesa (Connekta importar)."""
    if isinstance(payload, str):
        return payload
    if isinstance(payload, dict):
        detalle = payload.get("detalle")
        if isinstance(detalle, list):
            textos = [
                str(d.get("f_detalle") or d.get("detalle") or d.get("mensaje") or "").strip()
                for d in detalle if isinstance(d, dict)
            ]
            textos = [t for t in dict.fromkeys(textos) if t]
            if textos:
                return " · ".join(textos)[:500]
        elif isinstance(detalle, str) and detalle.strip():
            return detalle.strip()[:500]
        for k in ("mensaje", "message", "error", "raw"):
            if payload.get(k):
                return str(payload[k])[:500]
    return str(payload)[:500]


def _rechazo_siesa(status: int, payload: Any) -> bool:
    if status >= 400:
        return True
    if isinstance(payload, dict) and "codigo" in payload:
        try:
            return int(payload["codigo"]) != 0
        except (TypeError, ValueError):
            return False
    return False


def _enviar_cierre(client: httpx.Client, url: str, headers: dict, doctos: List[int]) -> Tuple[bool, Any]:
    """Envía a Siesa el cierre de `doctos`. Devuelve (aceptado, respuesta de Siesa);
    si no hubo respuesta (red/timeout), la respuesta es el texto del error."""
    body = {"Documentos": [{"f850_consec_docto": str(d)} for d in doctos]}
    try:
        resp = client.post(url, headers=headers, json=body)
    except httpx.HTTPError as e:
        return False, f"Error al contactar Siesa: {e}"
    try:
        payload = resp.json()
    except ValueError:
        payload = {"raw": resp.text}
    return (not _rechazo_siesa(resp.status_code, payload)), payload


def cerrar_en_siesa(doctos: List[int], disparador: str = "cierre") -> dict:
    """
    Cierra varias OPs en Siesa. Primero se envían todas en una llamada; Siesa
    rechaza el lote completo si una sola falla, así que en ese caso se envían una
    a una: las válidas se cierran y solo las que Siesa rechaza vuelven con su error.
    Al final se sincroniza con Siesa y se confirma el estado real de cada OP.

    Devuelve {ok, enviados, cerradas, fallidas: {docto: error}, sin_confirmar,
    respuesta, sync}. Lanza CierreNoConfigurado si falta la configuración.
    """
    doctos = list(dict.fromkeys(doctos))
    url, headers = config_cierre()

    errores: Dict[int, str] = {}
    respuesta: Any = None
    with httpx.Client(timeout=120.0) as client:
        aceptado, respuesta = _enviar_cierre(client, url, headers, doctos)
        if not aceptado:
            if len(doctos) == 1 or isinstance(respuesta, str):
                # Una sola OP, o Siesa no respondió (no se sabe qué aplicó): no se
                # reintenta; la sincronización de abajo dice cuáles quedaron cerradas.
                errores = {d: mensaje_siesa(respuesta) for d in doctos}
            else:
                with ThreadPoolExecutor(max_workers=CIERRE_HILOS) as pool:
                    resultados = pool.map(
                        lambda d: _enviar_cierre(client, url, headers, [d]), doctos,
                    )
                    for d, (ok_d, resp_d) in zip(doctos, resultados):
                        if not ok_d:
                            errores[d] = mensaje_siesa(resp_d)
                respuesta = None

    sync = sync_tras_cierre(disparador)

    # Confirmación con el estado real de Siesa (si la sincronización corrió).
    sin_confirmar: List[int] = []
    if sync.get("ok") is True:
        with SessionLocal() as db:
            abiertas = {
                d for (d,) in db.query(OpNumero.docto)
                .filter(OpNumero.docto.in_(doctos), OpNumero.estados == 1, es_producto())
                .distinct()
            }
        # Siesa dio error pero la OP ya no está abierta: quedó cerrada (p. ej. ya lo estaba).
        errores = {d: e for d, e in errores.items() if d in abiertas}
        sin_confirmar = [d for d in doctos if d in abiertas and d not in errores]

    cerradas = [d for d in doctos if d not in errores and d not in sin_confirmar]
    return {
        "ok": not errores and not sin_confirmar,
        "enviados": len(doctos),
        "cerradas": cerradas,
        "fallidas": {d: errores[d] for d in doctos if d in errores},
        "sin_confirmar": sin_confirmar,
        "respuesta": respuesta,
        "sync": sync,
    }
