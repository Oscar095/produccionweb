# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

**KOS Colombia** — MES (Manufacturing Execution System) that replaces AppSheet for industrial production planning. Connects to an existing Azure SQL Server database (`kos_apps`) without modifying its `dbo.*` tables. Only writes to the `planeacion.*` schema.

## Commands

### Backend (from `/backend`)
```bash
uvicorn main:app --reload --port 8000
# Swagger UI: http://localhost:8000/docs
```

### Frontend (from `/frontend`)
```bash
npm run dev        # Dev server: http://localhost:5173
npm run build      # tsc -b && vite build
npm run lint       # ESLint
npm run preview    # Preview production build
```

### Docker (full stack)
```bash
docker-compose up --build
# Backend: http://localhost:8000 | Frontend: http://localhost:3000
```

### Database migration (optional, runs automatically on startup)
```bash
sqlcmd -S myappskos.database.windows.net -U kos -P "password" \
       -d kos_apps -i migrations/001_create_planeacion_schema.sql
```

## Architecture

### Backend — FastAPI + SQLAlchemy 2.0
- **Entry point:** `backend/main.py` — registers routers, creates `planeacion.*` tables on startup, and runs idempotent seeds (column migrations on `rutas_siesa`, default permissions for new modules like `koski_ia`).
- **Database:** `backend/database.py` — parses ADO.NET `CONN_STRING_SQL` env var, builds SQLAlchemy URL for Azure SQL with `pyodbc` + ODBC Driver 18. Exports `engine`, `SessionLocal`, `get_db` and `Base`.
- **Auth:** `backend/auth.py` — JWT (HS256, 8h expiry), bcrypt password hashing, `get_current_user` dependency, `require_roles()` factory. JWT `SECRET_KEY` must be changed in production.
- **Models:**
  - `backend/models/planning.py` — writable tables (`planeacion.*`): `Usuario`, `Rol`, `RolPermiso`, `Asignacion`, `ParadaProgramada`, `ResumenSemanal`, `RutaSiesa`, `KanbanPrioridad`, `MaquinaPrioridad`.
  - `backend/models/production.py` — read-only `dbo.*`: `CentroCostos`, `Maquina`, `RegistroProduccion`, `PersonalPlanta`. **`OpNumero` is NOT `dbo.op_numeros`** (the app no longer reads that table): it maps `planeacion.op_numeros_live` (same columns as the old dbo table + `estado_siesa`, `fecha_cumplida`, `pedidos`, `clientes`, `fuente` = `siesa`|`historial`, `ruta_inferida` obsolete), built only from the Siesa API by `services/ops_live.py`. `OpsLiveEstado` holds the sync status row. `ext1` = marca code (K001 = BLANCO; the marca text is `marca`), `ext2` = **calibre** code (K010, K012, K013, K016…; `9999` on tapas). The API doesn't send either, so only rows inherited from the old dbo table have them (OPs up to ~18228).
  - `backend/models/maintenance.py` — read-only `dbo.*` for maintenance.
- **Schemas:** `backend/schemas/` — Pydantic v2 models per module (`auth`, `gantt`, `production`, `planning`, `maintenance`, `reports`, `roles`, `config`, `koski_ia`).
- **Routers** (one file per module under `backend/routers/`):
  - `auth.py` — login, user CRUD, password reset (`/api/auth`).
  - `gantt.py` — `/api/gantt` Gantt data assembly; `/api/gantt/pedidos-listos` (see "Valores de pedidos en el Gantt" below).
  - `production.py` — `/api/production` orders, KPIs, machines, operators, production records.
  - `planning.py` — `/api/planning` board, kanban, asignaciones, paradas, capacidad, feasibility, timeline, kanban prioridades, integration with Siesa external API for closing OPs.
  - `kanban_maquinas.py` — `/api/planning/kanban-maquinas` Kanban por Máquina (see "Kanban por Máquina" below).
  - `maintenance.py` — `/api/maintenance` maintenance tickets.
  - `reports.py` — `/api/reports` weekly summaries (PDF via reportlab) and production reports.
  - `roles.py` — `/api/roles` dynamic role/permission CRUD. The `MODULOS` constant lists every UI module that can be permissioned.
  - `config.py` — `/api/config` machines / centros de costo / rutas SIESA admin.
  - `koski_ia.py` — `/api/chat` and `/api/chat/stream` (SSE) for the AI chat assistant.
