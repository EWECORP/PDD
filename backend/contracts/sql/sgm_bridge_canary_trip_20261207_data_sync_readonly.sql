-- Ejecutar en data-sync PROD. Solo lectura, antes o despues del alta.
-- Devuelve las tres lineas del viaje aunque todavia no exista ledger DMZ.
IF DB_NAME() <> N'data-sync'
    THROW 51054, 'PDD bridge: conectar primero a data-sync PROD', 1;

;WITH expected AS (
    SELECT e.line_uuid, e.articulo, e.sucursal, e.quantity,
           e.q_factor, e.q_bultos, e.expected_sgm_id, e.expected_ini_id
    FROM (VALUES
        (CONVERT(uniqueidentifier, '73c70488-a7e4-4e68-b1dd-503174bf076b'),
         2006, 3, 20, 20, 1, 10368276, 167286115),
        (CONVERT(uniqueidentifier, '951a91b7-70a5-41fc-9212-337f17926db4'),
         2231, 3, 10, 10, 1, 10368273, 167286114),
        (CONVERT(uniqueidentifier, 'a27ff106-5de8-41e5-9bb8-8e6472049567'),
         2904, 3, 12, 6, 2, 10368277, 167286116)
    ) AS e(line_uuid, articulo, sucursal, quantity, q_factor, q_bultos,
           expected_sgm_id, expected_ini_id)
)
SELECT e.line_uuid, e.articulo AS expected_articulo,
       e.sucursal AS expected_sucursal, e.quantity AS expected_quantity,
       e.q_factor AS expected_factor, e.q_bultos AS expected_bultos,
       e.expected_sgm_id, e.expected_ini_id,
       b.status AS bridge_status, b.u_id_sincro, b.ini_id,
       b.error_code, b.error_message,
       s.id AS staging_id, s.estado AS staging_status,
       s.estado_vk AS staging_vk_status,
       s.vchUsuario AS staging_user, s.vchTerminal AS staging_terminal,
       p.U_ID_SINCRO AS sgm_id, p.C_ARTICULO AS sgm_articulo,
       p.C_SUCU_ORIG AS sgm_origin_cd, p.C_SUCU_DEST AS sgm_sucursal,
       p.Q_BULTOS AS sgm_q_bultos, p.Q_FACTOR AS sgm_q_factor,
       p.M_ENVIADO AS sgm_m_enviado,
       v.INIId AS vk_ini_id, v.INIIdSincro AS vk_sgm_id,
       v.INIArtId AS vk_articulo, v.INIDepId AS vk_origin_cd,
       v.INIEntId AS vk_sucursal, v.INIUxB AS vk_factor,
       v.INICnt1 AS vk_quantity, v.INICnt2 AS vk_quantity_2,
       v.INICnt1Pre AS vk_prepared, v.INICnt1Rem AS vk_remitted,
       v.INIEst AS vk_status,
       CASE WHEN v.INIEst = 'ETR'
                 AND coalesce(v.INICnt1Pre, 0) = 0
                 AND coalesce(v.INICnt1Rem, 0) = 0
            THEN 'ANULADO_SIN_AVANCE'
            WHEN v.INIEst = 'ACO'
                 AND coalesce(v.INICnt1Pre, 0) = 0
                 AND coalesce(v.INICnt1Rem, 0) = 0
            THEN 'ACTIVO_SIN_PREPARAR'
            ELSE 'REVISAR_ESTADO'
       END AS vk_retirement_check,
       CASE WHEN b.bridge_line_id IS NULL THEN 'SIN_LEDGER'
            WHEN b.status IN ('UNKNOWN', 'SGM_CALLING', 'VK_CALLING')
                THEN 'CONCILIAR'
            WHEN b.status = 'RESERVED' THEN 'SIN_ALTA'
            WHEN b.status = 'SGM_OK' THEN 'SGM_SIN_VK'
            WHEN b.status = 'VK_OK'
                 AND b.u_id_sincro = e.expected_sgm_id
                 AND b.ini_id = e.expected_ini_id
                 AND s.estado = 'PROCESADO'
                 AND s.estado_vk = 'PROCESADO'
                 AND s.vchUsuario = 'CONNEXA'
                 AND p.U_ID_SINCRO = b.u_id_sincro
                 AND p.C_ARTICULO = e.articulo
                 AND p.C_SUCU_ORIG = 41
                 AND p.C_SUCU_DEST = e.sucursal
                 AND p.Q_BULTOS = e.q_bultos
                 AND p.Q_FACTOR = e.q_factor
                 AND p.M_ENVIADO = 'S'
                 AND v.INIId = b.ini_id
                 AND v.INIIdSincro = b.u_id_sincro
                 AND v.INIArtId = e.articulo
                 AND v.INIDepId = 41
                 AND v.INIEntId = e.sucursal
                 AND v.INIUxB = e.q_factor
                 AND v.INICnt1 = e.quantity
                 AND v.INICnt2 = 0
            THEN 'ALTA_CONFIRMADA'
            ELSE 'REVISAR'
       END AS verification
FROM expected AS e
LEFT JOIN repl.PDD_BRIDGE_LINE AS b
  ON b.valkimia_import_line_uuid = e.line_uuid
 AND b.environment = 'PROD'
 AND b.remote_environment = 'PROD'
 AND b.dispatch_trip_uuid =
     CONVERT(uniqueidentifier, '43e152b2-728f-436b-ac7d-9b13f27be27c')
LEFT JOIN repl.TRANSF_CONNEXA_IN AS s
  ON s.id = b.staging_id
LEFT JOIN [DIARCOP001].[DiarcoP].[dbo].[T058_ARTICULOS_TRANSF_PEND] AS p
  ON p.U_ID_SINCRO = b.u_id_sincro
LEFT JOIN repl.V_VALKIMIA_ESTADO_TRANFERENCIAS AS v
  ON v.INIIdSincro = b.u_id_sincro
ORDER BY e.articulo, v.INIId;
