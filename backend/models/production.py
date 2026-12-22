"""
Modelos SQLAlchemy para tablas existentes de producción (dbo.*).
Solo lectura — no se modifica el esquema existente de AppSheet.
"""
from sqlalchemy import Column, Integer, BigInteger, String, Text, DateTime, Numeric, Boolean, ForeignKey, Unicode, UnicodeText
from sqlalchemy.orm import relationship
from database import Base


class CentroCostos(Base):
    __tablename__ = "centro_costos"
    __table_args__ = {"schema": "dbo"}

    Id             = Column(Integer, primary_key=True)
    created_at     = Column(DateTime)
    centro         = Column(Text)
    tipo_inv       = Column(Text)
    und            = Column(Text)

    maquinas = relationship("Maquina", back_populates="centro_costos")


class Maquina(Base):
    __tablename__ = "maquinas"
    __table_args__ = {"schema": "dbo"}

    Id               = Column(Integer, primary_key=True)
    created_at       = Column(DateTime)
    nombre           = Column(Text, nullable=False)
    capacidad_hora   = Column(Integer, nullable=False)   # unidades por hora
    centro_costos_id = Column(Integer, ForeignKey("dbo.centro_costos.Id"), nullable=False)
    estado           = Column(Integer, ForeignKey("dbo.estados_maquinas.Id"), nullable=False)
    rutas_siesa      = Column(Text)
    rutas_siesa_id   = Column(Integer, ForeignKey("planeacion.rutas_siesa.id"), nullable=True)
    calcula_capacidad = Column(Boolean, nullable=False, default=True)

    centro_costos      = relationship("CentroCostos", back_populates="maquinas")
    estado_obj         = relationship("EstadoMaquina")
    ruta_siesa_obj     = relationship("RutaSiesa", back_populates="maquinas")
    registros          = relationship("RegistroProduccion", back_populates="maquina_obj")
    solicitudes        = relationship("SolicitudMantenimiento", back_populates="maquina_obj")
    asignaciones       = relationship("Asignacion", back_populates="maquina_obj")
    paradas_programadas = relationship("ParadaProgramada", back_populates="maquina_obj")


class OpNumero(Base):
    """
    Órdenes de producción EN LÍNEA (planeacion.op_numeros_live).

    Misma forma que la antigua dbo.op_numeros, así que todos los consumidores
    (planeación, gantt, indicadores, Koski IA...) funcionan igual.
    services/ops_live.py la reconstruye cada minuto desde la API Siesa
    (Connekta, API_OPS_PRODUCCION) —ya no se lee dbo.op_numeros— y también
    justo después de cerrar OPs desde la app. Las OPs que dejan de salir en la
    API quedan como historial (fuente='historial', estados=3).

    El campo 'docto' es el número de OP visible al usuario.
    'cant_consumida' vs 'cantidad' determina el estado:
      0              → Pendiente
      0 < x < cant  → En proceso
      x >= cant      → Completado
    """
    __tablename__ = "op_numeros_live"
    __table_args__ = {"schema": "planeacion"}

    # Renglones heredados de dbo.op_numeros conservan su Id original; los nuevos
    # usan 1_000_000_000 + docto*100 + n. Se mantiene por (docto, tipo_inv, ítem).
    Id            = Column(Integer, primary_key=True, autoincrement=False)
    created_at    = Column(DateTime)                   # fecha del documento de la OP en Siesa
    id_item       = Column(Integer)
    item          = Column(UnicodeText, nullable=False)
    marca         = Column(UnicodeText)
    docto         = Column(Integer, nullable=False, index=True)   # número de OP
    tipo_inv      = Column(Unicode(50))
    ext1          = Column(Unicode(100))               # código de la marca (K001 = BLANCO…)
    ext2          = Column(Unicode(100))               # calibre (código: K010, K012, K013, K016…)
    bodega        = Column(Integer)
    und_medida    = Column(Unicode(50))
    lote          = Column(Unicode(50))
    cantidad      = Column(Integer)                    # qty pedida
    cod_barras    = Column(Unicode(50))
    cant_consumida = Column(Integer)                   # qty producida hasta ahora
    f851_fecha_terminacion = Column(DateTime)          # fecha comprometida de entrega
    estados       = Column(Integer, index=True)        # 1=activa, 3=cerrada/cumplida
    ruta_op       = Column(UnicodeText)                # ruta de producción asociada

    # ── Campos extra que solo aporta la API de Siesa ──
    estado_siesa   = Column(Unicode(30))               # Aprobado | Comprometido | Cumplido | Cerrado
    fecha_cumplida = Column(DateTime)
    pedidos        = Column(UnicodeText)               # pedidos relacionados
    clientes       = Column(UnicodeText)
    fuente         = Column(Unicode(12))               # siesa | historial (ya no sale en la API)
    ruta_inferida  = Column(Boolean, nullable=False, default=False)  # obsoleto: la ruta ya viene de Siesa

    # No relationship to Asignacion — se consulta via Asignacion.op_docto == docto


class OpsLiveEstado(Base):
    """Estado de la sincronización de OPs en línea (una sola fila, id=1)."""
    __tablename__ = "ops_live_estado"
    __table_args__ = {"schema": "planeacion"}

    id             = Column(Integer, primary_key=True, autoincrement=False)
    ultima_sync    = Column(DateTime)       # UTC — último intento terminado
    ultima_sync_ok = Column(DateTime)       # UTC — último intento con respuesta válida de Siesa
    ultimo_cambio  = Column(DateTime)       # UTC — última vez que cambió la tabla (versión para el frontend)
    ok             = Column(Boolean)
    error          = Column(Unicode(1000))
    disparador     = Column(Unicode(20))    # auto | manual | cierre | arranque
    filas          = Column(Integer)
    ops            = Column(Integer)
    filas_siesa    = Column(Integer)
    filas_sql      = Column(Integer)
    cambios        = Column(Integer)
    duracion_ms    = Column(Integer)


class RegistroProduccion(Base):
    __tablename__ = "registro_produccion"
    __table_args__ = {"schema": "dbo", "implicit_returning": False}

    Id             = Column(Integer, primary_key=True)
    created_at     = Column(DateTime)
    fecha          = Column(DateTime, nullable=False)
    maquina        = Column(Integer, ForeignKey("dbo.maquinas.Id"), nullable=False)
    numero_op      = Column(Integer, nullable=False)   # = op_numeros.docto
    operario       = Column(Integer, ForeignKey("dbo.personal_planta.Id"))
    produccion     = Column(Integer, nullable=False)
    clase_b        = Column(Integer)
    desecho        = Column(Integer)
    lider_turno    = Column(Integer, ForeignKey("dbo.personal_planta.Id"))
    registro_siesa = Column(Integer)
    lote           = Column(Text)
    kg_lote        = Column(Integer)
    id_appsheet    = Column(String(50))
    resultado_siesa = Column(Text)

    maquina_obj    = relationship("Maquina", back_populates="registros")


class PersonalPlanta(Base):
    __tablename__ = "personal_planta"
    __table_args__ = {"schema": "dbo"}

    Id              = Column(Integer, primary_key=True)
    created_at      = Column(DateTime)
    nombre_operario = Column(Text, nullable=False)
    cedula          = Column(BigInteger, nullable=False)
    estado          = Column(Boolean, nullable=False, default=True)
    cargo           = Column(Integer, ForeignKey("dbo.cargos_planta.Id"))
