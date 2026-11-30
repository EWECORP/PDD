-- Diagnostico de candidatos del puente en connexa_platform_test.
-- Solo lectura. Expone cada condicion del filtro sin ocultar filas por JOIN.

SELECT current_database() AS source_database;

SELECT i.valkimia_import_uuid AS import_uuid,
       l.valkimia_import_line_uuid AS line_uuid,
       t.dispatch_trip_uuid AS trip_uuid,
       ARRAY_REMOVE(ARRAY[
           CASE WHEN i.adapter_code IS DISTINCT FROM 'VALKIMIA' THEN 'ADAPTER_NO_VALKIMIA' END,
           CASE WHEN i.status IS DISTINCT FROM 'PENDING' THEN 'IMPORT_NO_PENDING' END,
           CASE WHEN l.valkimia_import_line_id IS NULL THEN 'SIN_LINEA_IMPORT' END,
           CASE WHEN l.external_reference IS NOT NULL OR l.external_line_reference IS NOT NULL THEN 'YA_TIENE_REFERENCIA' END,
           CASE WHEN tl.dispatch_trip_line_id IS NULL THEN 'SIN_LINEA_VIAJE' END,
           CASE WHEN i.dispatch_trip_id IS DISTINCT FROM tl.dispatch_trip_id THEN 'VIAJE_IMPORT_DISTINTO' END,
           CASE WHEN t.dispatch_trip_id IS NULL THEN 'SIN_VIAJE' END,
           CASE WHEN p.dispatch_plan_id IS NULL THEN 'SIN_PLAN' END,
           CASE WHEN s.dispatch_trip_stop_id IS NULL THEN 'SIN_PARADA' END,
           CASE WHEN i.dispatch_trip_stop_id IS NOT NULL AND i.dispatch_trip_stop_id IS DISTINCT FROM tl.dispatch_trip_stop_id THEN 'PARADA_IMPORT_DISTINTA' END,
           CASE WHEN l.sucursal IS DISTINCT FROM s.sucursal THEN 'SUCURSAL_DISTINTA' END,
           CASE WHEN NOT (
               (tl.published_quantity = 0 AND tl.status IN ('RESERVED','PUBLISH_PENDING'))
               OR (tl.published_quantity = tl.planned_quantity AND tl.status = 'PUBLISH_PENDING')
           ) THEN 'CANTIDAD_O_ESTADO_NO_PUBLICABLE' END,
           CASE WHEN p.status NOT IN ('APPROVED','PARTIALLY_PUBLISHED') OR p.status IS NULL THEN 'PLAN_NO_APROBADO' END,
           CASE WHEN t.status NOT IN ('APPROVED','PUBLISH_PENDING') OR t.status IS NULL THEN 'VIAJE_NO_APROBADO' END,
           CASE WHEN l.units_per_package IS NULL OR l.units_per_package <= 0 THEN 'SIN_FACTOR_VALIDO' END
       ]::text[], NULL) AS motivos_exclusion,
       i.adapter_code,
       i.status AS import_status,
       i.dispatch_trip_id AS import_trip_id,
       i.dispatch_trip_stop_id AS import_stop_id,
       l.dispatch_trip_line_id,
       l.imported_quantity,
       l.units_per_package,
       l.external_reference,
       l.external_line_reference,
       tl.dispatch_trip_id AS line_trip_id,
       tl.dispatch_trip_stop_id AS line_stop_id,
       tl.planned_quantity,
       tl.published_quantity,
       tl.uom,
       tl.status AS trip_line_status,
       t.status AS trip_status,
       p.status AS plan_status,
       s.sucursal AS stop_sucursal,
       l.sucursal AS line_sucursal
FROM stock_management.pdd_valkimia_import AS i
LEFT JOIN stock_management.pdd_valkimia_import_line AS l
  ON l.valkimia_import_id = i.valkimia_import_id
LEFT JOIN stock_management.pdd_dispatch_trip_line AS tl
  ON tl.dispatch_trip_line_id = l.dispatch_trip_line_id
LEFT JOIN stock_management.pdd_dispatch_trip AS t
  ON t.dispatch_trip_id = tl.dispatch_trip_id
LEFT JOIN stock_management.pdd_dispatch_plan AS p
  ON p.dispatch_plan_id = t.dispatch_plan_id
LEFT JOIN stock_management.pdd_dispatch_trip_stop AS s
  ON s.dispatch_trip_stop_id = tl.dispatch_trip_stop_id
ORDER BY i.requested_at DESC, i.valkimia_import_id DESC, l.valkimia_import_line_id
LIMIT 50;
