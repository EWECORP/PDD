-- Diagnostico de solo lectura para el puente PDD en data-sync.
-- Ejecutar con la identidad que usara el worker Prefect. No instala objetos
-- ni llama a procedimientos remotos.

IF DB_NAME() <> N'data-sync'
    THROW 51010, 'PDD bridge: conectar primero a data-sync del ambiente elegido', 1;

SELECT DB_NAME() AS database_name,
       ORIGINAL_LOGIN() AS login_name,
       USER_NAME() AS database_user;

SELECT N'repl.TRANSF_CONNEXA_IN' AS object_name,
       OBJECT_ID(N'repl.TRANSF_CONNEXA_IN', N'U') AS object_id,
       HAS_PERMS_BY_NAME(N'repl.TRANSF_CONNEXA_IN', N'OBJECT', N'SELECT') AS can_select,
       HAS_PERMS_BY_NAME(N'repl.TRANSF_CONNEXA_IN', N'OBJECT', N'INSERT') AS can_insert,
       HAS_PERMS_BY_NAME(N'repl.TRANSF_CONNEXA_IN', N'OBJECT', N'UPDATE') AS can_update
UNION ALL
SELECT N'repl.PDD_BRIDGE_LINE',
       OBJECT_ID(N'repl.PDD_BRIDGE_LINE', N'U'),
       HAS_PERMS_BY_NAME(N'repl.PDD_BRIDGE_LINE', N'OBJECT', N'SELECT'),
       HAS_PERMS_BY_NAME(N'repl.PDD_BRIDGE_LINE', N'OBJECT', N'INSERT'),
       HAS_PERMS_BY_NAME(N'repl.PDD_BRIDGE_LINE', N'OBJECT', N'UPDATE')
UNION ALL
SELECT N'repl.V_VALKIMIA_ESTADO_TRANFERENCIAS',
       OBJECT_ID(N'repl.V_VALKIMIA_ESTADO_TRANFERENCIAS', N'V'),
       HAS_PERMS_BY_NAME(N'repl.V_VALKIMIA_ESTADO_TRANFERENCIAS', N'OBJECT', N'SELECT'),
       NULL, NULL;

SELECT name AS linked_server_name, product, data_source, is_data_access_enabled
FROM sys.servers
WHERE is_linked = 1
ORDER BY name;

-- Revisar las definiciones instaladas: el puente deja ambos UUID legacy nulos
-- para no entrar en sus retornos. La fecha ayuda a detectar cambios recientes.
SELECT SCHEMA_NAME(o.schema_id) + N'.' + o.name AS object_name,
       o.type_desc, o.modify_date
FROM sys.objects AS o
WHERE o.object_id IN (
    OBJECT_ID(N'repl.SP_TRANSF_CONNEXA_RETORNO_CABECERAS'),
    OBJECT_ID(N'repl.SP_TRANSF_CONNEXA_RETORNO_DETALLES_ERROR'),
    OBJECT_ID(N'repl.SP_TRANSF_CONNEXA_OBTENER_RETORNO_ESTADOS'),
    OBJECT_ID(N'repl.V_CONNEXA_VK_BASE'),
    OBJECT_ID(N'repl.V_CONNEXA_RETORNO_CABECERAS_VK')
)
ORDER BY object_name;

IF OBJECT_ID(N'repl.TRANSF_CONNEXA_IN', N'U') IS NOT NULL
    EXEC(N'SELECT estado, estado_vk, COUNT_BIG(*) AS row_count
           FROM repl.TRANSF_CONNEXA_IN
           GROUP BY estado, estado_vk
           ORDER BY estado, estado_vk');

IF OBJECT_ID(N'repl.PDD_BRIDGE_LINE', N'U') IS NOT NULL
BEGIN
    SELECT COL_LENGTH(N'repl.PDD_BRIDGE_LINE', N'remote_environment')
           AS remote_environment_column_length;

    SELECT name AS bridge_index
    FROM sys.indexes
    WHERE object_id = OBJECT_ID(N'repl.PDD_BRIDGE_LINE')
      AND name IN (N'ux_pdd_bridge_sgm_id', N'ux_pdd_bridge_ini_id')
    ORDER BY name;

    EXEC(N'SELECT environment, status, COUNT_BIG(*) AS row_count
           FROM repl.PDD_BRIDGE_LINE
           GROUP BY environment, status
           ORDER BY environment, status');
END;
