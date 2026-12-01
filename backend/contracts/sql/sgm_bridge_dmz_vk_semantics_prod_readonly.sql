-- Ejecutar en data-sync PROD. El SELECT remoto usa la relacion de confianza
-- existente; no invoca el procedimiento Valkimia ni modifica datos.
IF DB_NAME() <> N'data-sync'
    THROW 51052, 'PDD bridge: conectar primero a data-sync PROD', 1;

IF NOT EXISTS (
    SELECT 1 FROM sys.servers
    WHERE name = N'DIARCO-VKMSQL\SQL2008R2' AND is_rpc_out_enabled = 1
)
    THROW 51053, 'PDD bridge: linked server VK sin RPC OUT', 1;

EXEC (N'
USE [VALKIMIA];
DECLARE @procedure_id int = OBJECT_ID(N''dbo.SD03_TRANSF_ALTA_DETALLE_VK'');
DECLARE @definition nvarchar(max) = OBJECT_DEFINITION(@procedure_id);

SELECT DB_NAME() AS remote_database,
       ORIGINAL_LOGIN() AS remote_login,
       USER_NAME() AS remote_database_user,
       CASE WHEN @procedure_id IS NULL THEN 0 ELSE 1 END AS installed,
       HAS_PERMS_BY_NAME(N''dbo.SD03_TRANSF_ALTA_DETALLE_VK'',
                         N''OBJECT'', N''VIEW DEFINITION'') AS can_view_definition,
       CASE WHEN @definition IS NULL THEN 0 ELSE 1 END AS definition_visible;

;WITH terms AS (
    SELECT keyword FROM (VALUES
        (N''@u_id_sincro''), (N''iniidsincro''), (N''intnecin''),
        (N''t058_articulos_transf_pend''), (N''m_enviado''),
        (N''@m_conection'')
    ) AS v(keyword)
), mentions AS (
    SELECT keyword, 1 AS mention_number,
           CHARINDEX(keyword, LOWER(@definition)) AS mention_position
    FROM terms
    UNION ALL
    SELECT keyword, mention_number + 1,
           CHARINDEX(keyword, LOWER(@definition), mention_position + LEN(keyword))
    FROM mentions
    WHERE mention_position > 0 AND mention_number < 25
)
SELECT keyword, mention_number,
       SUBSTRING(@definition,
                 CASE WHEN mention_position > 200 THEN mention_position - 200 ELSE 1 END,
                 700) AS source_context
FROM mentions
WHERE mention_position > 0
ORDER BY keyword, mention_number
OPTION (MAXRECURSION 200);
') AT [DIARCO-VKMSQL\SQL2008R2];
