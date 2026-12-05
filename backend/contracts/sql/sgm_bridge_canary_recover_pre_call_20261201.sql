-- Recuperacion puntual del fallo ANTES de cursor.execute en la corrida
-- Prefect 9d162bc0-c0df-4f41-a625-5898a61c4686.
-- Ejecutar en data-sync PROD SOLO despues de verificar r3 y RPC_RUNTIME_OK
-- en el worker, y de repetir el preflight de solo lectura.
-- Este script MODIFICA una fila del ledger. No invoca altas SGM/VK.
IF DB_NAME() <> N'data-sync'
    THROW 51060, 'PDD bridge: conectar primero a data-sync PROD', 1;

-- El error conocido ocurrio al asignar cursor.timeout antes de ejecutar SQL.
-- Rechazar la recuperacion si SGM contiene una fila de esta clave o
-- cualquier otro pendiente del articulo que alcance el SP nativo.
IF EXISTS (
    SELECT 1
    FROM [DIARCOP001].[DiarcoP].[dbo].[T058_ARTICULOS_TRANSF_PEND]
    WHERE C_ARTICULO = 12025 AND C_SUCU_ORIG = 41
      AND C_SUCU_DEST = 10
)
    THROW 51061, 'PDD bridge: existe fila SGM para la clave canario', 1;

IF EXISTS (
    SELECT 1
    FROM [DIARCOP001].[DiarcoP].[dbo].[T058_ARTICULOS_TRANSF_PEND]
    WHERE C_ARTICULO = 12025 AND C_SUCU_ORIG = 41
      AND M_ENVIADO = 'N'
)
    THROW 51062, 'PDD bridge: hay otra fila SGM pendiente del articulo', 1;

SET XACT_ABORT ON;
BEGIN TRAN;

UPDATE b
   SET status = 'RESERVED',
       error_code = NULL,
       error_message = NULL,
       updated_at = SYSDATETIME()
FROM repl.PDD_BRIDGE_LINE AS b
JOIN repl.TRANSF_CONNEXA_IN AS s ON s.id = b.staging_id
WHERE b.environment = 'TEST'
  AND b.remote_environment = 'PROD'
  AND b.valkimia_import_uuid =
      CONVERT(uniqueidentifier, '736f60f0-0f32-4ddf-9a76-a5148e04f8d0')
  AND b.dispatch_trip_uuid =
      CONVERT(uniqueidentifier, '021f5590-887c-4170-a177-35ae3a92a4ef')
  AND b.valkimia_import_line_uuid =
      CONVERT(uniqueidentifier, 'ff8e22e9-622f-4bc6-bef2-d7a722aa4123')
  AND b.staging_id = 1
  AND b.status = 'UNKNOWN'
  AND b.error_code = 'SGM_CALL_UNKNOWN'
  AND b.error_message LIKE '%pyodbc.Cursor%timeout%'
  AND b.u_id_sincro IS NULL AND b.ini_id IS NULL
  AND b.terminal = 'PFF8E22E96'
  AND s.estado = 'PDD_BRIDGE' AND s.estado_vk = 'PDD_BRIDGE'
  AND s.u_id_sincro IS NULL
  AND s.c_articulo = 12025 AND s.c_sucu_orig = 41 AND s.c_sucu_dest = 10
  AND s.q_bultos = 1 AND s.q_factor = 1
  AND s.vchUsuario = 'CONNEXA' AND s.vchTerminal = 'PFF8E22E96'
  AND s.connexa_header_uuid IS NULL AND s.connexa_detail_uuid IS NULL;

IF @@ROWCOUNT <> 1
BEGIN
    ROLLBACK;
    THROW 51063, 'PDD bridge: estado distinto; no se recupero ninguna fila', 1;
END;

COMMIT;

SELECT b.environment, b.remote_environment, b.status, b.staging_id,
       b.u_id_sincro, b.ini_id, b.error_code, b.error_message,
       s.estado, s.estado_vk
FROM repl.PDD_BRIDGE_LINE AS b
JOIN repl.TRANSF_CONNEXA_IN AS s ON s.id = b.staging_id
WHERE b.environment = 'TEST'
  AND b.valkimia_import_line_uuid =
      CONVERT(uniqueidentifier, 'ff8e22e9-622f-4bc6-bef2-d7a722aa4123');
