"""
KOS Xpress — Sistema de Planeación de Producción
FastAPI backend — Python 3.11
"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
from database import engine, Base
from models import *   # registra todos los modelos con Base

# Importar modelos de planeacion para crear tablas si no existen
from models.planning import (
    Usuario, Asignacion, ParadaProgramada, ResumenSemanal,
    Rol, RolPermiso, RutaSiesa, KanbanPrioridad, KanbanCheck, MetaKPI, OpCierre,
    MaquinaPrioridad, OpParcial, CierreAutoCorrida, CierreAutoOp,
)

from models.production import OpNumero, OpsLiveEstado
from services import cierre_auto, ops_live

from routers import auth, gantt, production, maintenance, planning, reports, roles, config, koski_ia, indicadores, analitica
from routers import kanban_maquinas

app = FastAPI(
    title="KOS Xpress — Planeación de Producción",
    description="API para el sistema MES de KOS Xpress. Reemplaza AppSheet con análisis y planeación.",
    version="1.0.0",
    docs_url="/docs",
    redoc_url="/redoc",
)

# CORS — ajustar en producción con los dominios reales
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000", "http://localhost:5173", "*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class _ActividadOpsLive:
    """
    Middleware ASGI puro (no BaseHTTPMiddleware, para no tocar el SSE del chat):
    marca actividad en cada request a /api para que la sincronización de OPs
    en línea corra solo mientras alguien usa la app.
    """
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and scope.get("path", "").startswith("/api/"):
            ops_live.marcar_actividad()
        await self.app(scope, receive, send)


app.add_middleware(_ActividadOpsLive)

# Registrar routers
app.include_router(auth.router)
app.include_router(gantt.router)
app.include_router(production.router)
app.include_router(maintenance.router)
app.include_router(planning.router)
app.include_router(reports.router)
app.include_router(roles.router)
app.include_router(config.router)
app.include_router(koski_ia.router)
app.include_router(indicadores.router)
app.include_router(analitica.router)
app.include_router(kanban_maquinas.router)


@app.on_event("startup")
def startup():
    """Crear tablas del esquema planeacion.* si no existen."""
    import os
    if not os.getenv("ANTHROPIC_API_KEY"):
        print("[startup] WARNING: ANTHROPIC_API_KEY no está configurada — Koski IA fallará al recibir requests.")

    # Solo crea tablas nuevas — no toca las existentes de dbo.*
    from sqlalchemy import text
    with engine.connect() as conn:
        # Crear esquema planeacion si no existe
        conn.execute(text("IF NOT EXISTS (SELECT * FROM sys.schemas WHERE name = 'planeacion') EXEC('CREATE SCHEMA planeacion')"))
        conn.commit()
    Base.metadata.create_all(
        bind=engine,
        tables=[
            RutaSiesa.__table__,
            Rol.__table__,
            RolPermiso.__table__,
            Usuario.__table__,
            Asignacion.__table__,
            ParadaProgramada.__table__,
            ResumenSemanal.__table__,
            KanbanPrioridad.__table__,
            KanbanCheck.__table__,
            MetaKPI.__table__,
            OpCierre.__table__,
            OpNumero.__table__,        # planeacion.op_numeros_live (OPs en línea)
            OpsLiveEstado.__table__,
            MaquinaPrioridad.__table__,  # Kanban por Máquina: nivel normal/alto/muy alto
            OpParcial.__table__,         #   y parciales de OP
            CierreAutoCorrida.__table__,  # cierre automático diario de OPs: corridas
            CierreAutoOp.__table__,       #   y resultado por OP
        ],
        checkfirst=True,
    )
    try:
        with engine.connect() as conn:
            conn.execute(text(
                "IF NOT EXISTS (SELECT 1 FROM planeacion.ops_live_estado WHERE id = 1) "
                "INSERT INTO planeacion.ops_live_estado (id) VALUES (1)"
            ))
            conn.commit()
    except Exception as e:
        print(f"[startup] ERROR sembrando ops_live_estado: {e}")

    # Seed metas KPI por defecto (idempotente)
    try:
        from database import SessionLocal
        _METAS_DEFAULT = [
            ("tasa_servicio",  "OTIF",                   95.0),
            ("disponibilidad", "Disponibilidad Equipos",  90.0),
            ("eficiencia",     "Eficiencia Equipos",      80.0),
            ("calidad",        "Calidad Equipos",         95.0),
            ("oee",            "OEE Equipos",             68.0),
        ]
        with SessionLocal() as session:
            for kpi, label, valor in _METAS_DEFAULT:
                existing = session.query(MetaKPI).filter(MetaKPI.kpi == kpi).first()
                if not existing:
                    session.add(MetaKPI(kpi=kpi, label=label, valor=valor))
                elif kpi == "tasa_servicio" and existing.label == "Tasa de Servicio":
                    existing.label = label   # la Tasa de Servicio pasó a ser el OTIF por OPK
                elif existing.valor < 0 or existing.valor > 100:
                    existing.valor = valor
                    session.add(existing)
            session.commit()
        print("[startup] seed metas KPI OK")
    except Exception as e:
        print(f"[startup] ERROR sembrando metas KPI: {e}")

    # Migraciones idempotentes de columnas agregadas a tablas existentes
    try:
        with engine.connect() as conn:
            # 1. Agregar columna si no existe
            conn.execute(text("""
                IF NOT EXISTS (
                    SELECT 1 FROM INFORMATION_SCHEMA.COLUMNS
                    WHERE TABLE_SCHEMA = 'planeacion'
                      AND TABLE_NAME   = 'rutas_siesa'
                      AND COLUMN_NAME  = 'orden'
                )
                BEGIN
                    EXEC('ALTER TABLE planeacion.rutas_siesa ADD orden INT NULL');
                END
            """))
            # 2. Rellenar NULLs con 0 (filas anteriores a la migración)
            conn.execute(text("UPDATE planeacion.rutas_siesa SET orden = 0 WHERE orden IS NULL"))
            conn.commit()
            print("[startup] migración 'orden' en rutas_siesa OK")
    except Exception as e:
        print(f"[startup] ERROR migrando 'orden' en rutas_siesa: {e}")

    # Migración idempotente: columnas de sincronización con Siesa en rutas_siesa
    try:
        with engine.connect() as conn:
            for col, ddl in (
                ("codigo_siesa", "NVARCHAR(20) NULL"),
                ("sincronizado_at", "DATETIME NULL"),
            ):
                conn.execute(text(f"""
                    IF NOT EXISTS (
                        SELECT 1 FROM INFORMATION_SCHEMA.COLUMNS
                        WHERE TABLE_SCHEMA = 'planeacion'
                          AND TABLE_NAME   = 'rutas_siesa'
                          AND COLUMN_NAME  = '{col}'
                    )
                    BEGIN
                        EXEC('ALTER TABLE planeacion.rutas_siesa ADD {col} {ddl}');
                    END
                """))
            conn.commit()
            print("[startup] migración sync Siesa en rutas_siesa OK")
    except Exception as e:
        print(f"[startup] ERROR migrando sync Siesa en rutas_siesa: {e}")

    # Migración idempotente: agregar calcula_capacidad a dbo.maquinas
    try:
        with engine.connect() as conn:
            conn.execute(text("""
                IF NOT EXISTS (
                    SELECT 1 FROM INFORMATION_SCHEMA.COLUMNS
                    WHERE TABLE_SCHEMA = 'dbo'
                      AND TABLE_NAME   = 'maquinas'
                      AND COLUMN_NAME  = 'calcula_capacidad'
                )
                BEGIN
                    EXEC('ALTER TABLE dbo.maquinas ADD calcula_capacidad BIT NOT NULL CONSTRAINT DF_maquinas_calcula_capacidad DEFAULT 1');
                END
            """))
            conn.commit()
            print("[startup] migración 'calcula_capacidad' en maquinas OK")
    except Exception as e:
        print(f"[startup] ERROR migrando 'calcula_capacidad' en maquinas: {e}")

    # Seed idempotente: garantiza que cada rol tenga al menos puede_ver=True para
    # módulos nuevos (koski_ia). No sobreescribe permisos ya configurados.
    try:
        from database import SessionLocal
        with SessionLocal() as session:
            roles_existentes = session.query(Rol).all()
            modulos_a_sembrar = ["koski_ia"]
            creados = 0
            for rol in roles_existentes:
                modulos_actuales = {p.modulo for p in rol.permisos}
                for modulo in modulos_a_sembrar:
                    if modulo not in modulos_actuales:
                        session.add(RolPermiso(
                            rol_id=rol.id,
                            modulo=modulo,
                            puede_ver=True,
                            puede_crear=False,
                            puede_editar=False,
                            puede_eliminar=False,
                        ))
                        creados += 1
            if creados:
                session.commit()
                print(f"[startup] seed permisos koski_ia: {creados} fila(s) creada(s)")
    except Exception as e:
        print(f"[startup] ERROR sembrando permisos koski_ia: {e}")

    # Seed idempotente del permiso cerrar_op SOLO para el rol Administrador.
    # Los demás roles deben configurarlo manualmente desde la UI de Roles.
    try:
        from database import SessionLocal
        with SessionLocal() as session:
            admin = session.query(Rol).filter(Rol.nombre == "Administrador").first()
            if admin:
                modulos_admin = {p.modulo for p in admin.permisos}
                if "cerrar_op" not in modulos_admin:
                    session.add(RolPermiso(
                        rol_id=admin.id,
                        modulo="cerrar_op",
                        puede_ver=True,
                        puede_crear=True,
                        puede_editar=True,
                        puede_eliminar=True,
                    ))
                    session.commit()
                    print("[startup] seed permiso cerrar_op para Administrador OK")
    except Exception as e:
        print(f"[startup] ERROR sembrando permiso cerrar_op: {e}")

    # Seed idempotente del permiso indicadores SOLO para el rol Administrador.
    # Los demás roles deben configurarlo manualmente desde la UI de Roles.
    try:
        from database import SessionLocal
        with SessionLocal() as session:
            admin = session.query(Rol).filter(Rol.nombre == "Administrador").first()
            if admin:
                modulos_admin = {p.modulo for p in admin.permisos}
                if "indicadores" not in modulos_admin:
                    session.add(RolPermiso(
                        rol_id=admin.id,
                        modulo="indicadores",
                        puede_ver=True,
                        puede_crear=True,
                        puede_editar=True,
                        puede_eliminar=True,
                    ))
                    session.commit()
                    print("[startup] seed permiso indicadores para Administrador OK")
    except Exception as e:
        print(f"[startup] ERROR sembrando permiso indicadores: {e}")

    # Seed idempotente del permiso valores_pedidos (valor pendiente de las OPs en el
    # Gantt, según el pedido de venta) SOLO para el rol Administrador.
    try:
        from database import SessionLocal
        with SessionLocal() as session:
            admin = session.query(Rol).filter(Rol.nombre == "Administrador").first()
            if admin and "valores_pedidos" not in {p.modulo for p in admin.permisos}:
                session.add(RolPermiso(
                    rol_id=admin.id,
                    modulo="valores_pedidos",
                    puede_ver=True,
                    puede_crear=False,
                    puede_editar=False,
                    puede_eliminar=False,
                ))
                session.commit()
                print("[startup] seed permiso valores_pedidos para Administrador OK")
    except Exception as e:
        print(f"[startup] ERROR sembrando permiso valores_pedidos: {e}")


_tareas_fondo: set = set()


@app.on_event("startup")
async def iniciar_ops_live():
    """Arranca la sincronización de OPs en línea (API Siesa) en segundo plano."""
    import asyncio
    import logging
    logging.getLogger("ops_live").setLevel(logging.INFO)
    if not os.getenv("API_OPS_PRODUCCION"):
        print("[startup] WARNING: API_OPS_PRODUCCION no está configurada — las OPs no se actualizarán (la tabla planeacion.op_numeros_live queda como está).")
    tarea = asyncio.create_task(ops_live.bucle_sincronizacion())
    _tareas_fondo.add(tarea)
    tarea.add_done_callback(_tareas_fondo.discard)

    # Cierre automático diario de OPs con pendiente < CIERRE_AUTO_UMBRAL_PCT.
    logging.getLogger("cierre_auto").setLevel(logging.INFO)
    if cierre_auto.activo():
        print(f"[startup] cierre automático de OPs: todos los días {cierre_auto.hora():%H:%M} (Colombia), "
              f"pendiente < {cierre_auto.umbral_pct():g} %")
    else:
        print("[startup] cierre automático de OPs DESACTIVADO (CIERRE_AUTO_ACTIVO=0)")
    tarea = asyncio.create_task(cierre_auto.bucle_cierre_auto())
    _tareas_fondo.add(tarea)
    tarea.add_done_callback(_tareas_fondo.discard)


@app.on_event("shutdown")
async def detener_ops_live():
    for tarea in list(_tareas_fondo):
        tarea.cancel()


@app.get("/health", tags=["health"])
def health():
    return {"status": "ok", "app": "KOS Xpress", "version": "1.0.0"}


# Servir frontend estático (solo si existe el build)
_static_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")
if os.path.isdir(_static_dir):
    app.mount("/assets", StaticFiles(directory=os.path.join(_static_dir, "assets")), name="assets")

    @app.get("/", include_in_schema=False)
    @app.get("/{full_path:path}", include_in_schema=False)
    def serve_spa(full_path: str = ""):
        # Servir archivos estáticos que existen (favicon, robots.txt, etc.)
        candidate = os.path.join(_static_dir, full_path)
        if full_path and os.path.isfile(candidate):
            return FileResponse(candidate)
        # Todo lo demás → index.html (React Router se encarga del routing)
        return FileResponse(os.path.join(_static_dir, "index.html"))
