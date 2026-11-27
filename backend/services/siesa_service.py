"""Integración de lectura con Siesa Connekta (ejecutarconsulta) y sincronización
de rutas hacia planeacion.rutas_siesa.

Emparejamiento de rutas:
  - Llave estable: f808_id  -> RutaSiesa.codigo_siesa
  - Nombre:        f808_descripcion -> RutaSiesa.nombre_ruta
    (es el mismo texto que trae dbo.op_numeros.ruta_op, por eso el nombre local
     debe ser idéntico al de Siesa para que Gantt/Planeación encuentren las OPs).
  - Primera sincronización: las rutas sin código se vinculan por nombre.

Nunca borra filas (las máquinas referencian rutas_siesa_id); solo crea,
renombra o desactiva.
"""
import os
import re
from datetime import datetime, timezone
from typing import Dict, List, Optional, Tuple

import httpx
from sqlalchemy.orm import Session

from models.planning import RutaSiesa


class SiesaError(Exception):
    """Fallo al consultar Siesa o respuesta inválida (-> HTTP 502)."""


class SiesaConfigError(Exception):
    """Falta configuración en .env (-> HTTP 500)."""


_MAX_PAGINAS = 50


def _credenciales() -> Dict[str, str]:
    # Acepta ConniKey/ConniToken y las variantes legacy CONNI_KEY/CONNI_TOKEN
    key = (os.getenv("ConniKey") or os.getenv("CONNI_KEY") or "").strip()
    token = (os.getenv("ConniToken") or os.getenv("CONNI_TOKEN") or "").strip()
    if not key or not token:
        raise SiesaConfigError("ConniKey o ConniToken no configurados en .env")
    return {"ConniKey": key, "ConniToken": token, "Content-Type": "application/json"}


def _campo(d: dict, *nombres: str):
    """Connekta devuelve llaves con tildes (total_páginas); tolera variantes sin tilde."""
    for n in nombres:
        if n in d:
            return d[n]
    return None


def connekta_consulta(url: str, tam_pag: int = 500, timeout: float = 60.0) -> List[dict]:
    """Ejecuta una consulta Connekta recorriendo todas las páginas.

    `url` es la URL de ejecutarconsulta tal cual está en .env (puede terminar en
    `&paginacion` sin valor); el parámetro de paginación se arma aquí.
    Lanza SiesaError si la respuesta es inválida o incompleta.
    """
    headers = _credenciales()
    base = re.sub(r"&paginacion(=[^&]*)?(?=&|$)", "", url.strip())

    filas: List[dict] = []
    total_registros: Optional[int] = None
    pagina = 1
    with httpx.Client(timeout=timeout) as client:
        while pagina <= _MAX_PAGINAS:
            final = f"{base}&paginacion=numPag={pagina}|tamPag={tam_pag}"
            try:
                resp = client.get(final, headers=headers)
            except httpx.HTTPError as e:
                raise SiesaError(f"Error al contactar Siesa: {e}") from e
            if resp.status_code >= 400:
                raise SiesaError(f"Siesa respondió HTTP {resp.status_code}: {resp.text[:300]}")
            try:
                data = resp.json()
            except ValueError as e:
                raise SiesaError(f"Respuesta no JSON de Siesa: {resp.text[:300]}") from e

            if data.get("codigo") not in (0, "0"):
                raise SiesaError(f"Siesa devolvió error: {data.get('mensaje') or data}")

            detalle = data.get("detalle") or {}
            datos = detalle.get("Datos") or []
            filas.extend(datos)

            total_registros = _campo(detalle, "total_registros")
            total_paginas = _campo(detalle, "total_páginas", "total_paginas") or 1
            if pagina >= int(total_paginas) or not datos:
                break
            pagina += 1

    if total_registros is not None and len(filas) != int(total_registros):
        raise SiesaError(
            f"Respuesta incompleta de Siesa: llegaron {len(filas)} de {total_registros} registros"
        )
    return filas


# ─── Sincronización de rutas ─────────────────────────────────────────────────

def _norm(s: Optional[str]) -> str:
    return " ".join((s or "").split()).upper()


def _limpio(s) -> str:
    return " ".join(str(s or "").split())


def _item(r_id, codigo, nombre, activo=None, cambios=None, nombre_anterior=None) -> dict:
    return {
        "id": r_id,
        "codigo_siesa": codigo or "",
        "nombre_ruta": nombre,
        "nombre_anterior": nombre_anterior,
        "activo": activo,
        "cambios": cambios or [],
    }


def _leer_rutas_siesa() -> Dict[str, Tuple[str, bool]]:
    url = (os.getenv("API_RUTAS_SIESA") or "").strip()
    if not url:
        raise SiesaConfigError("API_RUTAS_SIESA no configurado en .env")

    rutas: Dict[str, Tuple[str, bool]] = {}
    for f in connekta_consulta(url):
        codigo = _limpio(f.get("f808_id"))
        nombre = _limpio(f.get("f808_descripcion"))
        if not codigo or not nombre or codigo in rutas:
            continue
        try:
            activo = int(f.get("f808_ind_estado") or 0) == 1
        except (TypeError, ValueError):
            activo = False
        rutas[codigo] = (nombre, activo)

    if not rutas:
        # Nunca desactivar todo por una respuesta vacía
        raise SiesaError("Siesa no devolvió rutas; no se modificó nada")
    return rutas


