"""
Analítica avanzada de indicadores — /api/analitica

Tendencias, acumulados, participaciones, rankings, cascada de pérdidas OEE,
Pareto de paradas y mapa de calor. Todo se apoya en `analitica_service`, que
construye una tabla de hechos diaria de una sola pasada y agrega en memoria.

Prefijo propio A PROPÓSITO: `/api/indicadores/{kpi}` es una ruta catch-all y se
tragaría cualquier path nuevo declarado después de ella.

Las funciones de período y meta se importan de `routers.indicadores` en vez de
duplicarse: la reconciliación entre `/api/analitica/*` y `/api/indicadores/{kpi}`
depende de que ambos resuelvan los límites del mes exactamente igual.
"""
from __future__ import annotations

from calendar import monthrange
from datetime import date, datetime, time, timedelta
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func
from sqlalchemy.orm import Session

from auth import get_current_user
from database import get_db
from models.production import OpNumero, RegistroProduccion
from routers.indicadores import _MESES_LARGO, _bounds_mes, _meta_para, _parse_mes
from schemas.analitica import (
    BucketOut,
    DesgloseMaquinaOut,
    DescriptivaOut,
    FilaDesgloseOut,
    FilaProduccionOut,
    EtapaCascadaOut,
    ExcluidaOut,
    FilaHeatmapOut,
    HeatmapOut,
    ItemParetoOut,
    ItemParticipacionOut,
    ItemRankingOut,
    KpiResumenOut,
    ObservadoOut,
    ParetoParadasOut,
    ParticipacionOut,
    PerdidasOut,
    PeriodoOut,
    ProduccionTablaOut,
    ProduccionTendenciaOut,
    PuntoTendenciaOut,
    RankingOut,
    ResumenOut,
    TendenciaOut,
    VolumenesOut,
)
from services import analitica_service as A
from services import produccion_service as P

router = APIRouter(prefix="/api/analitica", tags=["analitica"])

KPIS = ["oee", "tasa_servicio", "disponibilidad", "eficiencia", "calidad"]

KPI_LABELS = {
    "oee": "OEE",
    "tasa_servicio": "OTIF",
    "disponibilidad": "Disponibilidad",
    "eficiencia": "Eficiencia",
    "calidad": "Calidad",
}

# Base mínima por defecto para entrar en un ranking. Sin esto el Top 10 se llena
# de máquinas que trabajaron tres horas con 100% de calidad.
MIN_HORAS_DEFECTO = 8.0
MIN_OPS_DEFECTO = 3


# ── Período ─────────────────────────────────────────────────

class Periodo:
    """
    Ventana de análisis + sus dos comparativos.

    `fin_acotado` corta a hoy (KPIs basados en horas operativas: un mes en curso
    no debe arrastrar los días futuros como denominador vacío). `fin_completo`
    llega a fin de mes, que es lo que necesita Tasa de Servicio, que cuenta OPs
    por fecha de entrega comprometida. Es la misma distinción que hace
    `routers/indicadores._bounds_mes(acotar_a_hoy)`.
    """

    def __init__(self, mes: Optional[str], ytd: bool):
        year, month = _parse_mes(mes)
        hoy = datetime.now()
        self.year = year
        self.month = month
        self.ytd = ytd

        if ytd:
            ini = datetime(year, 1, 1)
            fin = min(datetime(year, 12, 31, 23, 59, 59), hoy)
            if fin < ini:
                fin = ini
            self.inicio, self.fin_acotado, self.fin_completo = ini, fin, fin
            self.label = f"Acumulado {year}"
            # No hay "período anterior" natural en YTD; el comparativo es el YTD
            # del año pasado recortado a la misma fecha.
            self.anterior = None
            ini_prev = datetime(year - 1, 1, 1)
            fin_prev = min(_mismo_dia_anio_anterior(fin), datetime(year - 1, 12, 31, 23, 59, 59))
            self.anio_anterior = (ini_prev, fin_prev) if fin_prev > ini_prev else None
        else:
            self.inicio, self.fin_acotado = _bounds_mes(year, month, acotar_a_hoy=True)
            _, self.fin_completo = _bounds_mes(year, month, acotar_a_hoy=False)
            self.label = f"{_MESES_LARGO[month]} {year}"
            py, pm = (year - 1, 12) if month == 1 else (year, month - 1)
            self.anterior = _bounds_mes(py, pm, acotar_a_hoy=False)
            self.anio_anterior = _bounds_mes(year - 1, month, acotar_a_hoy=False)

    def out(self) -> PeriodoOut:
        return PeriodoOut(
            inicio=self.inicio.date(), fin=self.fin_completo.date(), label=self.label
        )


def _mismo_dia_anio_anterior(dt: datetime) -> datetime:
    try:
        return dt.replace(year=dt.year - 1)
    except ValueError:      # 29 de febrero
        return dt.replace(year=dt.year - 1, day=28)


