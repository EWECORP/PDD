-- Ejecutar en data-sync PROD. Solo lectura.
-- T058 M_ENVIADO='S' son transferencias enviadas a VKM; comparar con ACO.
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
       sum(p.Q_BULTOS * p.Q_FACTOR) AS sgm_units,
       count(*) AS sgm_rows
FROM [DIARCOP001].[DiarcoP].[dbo].[T058_ARTICULOS_TRANSF_PEND] AS p
WHERE p.C_SUCU_ORIG = 41
  AND p.C_SUCU_DEST IN (5, 10, 18, 38)
  AND p.M_ENVIADO = 'S'
GROUP BY p.C_SUCU_DEST, p.C_ARTICULO
ORDER BY p.C_SUCU_DEST, p.C_ARTICULO;

SELECT v.INIEntId AS sucursal, v.INIArtId AS codigo_articulo,
       sum(v.INICnt1) AS vk_aco_units,
       sum(v.INICnt1Pre) AS prepared_units,
       sum(v.INICnt1Rem) AS remitted_units,
       count(*) AS vk_rows
FROM repl.V_VALKIMIA_ESTADO_TRANFERENCIAS AS v
WHERE v.INIDepId = 41
  AND v.INIEntId IN (5, 10, 18, 38)
  AND v.INIEst = 'ACO'
GROUP BY v.INIEntId, v.INIArtId
ORDER BY v.INIEntId, v.INIArtId;