- **Services** (`backend/services/`) — business logic:
  - `gantt_service.py` — assembles tasks (asignaciones + paradas + tickets) for Gantt.
  - `planning_engine.py` — capacity and feasibility calculations.
  - `report_service.py` — weekly summary + PDF generation (reportlab).
  - `working_hours.py` — operative-hour math; plant runs 24h Mon–Fri, weekends excluded.
  - `ops_live.py` — **OPs en línea, solo API**. Rebuilds `planeacion.op_numeros_live` from the Siesa Connekta query `API_OPS_PRODUCCION` (`koscolombia_OrdenesProduccion`: one row per OP renglón with state, quantities, dates, `ruta_op`, pedidos, clientes). `dbo.op_numeros` (ETL, ~15 min delay, 2000-row cap) is no longer read. Match key per row: docto + tipo_inv + item; a matched row keeps its `Id` and any master data the API lacks (`ext1`, `ext2`, `lote`, `und_medida`, `id_item`, `bodega`, `cod_barras` — taken from the API automatically if the query adds columns with those names). New rows get `Id` = 1_000_000_000 + docto*100 + n. `created_at` = the OP's `Fecha_docto`. OPs that drop out of the API (closed/annulled in Siesa) are kept as history (`fuente='historial'`, `estados=3`, `estado_siesa='Cerrado'`) for `OPS_LIVE_RETENCION_DIAS`. A response with < 50% of the previous OPs is rejected unless the next one confirms it; if Siesa fails the table stays as is. Writes are a row diff (fast_executemany), guarded by `sp_getapplock` for multi-worker safety. Runs at startup, every `OPS_LIVE_INTERVALO_SEG` while the app has `/api` traffic (pauses after `OPS_LIVE_INACTIVIDAD_SEG` idle), right after `cerrar-op`/`cerrar-ops-masivo`, and on `POST /api/production/ops-live/sync`. Status: `GET /api/production/ops-live/estado`.
  - `cierre_ops.py` — closing OPs in Siesa (`API_CERRAR_OPS`): `cerrar_en_siesa(doctos)` sends the batch, falls back to one-by-one if Siesa rejects it, then syncs and confirms. Used by `cerrar-ops-masivo` and by `cierre_auto.py`.
  - `cierre_auto.py` — daily automatic OP closing (see "Cierre automático de OPs" below).
  - `pedidos_ventas.py` — Siesa sales orders (`API_PEDIDOS_VENTAS`, Connekta `koscolombia_Pedidos_Ventas`, one row per pedido line). Kept **in memory only** (no table), refreshed in the background every `PEDIDOS_VENTAS_TTL_SEG`; the first request waits for Siesa (~2 s); if Siesa fails the last good copy is used. `precios_por_op()` and `pedidos_listos()` (see "Valores de pedidos en el Gantt").
  - `koski_ia_service.py` — Anthropic Claude agentic loop (anthropic SDK) with hybrid model (Haiku fast / Sonnet deep) and the `gerente-procesos` skill embedded in a cacheable system block.
  - `koski_ia_tools.py` — tool implementations + `ANTHROPIC_TOOLS` exposed to Claude (input_schema format).

