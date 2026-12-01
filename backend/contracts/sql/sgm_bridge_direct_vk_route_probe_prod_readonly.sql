-- Diagnostico de solo lectura para una ruta VK por u_id_sincro.
-- Ejecutar en data-sync PROD. No invoca SP ni modifica transferencias.

IF DB_NAME() <> N'data-sync'
    THROW 51050, 'PDD bridge: conectar primero a data-sync PROD', 1;

-- El SP nativo actual usa T056 para seleccionar articulos por terminal.
-- Un terminal tecnico nuevo no necesariamente tiene ese articulo seleccionado.
SELECT COUNT_BIG(*) AS selected_article_for_pilot_terminal
FROM [DIARCOP001].[DiarcoP].[dbo].[T056_ARTICULOS_SELEC_GEREN]
WHERE C_TERMINAL = 'PFF8E22E96'
  AND C_ARTICULO = 12025;

-- Cuantas transferencias SGM pendientes del articulo podria alcanzar el SP.
SELECT C_ARTICULO, C_SUCU_ORIG, C_SUCU_DEST, M_ENVIADO,
       COUNT_BIG(*) AS pending_rows
FROM [DIARCOP001].[DiarcoP].[dbo].[T058_ARTICULOS_TRANSF_PEND]
WHERE C_ARTICULO = 12025
  AND C_SUCU_ORIG = 41
  AND M_ENVIADO = 'N'
GROUP BY C_ARTICULO, C_SUCU_ORIG, C_SUCU_DEST, M_ENVIADO
ORDER BY C_SUCU_DEST;

-- Ruta historica alternativa: alta VK especifica con U_ID_SINCRO de SGM.
SELECT name AS linked_server_name, data_source,
       is_data_access_enabled, is_rpc_out_enabled
FROM sys.servers
WHERE name = N'DIARCO-VKMSQL\SQL2008R2';

SELECT s.name AS schema_name, p.name AS procedure_name,
       p.modify_date, prm.parameter_id,
       prm.name AS parameter_name, ty.name AS data_type,
       prm.precision, prm.scale, prm.max_length, prm.is_output
FROM [DIARCO-VKMSQL\SQL2008R2].[VALKIMIA].[sys].[procedures] AS p
JOIN [DIARCO-VKMSQL\SQL2008R2].[VALKIMIA].[sys].[schemas] AS s
  ON s.schema_id = p.schema_id
LEFT JOIN [DIARCO-VKMSQL\SQL2008R2].[VALKIMIA].[sys].[parameters] AS prm
  ON prm.object_id = p.object_id
LEFT JOIN [DIARCO-VKMSQL\SQL2008R2].[VALKIMIA].[sys].[types] AS ty
  ON ty.user_type_id = prm.user_type_id
WHERE s.name = N'dbo'
  AND p.name = N'SD03_TRANSF_ALTA_DETALLE_VK'
ORDER BY prm.parameter_id;

-- Buscar cualquier otro wrapper instalado que invoque el alta VK puntual.
-- No ejecutar los procedimientos listados; este SELECT solo lee sus definiciones.
SELECT SCHEMA_NAME(o.schema_id) AS schema_name, o.name AS object_name,
       o.type_desc, o.modify_date,
       CASE WHEN m.definition LIKE N'%SD03_TRANSF_ALTA_DETALLE_VK%'
            THEN 1 ELSE 0 END AS calls_direct_vk,
       CASE WHEN m.definition LIKE N'%SD03_GERENCIA_SINCRO_IDA_VK%'
            THEN 1 ELSE 0 END AS calls_native_sgm_vk,
       SUBSTRING(m.definition,
                 CASE WHEN x.call_pos > 180 THEN x.call_pos - 180 ELSE 1 END,
                 900) AS call_context
FROM sys.objects AS o
JOIN sys.sql_modules AS m ON m.object_id = o.object_id
OUTER APPLY (SELECT COALESCE(
    NULLIF(CHARINDEX(N'SD03_TRANSF_ALTA_DETALLE_VK', m.definition), 0),
    NULLIF(CHARINDEX(N'SD03_GERENCIA_SINCRO_IDA_VK', m.definition), 0)
    ) AS call_pos) AS x
WHERE m.definition LIKE N'%SD03_TRANSF_ALTA_DETALLE_VK%'
   OR m.definition LIKE N'%SD03_GERENCIA_SINCRO_IDA_VK%'
ORDER BY schema_name, object_name;
