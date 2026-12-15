-- Ejecutar en data-sync PROD, antes y despues de la limpieza de cada sucursal.
-- Reemplazar la lista para la sucursal a activar. Solo lectura.
IF DB_NAME() <> N'data-sync'
    THROW 51054, 'Conectar primero a data-sync PROD', 1;

SELECT p.C_SUCU_DEST AS sucursal, p.M_ENVIADO,
       COUNT_BIG(*) AS filas,
       SUM(p.Q_BULTOS * p.Q_FACTOR) AS unidades,
       MIN(p.F_ALTA) AS alta_minima,
       MAX(p.F_ALTA) AS alta_maxima
FROM [DIARCOP001].[DiarcoP].[dbo].[T058_ARTICULOS_TRANSF_PEND] AS p
WHERE p.C_SUCU_ORIG = 41 AND p.C_SUCU_DEST IN (5, 38)
GROUP BY p.C_SUCU_DEST, p.M_ENVIADO
ORDER BY p.C_SUCU_DEST, p.M_ENVIADO;

SELECT v.INIEntId AS sucursal, v.INIEst AS estado,
       RTRIM(ISNULL(v.INIUsuReg, '')) AS usuario_origen,
       COUNT_BIG(*) AS filas,
       SUM(v.INICnt1) AS unidades_originales,
       SUM(ISNULL(v.INICnt1Pre, 0)) AS unidades_preparadas,
       SUM(ISNULL(v.INICnt1Rem, 0)) AS unidades_remitidas,
       SUM(CASE WHEN v.INIEst IN ('ACO','PRE')
                     AND v.INICnt1 > ISNULL(v.INICnt1Rem, 0)
                THEN 1 ELSE 0 END) AS filas_activas_pendientes,
       SUM(CASE WHEN v.INIEst IN ('ACO','PRE')
                     AND v.INICnt1 > ISNULL(v.INICnt1Rem, 0)
                THEN v.INICnt1 - ISNULL(v.INICnt1Rem, 0) ELSE 0 END)
           AS unidades_activas_pendientes
FROM [DIARCO-VKMSQL\SQL2008R2].[VALKIMIA].[dbo].[IntNecIN] AS v
WHERE v.INIDepId = 41 AND v.INIEntId IN (5, 38)
GROUP BY v.INIEntId, v.INIEst, RTRIM(ISNULL(v.INIUsuReg, ''))
ORDER BY v.INIEntId, v.INIEst, usuario_origen;

-- Las dos consultas siguientes deben devolver cero filas antes del corte.
-- REM y ETR son terminales: se muestran arriba para auditoria, pero no bloquean.
-- Un estado no reconocido bloquea el corte aunque su cantidad sea cero.
SELECT TOP (50) p.C_SUCU_DEST AS sucursal, p.U_ID_SINCRO,
       p.C_ARTICULO, p.Q_BULTOS, p.Q_FACTOR, p.F_ALTA
FROM [DIARCOP001].[DiarcoP].[dbo].[T058_ARTICULOS_TRANSF_PEND] AS p
WHERE p.C_SUCU_ORIG = 41 AND p.C_SUCU_DEST IN (5, 38)
  AND p.M_ENVIADO = 'N'
ORDER BY p.C_SUCU_DEST, p.U_ID_SINCRO;

SELECT TOP (50) v.INIEntId AS sucursal, v.INIId,
       v.INIIdSincro, v.INIArtId, v.INIEst, v.INICnt1,
       v.INICnt1Pre, v.INICnt1Rem, v.INIUsuReg
FROM [DIARCO-VKMSQL\SQL2008R2].[VALKIMIA].[dbo].[IntNecIN] AS v
WHERE v.INIDepId = 41 AND v.INIEntId IN (5, 38)
  AND (
        (v.INIEst IN ('ACO','PRE')
         AND v.INICnt1 > ISNULL(v.INICnt1Rem, 0))
        OR v.INIEst IS NULL
        OR v.INIEst NOT IN ('ACO','PRE','REM','ETR')
      )
  AND RTRIM(ISNULL(v.INIUsuReg, '')) <> 'CONNEXA'
ORDER BY v.INIEntId, v.INIId;
