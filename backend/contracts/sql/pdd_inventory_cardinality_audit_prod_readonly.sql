-- Ejecutar en connexa_platform_ms PROD. Solo lectura.
-- Primera consulta: reproduce las uniones activas de DAILY_DECAS para el ultimo
-- scope aprobado. Una fila con pdd_read_rows > 1 detendra el calculo.
-- El campo is_current del scope operativo no esta marcado en PROD; por eso se
-- selecciona la ultima version aprobada, igual a la usada por PDVB el 27/12/2026.
WITH latest_scope AS (
    SELECT scope_version_id, scope_version_uuid, business_date
    FROM stock_management.pdd_distribution_scope_version
    WHERE origin_cd = 41 AND status = 'APPROVED'
    ORDER BY business_date DESC, scope_version_id DESC
    LIMIT 1
), scope AS (
    SELECT v.scope_version_uuid, v.business_date,
           sp.codigo_articulo, sp.destination_branch AS sucursal
    FROM latest_scope AS v
    JOIN stock_management.pdd_distribution_scope_pair AS sp
      ON sp.scope_version_id = v.scope_version_id
)
SELECT x.scope_version_uuid, x.business_date,
       x.codigo_articulo, x.sucursal,
       count(*) AS pdd_read_rows,
       count(DISTINCT p.id) AS product_count,
       count(DISTINCT s.id) AS site_count,
       count(DISTINCT ps.id) AS product_site_count,
       count(DISTINCT r.id) AS replenishment_count,
       count(DISTINCT r.id) FILTER (WHERE r.active IS TRUE)
           AS active_replenishment_count,
       count(DISTINCT q.replenishment_id) AS view_policy_count
FROM scope AS x
LEFT JOIN inventory.inv_product AS p
  ON p.ext_code = x.codigo_articulo::text
LEFT JOIN inventory.inv_site AS s
  ON s.code = x.sucursal::text
LEFT JOIN inventory.inv_product_site AS ps
  ON ps.product_id = p.id AND ps.site_id = s.id AND ps.active IS TRUE
LEFT JOIN inventory.inv_product_site_replenishment AS r
  ON r.product_site_id = ps.id AND r.active IS TRUE
LEFT JOIN inventory.inv_planning_parameters_v AS q
  ON q.product_site_id = ps.id AND q.replenishment_id = r.id
GROUP BY x.scope_version_uuid, x.business_date,
         x.codigo_articulo, x.sucursal
HAVING count(*) > 1
ORDER BY x.sucursal, x.codigo_articulo;

-- Segunda consulta: pares del scope sin un parametro activo. DAILY_DECAS los
-- excluye si no exceden PDD_INVENTORY_MAX_EXCLUDED_PAIRS (maximo 1000).
WITH latest_scope AS (
    SELECT scope_version_id, scope_version_uuid, business_date
    FROM stock_management.pdd_distribution_scope_version
    WHERE origin_cd = 41 AND status = 'APPROVED'
    ORDER BY business_date DESC, scope_version_id DESC
    LIMIT 1
), scope AS (
    SELECT v.scope_version_uuid, v.business_date,
           sp.codigo_articulo, sp.destination_branch AS sucursal
    FROM latest_scope AS v
    JOIN stock_management.pdd_distribution_scope_pair AS sp
      ON sp.scope_version_id = v.scope_version_id
)
SELECT x.scope_version_uuid, x.business_date,
       x.codigo_articulo, x.sucursal,
       count(DISTINCT p.id) AS product_count,
       count(DISTINCT s.id) AS site_count,
       count(DISTINCT ps.id) AS active_product_site_count,
       count(DISTINCT r.id) AS active_replenishment_count,
       count(DISTINCT q.replenishment_id) AS active_view_policy_count,
       CASE
           WHEN count(DISTINCT p.id) = 0 THEN 'PRODUCT_MISSING'
           WHEN count(DISTINCT s.id) = 0 THEN 'SITE_MISSING'
           WHEN count(DISTINCT ps.id) = 0 THEN 'ACTIVE_PRODUCT_SITE_MISSING'
           WHEN count(DISTINCT r.id) = 0 THEN 'ACTIVE_REPLENISHMENT_MISSING'
           ELSE 'ACTIVE_VIEW_POLICY_MISSING'
       END AS exclusion_reason
FROM scope AS x
LEFT JOIN inventory.inv_product AS p
  ON p.ext_code = x.codigo_articulo::text
LEFT JOIN inventory.inv_site AS s
  ON s.code = x.sucursal::text
LEFT JOIN inventory.inv_product_site AS ps
  ON ps.product_id = p.id AND ps.site_id = s.id AND ps.active IS TRUE
LEFT JOIN inventory.inv_product_site_replenishment AS r
  ON r.product_site_id = ps.id AND r.active IS TRUE
LEFT JOIN inventory.inv_planning_parameters_v AS q
  ON q.product_site_id = ps.id AND q.replenishment_id = r.id
GROUP BY x.scope_version_uuid, x.business_date,
         x.codigo_articulo, x.sucursal
HAVING count(DISTINCT p.id) = 0 OR count(DISTINCT s.id) = 0
    OR count(DISTINCT ps.id) = 0 OR count(DISTINCT r.id) = 0
    OR count(DISTINCT q.replenishment_id) = 0
ORDER BY x.sucursal, x.codigo_articulo;

-- Tercera consulta: duplicados historicos en todo Inventory, incluso fuera del
-- scope. Los inactivos no multiplican la lectura corregida de PDD.
WITH latest_scope AS (
    SELECT scope_version_id
    FROM stock_management.pdd_distribution_scope_version
    WHERE origin_cd = 41 AND status = 'APPROVED'
    ORDER BY business_date DESC, scope_version_id DESC
    LIMIT 1
), current_pairs AS (
    SELECT sp.codigo_articulo::text AS codigo_articulo,
           sp.destination_branch::text AS sucursal
    FROM stock_management.pdd_distribution_scope_pair AS sp
    JOIN latest_scope AS v ON v.scope_version_id = sp.scope_version_id
)
SELECT p.ext_code AS codigo_articulo, s.code AS sucursal,
       count(DISTINCT ps.id) AS product_site_count,
       count(DISTINCT r.id) AS replenishment_count,
       count(DISTINCT ps.id) FILTER (WHERE ps.active IS TRUE)
           AS active_product_site_count,
       count(DISTINCT r.id) FILTER (WHERE r.active IS TRUE)
           AS active_replenishment_count,
       count(DISTINCT r.id) FILTER (
           WHERE ps.active IS TRUE AND r.active IS TRUE
       ) AS active_replenishment_on_active_site_count,
       (cp.codigo_articulo IS NOT NULL) AS in_latest_approved_scope
FROM inventory.inv_product_site AS ps
JOIN inventory.inv_product AS p ON p.id = ps.product_id
JOIN inventory.inv_site AS s ON s.id = ps.site_id
LEFT JOIN inventory.inv_product_site_replenishment AS r
  ON r.product_site_id = ps.id
LEFT JOIN current_pairs AS cp
  ON cp.codigo_articulo = p.ext_code AND cp.sucursal = s.code
GROUP BY p.ext_code, s.code, cp.codigo_articulo
HAVING count(DISTINCT ps.id) > 1 OR count(DISTINCT r.id) > 1
ORDER BY p.ext_code, s.code;
