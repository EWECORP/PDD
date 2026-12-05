-- Piloto CONNEXA PROD -> SGM PROD. Ejecutar en connexa_platform_ms.
-- Solo lectura. La segunda consulta refleja el filtro SQL del puente r5;
-- la vista previa aplica despues validaciones adicionales por linea.

SELECT current_database() AS source_database,
       (SELECT count(*) FROM stock_management.pdd_dispatch_plan) AS planes,
       (SELECT count(*) FROM stock_management.pdd_dispatch_trip) AS viajes,
       (SELECT count(*) FROM stock_management.pdd_valkimia_import) AS importaciones,
       (SELECT count(*) FROM stock_management.pdd_valkimia_import AS i
        WHERE i.adapter_code = 'VALKIMIA' AND i.status = 'PENDING')
           AS importaciones_valkimia_pendientes;

SELECT t.dispatch_trip_uuid AS trip_uuid,
       l.valkimia_import_line_uuid AS line_uuid,
       i.valkimia_import_uuid AS import_uuid,
       i.requested_at,
       tl.c_proveedor_primario AS proveedor_sgm,
       l.codigo_articulo,
       l.sucursal,
       l.imported_quantity,
       l.units_per_package,
       tl.uom,
       tl.planned_quantity,
       tl.published_quantity,
       p.status AS plan_status,
       t.status AS trip_status,
       tl.status AS trip_line_status
FROM stock_management.pdd_valkimia_import_line AS l
JOIN stock_management.pdd_valkimia_import AS i
  ON i.valkimia_import_id = l.valkimia_import_id
JOIN stock_management.pdd_dispatch_trip_line AS tl
  ON tl.dispatch_trip_line_id = l.dispatch_trip_line_id
JOIN stock_management.pdd_dispatch_trip AS t
  ON t.dispatch_trip_id = tl.dispatch_trip_id
 AND t.dispatch_trip_id = i.dispatch_trip_id
JOIN stock_management.pdd_dispatch_plan AS p
  ON p.dispatch_plan_id = t.dispatch_plan_id
JOIN stock_management.pdd_dispatch_trip_stop AS s
  ON s.dispatch_trip_stop_id = tl.dispatch_trip_stop_id
 AND (i.dispatch_trip_stop_id IS NULL
      OR i.dispatch_trip_stop_id = s.dispatch_trip_stop_id)
WHERE current_database() = 'connexa_platform_ms'
  AND i.adapter_code = 'VALKIMIA'
  AND i.status = 'PENDING'
  AND l.external_reference IS NULL
  AND l.external_line_reference IS NULL
  AND ((tl.published_quantity = 0
        AND tl.status IN ('RESERVED', 'PUBLISH_PENDING'))
       OR (tl.published_quantity = tl.planned_quantity
           AND tl.status = 'PUBLISH_PENDING'))
  AND p.status IN ('APPROVED', 'PARTIALLY_PUBLISHED')
  AND t.status IN ('APPROVED', 'PUBLISH_PENDING')
  AND tl.c_proveedor_primario IN (619, 33716, 14338, 35060, 7668)
ORDER BY i.requested_at, i.valkimia_import_id, l.valkimia_import_line_id
LIMIT 20;
