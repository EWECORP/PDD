-- Ejecutar en connexa_platform_ms. Solo lectura.
-- Repetir con snapshot nuevo antes de activar cada sucursal.
SELECT current_database() AS database_name, b.business_date, b.sucursal,
       count(*) AS backlog_lines,
       count(DISTINCT b.codigo_articulo) AS articles,
       sum(b.d_open_quantity) AS d_units,
       sum(b.e_open_quantity) AS e_units,
       sum(b.c_open_quantity) AS c_units,
       sum(b.a_open_quantity) AS a_units,
       sum(b.s_open_quantity) AS s_units,
       sum(b.available_to_plan_quantity) AS available_units,
       count(*) FILTER (WHERE b.freshness_status <> 'CURRENT')
           AS noncurrent_lines
FROM stock_management.pdd_current_backlog_line AS b
WHERE current_database() = 'connexa_platform_ms'
  AND b.sucursal IN (5, 10, 18, 38)
GROUP BY b.business_date, b.sucursal
ORDER BY b.sucursal;

SELECT b.business_date, b.sucursal, b.codigo_articulo,
       sum(b.available_to_plan_quantity) AS available_units,
       string_agg(DISTINCT b.freshness_status, ',') AS freshness
FROM stock_management.pdd_current_backlog_line AS b
WHERE current_database() = 'connexa_platform_ms'
  AND b.sucursal IN (5, 10, 18, 38)
GROUP BY b.business_date, b.sucursal, b.codigo_articulo
ORDER BY b.sucursal, b.codigo_articulo;
