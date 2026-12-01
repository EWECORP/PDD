-- Ejecutar en data-sync PROD antes y despues del canario. Solo lectura.
-- Antes del alta se esperan cero filas; despues, exactamente un ledger TEST->PROD.
IF DB_NAME() <> N'data-sync'
    THROW 51054, 'PDD bridge: conectar primero a data-sync PROD', 1;

SELECT b.environment, b.remote_environment, b.status,
       b.valkimia_import_uuid, b.valkimia_import_line_uuid,
       b.u_id_sincro, b.ini_id, b.error_code, b.error_message,
       s.id AS staging_id, s.vchUsuario, s.vchTerminal,
       s.connexa_header_uuid, s.connexa_detail_uuid,
       s.estado, s.estado_vk,
       p.M_ENVIADO AS sgm_m_enviado, p.Q_BULTOS AS sgm_q_bultos,
       p.Q_FACTOR AS sgm_q_factor
FROM repl.PDD_BRIDGE_LINE AS b
JOIN repl.TRANSF_CONNEXA_IN AS s ON s.id = b.staging_id
LEFT JOIN [DIARCOP001].[DiarcoP].[dbo].[T058_ARTICULOS_TRANSF_PEND] AS p
  ON p.U_ID_SINCRO = b.u_id_sincro
WHERE b.environment = 'TEST'
  AND b.remote_environment = 'PROD'
  AND b.valkimia_import_line_uuid =
      CONVERT(uniqueidentifier, 'ff8e22e9-622f-4bc6-bef2-d7a722aa4123');

SELECT v.INIId, v.INIIdSincro, v.INIArtId, v.INIDepId,
       v.INIEntId, v.INIUxB, v.INICnt1, v.INICnt2,
       v.INIEst, v.INIUsuReg
FROM repl.V_VALKIMIA_ESTADO_TRANFERENCIAS AS v
JOIN repl.PDD_BRIDGE_LINE AS b ON b.u_id_sincro = v.INIIdSincro
WHERE b.environment = 'TEST'
  AND b.remote_environment = 'PROD'
  AND b.valkimia_import_line_uuid =
      CONVERT(uniqueidentifier, 'ff8e22e9-622f-4bc6-bef2-d7a722aa4123')
ORDER BY v.INIId;
