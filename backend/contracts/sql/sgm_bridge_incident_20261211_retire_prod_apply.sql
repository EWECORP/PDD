-- APLICACION del descarte de la planificacion PROD PD-2026-12-10-4647.
-- Ejecutar solo en connexa_platform_ms tras confirmar el ledger DMZ y la disposicion VKM.
-- Antes de aplicar: conciliar data-sync/SGM/VKM con el script del incidente.
-- La unica alta tecnica reconocida por CONNEXA es SGM 10412599 /
-- VKM 167558132; su eliminacion en VKM queda a cargo de Operaciones.
-- Este script no altera SGM, VKM ni el ledger DMZ.

BEGIN;
SET TRANSACTION ISOLATION LEVEL SERIALIZABLE;
SET LOCAL lock_timeout = '5s';
SET LOCAL statement_timeout = '60s';

DO $retire$
DECLARE
    v_import_id bigint;
    v_trip_id bigint;
    v_plan_id bigint;
    v_snapshot uuid;
    v_count bigint;
    v_changed bigint;
    v_reason text := 'Descarte PDD 11/12/2026: publicacion parcial de prueba; 1 alta tecnica SGM/VKM excluida de operacion y destinada a descarte manual en VKM.';
BEGIN
    IF current_database() <> 'connexa_platform_ms' THEN
        RAISE EXCEPTION 'Base incorrecta: %', current_database();
    END IF;
    IF NOT pg_try_advisory_xact_lock(
        741205, hashtext('12eab38c-352b-4432-a29d-6994b816f31b')
    ) THEN
        RAISE EXCEPTION 'Otra corrida del puente usa este viaje';
    END IF;

    SELECT i.valkimia_import_id, t.dispatch_trip_id,
           p.dispatch_plan_id, p.backlog_snapshot_version
      INTO v_import_id, v_trip_id, v_plan_id, v_snapshot
      FROM stock_management.pdd_valkimia_import AS i
      JOIN stock_management.pdd_dispatch_trip AS t
        ON t.dispatch_trip_id = i.dispatch_trip_id
      JOIN stock_management.pdd_dispatch_plan AS p
        ON p.dispatch_plan_id = t.dispatch_plan_id
     WHERE i.valkimia_import_uuid =
           '08c92e48-1ef6-4a49-b9e5-4718ceefc18f'::uuid
       AND t.dispatch_trip_uuid =
           '12eab38c-352b-4432-a29d-6994b816f31b'::uuid
       AND t.trip_code = 'PV-2026-12-11-1216'
       AND p.dispatch_plan_uuid =
           '84319281-e17b-48f9-bcde-d83eeeb0972e'::uuid
       AND p.plan_code = 'PD-2026-12-10-4647'
       AND p.business_date = DATE '2026-12-10'
       AND i.adapter_code = 'VALKIMIA'
       AND i.origin_cd = 41
       AND i.status = 'PENDING'
       AND i.line_count = 208
       AND i.total_imported_quantity = 15457
       AND i.total_prepared_quantity = 0
       AND t.status = 'PUBLISH_PENDING'
       AND p.status = 'PARTIALLY_PUBLISHED'
       AND i.backlog_snapshot_version = p.backlog_snapshot_version
     FOR UPDATE OF i, t, p;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Cabecera del incidente ausente o modificada';
    END IF;

    SELECT count(*) INTO v_count
      FROM stock_management.pdd_valkimia_import
     WHERE origin_cd = 41 AND status IN ('PENDING','ACCEPTED','PARTIAL');
    IF v_count <> 1 THEN
        RAISE EXCEPTION 'Importaciones activas CD41: %, esperado 1', v_count;
    END IF;
    SELECT count(*) INTO v_count
      FROM stock_management.pdd_dispatch_trip
     WHERE dispatch_plan_id = v_plan_id;
    IF v_count <> 1 THEN
        RAISE EXCEPTION 'Viajes del plan: %, esperado 1', v_count;
    END IF;
    SELECT count(*) INTO v_count
      FROM stock_management.pdd_valkimia_import
     WHERE dispatch_trip_id = v_trip_id;
    IF v_count <> 1 THEN
        RAISE EXCEPTION 'Importaciones del viaje: %, esperado 1', v_count;
    END IF;

    PERFORM 1 FROM stock_management.pdd_dispatch_trip_stop
     WHERE dispatch_trip_id = v_trip_id FOR UPDATE;
    SELECT count(*) INTO v_count
      FROM stock_management.pdd_dispatch_trip_stop
     WHERE dispatch_trip_id = v_trip_id
       AND stop_sequence = 1 AND sucursal = 10 AND status = 'PLANNED';
    IF v_count <> 1 OR
       (SELECT count(*) FROM stock_management.pdd_dispatch_trip_stop
         WHERE dispatch_trip_id = v_trip_id) <> 1 THEN
        RAISE EXCEPTION 'Paradas del viaje inesperadas';
    END IF;

    PERFORM 1
      FROM stock_management.pdd_valkimia_import_line AS il
      JOIN stock_management.pdd_dispatch_trip_line AS tl
        ON tl.dispatch_trip_line_id = il.dispatch_trip_line_id
      JOIN stock_management.pdd_current_backlog_line AS b
        ON b.backlog_line_uuid = tl.backlog_line_uuid
     WHERE il.valkimia_import_id = v_import_id
     FOR UPDATE OF il, tl, b;

    SELECT count(*),
           count(DISTINCT tl.backlog_line_uuid)
      INTO v_count, v_changed
      FROM stock_management.pdd_valkimia_import_line AS il
      JOIN stock_management.pdd_dispatch_trip_line AS tl
        ON tl.dispatch_trip_line_id = il.dispatch_trip_line_id
     WHERE il.valkimia_import_id = v_import_id
       AND tl.dispatch_trip_id = v_trip_id;
    IF v_count <> 208 OR v_changed <> 208 OR
       (SELECT count(*) FROM stock_management.pdd_dispatch_trip_line
         WHERE dispatch_trip_id = v_trip_id) <> 208 THEN
        RAISE EXCEPTION 'Cantidad o identidad de lineas inesperada';
    END IF;

    SELECT count(*) INTO v_count
      FROM stock_management.pdd_valkimia_import_line AS il
      JOIN stock_management.pdd_dispatch_trip_line AS tl
        ON tl.dispatch_trip_line_id = il.dispatch_trip_line_id
      JOIN stock_management.pdd_current_backlog_line AS b
        ON b.backlog_line_uuid = tl.backlog_line_uuid
     WHERE il.valkimia_import_id = v_import_id
       AND tl.dispatch_trip_id = v_trip_id
       AND il.status_id = 1
       AND il.imported_quantity = tl.planned_quantity
       AND tl.published_quantity = tl.planned_quantity
       AND il.backlog_line_uuid = tl.backlog_line_uuid
       AND il.accepted_quantity = 0
       AND il.prepared_quantity = 0
       AND il.dispatched_quantity = 0
       AND il.delivered_quantity = 0
       AND il.cancelled_quantity = 0
       AND il.rejected_quantity = 0
       AND tl.accepted_quantity = 0
       AND tl.prepared_quantity = 0
       AND tl.dispatched_quantity = 0
       AND tl.delivered_quantity = 0
       AND tl.cancelled_quantity = 0
       AND tl.rejected_quantity = 0
       AND tl.backlog_snapshot_version = v_snapshot
       AND b.snapshot_version = v_snapshot
       AND b.business_date = DATE '2026-12-10'
       AND b.active_planned_quantity = tl.planned_quantity
       AND b.active_imported_quantity = 0
       AND (
           (il.valkimia_import_line_uuid =
              '92df8399-cd03-4c0a-85b1-8c509167eb96'::uuid
            AND il.codigo_articulo = 43015 AND il.sucursal = 10
            AND il.imported_quantity = 12
            AND il.units_per_package = 6
            AND il.external_reference = '10412599'
            AND il.external_line_reference = '167558132'
            AND tl.status = 'PUBLISHED')
           OR
           (il.valkimia_import_line_uuid <>
              '92df8399-cd03-4c0a-85b1-8c509167eb96'::uuid
            AND il.external_reference IS NULL
            AND il.external_line_reference IS NULL
            AND tl.status = 'PUBLISH_PENDING')
       );
    IF v_count <> 208 THEN
        RAISE EXCEPTION 'Estado de lineas, identidades o reservas: %/208', v_count;
    END IF;

    SELECT count(*) INTO v_count
      FROM stock_management.pdd_valkimia_import_line_status
     WHERE (id = 1 AND name = 'IMPORTED')
        OR (id = 7 AND name = 'CANCELLED');
    IF v_count <> 2 THEN RAISE EXCEPTION 'Catalogo de estados inesperado'; END IF;

    SELECT count(*) INTO v_count
      FROM stock_management.pdd_execution_event
     WHERE valkimia_import_id = v_import_id;
    IF v_count <> 0 THEN RAISE EXCEPTION 'Hay eventos de ejecucion'; END IF;
    SELECT count(*) INTO v_count
      FROM stock_management.pdd_valkimia_batch_event
     WHERE valkimia_import_id = v_import_id;
    IF v_count <> 0 THEN RAISE EXCEPTION 'Hay eventos de lote'; END IF;
    SELECT count(*) INTO v_count
      FROM stock_management.pdd_valkimia_dispatch
     WHERE valkimia_import_id = v_import_id;
    IF v_count <> 0 THEN RAISE EXCEPTION 'Hay despachos'; END IF;
    SELECT count(*) INTO v_count
      FROM stock_management.pdd_dispatch_line_allocation AS a
      JOIN stock_management.pdd_dispatch_trip_line AS tl
        ON tl.dispatch_trip_line_id = a.dispatch_trip_line_id
     WHERE tl.dispatch_trip_id = v_trip_id;
    IF v_count <> 0 THEN RAISE EXCEPTION 'Hay asignaciones de fuente'; END IF;

    PERFORM 1 FROM stock_management.pdd_integration_message
     WHERE payload_reference =
           'pdd_valkimia_import:08c92e48-1ef6-4a49-b9e5-4718ceefc18f'
     FOR UPDATE;
    SELECT count(*) INTO v_count
      FROM stock_management.pdd_integration_message
     WHERE payload_reference =
           'pdd_valkimia_import:08c92e48-1ef6-4a49-b9e5-4718ceefc18f'
       AND interface_code = 'VALKIMIA_LEGACY'
       AND direction = 'OUTBOUND'
       AND message_type = 'VALKIMIA_IMPORT_REQUESTED'
       AND status = 'PENDING'
       AND attempt_count = 0
       AND processed_at IS NULL;
    IF v_count <> 1 OR
       (SELECT count(*) FROM stock_management.pdd_integration_message
         WHERE payload_reference =
           'pdd_valkimia_import:08c92e48-1ef6-4a49-b9e5-4718ceefc18f') <> 1 THEN
        RAISE EXCEPTION 'Outbox inesperado';
    END IF;

    UPDATE stock_management.pdd_valkimia_import_line
       SET status_id = 7, cancelled_quantity = imported_quantity,
           last_updated_at = clock_timestamp(), row_version = row_version + 1
     WHERE valkimia_import_id = v_import_id AND status_id = 1;
    GET DIAGNOSTICS v_changed = ROW_COUNT;
    IF v_changed <> 208 THEN RAISE EXCEPTION 'Import lines: %/208', v_changed; END IF;

    UPDATE stock_management.pdd_dispatch_trip_line
       SET status = 'CANCELLED', cancelled_quantity = planned_quantity,
           updated_at = clock_timestamp(), row_version = row_version + 1
     WHERE dispatch_trip_id = v_trip_id
       AND status IN ('PUBLISH_PENDING','PUBLISHED');
    GET DIAGNOSTICS v_changed = ROW_COUNT;
    IF v_changed <> 208 THEN RAISE EXCEPTION 'Trip lines: %/208', v_changed; END IF;

    UPDATE stock_management.pdd_current_backlog_line AS b
       SET active_planned_quantity = 0, row_version = b.row_version + 1
      FROM stock_management.pdd_dispatch_trip_line AS tl
     WHERE tl.dispatch_trip_id = v_trip_id
       AND tl.backlog_line_uuid = b.backlog_line_uuid
       AND b.active_planned_quantity = tl.planned_quantity;
    GET DIAGNOSTICS v_changed = ROW_COUNT;
    IF v_changed <> 208 THEN RAISE EXCEPTION 'Reservas: %/208', v_changed; END IF;

    UPDATE stock_management.pdd_dispatch_trip_stop
       SET status = 'CANCELLED', updated_at = clock_timestamp(),
           row_version = row_version + 1
     WHERE dispatch_trip_id = v_trip_id AND status = 'PLANNED';
    GET DIAGNOSTICS v_changed = ROW_COUNT;
    IF v_changed <> 1 THEN RAISE EXCEPTION 'Paradas: %/1', v_changed; END IF;

    UPDATE stock_management.pdd_dispatch_trip
       SET status = 'CANCELLED', updated_at = clock_timestamp(),
           row_version = row_version + 1
     WHERE dispatch_trip_id = v_trip_id AND status = 'PUBLISH_PENDING';
    GET DIAGNOSTICS v_changed = ROW_COUNT;
    IF v_changed <> 1 THEN RAISE EXCEPTION 'Viajes: %/1', v_changed; END IF;

    UPDATE stock_management.pdd_dispatch_plan
       SET status = 'CANCELLED', cancelled_by = 'OPERACIONES_PDD',
           cancelled_at = clock_timestamp(), cancellation_reason = v_reason,
           updated_at = clock_timestamp(), row_version = row_version + 1
     WHERE dispatch_plan_id = v_plan_id
       AND status = 'PARTIALLY_PUBLISHED';
    GET DIAGNOSTICS v_changed = ROW_COUNT;
    IF v_changed <> 1 THEN RAISE EXCEPTION 'Planes: %/1', v_changed; END IF;

    UPDATE stock_management.pdd_valkimia_import
       SET status = 'CANCELLED',
           detail = coalesce(detail, '{}'::jsonb) || jsonb_build_object(
               'incident_20261211', jsonb_build_object(
                   'reason', v_reason,
                   'sgm_id', 10412599,
                   'vk_ini_id', 167558132,
                   'external_disposition', 'MANUAL_CLEANUP_TO_VERIFY',
                   'recorded_at', clock_timestamp()))
     WHERE valkimia_import_id = v_import_id AND status = 'PENDING';
    GET DIAGNOSTICS v_changed = ROW_COUNT;
    IF v_changed <> 1 THEN RAISE EXCEPTION 'Importaciones: %/1', v_changed; END IF;

    UPDATE stock_management.pdd_integration_message
       SET status = 'DEAD_LETTER', next_attempt_at = NULL,
           processed_at = clock_timestamp(), error_detail = v_reason
     WHERE payload_reference =
           'pdd_valkimia_import:08c92e48-1ef6-4a49-b9e5-4718ceefc18f'
       AND status = 'PENDING' AND attempt_count = 0;
    GET DIAGNOSTICS v_changed = ROW_COUNT;
    IF v_changed <> 1 THEN RAISE EXCEPTION 'Outbox: %/1', v_changed; END IF;

    INSERT INTO stock_management.pdd_business_event_log
        (entity_type, entity_id, event_type, actor_type, actor_id,
         reason, before_state, after_state, metadata)
    VALUES (
        'pdd_valkimia_import',
        '08c92e48-1ef6-4a49-b9e5-4718ceefc18f',
        'INCIDENT_RETIRED', 'USER', 'OPERACIONES_PDD', v_reason,
        jsonb_build_object('import','PENDING',
                           'trip','PUBLISH_PENDING',
                           'plan','PARTIALLY_PUBLISHED',
                           'active_planned_quantity',15457),
        jsonb_build_object('import','CANCELLED',
                           'trip','CANCELLED',
                           'plan','CANCELLED',
                           'active_planned_quantity',0),
        jsonb_build_object('external_cleanup','MANUAL_CLEANUP_TO_VERIFY',
                           'sgm_id',10412599,'vk_ini_id',167558132));

    SELECT count(*) INTO v_count
      FROM stock_management.pdd_valkimia_import
     WHERE origin_cd = 41 AND status IN ('PENDING','ACCEPTED','PARTIAL');
    IF v_count <> 0 THEN
        RAISE EXCEPTION 'Siguen % importaciones activas CD41', v_count;
    END IF;
    RAISE NOTICE 'SIMULACION_OK: 208 lineas, 15457 unidades liberadas, plan/viaje/importacion/outbox cerrados';
