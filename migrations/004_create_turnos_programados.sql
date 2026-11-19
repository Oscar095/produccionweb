-- Migration 004: Crear tabla planeacion.turnos_programados
-- Ejecutar contra: kos_apps (Azure SQL Server)
--
-- Opcional: el backend la crea al arrancar (Base.metadata.create_all con
-- checkfirst=True). Este script existe para crearla a mano si hace falta.
--
-- Una fila = un turno que Planeación programó para una máquina. Es la base del
-- tiempo planificado del OEE (backend/services/oee_base.py).
--   fecha : día productivo (06:00 → 06:00 del día siguiente)
--   turno : 1 = 06-14 · 2 = 14-22 · 3 = 22-06

IF NOT EXISTS (
    SELECT 1 FROM INFORMATION_SCHEMA.TABLES
    WHERE TABLE_SCHEMA = 'planeacion' AND TABLE_NAME = 'turnos_programados'
)
BEGIN
    CREATE TABLE planeacion.turnos_programados (
        id          INT IDENTITY(1,1) PRIMARY KEY,
        maquina_id  INT NOT NULL REFERENCES dbo.maquinas(Id),
        fecha       DATE NOT NULL,
        turno       INT NOT NULL,
        created_by  INT NULL REFERENCES planeacion.usuarios(id),
        created_at  DATETIME NULL,
        CONSTRAINT uq_turnos_programados_maquina_fecha_turno UNIQUE (maquina_id, fecha, turno)
    );
    CREATE INDEX ix_planeacion_turnos_programados_maquina_id ON planeacion.turnos_programados (maquina_id);
    CREATE INDEX ix_planeacion_turnos_programados_fecha ON planeacion.turnos_programados (fecha);
END;
