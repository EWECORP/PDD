-- Ejecutar en connexa_platform_ms. Solo lectura; no cancela ninguna fila.
-- Estado necesario para preparar el retiro del canary PROD 07/12/2026.

WITH target AS (
    SELECT i.valkimia_import_id, i.valkimia_import_uuid,
           i.status AS import_status, i.line_count,
           i.total_imported_quantity, i.total_prepared_quantity,
           t.dispatch_trip_id, t.dispatch_trip_uuid,
           t.status AS trip_status,
           p.dispatch_plan_id, p.plan_code, p.status AS plan_status
    FROM stock_management.pdd_valkimia_import AS i
    JOIN stock_management.pdd_dispatch_trip AS t
      ON t.dispatch_trip_id = i.dispatch_trip_id
    JOIN stock_management.pdd_dispatch_plan AS p
      ON p.dispatch_plan_id = t.dispatch_plan_id
    WHERE i.valkimia_import_uuid =
          'dc0dd5ef-0973-495f-bdbf-5f1eb837758a'::uuid
      AND t.dispatch_trip_uuid =
          '43e152b2-728f-436b-ac7d-9b13f27be27c'::uuid
),
active_imports AS (
    SELECT count(*) AS active_count
    FROM stock_management.pdd_valkimia_import
    WHERE origin_cd = 41
      AND status IN ('PENDING', 'ACCEPTED', 'PARTIAL')
)
SELECT current_database() AS database_name,
       target.valkimia_import_uuid, target.import_status,
       target.line_count, target.total_imported_quantity,
       target.total_prepared_quantity,
       target.dispatch_trip_uuid, target.trip_status,
       target.plan_code, target.plan_status,
       active_imports.active_count AS active_imports_cd41,
       outbox.message_count, outbox.message_statuses,
       outbox.max_attempt_count, outbox.processed_count,
       stops.stop_count, stops.stop_statuses,
       (SELECT count(*) FROM stock_management.pdd_dispatch_trip AS x
        WHERE x.dispatch_plan_id = target.dispatch_plan_id) AS plan_trip_count,
       (SELECT count(*) FROM stock_management.pdd_valkimia_import AS x
        WHERE x.dispatch_trip_id = target.dispatch_trip_id) AS trip_import_count,
       events.execution_events, events.batch_events,
       events.dispatch_rows,
       il.valkimia_import_line_uuid, il.external_reference AS u_id_sincro,
       il.external_line_reference AS ini_id,
       il.status_id AS import_line_status_id,
       ils.name AS import_line_status,
       il.imported_quantity, il.accepted_quantity AS import_accepted,
       il.prepared_quantity AS import_prepared,
       il.dispatched_quantity AS import_dispatched,
       il.delivered_quantity AS import_delivered,
       il.cancelled_quantity AS import_cancelled,
       il.rejected_quantity AS import_rejected,
       tl.dispatch_trip_line_uuid, tl.codigo_articulo, tl.sucursal,
       tl.status AS trip_line_status,
       tl.planned_quantity, tl.published_quantity,
       tl.accepted_quantity AS trip_accepted,
       tl.prepared_quantity AS trip_prepared,
       tl.dispatched_quantity AS trip_dispatched,
       tl.delivered_quantity AS trip_delivered,
       tl.cancelled_quantity AS trip_cancelled,
       tl.rejected_quantity AS trip_rejected,
       alloc.allocation_count, alloc.planned_allocated,
       alloc.prepared_allocated, alloc.dispatched_allocated,
       alloc.cancelled_allocated,
       b.active_planned_quantity AS current_active_planned,
       b.active_imported_quantity AS current_active_imported,
       b.available_to_plan_quantity AS current_available_to_plan
FROM target
CROSS JOIN active_imports
JOIN stock_management.pdd_valkimia_import_line AS il
  ON il.valkimia_import_id = target.valkimia_import_id
JOIN stock_management.pdd_dispatch_trip_line AS tl
  ON tl.dispatch_trip_line_id = il.dispatch_trip_line_id
LEFT JOIN stock_management.pdd_valkimia_import_line_status AS ils
  ON ils.id = il.status_id
LEFT JOIN stock_management.pdd_current_backlog_line AS b
  ON b.backlog_line_uuid = tl.backlog_line_uuid
LEFT JOIN LATERAL (
    SELECT count(*) AS allocation_count,
           coalesce(sum(a.planned_allocated_quantity), 0) AS planned_allocated,
           coalesce(sum(a.prepared_allocated_quantity), 0) AS prepared_allocated,
           coalesce(sum(a.dispatched_allocated_quantity), 0) AS dispatched_allocated,
           coalesce(sum(a.cancelled_allocated_quantity), 0) AS cancelled_allocated
    FROM stock_management.pdd_dispatch_line_allocation AS a
    WHERE a.dispatch_trip_line_id = tl.dispatch_trip_line_id
) AS alloc ON true
LEFT JOIN LATERAL (
    SELECT count(*) AS message_count,
           string_agg(m.status, ',' ORDER BY m.integration_message_id)
               AS message_statuses,
           max(m.attempt_count) AS max_attempt_count,
           count(*) FILTER (WHERE m.processed_at IS NOT NULL)
               AS processed_count
    FROM stock_management.pdd_integration_message AS m
    WHERE m.payload_reference =
          'pdd_valkimia_import:dc0dd5ef-0973-495f-bdbf-5f1eb837758a'
) AS outbox ON true
LEFT JOIN LATERAL (
    SELECT count(*) AS stop_count,
           string_agg(s.status, ',' ORDER BY s.stop_sequence)
               AS stop_statuses
    FROM stock_management.pdd_dispatch_trip_stop AS s
    WHERE s.dispatch_trip_id = target.dispatch_trip_id
) AS stops ON true
LEFT JOIN LATERAL (
    SELECT (SELECT count(*) FROM stock_management.pdd_execution_event AS e
            WHERE e.valkimia_import_id = target.valkimia_import_id)
               AS execution_events,
           (SELECT count(*) FROM stock_management.pdd_valkimia_batch_event AS e
            WHERE e.valkimia_import_id = target.valkimia_import_id)
               AS batch_events,
           (SELECT count(*) FROM stock_management.pdd_valkimia_dispatch AS d
            WHERE d.valkimia_import_id = target.valkimia_import_id)
               AS dispatch_rows
) AS events ON true
WHERE current_database() = 'connexa_platform_ms'
ORDER BY tl.codigo_articulo, il.valkimia_import_line_id;
