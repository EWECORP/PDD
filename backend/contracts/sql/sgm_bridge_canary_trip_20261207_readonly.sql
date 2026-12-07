-- Canary PDD PROD del 07/12/2026. Ejecutar solo en connexa_platform_ms.
-- Una sola consulta de solo lectura para copiar una unica grilla de resultados.
-- Operaciones aprobo usar la foto del 06/12; la comparacion con la foto
-- vigente es informativa y no bloquea por si sola este canary.

WITH current_snapshot AS (
    SELECT min(b.business_date) AS business_date,
           count(DISTINCT b.snapshot_version) AS snapshot_count,
           min(b.snapshot_version::text) AS snapshot_version
    FROM stock_management.pdd_current_backlog_line AS b
),
active_imports AS (
    SELECT count(*) AS active_import_count,
           count(*) FILTER (WHERE status = 'PENDING') AS pending_import_count
    FROM stock_management.pdd_valkimia_import
    WHERE origin_cd = 41
      AND status IN ('PENDING', 'ACCEPTED', 'PARTIAL')
),
trip AS (
    SELECT t.dispatch_trip_id, t.dispatch_trip_uuid, t.trip_code,
           t.status AS trip_status,
           p.plan_code, p.business_date AS plan_business_date,
           p.backlog_snapshot_version AS plan_snapshot_version,
           p.status AS plan_status
    FROM stock_management.pdd_dispatch_trip AS t
    JOIN stock_management.pdd_dispatch_plan AS p
      ON p.dispatch_plan_id = t.dispatch_plan_id
    WHERE t.dispatch_trip_uuid = '43e152b2-728f-436b-ac7d-9b13f27be27c'::uuid
)
SELECT current_database() AS database_name,
       trip.plan_code, trip.plan_business_date,
       trip.plan_snapshot_version, trip.plan_status,
       trip.trip_code, trip.dispatch_trip_uuid, trip.trip_status,
       current_snapshot.business_date AS current_backlog_business_date,
       current_snapshot.snapshot_version AS current_backlog_snapshot_version,
       (trip.plan_snapshot_version::text = current_snapshot.snapshot_version
        AND current_snapshot.snapshot_count = 1) AS plan_uses_current_snapshot,
       active_imports.active_import_count,
       active_imports.pending_import_count,
       count(*) OVER () AS trip_line_rows,
       tl.dispatch_trip_line_uuid, tl.codigo_articulo, tl.sucursal,
       s.sucursal AS stop_sucursal, tl.c_proveedor_primario,
       tl.uom, tl.status AS trip_line_status,
       tl.planned_quantity, tl.published_quantity,
       tl.backlog_snapshot_version AS line_snapshot_version,
       i.valkimia_import_uuid, i.status AS import_status,
       il.valkimia_import_line_uuid, il.imported_quantity,
       il.units_per_package AS q_factor,
       il.imported_quantity / NULLIF(il.units_per_package, 0) AS q_bultos,
       il.external_reference AS u_id_sincro,
       il.external_line_reference AS ini_id
FROM trip
CROSS JOIN current_snapshot
CROSS JOIN active_imports
JOIN stock_management.pdd_dispatch_trip_line AS tl
  ON tl.dispatch_trip_id = trip.dispatch_trip_id
LEFT JOIN stock_management.pdd_dispatch_trip_stop AS s
  ON s.dispatch_trip_stop_id = tl.dispatch_trip_stop_id
LEFT JOIN stock_management.pdd_valkimia_import_line AS il
  ON il.dispatch_trip_line_id = tl.dispatch_trip_line_id
LEFT JOIN stock_management.pdd_valkimia_import AS i
  ON i.valkimia_import_id = il.valkimia_import_id
ORDER BY tl.codigo_articulo, tl.dispatch_trip_line_id;
