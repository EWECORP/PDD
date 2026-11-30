-- Ultimas guardas de solo lectura antes del piloto PDD en data-sync PROD.
-- No ejecuta procedimientos ni modifica datos.

IF DB_NAME() <> N'data-sync'
    THROW 51030, 'PDD bridge: conectar primero a data-sync PROD', 1;

-- Los retornos legacy deben ignorar filas sin UUID de CONNEXA.
WITH expected AS (
    SELECT v.object_name, v.required_detail
    FROM (VALUES
        (N'repl.SP_TRANSF_CONNEXA_RETORNO_CABECERAS', 0),
        (N'repl.SP_TRANSF_CONNEXA_RETORNO_DETALLES_ERROR', 1),
        (N'repl.SP_TRANSF_CONNEXA_OBTENER_RETORNO_ESTADOS', 0),
        (N'repl.V_CONNEXA_VK_BASE', 1)
    ) AS v(object_name, required_detail)
)
SELECT e.object_name, e.required_detail,
       CASE WHEN m.definition IS NULL THEN NULL
            WHEN CHARINDEX(N'connexa_header_uuidisnotnull', d.compact_definition) > 0
            THEN 1 ELSE 0 END AS header_uuid_guard,
       CASE WHEN e.required_detail = 0 OR m.definition IS NULL THEN NULL
            WHEN CHARINDEX(N'connexa_detail_uuidisnotnull', d.compact_definition) > 0
            THEN 1 ELSE 0 END AS detail_uuid_guard
FROM expected AS e
LEFT JOIN sys.sql_modules AS m ON m.object_id = OBJECT_ID(e.object_name)
OUTER APPLY (
    SELECT LOWER(REPLACE(REPLACE(REPLACE(REPLACE(m.definition,
           CHAR(13), N''), CHAR(10), N''), CHAR(9), N''), N' ', N''))
           AS compact_definition
) AS d
ORDER BY e.object_name;

-- Mostrar el uso de @pTerminal posterior a su declaracion en SGM.
SELECT p.name AS procedure_name,
       CASE WHEN m.definition IS NULL THEN 0 ELSE 1 END AS definition_visible,
       CASE WHEN second_use.pos IS NULL OR second_use.pos = 0 THEN 0 ELSE 1 END
            AS terminal_used_after_declaration,
       CASE WHEN second_use.pos IS NULL OR second_use.pos = 0 THEN NULL
            ELSE SUBSTRING(m.definition,
                 CASE WHEN second_use.pos > 120 THEN second_use.pos - 120 ELSE 1 END,
                 400) END AS terminal_use_context
FROM [DIARCOP001].[DiarcoP].[sys].[procedures] AS p
JOIN [DIARCOP001].[DiarcoP].[sys].[schemas] AS s
  ON s.schema_id = p.schema_id
LEFT JOIN [DIARCOP001].[DiarcoP].[sys].[sql_modules] AS m
  ON m.object_id = p.object_id
OUTER APPLY (
    SELECT CHARINDEX(N'@pterminal', LOWER(m.definition)) AS pos
) AS first_use
OUTER APPLY (
    SELECT CASE WHEN first_use.pos > 0
                THEN CHARINDEX(N'@pterminal', LOWER(m.definition),
                               first_use.pos + LEN(N'@pterminal'))
                ELSE 0 END AS pos
) AS second_use
WHERE s.name = N'dbo'
  AND p.name = N'SD03_GERENCIA_SINCRO_IDA_VK';

-- Ejecuta solo SELECT en SGM con la identidad mapeada del linked server.
-- Si can_view_definition=0, pedir VIEW DEFINITION de este SP al DBA.
-- Si is_encrypted=1, solicitar al responsable SGM la semantica de @pTerminal.
EXEC (N'
USE [DiarcoP];
SELECT ORIGINAL_LOGIN() AS remote_login,
       USER_NAME() AS remote_database_user,
       HAS_PERMS_BY_NAME(N''dbo.SD03_GERENCIA_SINCRO_IDA_VK'',
                         N''OBJECT'', N''EXECUTE'') AS can_execute,
       HAS_PERMS_BY_NAME(N''dbo.SD03_GERENCIA_SINCRO_IDA_VK'',
                         N''OBJECT'', N''VIEW DEFINITION'') AS can_view_definition,
       OBJECTPROPERTY(OBJECT_ID(N''dbo.SD03_GERENCIA_SINCRO_IDA_VK''),
                      N''IsEncrypted'') AS is_encrypted,
       OBJECT_DEFINITION(OBJECT_ID(N''dbo.SD03_GERENCIA_SINCRO_IDA_VK''))
           AS procedure_definition;
') AT [DIARCOP001];
