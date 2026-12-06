-- Solo lectura en connexa_platform_ms. Reemplazar el UUID por el viaje PROD.
-- Verifica avance de todas las lineas, incluso si falta una importacion.

SELECT t.dispatch_trip_uuid AS trip_uuid,
       t.status AS trip_status,
       count(*) AS trip_lines,
       count(*) FILTER (WHERE il.valkimia_import_line_uuid IS NULL)
           AS lines_without_import,
       count(*) FILTER (
           WHERE il.external_reference IS NOT NULL
             AND il.external_line_reference IS NOT NULL
       ) AS lines_with_both_external_ids,
       count(*) FILTER (
           WHERE il.external_reference IS NULL
              OR il.external_line_reference IS NULL
       ) AS lines_without_both_external_ids,
       array_agg(DISTINCT i.status ORDER BY i.status)
           FILTER (WHERE i.status IS NOT NULL) AS import_statuses
FROM stock_management.pdd_dispatch_trip AS t
JOIN stock_management.pdd_dispatch_trip_line AS tl
  ON tl.dispatch_trip_id = t.dispatch_trip_id
LEFT JOIN stock_management.pdd_valkimia_import_line AS il
  ON il.dispatch_trip_line_id = tl.dispatch_trip_line_id
LEFT JOIN stock_management.pdd_valkimia_import AS i
  ON i.valkimia_import_id = il.valkimia_import_id
WHERE current_database() = 'connexa_platform_ms'
  AND t.dispatch_trip_uuid = 'PEGAR_UUID_VIAJE_PROD'::uuid
GROUP BY t.dispatch_trip_uuid, t.status;

-- Una misma sucursal y articulo repetidos dentro del viaje requieren revision:
-- la sincronizacion nativa SGM/VKM es por articulo, no por linea CONNEXA.
SELECT tl.sucursal, tl.codigo_articulo, count(*) AS repeated_lines
FROM stock_management.pdd_dispatch_trip AS t
JOIN stock_management.pdd_dispatch_trip_line AS tl
  ON tl.dispatch_trip_id = t.dispatch_trip_id
WHERE current_database() = 'connexa_platform_ms'
  AND t.dispatch_trip_uuid = 'PEGAR_UUID_VIAJE_PROD'::uuid
GROUP BY tl.sucursal, tl.codigo_articulo
HAVING count(*) > 1
ORDER BY repeated_lines DESC, tl.sucursal, tl.codigo_articulo;
