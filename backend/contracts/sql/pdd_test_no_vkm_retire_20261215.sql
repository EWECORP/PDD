-- Cierre excepcional del plan TEST PD-2026-12-10-6114 sin VKM TEST.
-- La verificacion previa en data-sync devolvio cero filas en PDD_BRIDGE_LINE
-- para esta importacion. No ejecutar si aparece cualquier evidencia remota.
-- Para simular, reemplazar el COMMIT final por ROLLBACK.
BEGIN;
SET TRANSACTION ISOLATION LEVEL SERIALIZABLE;
SET LOCAL lock_timeout = '5s';
SET LOCAL statement_timeout = '90s';

DO $retire$
DECLARE
    v_import_id bigint;
    v_trip_id bigint;
    v_plan_id bigint;
    v_count bigint;
    v_valid bigint;
    v_changed bigint;
    v_total numeric;
    v_reason text := 'TEST sin VKM: cierre controlado de importacion no enviada; ledger DMZ vacio, outbox sin intentos e IDs externos ausentes. Libera reserva para continuar el calculo diario.';
BEGIN
    IF current_database() <> 'connexa_platform_test' THEN
        RAISE EXCEPTION 'Base incorrecta: %', current_database();
    END IF;
    IF NOT pg_try_advisory_xact_lock(
        741205, hashtext('b2f720eb-060c-469f-bede-37dd23846267')
    ) THEN
        RAISE EXCEPTION 'Otra corrida del puente usa este viaje';
    END IF;

    SELECT i.valkimia_import_id, t.dispatch_trip_id, p.dispatch_plan_id
      INTO v_import_id, v_trip_id, v_plan_id
      FROM stock_management.pdd_valkimia_import i
      JOIN stock_management.pdd_dispatch_trip t
        ON t.dispatch_trip_id = i.dispatch_trip_id
      JOIN stock_management.pdd_dispatch_plan p
        ON p.dispatch_plan_id = t.dispatch_plan_id
     WHERE i.valkimia_import_uuid =
           'b3a082bd-5fa0-463c-840e-bf62490777f1'::uuid
       AND t.dispatch_trip_uuid =
           'b2f720eb-060c-469f-bede-37dd23846267'::uuid
       AND t.trip_code = 'PV-2026-12-11-6218'
       AND p.dispatch_plan_uuid =
           'a5c81cbe-19ce-432f-b798-7eafe962b94d'::uuid
       AND p.plan_code = 'PD-2026-12-10-6114'
       AND p.business_date = DATE '2026-12-10'
       AND i.adapter_code = 'VALKIMIA'
       AND i.origin_cd = 41
       AND i.status = 'PENDING'
       AND i.line_count = 169
       AND i.total_imported_quantity = 5662
       AND i.total_prepared_quantity = 0
       AND i.imported_at IS NULL
       AND t.status = 'PUBLISH_PENDING'
       AND p.status = 'APPROVED'
       AND i.backlog_snapshot_version = p.backlog_snapshot_version
     FOR UPDATE OF i, t, p;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Cabecera modificada o inesperada';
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
       AND stop_sequence = 1 AND sucursal = 38 AND status = 'PLANNED';
    IF v_count <> 1 OR
       (SELECT count(*) FROM stock_management.pdd_dispatch_trip_stop
         WHERE dispatch_trip_id = v_trip_id) <> 1 THEN
        RAISE EXCEPTION 'Paradas inesperadas';
    END IF;

    PERFORM 1
      FROM stock_management.pdd_valkimia_import_line il
      JOIN stock_management.pdd_dispatch_trip_line tl
        ON tl.dispatch_trip_line_id = il.dispatch_trip_line_id
      JOIN stock_management.pdd_current_backlog_line b
        ON b.backlog_line_uuid = tl.backlog_line_uuid
     WHERE il.valkimia_import_id = v_import_id
     FOR UPDATE OF il, tl, b;

    SELECT count(*), count(DISTINCT tl.backlog_line_uuid),
           count(*) FILTER (WHERE
               il.status_id = 1
               AND il.external_reference IS NULL
               AND il.external_line_reference IS NULL
               AND il.imported_quantity = tl.planned_quantity
               AND il.backlog_line_uuid = tl.backlog_line_uuid
               AND tl.published_quantity = tl.planned_quantity
               AND tl.status = 'PUBLISH_PENDING'
               AND tl.sucursal = 38 AND il.sucursal = 38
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
               AND b.snapshot_version = tl.backlog_snapshot_version
               AND b.active_planned_quantity = tl.planned_quantity
               AND b.active_imported_quantity = 0),
           sum(il.imported_quantity)
      INTO v_count, v_valid, v_changed, v_total
      FROM stock_management.pdd_valkimia_import_line il
      JOIN stock_management.pdd_dispatch_trip_line tl
        ON tl.dispatch_trip_line_id = il.dispatch_trip_line_id
      JOIN stock_management.pdd_current_backlog_line b
        ON b.backlog_line_uuid = tl.backlog_line_uuid
     WHERE il.valkimia_import_id = v_import_id
       AND tl.dispatch_trip_id = v_trip_id;
    IF v_count <> 169 OR v_valid <> 169 OR v_changed <> 169
       OR v_total <> 5662 OR
       (SELECT count(*) FROM stock_management.pdd_dispatch_trip_line
         WHERE dispatch_trip_id = v_trip_id) <> 169 THEN
        RAISE EXCEPTION 'Lineas/reservas inesperadas: %, %, %, %',
            v_count, v_valid, v_changed, v_total;
    END IF;

    SELECT count(*) INTO v_count
      FROM stock_management.pdd_valkimia_import_line_status
     WHERE (id = 1 AND name = 'IMPORTED')
        OR (id = 7 AND name = 'CANCELLED');
    IF v_count <> 2 THEN
        RAISE EXCEPTION 'Catalogo de estados inesperado';
    END IF;
    IF (SELECT count(*) FROM stock_management.pdd_execution_event
         WHERE valkimia_import_id = v_import_id) <> 0 OR
       (SELECT count(*) FROM stock_management.pdd_valkimia_batch_event
         WHERE valkimia_import_id = v_import_id) <> 0 OR
       (SELECT count(*) FROM stock_management.pdd_valkimia_dispatch
         WHERE valkimia_import_id = v_import_id) <> 0 OR
       (SELECT count(*) FROM stock_management.pdd_dispatch_line_allocation a
         JOIN stock_management.pdd_dispatch_trip_line tl
           ON tl.dispatch_trip_line_id = a.dispatch_trip_line_id
        WHERE tl.dispatch_trip_id = v_trip_id) <> 0 THEN
        RAISE EXCEPTION 'Existen eventos, despachos o asignaciones';
    END IF;

    PERFORM 1 FROM stock_management.pdd_integration_message
     WHERE payload_reference =
           'pdd_valkimia_import:b3a082bd-5fa0-463c-840e-bf62490777f1'
     FOR UPDATE;
    SELECT count(*) INTO v_count
      FROM stock_management.pdd_integration_message
     WHERE payload_reference =
           'pdd_valkimia_import:b3a082bd-5fa0-463c-840e-bf62490777f1'
       AND interface_code = 'VALKIMIA_LEGACY'
       AND direction = 'OUTBOUND'
       AND message_type = 'VALKIMIA_IMPORT_REQUESTED'
       AND status = 'PENDING' AND attempt_count = 0
       AND processed_at IS NULL;
    IF v_count <> 1 OR
       (SELECT count(*) FROM stock_management.pdd_integration_message
         WHERE payload_reference =
           'pdd_valkimia_import:b3a082bd-5fa0-463c-840e-bf62490777f1') <> 1 THEN
        RAISE EXCEPTION 'Outbox modificado o inesperado';
    END IF;

    UPDATE stock_management.pdd_valkimia_import_line
       SET status_id = 7, cancelled_quantity = imported_quantity,
           last_updated_at = clock_timestamp(), row_version = row_version + 1
     WHERE valkimia_import_id = v_import_id AND status_id = 1;
    GET DIAGNOSTICS v_changed = ROW_COUNT;
    IF v_changed <> 169 THEN RAISE EXCEPTION 'Import lines: %/169', v_changed; END IF;

    UPDATE stock_management.pdd_dispatch_trip_line
       SET status = 'CANCELLED', cancelled_quantity = planned_quantity,
           updated_at = clock_timestamp(), row_version = row_version + 1
     WHERE dispatch_trip_id = v_trip_id AND status = 'PUBLISH_PENDING';
    GET DIAGNOSTICS v_changed = ROW_COUNT;
    IF v_changed <> 169 THEN RAISE EXCEPTION 'Trip lines: %/169', v_changed; END IF;

    UPDATE stock_management.pdd_current_backlog_line b
       SET active_planned_quantity = 0, row_version = b.row_version + 1
      FROM stock_management.pdd_dispatch_trip_line tl
     WHERE tl.dispatch_trip_id = v_trip_id
       AND tl.backlog_line_uuid = b.backlog_line_uuid
       AND b.active_planned_quantity = tl.planned_quantity;
    GET DIAGNOSTICS v_changed = ROW_COUNT;
    IF v_changed <> 169 THEN RAISE EXCEPTION 'Reservas: %/169', v_changed; END IF;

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
       SET status = 'CANCELLED', cancelled_by = 'OPERACIONES_PDD_TEST',
           cancelled_at = clock_timestamp(), cancellation_reason = v_reason,
           updated_at = clock_timestamp(), row_version = row_version + 1
     WHERE dispatch_plan_id = v_plan_id AND status = 'APPROVED';
    GET DIAGNOSTICS v_changed = ROW_COUNT;
    IF v_changed <> 1 THEN RAISE EXCEPTION 'Planes: %/1', v_changed; END IF;

    UPDATE stock_management.pdd_valkimia_import
       SET status = 'CANCELLED',
           detail = coalesce(detail, '{}'::jsonb) || jsonb_build_object(
               'test_no_vkm_20261215', jsonb_build_object(
                   'reason', v_reason,
                   'remote_ledger', 'EMPTY_AT_PREFLIGHT',
                   'recorded_at', clock_timestamp()))
     WHERE valkimia_import_id = v_import_id AND status = 'PENDING';
    GET DIAGNOSTICS v_changed = ROW_COUNT;
    IF v_changed <> 1 THEN RAISE EXCEPTION 'Importaciones: %/1', v_changed; END IF;

    UPDATE stock_management.pdd_integration_message
       SET status = 'DEAD_LETTER', next_attempt_at = NULL,
           processed_at = clock_timestamp(), error_detail = v_reason
     WHERE payload_reference =
           'pdd_valkimia_import:b3a082bd-5fa0-463c-840e-bf62490777f1'
       AND status = 'PENDING' AND attempt_count = 0;
    GET DIAGNOSTICS v_changed = ROW_COUNT;
    IF v_changed <> 1 THEN RAISE EXCEPTION 'Outbox: %/1', v_changed; END IF;

    INSERT INTO stock_management.pdd_business_event_log
        (entity_type, entity_id, event_type, actor_type, actor_id,
         reason, before_state, after_state, metadata)
    VALUES (
        'pdd_valkimia_import',
        'b3a082bd-5fa0-463c-840e-bf62490777f1',
        'TEST_NO_VKM_RETIRED', 'USER', 'OPERACIONES_PDD_TEST', v_reason,
        jsonb_build_object('import','PENDING','trip','PUBLISH_PENDING',
                           'plan','APPROVED','active_planned_quantity',5662),
        jsonb_build_object('import','CANCELLED','trip','CANCELLED',
                           'plan','CANCELLED','active_planned_quantity',0),
        jsonb_build_object('remote_ledger','EMPTY_AT_PREFLIGHT',
                           'line_count',169,'released_quantity',5662));

    SELECT count(*) INTO v_count
      FROM stock_management.pdd_valkimia_import
     WHERE origin_cd = 41 AND status IN ('PENDING','ACCEPTED','PARTIAL');
    IF v_count <> 0 THEN
        RAISE EXCEPTION 'Siguen % importaciones activas CD41', v_count;
    END IF;
    RAISE NOTICE 'CIERRE_OK: 169 lineas, 5662 unidades liberadas, plan/viaje/importacion/outbox cerrados';