### Frontend — React 18 + TypeScript + Vite
- **State:** `frontend/src/store/auth.ts` — Zustand store. JWT and `permisos` map (`{[modulo]: {ver, crear, editar, eliminar}}`) live in `localStorage` (`kos_token`, `kos_user`).
- **API clients:** `frontend/src/api/` — axios per module via `client.ts` base. The chat module uses native `fetch` + `ReadableStream` for SSE (`koski_ia.ts`); axios doesn't support streaming response bodies.
- **Pages** (`frontend/src/pages/`): `Login`, `Dashboard`, `Gantt`, `Planning`, `Orders`, `Maintenance`, `Reports`, `Usuarios`, `Configuracion`, `Chat`.
- **Layout:** `frontend/src/components/Layout.tsx` — sidebar nav with `NAV` array; each entry has `modulo` key matching a permission key. Items are filtered by `user.permisos[modulo].ver`.
- **Data fetching:** TanStack React Query for axios calls. Chat uses `useState` + `fetch` directly (streaming).
- **OPs en línea:** `hooks/useOpsLive.ts` — `useOpsLiveWatcher()` (mounted once in `Layout`) polls `/ops-live/estado` every 20 s and invalidates OP queries (`orders`, `kanban`, `timeline`, `gantt`, `gantt-capacidades`, `ops-abiertas`, `kpis`) when `ultimo_cambio` changes. `components/OpsLiveBadge.tsx` shows "En línea con Siesa · hace X" + an Actualizar button (Orders, Planning headers). A new screen that shows OP data should add its query key to `CONSULTAS_DE_OPS`.
- **Captura de datos desactivada:** `config/features.ts` — `CAPTURA_PRODUCCION` (Registrar Producción) and `CAPTURA_MANTENIMIENTO` (create tickets, change state, bitácora) are `false`; data capture moved to a separate app and this one is visualization/planning only. Backend endpoints are still in place.
- **UI:** Tailwind CSS + lucide-react icons + Recharts (charts) + @dnd-kit (drag & drop in Planning board) + custom SVG Gantt.

### Key Architectural Constraints
- `dbo.*` tables are **read-only** — AppSheet continues to operate on them.
- All new data lives in `planeacion.*` schema.
- Backend auto-creates `planeacion.*` tables on startup (`checkfirst=True`) — safe to restart.
- Idempotent startup migrations live in `main.py`'s `startup` handler (column adds, permission seeds for new modules). Adding a new permissionable module requires (a) adding it to `MODULOS` in `routers/roles.py`, (b) seeding `puede_ver=True` for existing roles in `main.py`'s startup, (c) adding the entry to the frontend `NAV` with the same `modulo` string.
- Azure SQL connections use `pool_pre_ping=True` and `pool_recycle=1800` to handle Azure idle connection drops.

### Roles & Permissions
Roles are **dynamic** (rows in `planeacion.roles`) with per-module permissions in `planeacion.rol_permisos`. The conventional set is:

| Rol | Acceso típico |
|-----|---------------|
| `Administrador` | Todo, incluido gestión de usuarios y roles |
| `Supervisor` | Asigna OPs, registra paradas, genera reportes |
| `Operador` | Lectura (dashboard, gantt, órdenes, mantenimiento) |

Backend enforcement: `Depends(require_roles("Administrador", "Supervisor"))` on each route. Frontend uses `usePermiso(modulo)` from `store/auth.ts` to gate UI elements.

The `MODULOS` list in `backend/routers/roles.py` is the source of truth for what modules can be permissioned. Current set: `dashboard`, `ordenes`, `gantt`, `planeacion`, `mantenimiento`, `reportes`, `usuarios`, `configuracion`, `koski_ia`, plus capability permissions with no sidebar entry: `cerrar_op`, `indicadores`, `valores_pedidos` (seeded only for Administrador; other roles get them in Usuarios → Roles). `auth.tiene_permiso()` checks one without raising, to hide part of a response.

## Modules