def _primer_dia_menos_meses(d: date, n: int) -> date:
    total = d.year * 12 + (d.month - 1) - n
    return date(total // 12, total % 12 + 1, 1)


def _fin_de_mes(d: date) -> date:
    return date(d.year, d.month, monthrange(d.year, d.month)[1])


# ── Carga de datos ──────────────────────────────────────────

def _ids_permitidas(db: Session, maquina_id: Optional[int], ruta_id: Optional[int]) -> Optional[set[int]]:
    """Conjunto de máquinas admitidas por los filtros, o None si no hay filtro."""
    if maquina_id is not None:
        return {maquina_id}
    if ruta_id is not None:
        return A.maquina_ids_de_ruta(db, ruta_id)
    return None


def _cargar(
    db: Session,
    desde: datetime,
    hasta: datetime,
    maquina_id: Optional[int],
    ruta_id: Optional[int],
    con_ops: bool = False,
) -> tuple[A.HechosBundle, list[A.HechoOp]]:
    bundle = A.build_hechos(db, desde, hasta, maquina_id, ruta_id)
    ops: list[A.HechoOp] = []
    if con_ops:
        ops = A.build_hechos_ops(db, desde, hasta, _ids_permitidas(db, maquina_id, ruta_id))
    return bundle, ops


def _kpis_rango(bundle: A.HechosBundle, desde: date, hasta: date) -> A.KpiSet:
    """KPIs agregados de un sub-rango, colapsando todo a una celda por máquina."""
    hs = [h for h in bundle.hechos if desde <= h.dia <= hasta]
    return A.kpis(A.celdas(bundle, lambda _d: "T", hs))


def _kpis_maquina_rango(bundle: A.HechosBundle, desde: date, hasta: date) -> dict[int, A.KpiSet]:
    hs = [h for h in bundle.hechos if desde <= h.dia <= hasta]
    return A.kpis_por_maquina(A.celdas(bundle, lambda _d: "T", hs))


def _tasa_rango(ops: list[A.HechoOp], desde: date, hasta: date) -> tuple[float, int, int]:
    return A.kpi_tasa_servicio(
        [o for o in ops if o.fecha_prometida and desde <= o.fecha_prometida <= hasta]
    )


def _valor_kpi(kpi: str, ks: A.KpiSet, ops: list[A.HechoOp], desde: date, hasta: date) -> Optional[float]:
    if kpi == "tasa_servicio":
        valor, total, _ = _tasa_rango(ops, desde, hasta)
        return valor if total > 0 else None
    if not A.tiene_base(ks, kpi):
        return None
    return ks.valor(kpi)


def _semaforo(valor: float, meta: Optional[float]) -> str:
    """Mismo criterio que `colorForValue` en el frontend."""
    ref = min(max(meta if meta is not None else 80.0, 1.0), 100.0)
    if valor >= ref:
        return "verde"
    if valor >= ref * 0.8:
        return "amarillo"
    return "rojo"


def _desc_out(d: dict) -> DescriptivaOut:
    return DescriptivaOut(**d)


# ── /resumen ────────────────────────────────────────────────

@router.get("/resumen", response_model=ResumenOut)
def get_resumen(
    mes: Optional[str] = Query(default=None, description="Mes YYYY-MM. Default: mes actual."),
    ytd: bool = Query(default=False),
    maquina_id: Optional[int] = Query(default=None),
    ruta_id: Optional[int] = Query(default=None),
    db: Session = Depends(get_db),
    _=Depends(get_current_user),
):
    """
    Vista ejecutiva: los cinco KPIs con su meta, su variación contra el período
    anterior y contra el año pasado, una sparkline de 12 meses, los volúmenes
    absolutos del período y la distribución semáforo de las máquinas.
    """
    p = Periodo(mes, ytd)

    # Rango a cargar: el período + 12 meses de sparkline + los comparativos.
    spark_ini = _primer_dia_menos_meses(p.fin_acotado.date(), 11)
    candidatos = [spark_ini, p.inicio.date()]
    if p.anterior:
        candidatos.append(p.anterior[0].date())
    if p.anio_anterior:
        candidatos.append(p.anio_anterior[0].date())
    rango_ini = datetime.combine(min(candidatos), datetime.min.time())

    bundle, ops = _cargar(db, rango_ini, p.fin_completo, maquina_id, ruta_id, con_ops=True)

    ini_d, fin_a, fin_c = p.inicio.date(), p.fin_acotado.date(), p.fin_completo.date()
    ks = _kpis_rango(bundle, ini_d, fin_a)
    tasa_valor, tasa_total, tasa_atrasadas = _tasa_rango(ops, ini_d, fin_c)

    # Sparkline: 12 buckets mensuales terminando en el mes del período.
    spark_buckets = A.buckets_mes(spark_ini, p.fin_acotado.date())[-12:]
    spark_ks = {b.clave: _kpis_rango(bundle, b.inicio, b.fin) for b in spark_buckets}
    spark_tasa = {b.clave: _tasa_rango(ops, b.inicio, b.fin) for b in spark_buckets}

    por_maquina = _kpis_maquina_rango(bundle, ini_d, fin_a)
    tasa_maq = A.tasa_por_maquina(
        [o for o in ops if o.fecha_prometida and ini_d <= o.fecha_prometida <= fin_c]
    )

    kpis_out: list[KpiResumenOut] = []
    for kpi in KPIS:
        meta = _meta_para(db, kpi)
        valor = tasa_valor if kpi == "tasa_servicio" else (ks.valor(kpi) if A.tiene_base(ks, kpi) else 0.0)

        def _comparativo(rango) -> Optional[float]:
            if not rango:
                return None
            d0, d1 = rango[0].date(), rango[1].date()
            prev_ks = _kpis_rango(bundle, d0, d1)
            return _valor_kpi(kpi, prev_ks, ops, d0, d1)

        v_ant = _comparativo(p.anterior)
        v_ano = _comparativo(p.anio_anterior)

        if kpi == "tasa_servicio":
            spark = [
                (spark_tasa[b.clave][0] if spark_tasa[b.clave][1] > 0 else None)
                for b in spark_buckets
            ]
        else:
            spark = [
                (spark_ks[b.clave].valor(kpi) if A.tiene_base(spark_ks[b.clave], kpi) else None)
                for b in spark_buckets
            ]

        conteo = {"verde": 0, "amarillo": 0, "rojo": 0}
        if kpi == "tasa_servicio":
            for _mid, (v, total, _a) in tasa_maq.items():
                if total > 0:
                    conteo[_semaforo(v, meta)] += 1
        else:
            for _mid, mk in por_maquina.items():
                if A.tiene_base(mk, kpi):
                    conteo[_semaforo(mk.valor(kpi), meta)] += 1

        kpis_out.append(KpiResumenOut(
            kpi=kpi,
            label=KPI_LABELS[kpi],
            valor=valor,
            meta=meta,
            delta_meta=round(valor - meta, 1) if meta is not None else None,
            delta_periodo_anterior=round(valor - v_ant, 1) if v_ant is not None else None,
            delta_anio_anterior=round(valor - v_ano, 1) if v_ano is not None else None,
            sparkline=spark,
            maquinas_verde=conteo["verde"],
            maquinas_amarillo=conteo["amarillo"],
            maquinas_rojo=conteo["rojo"],
        ))

    return ResumenOut(
        periodo=p.out(),
        kpis=kpis_out,
        sparkline_labels=[b.label for b in spark_buckets],
        volumenes=VolumenesOut(
            produccion_buena=ks.buena,
            clase_b=ks.clase_b,
            desecho_raw=ks.desecho_raw,
            desecho_und=ks.desecho_und,
            produccion_total=ks.produccion_total,
            produccion_real=ks.produccion_real,
            produccion_teorica=round(ks.produccion_teorica, 1),
            horas_operativas=round(ks.horas_operativas, 1),
            horas_parada=round(ks.horas_parada, 1),
            n_maquinas=ks.n_maquinas,
            n_registros=ks.n_registros,
            dias_con_registro=ks.dias,
            ops_comprometidas=tasa_total,
            ops_atrasadas=tasa_atrasadas,
        ),
    )


# ── /tendencia ──────────────────────────────────────────────

@router.get("/tendencia", response_model=TendenciaOut)
def get_tendencia(
    kpi: str = Query(default="oee"),
    granularidad: str = Query(default="mes", pattern="^(mes|semana)$"),
    periodos: int = Query(default=12, ge=2, le=52),
    mes: Optional[str] = Query(default=None),
    maquina_id: Optional[int] = Query(default=None),
    ruta_id: Optional[int] = Query(default=None),
    db: Session = Depends(get_db),
    _=Depends(get_current_user),
):
    """
    Serie temporal del KPI terminando en el mes seleccionado: valor del bucket,
    acumulado corrido, media móvil de 3 y el mismo bucket del año anterior.

    El acumulado se recalcula sobre el rango [primer bucket .. bucket actual], no
    es un promedio de porcentajes — un KPI acumulado es el KPI del período
    acumulado.
    """
    kpi = kpi.replace("-", "_").lower()
    if kpi not in KPIS:
        raise HTTPException(status_code=404, detail=f"KPI '{kpi}' no encontrado")

    p = Periodo(mes, ytd=False)
    fin_d = p.fin_acotado.date() if kpi != "tasa_servicio" else p.fin_completo.date()

    if granularidad == "mes":
        ini_serie = _primer_dia_menos_meses(fin_d, periodos - 1)
        buckets = A.buckets_mes(ini_serie, fin_d)[-periodos:]
        bucket_fn = A.clave_mes
    else:
        ini_serie = fin_d - timedelta(weeks=periodos - 1)
        ini_serie -= timedelta(days=ini_serie.weekday())
        buckets = A.buckets_semana(ini_serie, fin_d)[-periodos:]
        bucket_fn = A.clave_semana

    if not buckets:
        raise HTTPException(status_code=400, detail="Rango de tendencia vacío")

    # Un año más atrás para poder pintar el comparativo del año anterior.
    carga_ini = datetime.combine(
        date(buckets[0].inicio.year - 1, buckets[0].inicio.month, 1), datetime.min.time()
    )
    carga_fin = datetime.combine(fin_d, datetime.max.time())
    bundle, ops = _cargar(
        db, carga_ini, carga_fin, maquina_id, ruta_id, con_ops=(kpi == "tasa_servicio")
    )

    meta = _meta_para(db, kpi)
    puntos: list[PuntoTendenciaOut] = []
    serie: list[Optional[float]] = []

    for b in buckets:
        ks = _kpis_rango(bundle, b.inicio, b.fin)
        valor = _valor_kpi(kpi, ks, ops, b.inicio, b.fin)
        serie.append(valor)

        ks_acum = _kpis_rango(bundle, buckets[0].inicio, b.fin)
        acumulado = _valor_kpi(kpi, ks_acum, ops, buckets[0].inicio, b.fin)

        try:
            prev_ini = b.inicio.replace(year=b.inicio.year - 1)
            prev_fin = b.fin.replace(year=b.fin.year - 1)
        except ValueError:
            prev_ini = b.inicio.replace(year=b.inicio.year - 1, day=28)
            prev_fin = b.fin.replace(year=b.fin.year - 1, day=28)
        ks_prev = _kpis_rango(bundle, prev_ini, prev_fin)
        anterior = _valor_kpi(kpi, ks_prev, ops, prev_ini, prev_fin)

        if kpi == "tasa_servicio":
            _v, total, _a = _tasa_rango(ops, b.inicio, b.fin)
            base = float(total)
        else:
            base = round(ks.horas_operativas, 1)

        puntos.append(PuntoTendenciaOut(
            bucket=b.clave,
            label=b.label,
            inicio=b.inicio,
            fin=b.fin,
            valor=valor,
            valor_acumulado=acumulado,
            valor_anio_anterior=anterior,
            meta_acumulada=meta,
            base=base,
            n_maquinas=ks.n_maquinas,
        ))

    mm = A.media_movil(serie, 3)
    for punto, v in zip(puntos, mm):
        punto.media_movil = v

    validos = [v for v in serie if v is not None]
    return TendenciaOut(
        kpi=kpi,
        granularidad=granularidad,
        meta=meta,
        pendiente=A.pendiente(validos),
        descriptiva=_desc_out(A.descriptiva(validos)),
        puntos=puntos,
    )


# ── /ranking ────────────────────────────────────────────────

@router.get("/ranking", response_model=RankingOut)
def get_ranking(
    kpi: str = Query(default="oee"),
    mes: Optional[str] = Query(default=None),
    ytd: bool = Query(default=False),
    top: int = Query(default=10, ge=1, le=50),
    criticas: int = Query(default=10, ge=1, le=50),
    min_horas: Optional[float] = Query(default=None, description="Base mínima. Default: max(8h, 5% de la mediana)."),
    maquina_id: Optional[int] = Query(default=None),
    ruta_id: Optional[int] = Query(default=None),
    db: Session = Depends(get_db),
    _=Depends(get_current_user),
):
    """
    Top N mejores máquinas y las N de mayor cuidado.

    Dos reglas hacen que esto sirva para decidir:

    1. **Umbral de exposición mínima.** Una máquina que trabajó tres horas con
       100% de calidad no es la mejor de la planta. Las que no llegan al umbral
       salen del ranking pero se devuelven en `excluidas` — nunca se ocultan.
    2. **Las críticas se ordenan por impacto, no por porcentaje.** Una máquina 10
       puntos bajo meta sobre un volumen grande cuesta más unidades que otra 40
       puntos abajo sobre volumen marginal.
    """
    kpi = kpi.replace("-", "_").lower()
    if kpi not in KPIS:
        raise HTTPException(status_code=404, detail=f"KPI '{kpi}' no encontrado")

    p = Periodo(mes, ytd)
    ini_d = p.inicio.date()
    fin_d = p.fin_completo.date() if kpi == "tasa_servicio" else p.fin_acotado.date()

    spark_ini = _primer_dia_menos_meses(fin_d, 5)
    carga_ini = datetime.combine(
        min(spark_ini, p.anterior[0].date() if p.anterior else spark_ini, ini_d),
        datetime.min.time(),
    )
    bundle, ops = _cargar(
        db, carga_ini, p.fin_completo, maquina_id, ruta_id, con_ops=(kpi == "tasa_servicio")
    )

    meta = _meta_para(db, kpi)
    spark_buckets = A.buckets_mes(spark_ini, fin_d)[-6:]

    # Motivo de parada dominante por máquina, para explicar el "por qué".
    motivo_top: dict[int, tuple[str, float]] = {}
    horas_motivo: dict[int, dict[str, float]] = {}
    for ev in bundle.paradas:
        horas = sum(h for d, h in ev.por_dia.items() if ini_d <= d <= fin_d)
        if horas <= 0:
            continue
        nombre = bundle.motivos.get(ev.motivo_id or -1) or "Sin motivo"
        horas_motivo.setdefault(ev.maquina_id, {})
        horas_motivo[ev.maquina_id][nombre] = horas_motivo[ev.maquina_id].get(nombre, 0.0) + horas
    for mid, mapa in horas_motivo.items():
        nombre, horas = max(mapa.items(), key=lambda kv: kv[1])
        motivo_top[mid] = (nombre, round(horas, 1))

    items: list[ItemRankingOut] = []
    excluidas: list[ExcluidaOut] = []

    if kpi == "tasa_servicio":
        actual = A.tasa_por_maquina(
            [o for o in ops if o.fecha_prometida and ini_d <= o.fecha_prometida <= fin_d]
        )
        previo = (
            A.tasa_por_maquina([
                o for o in ops
                if o.fecha_prometida and p.anterior[0].date() <= o.fecha_prometida <= p.anterior[1].date()
            ]) if p.anterior else {}
        )
        # Sparkline POR MÁQUINA (no la global): se calcula una vez por bucket y
        # se indexa por máquina, en vez de recalcular dentro del bucle.
        spark_tasa = {
            b.clave: A.tasa_por_maquina(
                [o for o in ops if o.fecha_prometida and b.inicio <= o.fecha_prometida <= b.fin]
            )
            for b in spark_buckets
        }
        for mid, (valor, total, atrasadas) in actual.items():
            nombre = "Sin asignar" if mid == 0 else (
                bundle.maquinas[mid].nombre if mid in bundle.maquinas else f"#{mid}"
            )
            if total < MIN_OPS_DEFECTO:
                excluidas.append(ExcluidaOut(
                    maquina_id=mid, maquina_nombre=nombre,
                    motivo=f"Sólo {total} OP(s) comprometidas (mínimo {MIN_OPS_DEFECTO})",
                ))
                continue
            gap = round(valor - meta, 1) if meta is not None else None
            prev = previo.get(mid)
            spark = [
                (spark_tasa[b.clave][mid][0]
                 if mid in spark_tasa[b.clave] and spark_tasa[b.clave][mid][1] > 0 else None)
                for b in spark_buckets
            ]
            items.append(ItemRankingOut(
                maquina_id=mid,
                maquina_nombre=nombre,
                valor=valor,
                gap_pts=gap,
                base_unidades=total,
                impacto_unidades=round(max(0.0, -(gap or 0.0)) / 100.0 * total, 2),
                tendencia_pts=round(valor - prev[0], 1) if prev and prev[1] > 0 else None,
                sparkline=spark,
            ))
        n_evaluadas = len(items)
        umbral = float(MIN_OPS_DEFECTO)
    else:
        actual = _kpis_maquina_rango(bundle, ini_d, fin_d)
        previo = (
            _kpis_maquina_rango(bundle, p.anterior[0].date(), p.anterior[1].date())
            if p.anterior else {}
        )
        con_base = {mid: k for mid, k in actual.items() if A.tiene_base(k, kpi)}

        if min_horas is not None:
            umbral = min_horas
        else:
            horas = sorted(k.horas_operativas for k in con_base.values())
            mediana = horas[len(horas) // 2] if horas else 0.0
            umbral = max(MIN_HORAS_DEFECTO, mediana * 0.05)

        spark_maq = {
            b.clave: _kpis_maquina_rango(bundle, b.inicio, b.fin) for b in spark_buckets
        }

        for mid, k in actual.items():
            info = bundle.maquinas.get(mid)
            nombre = info.nombre if info else f"#{mid}"
            if mid not in con_base:
                excluidas.append(ExcluidaOut(
                    maquina_id=mid, maquina_nombre=nombre,
                    motivo=_motivo_sin_base(kpi), base_horas=round(k.horas_operativas, 1),
                ))
                continue
            if k.horas_operativas < umbral:
                excluidas.append(ExcluidaOut(
                    maquina_id=mid, maquina_nombre=nombre,
                    motivo=f"Base insuficiente: {k.horas_operativas:.1f} h (mínimo {umbral:.1f} h)",
                    base_horas=round(k.horas_operativas, 1),
                ))
                continue

            valor = k.valor(kpi)
            gap = round(valor - meta, 1) if meta is not None else None
            base_impacto = k.produccion_total if kpi == "calidad" else k.produccion_teorica
            prev = previo.get(mid)

            pilar = None
            if kpi == "oee":
                pilar = min(
                    [("Disponibilidad", k.disponibilidad),
                     ("Rendimiento", k.eficiencia),
                     ("Calidad", k.calidad)],
                    key=lambda kv: kv[1],
                )[0]

            mt = motivo_top.get(mid)
            items.append(ItemRankingOut(
                maquina_id=mid,
                maquina_nombre=nombre,
                valor=valor,
                gap_pts=gap,
                base_horas=round(k.horas_operativas, 1),
                base_unidades=k.produccion_total,
                impacto_unidades=round(max(0.0, -(gap or 0.0)) / 100.0 * base_impacto, 1),
                tendencia_pts=(
                    round(valor - prev.valor(kpi), 1)
                    if prev and A.tiene_base(prev, kpi) else None
                ),
                disponibilidad_pct=k.disponibilidad,
                rendimiento_pct=k.eficiencia,
                calidad_pct=k.calidad,
                pilar_debil=pilar,
                motivo_top=mt[0] if mt else None,
                motivo_top_horas=mt[1] if mt else None,
                sparkline=[
                    (spark_maq[b.clave][mid].valor(kpi)
                     if mid in spark_maq[b.clave] and A.tiene_base(spark_maq[b.clave][mid], kpi)
                     else None)
                    for b in spark_buckets
                ],
            ))
        n_evaluadas = len(items)

    mejores = sorted(items, key=lambda i: i.valor, reverse=True)[:top]

    # Sólo son críticas las que están POR DEBAJO de la meta. Si el KPI no tiene
    # meta configurada no hay contra qué medir la brecha y se listan las de peor
    # valor; pero si la meta existe y nadie la incumple, la lista va vacía — no
    # se inventan críticas para llenar el panel.
    if meta is None:
        pool = sorted(items, key=lambda i: i.valor)
    else:
        pool = sorted(
            [i for i in items if i.gap_pts is not None and i.gap_pts < 0],
            key=lambda i: (i.impacto_unidades, -i.valor), reverse=True,
        )
    criticas_out = pool[:criticas]

    excluidas.sort(key=lambda e: e.base_horas, reverse=True)
    return RankingOut(
        kpi=kpi,
        meta=meta,
        min_horas=round(umbral, 1),
        n_evaluadas=n_evaluadas,
        mejores=mejores,
        criticas=criticas_out,
        excluidas=excluidas,
    )


def _motivo_sin_base(kpi: str) -> str:
    return {
        "eficiencia": "Sin capacidad configurada (capacidad_hora = 0 o calcula_capacidad = False)",
        "calidad": "Sin producción registrada en el período",
        "disponibilidad": "Sin horas operativas en el período",
        "oee": "Falta base en alguno de los tres pilares (D, R o Q)",
    }.get(kpi, "Sin base en el período")


# ── /participacion ──────────────────────────────────────────

_METRICA_UNIDAD = {
    "produccion": "und",
    "buena": "und",
    "desecho": "und (desecho)",
    "horas_parada": "h",
    "horas_operativas": "h",
}


@router.get("/participacion", response_model=ParticipacionOut)
def get_participacion(
    dimension: str = Query(default="maquina", pattern="^(maquina|ruta|centro|marca|item)$"),
    metrica: str = Query(default="produccion", pattern="^(produccion|buena|desecho|horas_parada|horas_operativas)$"),
    mes: Optional[str] = Query(default=None),
    ytd: bool = Query(default=False),
    top: int = Query(default=10, ge=1, le=50),
    maquina_id: Optional[int] = Query(default=None),
    ruta_id: Optional[int] = Query(default=None),
    db: Session = Depends(get_db),
    _=Depends(get_current_user),
):
    """
    Reparto de una métrica entre las categorías de una dimensión, con porcentaje
    acumulado para leerlo como Pareto. Lo que sobra del Top N se agrupa en "Otros"
    en vez de desaparecer, para que los porcentajes sigan sumando 100.
    """
    if dimension in ("marca", "item") and metrica in ("horas_parada", "horas_operativas"):
        raise HTTPException(
            status_code=400,
            detail=f"La métrica '{metrica}' es por máquina; no se puede repartir por {dimension}.",
        )

    p = Periodo(mes, ytd)
    ini_d, fin_d = p.inicio.date(), p.fin_acotado.date()

    if dimension in ("marca", "item"):
        totales = _participacion_por_op(db, p, metrica, dimension, maquina_id, ruta_id)
    else:
        bundle, _ = _cargar(db, p.inicio, p.fin_acotado, maquina_id, ruta_id)
        totales = {}
        for h in bundle.hechos:
            if not (ini_d <= h.dia <= fin_d):
                continue
            info = bundle.maquinas.get(h.maquina_id)
            if info is None:
                continue
            if dimension == "maquina":
                clave, etiqueta = str(info.maquina_id), info.nombre
            elif dimension == "ruta":
                clave = str(info.ruta_id or 0)
                etiqueta = info.ruta_nombre or "Sin ruta"
            else:
                clave = str(info.centro_id or 0)
                etiqueta = info.centro_nombre or "Sin centro"
            valor = {
                "produccion": h.buena + h.clase_b + h.desecho_raw,
                "buena": h.buena,
                "desecho": h.desecho_raw,
                "horas_parada": h.horas_parada,
                "horas_operativas": h.horas_operativas,
            }[metrica]
            actual = totales.get(clave, (etiqueta, 0.0))
            totales[clave] = (etiqueta, actual[1] + float(valor))

    return _armar_participacion(totales, dimension, metrica, top)


def _participacion_por_op(
    db: Session,
    p: Periodo,
    metrica: str,
    dimension: str,
    maquina_id: Optional[int],
    ruta_id: Optional[int],
) -> dict[str, tuple[str, float]]:
    """
    Producción agregada por marca o item.

    Se hace en dos queries y se cruza en Python en vez de con un JOIN: cada
    `docto` tiene ~3 filas en `op_numeros` (el producto real más sus componentes
    WIP) y un JOIN directo multiplicaría la producción. Filtrando por
    `tipo_inv = 1430K.ex` y quedándose con una fila por docto se evita el fan-out.
    """
    q = db.query(
        RegistroProduccion.numero_op,
        func.sum(func.coalesce(RegistroProduccion.produccion, 0)),
        func.sum(func.coalesce(RegistroProduccion.clase_b, 0)),
        func.sum(func.coalesce(RegistroProduccion.desecho, 0)),
    ).filter(
        RegistroProduccion.fecha >= p.inicio,
        RegistroProduccion.fecha <= p.fin_acotado,
    )
    ids = _ids_permitidas(db, maquina_id, ruta_id)
    if ids is not None:
        q = q.filter(RegistroProduccion.maquina.in_(ids or {-1}))
    filas = q.group_by(RegistroProduccion.numero_op).all()
    if not filas:
        return {}

    doctos = [f[0] for f in filas if f[0] is not None]
    etiquetas: dict[int, str] = {}
    for docto, marca, item in (
        db.query(OpNumero.docto, OpNumero.marca, OpNumero.item)
        .filter(OpNumero.docto.in_(doctos), OpNumero.tipo_inv.like("%1430K.ex%"))
        .all()
    ):
        if docto in etiquetas:
            continue
        valor = (marca if dimension == "marca" else item) or ""
        etiquetas[docto] = valor.strip() or ("Sin marca" if dimension == "marca" else "Sin item")

    totales: dict[str, tuple[str, float]] = {}
    for numero_op, buena, clase_b, desecho in filas:
        etiqueta = etiquetas.get(numero_op, "Sin clasificar")
        valor = {
            "produccion": int(buena or 0) + int(clase_b or 0) + int(desecho or 0),
            "buena": int(buena or 0),
            "desecho": int(desecho or 0),
        }[metrica]
        actual = totales.get(etiqueta, (etiqueta, 0.0))
        totales[etiqueta] = (etiqueta, actual[1] + float(valor))
    return totales


def _armar_participacion(
    totales: dict[str, tuple[str, float]], dimension: str, metrica: str, top: int
) -> ParticipacionOut:
    orden = sorted(totales.items(), key=lambda kv: kv[1][1], reverse=True)
    orden = [o for o in orden if o[1][1] > 0]
    total = sum(v[1] for _k, v in orden)

    items: list[ItemParticipacionOut] = []
    acumulado = 0.0
    for clave, (etiqueta, valor) in orden[:top]:
        pct = (valor / total * 100) if total else 0.0
        acumulado += pct
        items.append(ItemParticipacionOut(
            clave=clave, etiqueta=etiqueta,
            valor=round(valor, 1), pct=round(pct, 1), pct_acumulado=round(min(acumulado, 100.0), 1),
        ))

    resto = orden[top:]
    if resto:
        valor = sum(v[1] for _k, v in resto)
        pct = (valor / total * 100) if total else 0.0
        items.append(ItemParticipacionOut(
            clave="__otros__", etiqueta=f"Otros ({len(resto)})",
            valor=round(valor, 1), pct=round(pct, 1), pct_acumulado=100.0,
        ))

    return ParticipacionOut(
        dimension=dimension,
        metrica=metrica,
        unidad=_METRICA_UNIDAD[metrica],
        total=round(total, 1),
        n_categorias=len(orden),
        items=items,
    )


# ── /perdidas ───────────────────────────────────────────────

@router.get("/perdidas", response_model=PerdidasOut)
def get_perdidas(
    mes: Optional[str] = Query(default=None),
    ytd: bool = Query(default=False),
    maquina_id: Optional[int] = Query(default=None),
    ruta_id: Optional[int] = Query(default=None),
    db: Session = Depends(get_db),
    _=Depends(get_current_user),
):
    """
    Cascada de pérdidas del OEE, en unidades.

    Se deriva de los tres pilares y no de sumas crudas, de modo que
    `buenas_equivalentes / produccion_teorica` es exactamente el OEE publicado.

    OJO: `teórica × D × R` NO es la producción real observada — Eficiencia no
    descuenta paradas (ya las cobra Disponibilidad). Por eso se devuelve además
    `observado`, y la UI debe rotular la cascada como "salida esperada según los
    pilares" con lo observado en un pie de reconciliación.
    """
    p = Periodo(mes, ytd)
    bundle, _ = _cargar(db, p.inicio, p.fin_acotado, maquina_id, ruta_id)
    ks = _kpis_rango(bundle, p.inicio.date(), p.fin_acotado.date())

    teorica = ks.produccion_teorica
    d, r, q = ks.disponibilidad / 100.0, ks.eficiencia / 100.0, ks.calidad / 100.0

    perd_d = teorica * (1 - d)
    perd_r = teorica * d * (1 - r)
    perd_q = teorica * d * r * (1 - q)
    buenas = teorica * d * r * q

    def _pct(v: float) -> float:
        return round(v / teorica * 100, 1) if teorica > 0 else 0.0

    etapas = [
        EtapaCascadaOut(clave="teorica", label="Producción teórica", tipo="total",
                        valor=round(teorica, 1), base=0.0, pct=100.0 if teorica else 0.0),
        EtapaCascadaOut(clave="perdida_disponibilidad", label="Pérdida por Disponibilidad",
                        tipo="perdida", valor=round(perd_d, 1),
                        base=round(teorica - perd_d, 1), pct=_pct(perd_d)),
        EtapaCascadaOut(clave="perdida_rendimiento", label="Pérdida por Rendimiento",
                        tipo="perdida", valor=round(perd_r, 1),
                        base=round(teorica * d - perd_r, 1), pct=_pct(perd_r)),
        EtapaCascadaOut(clave="perdida_calidad", label="Pérdida por Calidad",
                        tipo="perdida", valor=round(perd_q, 1),
                        base=round(teorica * d * r - perd_q, 1), pct=_pct(perd_q)),
        EtapaCascadaOut(clave="buenas", label="Buenas equivalentes", tipo="resultado",
                        valor=round(buenas, 1), base=0.0, pct=_pct(buenas)),
    ]

    return PerdidasOut(
        periodo=p.out(),
        produccion_teorica=round(teorica, 1),
        perdida_disponibilidad=round(perd_d, 1),
        perdida_rendimiento=round(perd_r, 1),
        perdida_calidad=round(perd_q, 1),
        buenas_equivalentes=round(buenas, 1),
        disponibilidad_pct=ks.disponibilidad,
        rendimiento_pct=ks.eficiencia,
        calidad_pct=ks.calidad,
        oee_pct=ks.oee,
        etapas=etapas,
        observado=ObservadoOut(
            produccion_buena=ks.buena,
            clase_b=ks.clase_b,
            desecho_raw=ks.desecho_raw,
            desecho_und=ks.desecho_und,
            produccion_real=ks.produccion_real,
        ),
    )


# ── /paradas/pareto ─────────────────────────────────────────

@router.get("/paradas/pareto", response_model=ParetoParadasOut)
def get_pareto_paradas(
    dimension: str = Query(default="motivo", pattern="^(motivo|asunto|maquina)$"),
    mes: Optional[str] = Query(default=None),
    ytd: bool = Query(default=False),
    top: int = Query(default=10, ge=1, le=50),
    maquina_id: Optional[int] = Query(default=None),
    ruta_id: Optional[int] = Query(default=None),
    db: Session = Depends(get_db),
    _=Depends(get_current_user),
):
    """
    Regla 80/20 de las horas de parada, desde `dbo.solicitudes_mantenimiento` —
    la misma fuente que alimenta el KPI de Disponibilidad, así que el Pareto
    explica exactamente las horas que ese KPI descuenta.

    MTTR = horas de parada / tickets. MTBF = horas operativas / tickets.
    """
    p = Periodo(mes, ytd)
    ini_d, fin_d = p.inicio.date(), p.fin_acotado.date()
    bundle, _ = _cargar(db, p.inicio, p.fin_acotado, maquina_id, ruta_id)
    ks = _kpis_rango(bundle, ini_d, fin_d)

    grupos: dict[str, tuple[str, float, int]] = {}
    total_horas = 0.0
    n_tickets = 0
    abiertos = 0

    for ev in bundle.paradas:
        horas = sum(h for d, h in ev.por_dia.items() if ini_d <= d <= fin_d)
        if horas <= 0:
            continue
        n_tickets += 1
        if ev.abierto:
            abiertos += 1
        total_horas += horas

        if dimension == "motivo":
            clave = str(ev.motivo_id or 0)
            etiqueta = bundle.motivos.get(ev.motivo_id or -1) or "Sin motivo"
        elif dimension == "asunto":
            clave = str(ev.asunto_id or 0)
            etiqueta = bundle.asuntos.get(ev.asunto_id or -1) or "Sin asunto"
        else:
            clave = str(ev.maquina_id)
            info = bundle.maquinas.get(ev.maquina_id)
            etiqueta = info.nombre if info else f"#{ev.maquina_id}"

        etq, h_acc, n_acc = grupos.get(clave, (etiqueta, 0.0, 0))
        grupos[clave] = (etq, h_acc + horas, n_acc + 1)

    orden = sorted(grupos.items(), key=lambda kv: kv[1][1], reverse=True)
    items: list[ItemParetoOut] = []
    acumulado = 0.0
    for clave, (etiqueta, horas, n_ev) in orden[:top]:
        pct = (horas / total_horas * 100) if total_horas else 0.0
        acumulado += pct
        items.append(ItemParetoOut(
            clave=clave, etiqueta=etiqueta, horas=round(horas, 1), n_eventos=n_ev,
            pct=round(pct, 1), pct_acumulado=round(min(acumulado, 100.0), 1),
            mttr_h=round(horas / n_ev, 2) if n_ev else 0.0,
        ))

    resto = orden[top:]
    if resto:
        horas = sum(v[1] for _k, v in resto)
        n_ev = sum(v[2] for _k, v in resto)
        items.append(ItemParetoOut(
            clave="__otros__", etiqueta=f"Otros ({len(resto)})", horas=round(horas, 1),
            n_eventos=n_ev, pct=round((horas / total_horas * 100) if total_horas else 0.0, 1),
            pct_acumulado=100.0, mttr_h=round(horas / n_ev, 2) if n_ev else 0.0,
        ))

    return ParetoParadasOut(
        dimension=dimension,
        periodo=p.out(),
        total_horas=round(total_horas, 1),
        n_tickets=n_tickets,
        tickets_abiertos=abiertos,
        mttr_h=round(total_horas / n_tickets, 2) if n_tickets else 0.0,
        mtbf_h=round(ks.horas_operativas / n_tickets, 2) if n_tickets else 0.0,
        items=items,
    )


# ── /heatmap ────────────────────────────────────────────────

@router.get("/heatmap", response_model=HeatmapOut)
def get_heatmap(
    kpi: str = Query(default="oee"),
    granularidad: str = Query(default="semana", pattern="^(mes|semana)$"),
    mes: Optional[str] = Query(default=None),
    ytd: bool = Query(default=False),
    maquina_id: Optional[int] = Query(default=None),
    ruta_id: Optional[int] = Query(default=None),
    db: Session = Depends(get_db),
    _=Depends(get_current_user),
):
    """
    Matriz máquina × bucket. Revela lo que el promedio esconde: una máquina que
    se cae siempre la misma semana, o una caída puntual que arrastra el mes.
    """
    kpi = kpi.replace("-", "_").lower()
    if kpi not in KPIS:
        raise HTTPException(status_code=404, detail=f"KPI '{kpi}' no encontrado")

    p = Periodo(mes, ytd)
    ini_d = p.inicio.date()
    fin_d = p.fin_completo.date() if kpi == "tasa_servicio" else p.fin_acotado.date()
    if fin_d < ini_d:
        fin_d = ini_d

    buckets = (
        A.buckets_mes(ini_d, fin_d) if granularidad == "mes" else A.buckets_semana(ini_d, fin_d)
    )
    bundle, ops = _cargar(
        db, p.inicio, p.fin_completo, maquina_id, ruta_id, con_ops=(kpi == "tasa_servicio")
    )
    meta = _meta_para(db, kpi)

    nombres: dict[int, str] = {mid: i.nombre for mid, i in bundle.maquinas.items()}
    matriz: dict[int, list[Optional[float]]] = {}

    if kpi == "tasa_servicio":
        for o in ops:
            if o.maquina_id not in nombres:
                nombres[o.maquina_id] = "Sin asignar" if o.maquina_id == 0 else f"#{o.maquina_id}"
        for i, b in enumerate(buckets):
            en_bucket = [
                o for o in ops if o.fecha_prometida and b.inicio <= o.fecha_prometida <= b.fin
            ]
            por_maq = A.tasa_por_maquina(en_bucket)
            for mid in nombres:
                fila = matriz.setdefault(mid, [None] * len(buckets))
                res = por_maq.get(mid)
                fila[i] = res[0] if res and res[1] > 0 else None
    else:
        for i, b in enumerate(buckets):
            por_maq = _kpis_maquina_rango(bundle, b.inicio, b.fin)
            for mid in nombres:
                fila = matriz.setdefault(mid, [None] * len(buckets))
                k = por_maq.get(mid)
                fila[i] = k.valor(kpi) if k and A.tiene_base(k, kpi) else None

    periodo_maq = (
        A.tasa_por_maquina([
            o for o in ops if o.fecha_prometida and ini_d <= o.fecha_prometida <= fin_d
        ]) if kpi == "tasa_servicio" else _kpis_maquina_rango(bundle, ini_d, fin_d)
    )

    # ── Carga de trabajo por máquina ──
    # El KPI solo no basta para priorizar: un 40% en una máquina que mueve el
    # 15% de la planta cuesta muchísimo más que el mismo 40% en una casi parada.
    #
    # La carga es SIEMPRE la misma base contra la que se mide cada indicador, de
    # modo que `impacto = brecha × carga` sale exacto y explicable:
    #   Calidad                → producción total del período (lo que sí se hizo)
    #   Disponibilidad/Efic/OEE→ capacidad teórica (capacidad_hora × horas op.)
    #   Tasa de Servicio       → OPs comprometidas
    es_tasa = kpi == "tasa_servicio"
    if es_tasa:
        carga_label, carga_unidad = "OPs comprometidas", "OPs"
    elif kpi == "calidad":
        carga_label, carga_unidad = "Producción del período", "und"
    else:
        carga_label, carga_unidad = "Capacidad del período", "und"

    filas: list[FilaHeatmapOut] = []
    for mid, valores in matriz.items():
        if all(v is None for v in valores):
            continue
        sin_cap = False
        if es_tasa:
            res = periodo_maq.get(mid)
            promedio = res[0] if res and res[1] > 0 else 0.0
            base = 0.0
            carga = float(res[1]) if res else 0.0
        else:
            k = periodo_maq.get(mid)
            promedio = k.valor(kpi) if k and A.tiene_base(k, kpi) else 0.0
            base = round(k.horas_operativas, 1) if k else 0.0
            carga = round(k.produccion_total if kpi == "calidad" else k.produccion_teorica, 1) if k else 0.0
            # Sólo es una carencia de configuración si el KPI depende de la
            # capacidad; Calidad se mide sobre producción real y no la necesita.
            if kpi != "calidad":
                info = bundle.maquinas.get(mid)
                sin_cap = info is not None and not info.cuenta_capacidad

        gap = (meta - promedio) if meta is not None else 0.0
        filas.append(FilaHeatmapOut(
            maquina_id=mid, maquina_nombre=nombres.get(mid),
            valores=valores, promedio=promedio, base_horas=base,
            carga=carga,
            impacto_unidades=round(max(0.0, gap) / 100.0 * carga, 1),
            sin_capacidad=sin_cap,
        ))

    carga_total = sum(f.carga for f in filas)
    for f in filas:
        f.carga_pct = round(f.carga / carga_total * 100, 1) if carga_total > 0 else 0.0

    filas.sort(key=lambda f: f.promedio, reverse=True)
    return HeatmapOut(
        kpi=kpi,
        granularidad=granularidad,
        meta=meta,
        buckets=[
            BucketOut(clave=b.clave, label=b.label, inicio=b.inicio, fin=b.fin) for b in buckets
        ],
        filas=filas,
        carga_label=carga_label,
        carga_unidad=carga_unidad,
        carga_total=round(carga_total, 1),
    )


# ── /desglose-maquina ───────────────────────────────────────

_DIAS_CORTO = ["Lun", "Mar", "Mié", "Jue", "Vie", "Sáb", "Dom"]
_MES_CORTO = ["", "Ene", "Feb", "Mar", "Abr", "May", "Jun", "Jul", "Ago", "Sep", "Oct", "Nov", "Dic"]


@router.get("/desglose-maquina", response_model=DesgloseMaquinaOut)
def get_desglose_maquina(
    maquina_id: int = Query(...),
    mes: Optional[str] = Query(default=None),
    ytd: bool = Query(default=False),
    granularidad: str = Query(default="dia", pattern="^(dia|semana|mes)$"),
    db: Session = Depends(get_db),
    _=Depends(get_current_user),
):
    """
    Disponibilidad, Eficiencia, Calidad y OEE de UNA máquina por día, semana o
    mes del período, con sus datos base. Misma tabla de hechos y mismas reglas
    que el resto de la analítica (suma numeradores y denominadores por bucket).
    """
    p = Periodo(mes, ytd)
    bundle, _ops = _cargar(db, p.inicio, p.fin_acotado, maquina_id, None)

    def _clave(d: date) -> str:
        if granularidad == "dia":
            return d.isoformat()
        return A.clave_semana(d) if granularidad == "semana" else A.clave_mes(d)

    dias_de: dict[str, list[date]] = {}
    for h in bundle.hechos:
        if h.maquina_id == maquina_id:
            dias_de.setdefault(_clave(h.dia), []).append(h.dia)
    por_bucket = A.kpis_por_bucket(A.celdas(bundle, _clave))

    filas: list[FilaDesgloseOut] = []
    for clave in sorted(por_bucket):
        ks = por_bucket[clave]
        dias = sorted(dias_de.get(clave, [])) or [p.inicio.date()]
        ini, fin = dias[0], dias[-1]
        if granularidad == "dia":
            label = f"{_DIAS_CORTO[ini.weekday()]} {ini.day:02d} {_MES_CORTO[ini.month]}"
        elif granularidad == "semana":
            label = f"Sem {ini.isocalendar()[1]} ({ini.day:02d}–{fin.day:02d} {_MES_CORTO[fin.month]})"
        else:
            label = f"{_MES_CORTO[ini.month]} {str(ini.year)[2:]}"
        con_cap = ks.produccion_teorica > 0
        con_prod = ks.produccion_total > 0
        con_horas = ks.horas_operativas > 0
        filas.append(FilaDesgloseOut(
            clave=clave, label=label, inicio=ini, fin=fin, dias=ks.dias,
            horas_operativas=round(ks.horas_operativas, 1),
            horas_parada=round(ks.horas_parada, 1),
            disponibilidad=ks.disponibilidad if con_horas else None,
            produccion_real=ks.produccion_real,
            produccion_teorica=round(ks.produccion_teorica),
            eficiencia=ks.eficiencia if con_cap else None,
            buena=ks.buena, clase_b=ks.clase_b, desecho=ks.desecho_und,
            produccion_total=ks.produccion_total,
            calidad=ks.calidad if con_prod else None,
            oee=ks.oee if (con_cap and con_prod and con_horas) else None,
        ))

    info = bundle.maquinas.get(maquina_id)
    return DesgloseMaquinaOut(
        maquina_id=maquina_id,
        maquina_nombre=info.nombre if info else None,
        granularidad=granularidad,
        periodo=p.out(),
        filas=filas,
    )


# ── /produccion ─────────────────────────────────────────────

_PATRON_DIM = "^(maquina|operario|lider|turno|ruta|dia|semana|mes)$"
_PATRON_GRUPO = "^(terminado|semiproceso)$"
_PATRON_IDS = r"^\d+(,\d+)*$"


def _ids_produccion(
    db: Session, maquina_id: Optional[int], ruta_id: Optional[int], maquinas: Optional[str],
) -> Optional[set[int]]:
    """Máquinas de los filtros generales, acotadas además a la lista `maquinas` ("3,7,12")."""
    ids = _ids_permitidas(db, maquina_id, ruta_id)
    if maquinas:
        lista = {int(x) for x in maquinas.split(",")}
        ids = lista if ids is None else ids & lista
    return ids


@router.get("/produccion/tendencia", response_model=ProduccionTendenciaOut)
def get_produccion_tendencia(
    mes: Optional[str] = Query(default=None),
    maquina_id: Optional[int] = Query(default=None),
    ruta_id: Optional[int] = Query(default=None),
    maquinas: Optional[str] = Query(default=None, pattern=_PATRON_IDS),
    grupo: Optional[str] = Query(default=None, pattern=_PATRON_GRUPO),
    meses: int = Query(default=12, ge=2, le=24),
    db: Session = Depends(get_db),
    _=Depends(get_current_user),
):
    """Producción por mes (buenas, clase B, desecho) de los `meses` que terminan en el mes elegido."""
    p = Periodo(mes, ytd=False)
    fin_d = p.fin_acotado.date()
    buckets = A.buckets_mes(_primer_dia_menos_meses(fin_d, meses - 1), fin_d)[-meses:]
    regs, cat = P.cargar(
        db, datetime.combine(buckets[0].inicio, time.min), p.fin_acotado,
        _ids_produccion(db, maquina_id, ruta_id, maquinas), grupo,
    )
    filas, _tot = P.agrupar(regs, "mes", cat)
    por_mes = {f["clave"]: f for f in filas}
    return ProduccionTendenciaOut(puntos=[
        FilaProduccionOut(**{**por_mes.get(b.clave, {"clave": b.clave}), "etiqueta": b.label})
        for b in buckets
    ])


@router.get("/produccion/tabla", response_model=ProduccionTablaOut)
def get_produccion_tabla(
    mes: Optional[str] = Query(default=None),
    ytd: bool = Query(default=False),
    maquina_id: Optional[int] = Query(default=None),
    ruta_id: Optional[int] = Query(default=None),
    maquinas: Optional[str] = Query(default=None, pattern=_PATRON_IDS),
    grupo: Optional[str] = Query(default=None, pattern=_PATRON_GRUPO),
    dimension: str = Query(default="maquina", pattern=_PATRON_DIM),
    filtro_dimension: Optional[str] = Query(default=None, pattern=_PATRON_DIM),
    filtro_clave: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
    _=Depends(get_current_user),
):
    """
    Producción del período agrupada por `dimension` (máquina, operario, líder de
    turno, turno, ruta, día, semana, mes). Con `filtro_dimension` + `filtro_clave`
    devuelve el desglose de una fila (p. ej. una máquina por día, o un operario
    por máquina). `maquinas` ("3,7,12") acota a esas máquinas, para comparar
    operarios en un grupo de máquinas.
    """
    p = Periodo(mes, ytd)
    regs, cat = P.cargar(
        db, p.inicio, p.fin_acotado, _ids_produccion(db, maquina_id, ruta_id, maquinas), grupo,
    )
    if filtro_dimension and filtro_clave is not None:
        regs = P.filtrar(regs, filtro_dimension, filtro_clave, cat)
    filas, totales = P.agrupar(regs, dimension, cat)
    return ProduccionTablaOut(
        periodo=p.out(),
        dimension=dimension,
        totales=FilaProduccionOut(**totales),
        filas=[FilaProduccionOut(**f) for f in filas],
    )
