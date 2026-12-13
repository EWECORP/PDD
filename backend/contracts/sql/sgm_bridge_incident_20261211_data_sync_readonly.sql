-- Incidente del viaje PDD PROD 11/12/2026. Ejecutar en data-sync PROD.
-- Solo lectura. No invoca procedimientos de alta ni modifica estados.
-- Importacion CONNEXA: 08c92e48-1ef6-4a49-b9e5-4718ceefc18f
-- Viaje: 12eab38c-352b-4432-a29d-6994b816f31b

IF DB_NAME() <> N'data-sync'
    THROW 51054, 'Conectar primero a data-sync PROD', 1;

-- Debe explicar cuantas lineas llegaron al ledger y si alguna tiene
-- resultado ambiguo o una identidad remota distinta de la unica confirmada
-- en CONNEXA (SGM 10412599 / VKM 167558132).
SELECT b.environment, b.remote_environment, b.status,
       COUNT(*) AS line_count,
       SUM(CASE WHEN b.u_id_sincro IS NOT NULL THEN 1 ELSE 0 END) AS with_sgm_id,
       SUM(CASE WHEN b.ini_id IS NOT NULL THEN 1 ELSE 0 END) AS with_vk_id,
       MIN(b.created_at) AS first_created_at,
       MAX(b.updated_at) AS last_updated_at
FROM repl.PDD_BRIDGE_LINE AS b
WHERE b.environment = 'PROD'
  AND b.remote_environment = 'PROD'
  AND b.valkimia_import_uuid = CONVERT(uniqueidentifier,
      '08c92e48-1ef6-4a49-b9e5-4718ceefc18f')
  AND b.dispatch_trip_uuid = CONVERT(uniqueidentifier,
      '12eab38c-352b-4432-a29d-6994b816f31b')
GROUP BY b.environment, b.remote_environment, b.status
ORDER BY b.status;

-- Todas las filas registradas para ese viaje. Las filas SGM_OK, UNKNOWN
-- o *_CALLING requieren conciliacion individual antes de descartarlo.
SELECT b.valkimia_import_line_uuid, b.status, b.staging_id,
       b.terminal, b.u_id_sincro, b.ini_id, b.error_code,
       b.error_message, b.created_at, b.updated_at,
       s.estado AS staging_status, s.estado_vk AS staging_vk_status,
       s.vchUsuario AS staging_user, s.vchTerminal AS staging_terminal,
       s.connexa_header_uuid, s.connexa_detail_uuid
FROM repl.PDD_BRIDGE_LINE AS b
LEFT JOIN repl.TRANSF_CONNEXA_IN AS s ON s.id = b.staging_id
WHERE b.environment = 'PROD'
  AND b.remote_environment = 'PROD'
  AND b.valkimia_import_uuid = CONVERT(uniqueidentifier,
      '08c92e48-1ef6-4a49-b9e5-4718ceefc18f')
  AND b.dispatch_trip_uuid = CONVERT(uniqueidentifier,
      '12eab38c-352b-4432-a29d-6994b816f31b')
ORDER BY b.bridge_line_id;

-- Identidad de la unica linea reconocida por CONNEXA. La fila VKM puede
-- desaparecer despues de la eliminacion manual; conservar este resultado
-- como evidencia previa.
SELECT p.U_ID_SINCRO, p.C_ARTICULO, p.C_SUCU_ORIG, p.C_SUCU_DEST,
       p.Q_BULTOS, p.Q_FACTOR, p.C_USUARIO, p.C_TERMINAL, p.M_ENVIADO,
       p.F_ALTA
FROM [DIARCOP001].[DiarcoP].[dbo].[T058_ARTICULOS_TRANSF_PEND] AS p
WHERE p.U_ID_SINCRO = 10412599;

SELECT v.INIId, v.INIIdSincro, v.INIArtId, v.INIDepId, v.INIEntId,
       v.INIUxB, v.INICnt1, v.INICnt1Pre, v.INICnt1Rem, v.INIEst,
       v.INIFecReg, v.INIFecEst, v.INIUsuReg
FROM repl.V_VALKIMIA_ESTADO_TRANFERENCIAS AS v
WHERE v.INIId = 167558132 OR v.INIIdSincro = 10412599;

-- El SP nativo selecciona por articulo y origen, no por UUID CONNEXA.
-- Esta grilla detecta otras T058 del articulo 43015 que pudieron entrar
-- en VKM durante la misma llamada, aunque no pertenezcan al viaje PDD.
SELECT p.U_ID_SINCRO, p.C_ARTICULO, p.C_SUCU_ORIG, p.C_SUCU_DEST,
       p.Q_BULTOS, p.Q_FACTOR, p.C_USUARIO, p.C_TERMINAL,
       p.M_ENVIADO, p.F_ALTA,
       v.INIId AS vk_ini_id, v.INIEst AS vk_status,
       v.INIFecEst AS vk_status_at, v.INIUsuReg AS vk_user,
       v.INICnt1Pre AS vk_prepared, v.INICnt1Rem AS vk_remitted
FROM [DIARCOP001].[DiarcoP].[dbo].[T058_ARTICULOS_TRANSF_PEND] AS p
LEFT JOIN repl.V_VALKIMIA_ESTADO_TRANFERENCIAS AS v
  ON v.INIIdSincro = p.U_ID_SINCRO
WHERE p.C_SUCU_ORIG = 41
  AND p.C_ARTICULO = 43015
  AND p.F_ALTA >= '20261211'
  AND p.F_ALTA < '20261212'
ORDER BY p.F_ALTA, p.U_ID_SINCRO, v.INIId;

-- El segundo staging (articulo 33908) recibio SGM_RC_98. Esta consulta
-- verifica que no haya quedado una T058 creada por su terminal.
SELECT p.U_ID_SINCRO, p.C_ARTICULO, p.C_SUCU_ORIG, p.C_SUCU_DEST,
       p.C_USUARIO, p.C_TERMINAL, p.M_ENVIADO, p.F_ALTA
FROM [DIARCOP001].[DiarcoP].[dbo].[T058_ARTICULOS_TRANSF_PEND] AS p
WHERE p.C_TERMINAL = 'PFED8949D6'
  AND p.F_ALTA >= '20261211'
  AND p.F_ALTA < '20261212'
ORDER BY p.U_ID_SINCRO;

-- Busca otras altas tecnicas CONNEXA del mismo dia. Si aparecen, revisar
-- sus identidades antes de afirmar que solo una fila alcanzo SGM/VKM.
SELECT p.U_ID_SINCRO, p.C_ARTICULO, p.C_SUCU_ORIG, p.C_SUCU_DEST,
       p.Q_BULTOS, p.Q_FACTOR, p.C_USUARIO, p.C_TERMINAL,
       p.M_ENVIADO, p.F_ALTA
FROM [DIARCOP001].[DiarcoP].[dbo].[T058_ARTICULOS_TRANSF_PEND] AS p
WHERE p.C_SUCU_ORIG = 41
  AND p.C_USUARIO = 'CONNEXA'
  AND p.F_ALTA >= '20261211'
  AND p.F_ALTA < '20261212'
ORDER BY p.F_ALTA, p.U_ID_SINCRO;