### Koski IA (AI chat assistant)
- **Hidden in the UI:** `KOSKI_IA = false` in `frontend/src/config/features.ts` removes the "Koski IA" sidebar entry and redirects `/chat` to `/dashboard`. Code, `/api/chat` endpoints and the `koski_ia` permission stay in place; set it to `true` to bring it back.
- **Stack:** Anthropic Claude via the official `anthropic` Python SDK, integrated directly into the FastAPI backend (no n8n, no separate orchestrator). Hybrid model selection per request: `mode="fast"` → Claude Haiku 4.5 (operational chat), `mode="deep"` → Claude Sonnet 4.6 (deep analysis with the `gerente-procesos` skill).
- **Tools** are plain Python functions in `services/koski_ia_tools.py` that receive the request's SQLAlchemy `Session` and reuse existing services (`gantt_service`, `planning_engine`, `report_service`) plus direct queries on `models.production` / `models.planning`. v1 is read-only. Analytical tools: `get_oee_breakdown`, `get_paradas_pareto`, `get_kpi_series`, `get_descriptiva`.
- **System prompt** is built in `services/koski_ia_service.py::_build_system_blocks()` as two blocks: (1) a cacheable block with `BASE_RULES` + the full `gerente-procesos` SKILL.md (loaded once at first request from `~/.claude/skills/gerente-procesos/SKILL.md` or `backend/skills/gerente-procesos/SKILL.md` as fallback); (2) a dynamic block with today's date, current user, and mode. The cacheable block uses Anthropic's `cache_control: {type: "ephemeral"}` so subsequent turns hit the cache.
- **Streaming** uses `sse-starlette`'s `EventSourceResponse`. The generator must yield `{"data": "<json>"}` dicts — sse-starlette wraps them in `data: ...\r\n\r\n` automatically. Internally the service consumes Anthropic's `client.messages.stream()` and re-emits events as the existing shape (`text`, `tool_call`, `tool_result`, `end`, `error`) so the frontend parser is unchanged.
- **Frontend SSE client** (`frontend/src/api/koski_ia.ts`) uses `fetch` + `ReadableStream` (not `EventSource`, which doesn't allow `Authorization` headers). The parser tolerates `\r\n\r\n`, `\n\n`, and `\r\r` separators. The client passes `mode` in the POST body; `Chat.tsx` exposes a Rápido/Análisis toggle.
- **Adding a tool** (3 steps in `services/koski_ia_tools.py`): write `tool_xxx(db, ...)` → register in `TOOLS` dict → add an entry to `ANTHROPIC_TOOLS` (Anthropic uses `input_schema`, not `parameters`; the description is what makes Claude decide to invoke it).

### Rutas SIESA sync
- `POST /api/config/rutas-siesa/sync` (`services/siesa_service.py`) reads `API_RUTAS_SIESA` via `connekta_consulta()` (handles `paginacion=numPag=N|tamPag=M`, rejects incomplete responses). `{aplicar:false}` = preview, `{aplicar:true, activar_nuevas}` = write.
- Matching: `f808_id` → `codigo_siesa` (stable key); `f808_descripcion` → `nombre_ruta`. The description (not the code) is what `dbo.op_numeros.ruta_op` contains, so `nombre_ruta` must equal it exactly. First sync links existing rows by name.
- Never deletes rows (machines reference `rutas_siesa_id`): creates, renames, or deactivates. Local `orden`/`descripcion` and local deactivations are preserved. New routes default to inactive. The Gantt shows only active routes that have at least one machine (`get_gantt_data(..., incluir_sin_maquinas=False)`); Koski IA's `get_gantt_data` tool passes `True` to also see routes without machines.

### Planning board (Kanban)
- The Planeación page (`pages/Planning.tsx`) shows only the Kanban por Máquina (no tabs). On 2026-12-16, at the user's request, the "Kanban por Ruta" (manual ordering, IMP/TRO/FOR/BOD checks, per-card "dar por cumplida"), "Proyección de Entregas" (`components/DeliveryTimeline.tsx`) and "Cierre Masivo" (`components/CierreMasivo.tsx`, which also holds the `CierreAutomatico` panel) views were removed from the UI. Their endpoints are still in place (`/kanban*`, `/timeline`, `cerrar-op`, `cerrar-ops-masivo`, `cierre-auto`); the Gantt still uses `cerrar-ops-masivo`.
- `KanbanPrioridad` table holds manual ordering per (machine, OP) for the old Kanban por Ruta. Endpoints in `routers/planning.py`: `/board`, `/kanban`, `/kanban/prioridades`, `/asignaciones`, `/prioridades`, `/paradas`, `/feasibility`, `/timeline`.
- `services/planning_engine.py` calculates weekly capacity (`get_capacidad_semana`) and feasibility (`get_feasibility`).
- `services/working_hours.py` provides operative-hour math (Mon–Fri, weekends excluded).

### Indicadores (page)
- `pages/Indicadores.tsx` (rebuilt 2026-12-22): shared filters (Mensual/Acumulado, mes, ruta, máquina; hidden on Capacidad) and four tabs: **OEE** (sub-tabs OEE / Disponibilidad / Eficiencia / Calidad, each showing its period value), **Capacidad** (`CapacidadesPanel`, unchanged), **Producción**, **OTIF**.
- `components/indicadores/VistaKpi.tsx` serves OEE, its three components and OTIF: header vs meta (`/api/indicadores/{kpi}`), monthly trend (`/api/analitica/tendencia`, `TendenciaChart`), machine table with expandable rows. OEE family rows expand into `DesgloseMaquina` (`GET /api/analitica/desglose-maquina?maquina_id&granularidad=dia|semana|mes`); OTIF rows into `OpsMaquinaOtif` (`/api/indicadores/tasa_servicio/ops?maquina_id`, accepts `ytd`/`ruta_id`, returns `fecha_creada`).
- `components/indicadores/VistaProduccion.tsx`: Todo / Producto terminado / Semiproceso toggle, period totals, monthly trend (`GET /api/analitica/produccion/tendencia`) and tables by máquina, operario, líder de turno, turno, ruta (`GET /api/analitica/produccion/tabla?dimension=`); a row expands into another dimension with `filtro_dimension` + `filtro_clave`. Logic in `services/produccion_service.py`: `produccion` = buenas; turno by record hour (T1 06–14, T2 14–22, T3 22–06; a record before 06 h belongs to the T3 that started the night before); "turnos" = distinct (shift start day, shift) with production; semiproceso = machine centro `tipo_inv` contains 1410.
  - **Multi-machine filter** (`SelectorMaquinas.tsx`, param `maquinas=3,7,12` on both endpoints, intersected with ruta/máquina): totals, trend and tables count only those machines. Options = machines with production in the period. The selection resets when ruta, máquina or grupo change; hidden when the general Máquina filter is set.
  - **Eficiencia del operario** (column shown on the Operario table and on any breakdown of/into operario; sort "Por eficiencia"): real (buenas + clase B + desecho) / Σ (capacidad_hora × 8 h) per (shift, machine) the operator worked — operators run up to 6 machines at once, each adds its base; if several operators record on the same machine and shift, the 8 h are split equally. Machines without capacity are left out, paradas are not discounted (same as OEE Eficiencia). It is higher than the OEE Eficiencia of the same machines because the OEE base is the whole plant day (L 18 h, M–V 24 h) even when a shift had no one.
- The old Resumen tab and its panels (cascada, Pareto de paradas, mapa de calor, rankings) were removed from the UI; their `/api/analitica/*` endpoints remain.

### OTIF por OPK (Indicadores; internal key `tasa_servicio`)
- Replaced the old "Tasa de Servicio" (2026-12-22). The key `tasa_servicio` is kept in URLs, `metas_kpi`, schemas and the frontend `KpiKey`; only the visible name is "OTIF" (`main.py` renames the meta label on startup).
- Single source: `indicadores_service.evaluar_otif(db, desde, hasta)` → `OpOtif` per OP; `compute_tasa_servicio`, `compute_tasa_servicio_por_maquina`, `/api/indicadores/tasa_servicio/ops`, `analitica_service.build_hechos_ops` and the Dashboard all use it. `get_indicador` evaluates the period once and derives weeks/months and machines with `resumir_otif`.
- Universe: OPs with a finished-product renglón (`tipo_inv` IN1430K) **and** a PK pedido (`pedidos LIKE '%PK%'`), by `f851_fecha_terminacion` of the PT renglón. Semiproceso renglones and stock OPs (no PK) don't count. Only `op_numeros_live` is read (PKs complete from ~June 2026); `op_cierre` orphans have no pedido and are left out.
- In Full = Siesa `cant_consumida ≥ 90 %` of `cantidad` (`UMBRAL_OTIF`). On Time = day it reached 90 % ≤ committed date. That day comes from (1) the formación production record where the cumulative reaches 90 %, (2) Siesa `fecha_cumplida`, (3) last formación record, (4) `op_cierre`.
- States: counted = A tiempo (meets), Tarde, Incompleta (closed in Siesa below 90 %), Atrasada (open, overdue, below 90 %); not counted = En plazo (not due yet), Anulada (closed with zero delivered), Sin fecha (≥ 90 % but no date and already due). OTIF = A tiempo / counted; 100 when nothing is counted.
- Machine of an OP = formación only: its route's machine, overridden by the formación machine with the most production (impresión/troquelado records are ignored).
- Closed OPs keep the last values seen before they left the Siesa API, so a delivery made right before closing may be missing.

### Cierre automático de OPs
- `services/cierre_auto.py`, background task started in `main.py`. Every day at `CIERRE_AUTO_HORA` (07:00, Colombia UTC−5) it closes in Siesa the open finished-product OPs (`estados=1`, renglón `IN1430K.EX`, same set as Cierre Masivo) with `cantidad − cant_consumida < CIERRE_AUTO_UMBRAL_PCT % × cantidad` (10 %; includes over-produced ones; if an OP has several product renglones, all must qualify).
- Each run: syncs OPs from Siesa first (if that fails, closes nothing → `error`), picks candidates, calls `cierre_ops.cerrar_en_siesa`, and logs the run in `planeacion.cierre_auto_corridas` + per-OP result in `planeacion.cierre_auto_ops` (`cerrada` | `fallida` with Siesa's message | `sin_confirmar`).
- Exactly once per day across workers/instances/local dev on the same DB: `sp_getapplock('kos_cierre_auto')` + a check for today's `programado` run inside the lock. If the app was down at 07:00 it runs at the next startup that day (enable Azure "Always On"). A run in `error` (nothing closed) retries every 15 min, max 4 per day; `ok`/`parcial` count as done.
- UI: panel `components/CierreAutomatico.tsx` (was at the top of Planeación → Cierre Masivo; that tab is no longer shown, so the panel is not reachable from the UI right now; the daily run is unaffected): schedule, OPs that qualify now, run history, "Ejecutar ahora" (manual run, does not replace the scheduled one). Endpoints: `GET /api/planning/cierre-auto`, `POST /api/planning/cierre-auto/ejecutar` (permission `cerrar_op`).

### Valores de pedidos en el Gantt
- Everything here needs the permission `valores_pedidos` (Administrador always) and is never shown on the TV: `/api/gantt?valores=true` only fills values if `tiene_permiso(...)`, the kiosk Gantt asks `valores=false`, and the frontend shows the column/tab only when the response says `valores_visibles`.
- **Columna "Valor pendiente"** (OP table of each centro): only on product renglones (`IN1430K*`); semiproceso rows stay empty. Value = `unidades_pendientes` × unit price of the OP's pedido line. Matching (`precios_por_op`): pedido key from `OpNumero.pedidos` ("001-PK-00020838") → lines whose `Descripción` equals the OP item (annulled ones only if nothing else) → if prices differ, by marca (code→description learned from OPs with `ext1`) and then by quantity. `valor_estado`: `ok` | `sin_pedido` | `pedido_no_encontrado` | `item_no_encontrado` | `ambiguo` | `sin_datos`. Each opened centro ends with a **Total** row (OPs, units and value of the rows shown), and the legend shows the value of everything shown.
- **Legend filter** (Gantt, everyone): Atrasado / En riesgo / A tiempo are checkboxes that filter OP rows by `clase` (none checked = all); centros with no matching OP are hidden. Selection for "Cerrar OPs" only counts OPs visible under the filter, and "select all" in a centro only takes its visible OPs — a filter must never close an OP that isn't on screen.
- **Pestaña "Pedidos listos"** (`components/PedidosListos.tsx`, `GET /api/gantt/pedidos-listos?minimo=80`): active pedidos (some line not Cumplido/Anulado with pending units; cartera state not considered) whose items with OP are ≥ 80 % ready. Per (pedido, item): `listo` = min(pending, max(units finished by its OPs − units already dispatched, stock in warehouse)); OPs = product renglones of OPs carrying that pedido and item, open or closed. Items without OP are shown apart and don't count. Value = `listo` × price. Checkbox filters (frontend only): Retenidos / Aprobados (OR between them) × Atrasados (entrega vencida), with count and value per checkbox.
- Pedidos API columns: Fecha, CO, Tipo Docto, Consec Docto, Item Ext (one per item+marca+calibre), Descripción, Marca and Calibre (codes), Estado (Aprobado, Retenido, Comprometido, En elaboración, Cumplido, Anulado — per line), Fecha Entrega, Fecha Cumplido, Cliente, Vendedor, Cantidad Pedida / Remisionada / Pendiente, Existencia Actual Bodega, Precio Unitario Base, Valor Subtotal (pedida × precio), Valor Subtotal Pendiente (pendiente × precio).
- Known gap (Dec 2026): the Connekta query only returns lines with `Fecha` in the last ~60 days and leaves out some open pedidos referenced by open OPs (e.g. PK 20604, 20605) → those OPs show "Pedido no llega". Fix belongs in the Siesa query.

### Kanban por Máquina
- The Planeación page, "Kanban por Máquina" (`components/KanbanMaquinas.tsx`, router `routers/kanban_maquinas.py`). One column per machine with `rutas_siesa_id`, except machines in state "No Disponible" (hidden; "En Mantenimiento" ones are shown dimmed); the daily work order of each machine.
- OPs are scheduled by hand ("+ Agregar OP" lists open OPs of the machine's route) and stored in `planeacion.asignaciones` (`prioridad` = work order, 1 = next; `fecha_inicio_plan` = when assigned, `fecha_fin_plan` from pending units / `capacidad_hora`). That table also feeds the timeline's machine column and the `sin_asignar` KPI.
- The OP row shown is the renglón whose `ruta_op` equals the machine's route name. An OP can sit on **several machines of the same route at once** (one `asignaciones` row each): it is split by capacity — each machine does `pendiente × cap / Σcap`, so each takes `pendiente / Σcap` hours (`_horas_parte`); `fin_maquina` = when that machine finishes its part in its own queue, `fin_estimado` = when the OP finishes (max over its machines). Adding/removing recalculates `fecha_fin_plan` of every row of that OP (`_recalcular_fin_plan`). "No Disponible" machines are ignored. The timeline shows all machines of an OP ("7 OZ 1 + 7 OZ 2"). Closed OPs (no longer `estados=1`) are hidden, not deleted.
- Two sections: **Semiproceso** on top (machines whose `centro_costos.tipo_inv` is `IN1410K*`: Flexo, digital printers, Punching, Troquelado Chino) and **Producto terminado** below (`IN1430K*`, formación). Field `grupo` in the response.
- `planeacion.maquina_prioridad` holds each machine's level (`normal` | `alto` | `muy_alto`, no row = normal). Within each section, columns sort available machines first, then muy alto → alto → normal, then route order. If staff is short, supervisors attend muy alto first.
- Reads need `planeacion.ver`; every change needs `planeacion.editar` (`require_permiso`; Administrador always). `fin_estimado` per OP chains the machine's queue from now (Mon–Fri 24 h); `llega_tarde` = finishes after `f851_fecha_terminacion`.
- **Parcial** (scissors button on the card, `PUT/DELETE /{maquina_id}/ops/{op_docto}/parcial`): schedule only part of a long OP. `planeacion.op_parciales`, one row per (route, OP), so it applies to every machine of the route that has the OP and is split by capacity like the OP. `cantidad` = units to produce from when it was set: produced = `cant_consumida − consumida_inicial`. Queue hours, `fecha_fin_plan` and `fin_estimado` use `a_producir` (what's left of the partial) instead of the whole pending (`_plan`). A fulfilled partial (`parcial_cumplido`) stays on the machine but at the end of the list, not draggable and adding no load, until another partial is set or it's removed (then it's moved to the end of the active order, `_al_final`). Editing a partial in progress keeps what was already produced of it. Removing the OP from the last machine of the route deletes its partial.
- **I / T** (Impreso / Troquelado) under the card's sequence number: the plant order is impresión → troquelado → formación, and an OP has two semiproceso renglones (`IN1410K*`) plus the product (`IN1430K*`). Siesa doesn't tag which semi renglón is which, so `_etapa` uses the item (`POLYBOARD…` = impresión, `HOJ…` = troquelado) and falls back to the route (`IMPRES` / `TROQUEL`). Field `etapas` per OP (`_etapas`, all renglones of the OP regardless of `estados`/`fuente`): `completo` (green) = renglón not `estados=1`, `estado_siesa='Cumplido'`, or `cant_consumida ≥ cantidad`; `parcial` (amber) = some delivery (`cant_consumida > 0`); `pendiente` = not shown.
- **Detalle de la OP** (ⓘ button next to the OP number, `GET /op/{op_docto}`, `planeacion.ver`): OP, calibre (`ext2` of the PT renglón, else of any renglón; "No llega de Siesa" when empty), pedido PK (`pedidos`), cliente, OP date, delivery, and every renglón as a component (impresión → troquelado → formación) with state, delivered/ordered, `f851_fecha_terminacion`, `fecha_cumplida`, Siesa state, and the board machines where it's scheduled (computed in the frontend from the route). No vendedor: the Connekta query `koscolombia_OrdenesProduccion` doesn't return it (columns: OP_Numero, Desc_item, Desc_normal_detalle_ext1, Estado, Id_tipo_inv_serv, Cant_planeada/ordenada/completa/pendiente, Clase_OP, Fecha_docto/cumplida/terminacion, ruta_op, Pedidos_relacionados, Clientes). The calibre isn't in it either: if the query adds a column named `Id_ext2_detalle`, `ext2`, `calibre` or `Desc_normal_detalle_ext2`, the sync fills `ext2` with it on its own (`_CAMPOS_OPCIONALES` in `ops_live.py`).

## Environment

`.env` in project root (not committed):
```
CONN_STRING_SQL=Data Source=myappskos.database.windows.net;Initial Catalog=kos_apps;User ID=...;Password=...
ANTHROPIC_API_KEY=<sk-ant-... required for Koski IA>
KOSKI_IA_MODEL_FAST=claude-haiku-4-5-20251001   # optional, default Haiku 4.5
KOSKI_IA_MODEL_DEEP=claude-sonnet-4-6           # optional, default Sonnet 4.6
API_CERRAR_OPS=<URL>               # Siesa external API for closing OPs (planning router)
API_RUTAS_SIESA=<URL>              # Siesa Connekta ejecutarconsulta koscolombia_MF_Rutas (config → "Actualizar desde Siesa")
API_OPS_PRODUCCION=<URL>           # Siesa Connekta koscolombia_OrdenesProduccion (OPs en línea); used as-is, ending in "&paginacion"
API_PEDIDOS_VENTAS=<URL>           # Siesa Connekta koscolombia_Pedidos_Ventas (valores de pedidos en el Gantt); used as-is
PEDIDOS_VENTAS_TTL_SEG=600         # optional: how long the in-memory copy of the pedidos is used before refreshing
ConniKey=...                       # CONNI_KEY / CONNI_TOKEN also accepted
ConniToken=...
OPS_LIVE_INTERVALO_SEG=60          # optional: background sync interval
OPS_LIVE_INACTIVIDAD_SEG=900       # optional: stop syncing after this long without /api requests
OPS_LIVE_RETENCION_DIAS=365        # optional: days to keep OPs that no longer appear in the API (closed), from fecha cumplida/terminación
CIERRE_AUTO_ACTIVO=1               # optional: 0 turns off the daily automatic OP closing (set it in local dev if prod should be the only one closing)
CIERRE_AUTO_HORA=07:00             # optional: time of the daily run, Colombia time
CIERRE_AUTO_UMBRAL_PCT=10          # optional: close OPs whose pending quantity is below this % of the ordered one (capped at 50)
```

Frontend env files:
- `frontend/.env.development` → `VITE_API_URL=http://localhost:8000` — required so the dev frontend hits the backend directly. The Vite proxy (`/api` → `:8000`) buffers SSE responses and breaks the chat stream; routing chat traffic past the proxy avoids that.
- `frontend/.env.production` → `VITE_API_URL=` (empty; same-origin in production behind the SPA mount).

## Deployment

Deployed on Azure App Service. The `backend/Dockerfile` is the deployment artifact. The `sys.path.insert` at the top of `main.py` exists for Azure Oryx build compatibility. The backend serves the built frontend from `backend/static/` (mounted at `/`) when present — see `serve_spa` in `main.py`.
