-- Ejecutar en connexa_platform_ms PROD. Solo lectura.
-- Articulo 10618 / sucursal 37: mostrar cada vinculo y su reposicion.
-- No unir la vista a las filas de reposicion en esta consulta: multiplicaria filas.

WITH target AS (
    SELECT p.id AS product_id, s.id AS site_id
    FROM inventory.inv_product AS p
    CROSS JOIN inventory.inv_site AS s
    WHERE p.ext_code = '10618'
      AND s.code = '37'
), detail AS (
    SELECT t.product_id, t.site_id,
           ps.id AS product_site_id,
           ps.active AS product_site_active,
           ps.active_for_purchase,
           ps.created_at AS product_site_created_at,
           r.id AS replenishment_id,
           r.active AS replenishment_active,
           r.target_stock_days, r.overstock_days,
           r.row_version AS replenishment_row_version,
           r.updated_at AS replenishment_updated_at,
           r.updated_by AS replenishment_updated_by
    FROM target AS t
    LEFT JOIN inventory.inv_product_site AS ps
      ON ps.product_id = t.product_id AND ps.site_id = t.site_id
    LEFT JOIN inventory.inv_product_site_replenishment AS r
      ON r.product_site_id = ps.id
), totals AS (
    SELECT count(DISTINCT product_site_id) AS product_site_count,
           count(DISTINCT replenishment_id) FILTER (
               WHERE replenishment_active IS TRUE
           ) AS active_replenishment_count
    FROM detail
)
SELECT d.*, t.product_site_count, t.active_replenishment_count
FROM detail AS d
CROSS JOIN totals AS t
ORDER BY d.product_site_id, d.replenishment_id;

-- La vista que consume PDD: debe devolver como maximo una fila por par.
SELECT q.product_site_id, q.replenishment_id,
       q.target_stock_days, q.overstock_days,
       q.product_site_active, q.active_for_purchase
FROM inventory.inv_planning_parameters_v AS q
JOIN inventory.inv_product AS p ON p.id = q.product_id
JOIN inventory.inv_site AS s ON s.id = q.site_id
WHERE p.ext_code = '10618' AND s.code = '37'
ORDER BY q.product_site_id, q.replenishment_id;

-- Contratos de unicidad instalados en las dos tablas involucradas.
SELECT c.relname AS table_name, con.conname AS constraint_name,
       pg_get_constraintdef(con.oid) AS definition
FROM pg_constraint AS con
JOIN pg_class AS c ON c.oid = con.conrelid
JOIN pg_namespace AS n ON n.oid = c.relnamespace
WHERE n.nspname = 'inventory'
  AND c.relname IN (
      'inv_product_site', 'inv_product_site_replenishment'
  )
  AND con.contype IN ('u', 'p')
ORDER BY c.relname, con.conname;
