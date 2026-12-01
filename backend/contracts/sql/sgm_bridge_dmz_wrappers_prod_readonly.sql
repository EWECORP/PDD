-- Ejecutar en data-sync PROD. Solo lectura: no llama a ningun SP de publicacion.
-- La version instalada puede diferir del archivo historico de ETL_DIARCO.
IF DB_NAME() <> N'data-sync'
    THROW 51051, 'PDD bridge: conectar primero a data-sync PROD', 1;

WITH expected AS (
    SELECT procedure_name
    FROM (VALUES
        (N'SP_PUBLICAR_TRANSF_CONNEXA_SGM'),
        (N'SP_PUBLICAR_TRANSF_CONNEXA_VK'),
        (N'SP_PUBLICAR_TRANSF_DUPLICADAS_SGM'),
        (N'SP_TRANSF_CONNEXA_MARCAR_RETORNO_ACK'),
        (N'SP_TRANSF_CONNEXA_OBTENER_RETORNO_ESTADOS'),
        (N'SP_TRANSF_CONNEXA_RETORNO_CABECERAS'),
        (N'SP_TRANSF_CONNEXA_RETORNO_DETALLES_ERROR')
    ) AS v(procedure_name)
)
SELECT e.procedure_name,
       p.modify_date,
       CASE WHEN p.object_id IS NULL THEN 0 ELSE 1 END AS installed,
       CASE WHEN m.definition IS NULL THEN 0 ELSE 1 END AS definition_visible,
       CASE WHEN m.definition LIKE N'%SD03_GERENCIA_SINCRO_IDA_VK%'
            THEN 1 ELSE 0 END AS calls_native_sgm_vk,
       CASE WHEN m.definition LIKE N'%SD03_TRANSF_ALTA_DETALLE_VK%'
            THEN 1 ELSE 0 END AS calls_direct_vk_via_dmz,
       CASE WHEN m.definition LIKE N'%TRANSF_CONNEXA_IN%'
            THEN 1 ELSE 0 END AS uses_shared_staging,
       CASE WHEN m.definition LIKE N'%T058_ARTICULOS_TRANSF_PEND%'
            THEN 1 ELSE 0 END AS mentions_sgm_t058
FROM expected AS e
LEFT JOIN sys.procedures AS p
  ON p.schema_id = SCHEMA_ID(N'repl') AND p.name = e.procedure_name
LEFT JOIN sys.sql_modules AS m ON m.object_id = p.object_id
ORDER BY e.procedure_name;

-- Parametros publicos: comprobar si alguno permite aislar un solo staging_id
-- o U_ID_SINCRO. Un @id local dentro del cuerpo no sirve como filtro externo.
SELECT p.name AS procedure_name, prm.parameter_id,
       prm.name AS parameter_name, ty.name AS data_type,
       prm.max_length, prm.precision, prm.scale, prm.is_output
FROM sys.procedures AS p
JOIN sys.parameters AS prm ON prm.object_id = p.object_id
JOIN sys.types AS ty ON ty.user_type_id = prm.user_type_id
WHERE p.schema_id = SCHEMA_ID(N'repl')
  AND p.name IN (N'SP_PUBLICAR_TRANSF_CONNEXA_SGM',
                 N'SP_PUBLICAR_TRANSF_CONNEXA_VK',
                 N'SP_PUBLICAR_TRANSF_DUPLICADAS_SGM')
ORDER BY p.name, prm.parameter_id;

-- Fragmento de la llamada remota en los publicadores instalados.
SELECT p.name AS procedure_name,
       SUBSTRING(m.definition,
                 CASE WHEN x.call_pos > 250 THEN x.call_pos - 250 ELSE 1 END,
                 1400) AS remote_call_context
FROM sys.procedures AS p
JOIN sys.sql_modules AS m ON m.object_id = p.object_id
CROSS APPLY (SELECT CASE
    WHEN CHARINDEX(N'SD03_GERENCIA_SINCRO_IDA_VK', m.definition) > 0
    THEN CHARINDEX(N'SD03_GERENCIA_SINCRO_IDA_VK', m.definition)
    WHEN CHARINDEX(N'SD03_TRANSF_ALTA_DETALLE_VK', m.definition) > 0
    THEN CHARINDEX(N'SD03_TRANSF_ALTA_DETALLE_VK', m.definition)
    ELSE CHARINDEX(N'SD03_TRANSF_ALTA_DETALLE', m.definition)
    END AS call_pos) AS x
WHERE p.schema_id = SCHEMA_ID(N'repl')
  AND p.name IN (N'SP_PUBLICAR_TRANSF_CONNEXA_SGM',
                 N'SP_PUBLICAR_TRANSF_CONNEXA_VK',
                 N'SP_PUBLICAR_TRANSF_DUPLICADAS_SGM')
  AND x.call_pos > 0
ORDER BY p.name;

-- Fragmento del claim sobre staging: muestra si existe un filtro por fila.
SELECT p.name AS procedure_name,
       SUBSTRING(m.definition,
                 CASE WHEN x.claim_pos > 180 THEN x.claim_pos - 180 ELSE 1 END,
                 900) AS staging_claim_context
FROM sys.procedures AS p
JOIN sys.sql_modules AS m ON m.object_id = p.object_id
CROSS APPLY (SELECT CHARINDEX(N'WHERE t.estado', m.definition) AS claim_pos) AS x
WHERE p.schema_id = SCHEMA_ID(N'repl')
  AND p.name IN (N'SP_PUBLICAR_TRANSF_CONNEXA_SGM',
                 N'SP_PUBLICAR_TRANSF_CONNEXA_VK',
                 N'SP_PUBLICAR_TRANSF_DUPLICADAS_SGM')
  AND x.claim_pos > 0
ORDER BY p.name;

-- La ruta por confianza depende del linked server de Valkimia.
SELECT name AS linked_server_name, data_source,
       is_data_access_enabled, is_rpc_out_enabled
FROM sys.servers
WHERE name IN (N'DIARCOP001', N'DIARCO-VKMSQL\SQL2008R2');
