-- Comprobacion remota de solo lectura desde data-sync PROD.
-- No invoca SP de alta, no crea transferencias y no cambia estados.
-- Ejecutar con la cuenta que usara el worker, tras confirmar que
-- DIARCOP001 apunta al SGM productivo esperado.

IF DB_NAME() <> N'data-sync'
    THROW 51020, 'PDD bridge: conectar primero a data-sync PROD', 1;

SELECT name AS linked_server_name, data_source,
       is_data_access_enabled, is_rpc_out_enabled
FROM sys.servers
WHERE name = N'DIARCOP001';

SELECT p.name AS procedure_name,
       p.modify_date,
       prm.parameter_id,
       prm.name AS parameter_name,
       ty.name AS data_type,
       prm.max_length,
       prm.precision,
       prm.scale,
       prm.is_output
FROM [DIARCOP001].[DiarcoP].[sys].[procedures] AS p
LEFT JOIN [DIARCOP001].[DiarcoP].[sys].[parameters] AS prm
  ON prm.object_id = p.object_id
LEFT JOIN [DIARCOP001].[DiarcoP].[sys].[types] AS ty
  ON ty.user_type_id = prm.user_type_id
WHERE p.name IN (N'SD03_TRANSF_ALTA_DETALLE',
                 N'SD03_GERENCIA_SINCRO_IDA_VK')
ORDER BY p.name, prm.parameter_id;

-- La vista existe localmente, pero esta lectura comprueba la ruta a VK.
SELECT TOP (1) INIId, INIIdSincro, INIEst
FROM repl.V_VALKIMIA_ESTADO_TRANFERENCIAS;

-- Guardas de los retornos legacy instalados en data-sync.
-- Se espera header_uuid_guard=1 en las cuatro filas y detail_uuid_guard=1
-- donde required_detail=1. NULL indica que la definicion no es visible.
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
       CASE WHEN e.required_detail = 0 THEN NULL
            WHEN m.definition IS NULL THEN NULL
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

-- Evidencia de uso del terminal en el cuerpo nativo SGM -> VK.
-- Una referencia puede ser solo la declaracion; revisar el contexto de la
-- segunda referencia antes de afirmar que filtra la transferencia.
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