END;
$retire$;

SELECT i.status AS import_status, t.status AS trip_status,
       p.status AS plan_status, m.status AS outbox_status,
       count(il.valkimia_import_line_id) AS import_lines,
       count(*) FILTER (WHERE il.status_id = 7) AS cancelled_import_lines,
       count(*) FILTER (WHERE tl.status = 'CANCELLED') AS cancelled_trip_lines,
       sum(il.cancelled_quantity) AS cancelled_quantity,
       sum(b.active_planned_quantity) AS active_planned_quantity,
       (SELECT count(*) FROM stock_management.pdd_valkimia_import active
         WHERE active.origin_cd = 41
           AND active.status IN ('PENDING','ACCEPTED','PARTIAL')) AS active_imports_cd41
FROM stock_management.pdd_valkimia_import i
JOIN stock_management.pdd_dispatch_trip t
  ON t.dispatch_trip_id = i.dispatch_trip_id
JOIN stock_management.pdd_dispatch_plan p
  ON p.dispatch_plan_id = t.dispatch_plan_id
JOIN stock_management.pdd_valkimia_import_line il
  ON il.valkimia_import_id = i.valkimia_import_id
JOIN stock_management.pdd_dispatch_trip_line tl
  ON tl.dispatch_trip_line_id = il.dispatch_trip_line_id
JOIN stock_management.pdd_current_backlog_line b
  ON b.backlog_line_uuid = tl.backlog_line_uuid
JOIN stock_management.pdd_integration_message m
  ON m.payload_reference =
     'pdd_valkimia_import:b3a082bd-5fa0-463c-840e-bf62490777f1'
WHERE i.valkimia_import_uuid =
      'b3a082bd-5fa0-463c-840e-bf62490777f1'::uuid
GROUP BY i.status, t.status, p.status, m.status;

COMMIT;
