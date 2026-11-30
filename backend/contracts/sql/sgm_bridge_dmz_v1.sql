-- Aplicar solo en data-sync del ambiente correcto, mediante cambio controlado.
-- El flujo Prefect nunca ejecuta este DDL automaticamente.
-- Las filas de staging de PDD usan estados propios para que los SP legacy
-- globales no las reclamen por accidente.

IF DB_NAME() <> N'data-sync'
    THROW 51000, 'PDD bridge: ejecutar en data-sync', 1;
GO

IF SCHEMA_ID(N'repl') IS NULL
    THROW 51001, 'PDD bridge: falta esquema repl', 1;
GO

IF OBJECT_ID(N'repl.TRANSF_CONNEXA_IN', N'U') IS NULL
    THROW 51002, 'PDD bridge: falta staging legacy', 1;
GO

IF OBJECT_ID(N'repl.PDD_BRIDGE_LINE', N'U') IS NULL
BEGIN
    CREATE TABLE repl.PDD_BRIDGE_LINE (
        bridge_line_id bigint IDENTITY(1,1) NOT NULL PRIMARY KEY,
        environment varchar(4) NOT NULL,
        remote_environment varchar(4) NOT NULL,
        valkimia_import_uuid uniqueidentifier NOT NULL,
        valkimia_import_line_uuid uniqueidentifier NOT NULL,
        dispatch_trip_uuid uniqueidentifier NOT NULL,
        dispatch_trip_line_uuid uniqueidentifier NOT NULL,
        staging_id int NOT NULL,
        terminal char(10) NOT NULL,
        payload_hash char(64) NOT NULL,
        status varchar(20) NOT NULL,
        u_id_sincro int NULL,
        ini_id numeric(12,0) NULL,
        error_code varchar(80) NULL,
        error_message varchar(255) NULL,
        created_at datetime2(0) NOT NULL DEFAULT sysdatetime(),
        updated_at datetime2(0) NOT NULL DEFAULT sysdatetime(),
        CONSTRAINT ck_pdd_bridge_environment CHECK (environment IN ('TEST','DESA','PROD')),
        CONSTRAINT ck_pdd_bridge_remote_environment CHECK (remote_environment IN ('TEST','DESA','PROD')),
        CONSTRAINT ck_pdd_bridge_environment_route CHECK (
            remote_environment = environment
            OR (environment = 'TEST' AND remote_environment = 'PROD')
        ),
        CONSTRAINT ck_pdd_bridge_status CHECK (status IN (
            'RESERVED','SGM_CALLING','SGM_OK','VK_CALLING','VK_OK','UNKNOWN'
        )),
        CONSTRAINT uq_pdd_bridge_line UNIQUE (environment, valkimia_import_line_uuid),
        CONSTRAINT uq_pdd_bridge_trip_line UNIQUE (environment, dispatch_trip_line_uuid),
        CONSTRAINT uq_pdd_bridge_staging UNIQUE (staging_id),
        CONSTRAINT uq_pdd_bridge_terminal UNIQUE (remote_environment, terminal)
    );
END;
GO

IF NOT EXISTS (
    SELECT 1 FROM sys.indexes
    WHERE object_id=OBJECT_ID(N'repl.PDD_BRIDGE_LINE')
      AND name=N'ux_pdd_bridge_sgm_id'
)
    CREATE UNIQUE INDEX ux_pdd_bridge_sgm_id
        ON repl.PDD_BRIDGE_LINE (remote_environment, u_id_sincro)
        WHERE u_id_sincro IS NOT NULL;
GO

IF NOT EXISTS (
    SELECT 1 FROM sys.indexes
    WHERE object_id=OBJECT_ID(N'repl.PDD_BRIDGE_LINE')
      AND name=N'ux_pdd_bridge_ini_id'
)
    CREATE UNIQUE INDEX ux_pdd_bridge_ini_id
        ON repl.PDD_BRIDGE_LINE (remote_environment, ini_id)
        WHERE ini_id IS NOT NULL;
GO

-- No declarar FK a TRANSF_CONNEXA_IN hasta verificar sus claves desplegadas.
-- Validar permisos: SELECT/INSERT/UPDATE solo a la cuenta tecnica del flujo.