END;
$retire$;

SELECT i.status AS import_status, t.status AS trip_status,
       p.status AS plan_status, m.status AS outbox_status,
       count(il.valkimia_import_line_id) AS import_lines,
       count(*) FILTER (WHERE il.status_id = 7) AS cancelled_import_lines,
       count(*) FILTER (WHERE tl.status = 'CANCELLED') AS cancelled_trip_lines,
       sum(il.cancelled_quantity) AS cancelled_quantity,
       sum(b.active_planned_quantity) AS active_planned_quantity,
       (SELECT count(*) FROM stock_management.pdd_valkimia_import AS active
         WHERE active.origin_cd = 41
           AND active.status IN ('PENDING','ACCEPTED','PARTIAL')) AS active_imports_cd41
FROM stock_management.pdd_valkimia_import AS i
JOIN stock_management.pdd_dispatch_trip AS t
  ON t.dispatch_trip_id = i.dispatch_trip_id
JOIN stock_management.pdd_dispatch_plan AS p
  ON p.dispatch_plan_id = t.dispatch_plan_id
JOIN stock_management.pdd_valkimia_import_line AS il
  ON il.valkimia_import_id = i.valkimia_import_id
JOIN stock_management.pdd_dispatch_trip_line AS tl
  ON tl.dispatch_trip_line_id = il.dispatch_trip_line_id
JOIN stock_management.pdd_current_backlog_line AS b
  ON b.backlog_line_uuid = tl.backlog_line_uuid
JOIN stock_management.pdd_integration_message AS m
  ON m.payload_reference =
     'pdd_valkimia_import:08c92e48-1ef6-4a49-b9e5-4718ceefc18f'
WHERE i.valkimia_import_uuid =
      '08c92e48-1ef6-4a49-b9e5-4718ceefc18f'::uuid
GROUP BY i.status, t.status, p.status, m.status;

COMMIT;
