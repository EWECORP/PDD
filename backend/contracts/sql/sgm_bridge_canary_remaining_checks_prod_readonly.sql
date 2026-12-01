-- Ejecutar todo el archivo en SGM PROD / DiarcoP. Solo lectura.
USE [DiarcoP];

-- Debe devolver pendientes=0 y M_VENDE_POR_PESO='N' antes del alta PDD.
SELECT COUNT_BIG(*) AS pending_article_12025_origin_41,
       (SELECT TOP (1) M_VENDE_POR_PESO
        FROM dbo.T050_ARTICULOS
        WHERE C_ARTICULO = 12025) AS m_vende_por_peso
FROM dbo.T058_ARTICULOS_TRANSF_PEND
WHERE C_ARTICULO = 12025
  AND C_SUCU_ORIG = 41
  AND M_ENVIADO = 'N';

-- Mapeo efectivo del SP nativo a las cantidades y factor de Valkimia.
DECLARE @definition nvarchar(max) = OBJECT_DEFINITION(
    OBJECT_ID(N'dbo.SD03_GERENCIA_SINCRO_IDA_VK')
);

SELECT SUBSTRING(@definition,
                 CHARINDEX(N'INSERT INTO', UPPER(@definition)),
                 2600) AS native_vk_insert_mapping
WHERE CHARINDEX(N'INSERT INTO', UPPER(@definition)) > 0;
