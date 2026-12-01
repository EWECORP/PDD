-- Ejecutar directamente en SGM PROD, base DiarcoP, con una cuenta que vea
-- definiciones. Es solo diagnostico: no invoca SP ni modifica T058.
USE [DiarcoP];

-- Comprobar si ya existe una transferencia para la clave del canario.
SELECT U_ID_SINCRO, C_ARTICULO, C_SUCU_ORIG, C_SUCU_DEST,
       Q_BULTOS, Q_FACTOR, C_TERMINAL, M_ENVIADO
FROM dbo.T058_ARTICULOS_TRANSF_PEND
WHERE C_ARTICULO = 12025
  AND C_SUCU_ORIG = 41
  AND C_SUCU_DEST = 10;

-- La ruta nativa con @pTerminal=NULL alcanzaria cualquier destino pendiente
-- del articulo 12025 desde CD 41. Debe quedar vacio antes del alta SGM PDD.
SELECT U_ID_SINCRO, C_ARTICULO, C_SUCU_ORIG, C_SUCU_DEST,
       Q_BULTOS, Q_FACTOR, C_TERMINAL, M_ENVIADO
FROM dbo.T058_ARTICULOS_TRANSF_PEND
WHERE C_ARTICULO = 12025
  AND C_SUCU_ORIG = 41
  AND M_ENVIADO = 'N'
ORDER BY U_ID_SINCRO;

-- Identificar procedimientos instalados que contienen tanto T058 como
-- M_ENVIADO; el resultado es inventario, no demuestra por si solo el efecto.
SELECT SCHEMA_NAME(p.schema_id) AS schema_name,
       p.name AS procedure_name, p.modify_date
FROM sys.procedures AS p
JOIN sys.sql_modules AS m ON m.object_id = p.object_id
WHERE m.definition LIKE N'%T058_ARTICULOS_TRANSF_PEND%'
  AND m.definition LIKE N'%M_ENVIADO%'
ORDER BY p.name;

DECLARE @definition nvarchar(max) = OBJECT_DEFINITION(
    OBJECT_ID(N'dbo.SD03_GERENCIA_SINCRO_IDA_VK')
);

SELECT CASE WHEN @definition IS NULL THEN 0 ELSE 1 END
       AS native_definition_visible;

-- Leer el predicado y las columnas modificadas al marcar el envio.
;WITH terms AS (
    SELECT keyword FROM (VALUES (N'm_enviado'),
                                (N't058_articulos_transf_pend'),
                                (N'u_id_sincro')) AS v(keyword)
), mentions AS (
    SELECT keyword, 1 AS mention_number,
           CHARINDEX(keyword, LOWER(@definition)) AS mention_position
    FROM terms
    UNION ALL
    SELECT keyword, mention_number + 1,
           CHARINDEX(keyword, LOWER(@definition), mention_position + LEN(keyword))
    FROM mentions
    WHERE mention_position > 0 AND mention_number < 30
)
SELECT keyword, mention_number,
       SUBSTRING(@definition,
                 CASE WHEN mention_position > 220 THEN mention_position - 220 ELSE 1 END,
                 900) AS source_context
FROM mentions
WHERE mention_position > 0
ORDER BY keyword, mention_number
OPTION (MAXRECURSION 200);

-- Revisar el mapeo efectivo a INIUxB, INICnt1 e INICnt2 antes de habilitar
-- PDD_BRIDGE_QUANTITY_MAPPING_CONFIRMED para este canario UNIT.
SELECT SUBSTRING(@definition,
                 CHARINDEX(N'INSERT INTO', UPPER(@definition)),
                 2600) AS native_vk_insert_mapping
WHERE CHARINDEX(N'INSERT INTO', UPPER(@definition)) > 0;