def sync_rutas_siesa(db: Session, *, aplicar: bool, activar_nuevas: bool = False) -> dict:
    """Compara las rutas de Siesa con planeacion.rutas_siesa.

    aplicar=False -> solo calcula la vista previa (no escribe).
    aplicar=True  -> escribe los cambios y hace commit.

    Reglas:
      - Ruta de Siesa sin par local          -> se crea (activa solo si activar_nuevas).
      - Nombre distinto al de Siesa          -> se renombra al de Siesa.
      - Inactiva en Siesa y activa local     -> se desactiva.
      - Activa en Siesa e inactiva local     -> se respeta la decisión local.
      - Ruta local activa que no está en Siesa -> se desactiva (no se borra).
      - orden y descripcion locales no se tocan.
    """
    siesa = _leer_rutas_siesa()
    ahora = datetime.now(timezone.utc).replace(tzinfo=None)

    locales: List[RutaSiesa] = db.query(RutaSiesa).all()
    por_codigo = {r.codigo_siesa.strip(): r for r in locales if r.codigo_siesa and r.codigo_siesa.strip()}
    por_nombre: Dict[str, RutaSiesa] = {}
    for r in locales:
        por_nombre.setdefault(_norm(r.nombre_ruta), r)
    # nombre normalizado -> id local que lo ocupa (-1 = ruta nueva aún sin id)
    nombres_tomados: Dict[str, int] = {_norm(r.nombre_ruta): r.id for r in locales}
    orden_nuevas = max((r.orden or 0 for r in locales), default=0) + 1

    usados: set = set()
    nuevas, actualizadas, desactivadas, conflictos = [], [], [], []
    creadas: List[Tuple[dict, RutaSiesa]] = []
    vinculadas = 0
    sin_cambios = 0

    for codigo, (nombre, activo_siesa) in siesa.items():
        local = por_codigo.get(codigo)
        if local is None:
            cand = por_nombre.get(_norm(nombre))
            cand_codigo = (cand.codigo_siesa or "").strip() if cand else ""
            if cand is not None and cand.id not in usados and cand_codigo in ("", codigo):
                local = cand

        if local is None:
            if _norm(nombre) in nombres_tomados:
                conflictos.append(_item(
                    None, codigo, nombre,
                    cambios=["Ya existe una ruta local con este nombre vinculada a otro código Siesa"],
                ))
                continue
            activo_nueva = activo_siesa and activar_nuevas
            it = _item(None, codigo, nombre, activo=activo_nueva)
            nuevas.append(it)
            nombres_tomados[_norm(nombre)] = -1
            if aplicar:
                obj = RutaSiesa(
                    nombre_ruta=nombre,
                    codigo_siesa=codigo,
                    orden=orden_nuevas,
                    activo=activo_nueva,
                    sincronizado_at=ahora,
                )
                db.add(obj)
                creadas.append((it, obj))
            continue

        usados.add(local.id)
        cambios: List[str] = []
        nombre_anterior = None

        if local.nombre_ruta != nombre:
            otro = nombres_tomados.get(_norm(nombre))
            if otro is not None and otro != local.id:
                conflictos.append(_item(
                    local.id, codigo, local.nombre_ruta, activo=local.activo,
                    cambios=[f"Siesa la llama '{nombre}', pero ese nombre ya lo usa otra ruta local"],
                ))
            else:
                cambios.append(f"Nombre: '{local.nombre_ruta}' → '{nombre}'")
                nombre_anterior = local.nombre_ruta
                nombres_tomados.pop(_norm(local.nombre_ruta), None)
                nombres_tomados[_norm(nombre)] = local.id
                if aplicar:
                    local.nombre_ruta = nombre

        se_desactiva = not activo_siesa and bool(local.activo)
        if se_desactiva:
            cambios.append("Inactiva en Siesa → se desactiva")

        se_vincula = (local.codigo_siesa or "").strip() != codigo

        if aplicar:
            local.codigo_siesa = codigo
            local.sincronizado_at = ahora
            if se_desactiva:
                local.activo = False

        nombre_final = nombre if nombre_anterior else local.nombre_ruta
        if se_desactiva:
            desactivadas.append(_item(local.id, codigo, nombre_final, False, cambios, nombre_anterior))
        elif cambios:
            actualizadas.append(_item(local.id, codigo, nombre_final, bool(local.activo), cambios, nombre_anterior))
        elif se_vincula:
            vinculadas += 1
        else:
            sin_cambios += 1

    for r in locales:
        if r.id in usados or not r.activo:
            continue
        n_maq = len(r.maquinas or [])
        motivo = "No existe en Siesa → se desactiva"
        if n_maq:
            motivo += f" (tiene {n_maq} máquina(s) asignada(s))"
        desactivadas.append(_item(r.id, r.codigo_siesa, r.nombre_ruta, False, [motivo]))
        if aplicar:
            r.activo = False

    if aplicar:
        try:
            db.flush()
            for it, obj in creadas:
                it["id"] = obj.id
            db.commit()
        except Exception:
            db.rollback()
            raise

    return {
        "aplicado": aplicar,
        "total_siesa": len(siesa),
        "nuevas": nuevas,
        "actualizadas": actualizadas,
        "desactivadas": desactivadas,
        "conflictos": conflictos,
        "vinculadas": vinculadas,
        "sin_cambios": sin_cambios,
    }
