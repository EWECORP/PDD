-- Ejecutar en data-sync PROD. Solo lectura.
-- M_ENVIADO='S' significa enviado a VKM, no pendiente: puede estar ACO,
-- PRE, REM o ETR. Comparar por sucursal/articulo y ciclo de vida, no igualar
-- el total historico SGM con el saldo ACO de VKM.
IF DB_NAME() <> N'data-sync'
    THROW 51054, 'Conectar primero a data-sync PROD', 1;

SELECT p.C_SUCU_DEST AS sucursal, p.M_ENVIADO,
       count(*) AS sgm_rows,
       count(DISTINCT p.C_ARTICULO) AS articles,
       sum(p.Q_BULTOS * p.Q_FACTOR) AS units,
       min(p.F_ALTA) AS oldest_f_alta,
       max(p.F_ALTA) AS newest_f_alta
FROM [DIARCOP001].[DiarcoP].[dbo].[T058_ARTICULOS_TRANSF_PEND] AS p
WHERE p.C_SUCU_ORIG = 41
  AND p.C_SUCU_DEST IN (5, 10, 18, 38)
GROUP BY p.C_SUCU_DEST, p.M_ENVIADO
ORDER BY p.C_SUCU_DEST, p.M_ENVIADO;

SELECT p.C_SUCU_DEST AS sucursal, p.C_ARTICULO AS codigo_articulo,
       p.M_ENVIADO,
       sum(p.Q_BULTOS * p.Q_FACTOR) AS sgm_units,
       count(*) AS sgm_rows
FROM [DIARCOP001].[DiarcoP].[dbo].[T058_ARTICULOS_TRANSF_PEND] AS p
WHERE p.C_SUCU_ORIG = 41
  AND p.C_SUCU_DEST IN (5, 10, 18, 38)
GROUP BY p.C_SUCU_DEST, p.C_ARTICULO, p.M_ENVIADO
ORDER BY p.C_SUCU_DEST, p.C_ARTICULO, p.M_ENVIADO;

SELECT v.INIEntId AS sucursal, v.INIArtId AS codigo_articulo,
       v.INIEst AS estado_vk,
       sum(v.INICnt1) AS vk_requested_units,
       sum(v.INICnt1Pre) AS prepared_units,
       sum(v.INICnt1Rem) AS remitted_units,
       sum(CASE WHEN v.INIEst IN ('ACO','PRE')
                     AND v.INICnt1 > ISNULL(v.INICnt1Rem, 0)
                THEN v.INICnt1 - ISNULL(v.INICnt1Rem, 0)
                ELSE 0 END) AS active_pending_units,
       count(*) AS vk_rows
FROM [DIARCO-VKMSQL\SQL2008R2].[VALKIMIA].[dbo].[IntNecIN] AS v
WHERE v.INIDepId = 41
  AND v.INIEntId IN (5, 10, 18, 38)
GROUP BY v.INIEntId, v.INIArtId, v.INIEst
ORDER BY v.INIEntId, v.INIArtId, v.INIEst;
