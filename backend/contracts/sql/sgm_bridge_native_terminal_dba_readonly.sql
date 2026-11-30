-- Ejecutar directamente en SGM PROD, base DiarcoP, con una cuenta autorizada
-- a ver la definicion. Solo lectura: no invoca el procedimiento.
USE [DiarcoP];

SELECT SCHEMA_NAME(p.schema_id) AS schema_name,
       p.name AS procedure_name,
       p.modify_date,
       OBJECTPROPERTY(p.object_id, N'IsEncrypted') AS is_encrypted,
       m.definition AS procedure_definition
FROM sys.procedures AS p
LEFT JOIN sys.sql_modules AS m ON m.object_id = p.object_id
WHERE p.object_id = OBJECT_ID(N'dbo.SD03_GERENCIA_SINCRO_IDA_VK');

-- Confirmar en el cuerpo que @pTerminal limita las filas T058 a enviar a VK.
-- No alcanza con que el parametro figure solo en la firma o en comentarios.

DECLARE @procedure_definition nvarchar(max) = OBJECT_DEFINITION(
    OBJECT_ID(N'dbo.SD03_GERENCIA_SINCRO_IDA_VK')
);

IF @procedure_definition IS NULL
    THROW 51040, 'No se puede leer la definicion del procedimiento SGM', 1;

;WITH terminal_mentions AS (
    SELECT 1 AS mention_number,
           CHARINDEX(N'@pterminal', LOWER(@procedure_definition)) AS mention_position
    UNION ALL
    SELECT mention_number + 1,
           CHARINDEX(N'@pterminal', LOWER(@procedure_definition),
                     mention_position + LEN(N'@pterminal'))
    FROM terminal_mentions
    WHERE mention_position > 0 AND mention_number < 20
)
SELECT mention_number,
       SUBSTRING(@procedure_definition,
                 CASE WHEN mention_position > 160 THEN mention_position - 160 ELSE 1 END,
                 520) AS terminal_context
FROM terminal_mentions
WHERE mention_position > 0
ORDER BY mention_number
OPTION (MAXRECURSION 25);
