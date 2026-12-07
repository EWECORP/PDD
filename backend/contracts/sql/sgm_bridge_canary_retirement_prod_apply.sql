-- Canary PROD 07/12/2026. Ejecutar en connexa_platform_ms.
-- APLICACION: el COMMIT final persiste todos los cambios. Ejecutar solo tras simulacion OK.
-- Requiere evidencia externa previa: INIId 167286114/115/116 en ETR,
-- remitido 0 y confirmacion VKM de cierre sin preparacion fisica.
-- No modifica data-sync, SGM, Valkimia ni el ledger del puente.

BEGIN;
SET TRANSACTION ISOLATION LEVEL SERIALIZABLE;
SET LOCAL lock_timeout = '5s';
SET LOCAL statement_timeout = '60s';

DO $retire_canary$
DECLARE
    v_import_id bigint;
    v_trip_id bigint;
    v_plan_id bigint;
    v_snapshot uuid;
    v_count bigint;
    v_changed bigint;
    v_reason text := 'Retiro canary PDD 07/12/2026: tres IntNecIN anuladas en VKM (ETR), sin preparacion fisica ni remito; conciliacion operatoria confirmada.';
BEGIN
    IF current_database() <> 'connexa_platform_ms' THEN
        RAISE EXCEPTION 'Base incorrecta: %', current_database();
    END IF;

    SELECT i.valkimia_import_id, t.dispatch_trip_id, p.dispatch_plan_id,
           p.backlog_snapshot_version
      INTO v_import_id, v_trip_id, v_plan_id, v_snapshot
      FROM stock_management.pdd_valkimia_import AS i
      JOIN stock_management.pdd_dispatch_trip AS t
        ON t.dispatch_trip_id = i.dispatch_trip_id
      JOIN stock_management.pdd_dispatch_plan AS p
        ON p.dispatch_plan_id = t.dispatch_plan_id
     WHERE i.valkimia_import_uuid = 'dc0dd5ef-0973-495f-bdbf-5f1eb837758a'::uuid
       AND t.dispatch_trip_uuid = '43e152b2-728f-436b-ac7d-9b13f27be27c'::uuid
       AND t.trip_code = 'PV-2026-12-07-1933'
       AND p.plan_code = 'PD-2026-12-06-5822'
       AND p.business_date = DATE '2026-12-06'
       AND i.origin_cd = 41
       AND i.status = 'PENDING'
       AND i.line_count = 3
       AND i.total_imported_quantity = 42
       AND i.total_prepared_quantity = 0
       AND t.status = 'PUBLISHED'
       AND p.status = 'PUBLISHED'
       AND i.backlog_snapshot_version = p.backlog_snapshot_version
     FOR UPDATE OF i, t, p;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Cabecera canary ausente o modificada; no se retiro nada';
    END IF;

    SELECT count(*) INTO v_count
      FROM stock_management.pdd_valkimia_import
     WHERE origin_cd = 41 AND status IN ('PENDING', 'ACCEPTED', 'PARTIAL');
    IF v_count <> 1 THEN
        RAISE EXCEPTION 'Importaciones activas CD41: %, esperado 1', v_count;
    END IF;

    SELECT count(*) INTO v_count
      FROM stock_management.pdd_dispatch_trip
     WHERE dispatch_plan_id = v_plan_id;
    IF v_count <> 1 THEN
        RAISE EXCEPTION 'El plan tiene % viajes, esperado 1', v_count;
    END IF;
    SELECT count(*) INTO v_count
      FROM stock_management.pdd_valkimia_import
     WHERE dispatch_trip_id = v_trip_id;
    IF v_count <> 1 THEN
        RAISE EXCEPTION 'El viaje tiene % importaciones, esperado 1', v_count;
    END IF;

    PERFORM 1 FROM stock_management.pdd_dispatch_trip_stop
     WHERE dispatch_trip_id = v_trip_id FOR UPDATE;
    SELECT count(*) INTO v_count
      FROM stock_management.pdd_dispatch_trip_stop
     WHERE dispatch_trip_id = v_trip_id
       AND stop_sequence = 1 AND sucursal = 3 AND status = 'PLANNED';
    IF v_count <> 1 OR (SELECT count(*) FROM stock_management.pdd_dispatch_trip_stop
                        WHERE dispatch_trip_id = v_trip_id) <> 1 THEN
        RAISE EXCEPTION 'Parada del canary inesperada';
    END IF;

    PERFORM 1
      FROM stock_management.pdd_valkimia_import_line AS il
      JOIN stock_management.pdd_dispatch_trip_line AS tl
        ON tl.dispatch_trip_line_id = il.dispatch_trip_line_id
      JOIN stock_management.pdd_current_backlog_line AS b
        ON b.backlog_line_uuid = tl.backlog_line_uuid
     WHERE il.valkimia_import_id = v_import_id
     FOR UPDATE OF il, tl, b;

    SELECT count(*) INTO v_count FROM stock_management.pdd_valkimia_import_line
     WHERE valkimia_import_id = v_import_id;
    IF v_count <> 3 OR (SELECT count(*) FROM stock_management.pdd_dispatch_trip_line
                        WHERE dispatch_trip_id = v_trip_id) <> 3 THEN
        RAISE EXCEPTION 'Cantidad de lineas inesperada';
    END IF;

    SELECT count(*) INTO v_count
      FROM (VALUES
        ('73c70488-a7e4-4e68-b1dd-503174bf076b'::uuid,
         '8a43b4aa-3044-4c6a-9512-b835dccbe10a'::uuid, 2006, 20::numeric,
         '10368276', '167286115'),
        ('951a91b7-70a5-41fc-9212-337f17926db4'::uuid,
         'afa8f1f6-9888-4145-9783-ea9030e27ad9'::uuid, 2231, 10::numeric,
         '10368273', '167286114'),
        ('a27ff106-5de8-41e5-9bb8-8e6472049567'::uuid,
         'f8090743-78f1-4c8b-a82a-9eb470f7c9c2'::uuid, 2904, 12::numeric,
         '10368277', '167286116')
      ) AS e(import_uuid, trip_line_uuid, articulo, qty, sgm_id, ini_id)
      JOIN stock_management.pdd_valkimia_import_line AS il
        ON il.valkimia_import_line_uuid = e.import_uuid
       AND il.valkimia_import_id = v_import_id
      JOIN stock_management.pdd_dispatch_trip_line AS tl
        ON tl.dispatch_trip_line_id = il.dispatch_trip_line_id
       AND tl.dispatch_trip_line_uuid = e.trip_line_uuid
       AND tl.dispatch_trip_id = v_trip_id
      JOIN stock_management.pdd_current_backlog_line AS b
        ON b.backlog_line_uuid = tl.backlog_line_uuid
     WHERE il.status_id = 1
       AND il.codigo_articulo = e.articulo AND il.sucursal = 3
       AND il.imported_quantity = e.qty
       AND il.external_reference = e.sgm_id
       AND il.external_line_reference = e.ini_id
       AND il.backlog_line_uuid = tl.backlog_line_uuid
       AND il.accepted_quantity = 0 AND il.prepared_quantity = 0
       AND il.dispatched_quantity = 0 AND il.delivered_quantity = 0
       AND il.cancelled_quantity = 0 AND il.rejected_quantity = 0
       AND tl.codigo_articulo = e.articulo AND tl.sucursal = 3
       AND tl.status = 'PUBLISHED'
       AND tl.planned_quantity = e.qty AND tl.published_quantity = e.qty
       AND tl.accepted_quantity = 0 AND tl.prepared_quantity = 0
       AND tl.dispatched_quantity = 0 AND tl.delivered_quantity = 0
       AND tl.cancelled_quantity = 0 AND tl.rejected_quantity = 0
       AND tl.backlog_snapshot_version = v_snapshot
       AND b.snapshot_version = v_snapshot
       AND b.business_date = DATE '2026-12-06'
       AND b.active_planned_quantity = e.qty
       AND b.active_imported_quantity = 0;
    IF v_count <> 3 THEN
        RAISE EXCEPTION 'Identidades, progreso o reservas no coinciden: %/3', v_count;
    END IF;

    SELECT count(*) INTO v_count
      FROM stock_management.pdd_valkimia_import_line_status
     WHERE (id = 1 AND name = 'IMPORTED') OR (id = 7 AND name = 'CANCELLED');
    IF v_count <> 2 THEN
        RAISE EXCEPTION 'Catalogo de estados de importacion inesperado';
    END IF;

    SELECT count(*) INTO v_count FROM stock_management.pdd_execution_event
     WHERE valkimia_import_id = v_import_id;
    IF v_count <> 0 THEN RAISE EXCEPTION 'Hay eventos de ejecucion'; END IF;
    SELECT count(*) INTO v_count FROM stock_management.pdd_valkimia_batch_event
     WHERE valkimia_import_id = v_import_id;
    IF v_count <> 0 THEN RAISE EXCEPTION 'Hay eventos de lote'; END IF;
    SELECT count(*) INTO v_count FROM stock_management.pdd_valkimia_dispatch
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
       'pdd_valkimia_import:dc0dd5ef-0973-495f-bdbf-5f1eb837758a'
     FOR UPDATE;
    SELECT count(*) INTO v_count
      FROM stock_management.pdd_integration_message
     WHERE payload_reference =
       'pdd_valkimia_import:dc0dd5ef-0973-495f-bdbf-5f1eb837758a'
       AND interface_code = 'VALKIMIA_LEGACY'
       AND direction = 'OUTBOUND'
       AND message_type = 'VALKIMIA_IMPORT_REQUESTED'
       AND status = 'PENDING' AND attempt_count = 0
       AND processed_at IS NULL;
    IF v_count <> 1 OR
       (SELECT count(*) FROM stock_management.pdd_integration_message
         WHERE payload_reference =
           'pdd_valkimia_import:dc0dd5ef-0973-495f-bdbf-5f1eb837758a') <> 1 THEN
        RAISE EXCEPTION 'Outbox del canary inesperado';
    END IF;

    UPDATE stock_management.pdd_valkimia_import_line
       SET status_id = 7,
           cancelled_quantity = imported_quantity,
           last_external_status = 'ETR',
           last_updated_at = clock_timestamp(), row_version = row_version + 1
     WHERE valkimia_import_id = v_import_id AND status_id = 1;
    GET DIAGNOSTICS v_changed = ROW_COUNT;
    IF v_changed <> 3 THEN RAISE EXCEPTION 'Import lines: %/3', v_changed; END IF;

    UPDATE stock_management.pdd_dispatch_trip_line
       SET status = 'CANCELLED', cancelled_quantity = planned_quantity,
           updated_at = clock_timestamp(), row_version = row_version + 1
     WHERE dispatch_trip_id = v_trip_id AND status = 'PUBLISHED';
    GET DIAGNOSTICS v_changed = ROW_COUNT;
    IF v_changed <> 3 THEN RAISE EXCEPTION 'Trip lines: %/3', v_changed; END IF;

    UPDATE stock_management.pdd_current_backlog_line AS b
       SET active_planned_quantity = 0, row_version = b.row_version + 1
      FROM stock_management.pdd_dispatch_trip_line AS tl
     WHERE tl.dispatch_trip_id = v_trip_id
       AND tl.backlog_line_uuid = b.backlog_line_uuid
       AND b.active_planned_quantity = tl.planned_quantity;
    GET DIAGNOSTICS v_changed = ROW_COUNT;
    IF v_changed <> 3 THEN RAISE EXCEPTION 'Reservas: %/3', v_changed; END IF;

    UPDATE stock_management.pdd_dispatch_trip_stop
       SET status = 'CANCELLED', updated_at = clock_timestamp(),
           row_version = row_version + 1
     WHERE dispatch_trip_id = v_trip_id AND status = 'PLANNED';
    GET DIAGNOSTICS v_changed = ROW_COUNT;
    IF v_changed <> 1 THEN RAISE EXCEPTION 'Paradas: %/1', v_changed; END IF;

    UPDATE stock_management.pdd_dispatch_trip
       SET status = 'CANCELLED', updated_at = clock_timestamp(),
           row_version = row_version + 1
     WHERE dispatch_trip_id = v_trip_id AND status = 'PUBLISHED';
    GET DIAGNOSTICS v_changed = ROW_COUNT;
    IF v_changed <> 1 THEN RAISE EXCEPTION 'Viajes: %/1', v_changed; END IF;

    UPDATE stock_management.pdd_dispatch_plan
       SET status = 'CANCELLED', cancelled_by = 'OPERACIONES_PDD',
           cancelled_at = clock_timestamp(), cancellation_reason = v_reason,
           updated_at = clock_timestamp(), row_version = row_version + 1
     WHERE dispatch_plan_id = v_plan_id AND status = 'PUBLISHED';
    GET DIAGNOSTICS v_changed = ROW_COUNT;
    IF v_changed <> 1 THEN RAISE EXCEPTION 'Planes: %/1', v_changed; END IF;

    UPDATE stock_management.pdd_valkimia_import
       SET status = 'CANCELLED',
           detail = coalesce(detail, '{}'::jsonb) || jsonb_build_object(
             'canary_retirement_20261207', jsonb_build_object(
               'actor', 'OPERACIONES_PDD', 'reason', v_reason,
               'remote_status', 'ETR', 'remote_remitted_quantity', 0,
               'remote_prepared_quantity_is_cancellation_marker', true,
               'ini_ids', jsonb_build_array(167286114, 167286115, 167286116),
               'recorded_at', clock_timestamp()))
     WHERE valkimia_import_id = v_import_id AND status = 'PENDING';
    GET DIAGNOSTICS v_changed = ROW_COUNT;
    IF v_changed <> 1 THEN RAISE EXCEPTION 'Importaciones: %/1', v_changed; END IF;

    UPDATE stock_management.pdd_integration_message
       SET status = 'DEAD_LETTER', next_attempt_at = NULL,
           processed_at = clock_timestamp(), error_detail = v_reason
     WHERE payload_reference =
       'pdd_valkimia_import:dc0dd5ef-0973-495f-bdbf-5f1eb837758a'
       AND status = 'PENDING' AND attempt_count = 0;
    GET DIAGNOSTICS v_changed = ROW_COUNT;
    IF v_changed <> 1 THEN RAISE EXCEPTION 'Outbox: %/1', v_changed; END IF;

    INSERT INTO stock_management.pdd_business_event_log
        (entity_type, entity_id, event_type, actor_type, actor_id,
         reason, before_state, after_state, metadata)
    VALUES
        ('pdd_valkimia_import',
         'dc0dd5ef-0973-495f-bdbf-5f1eb837758a',
         'CANARY_RETIRED', 'USER', 'OPERACIONES_PDD', v_reason,
         jsonb_build_object('import', 'PENDING', 'trip', 'PUBLISHED',
                            'plan', 'PUBLISHED', 'active_planned_quantity', 42),
         jsonb_build_object('import', 'CANCELLED', 'trip', 'CANCELLED',
                            'plan', 'CANCELLED', 'active_planned_quantity', 0),
         jsonb_build_object('remote_status', 'ETR', 'remote_remitted_quantity', 0,
                            'ini_ids', jsonb_build_array(167286114, 167286115, 167286116)));

    SELECT count(*) INTO v_count FROM stock_management.pdd_valkimia_import
     WHERE origin_cd = 41 AND status IN ('PENDING', 'ACCEPTED', 'PARTIAL');
    IF v_count <> 0 THEN
        RAISE EXCEPTION 'Siguen % importaciones activas CD41', v_count;
    END IF;
    RAISE NOTICE 'CIERRE_OK: 3 lineas canceladas, 42 unidades liberadas; importacion, viaje, plan y outbox cerrados';
END;
$retire_canary$;

-- Resultado dentro de la transaccion. Debe mostrar 3 lineas canceladas y
-- reservas en cero. El COMMIT siguiente persiste todo.
SELECT i.status AS import_status, t.status AS trip_status,
       p.status AS plan_status, il.valkimia_import_line_uuid,
       il.status_id, il.cancelled_quantity,
       il.external_reference AS u_id_sincro,
       il.external_line_reference AS ini_id,
       tl.status AS trip_line_status, tl.cancelled_quantity AS trip_cancelled,
       b.active_planned_quantity, b.active_imported_quantity,
       m.status AS outbox_status,
       (SELECT count(*) FROM stock_management.pdd_valkimia_import AS active
         WHERE active.origin_cd = 41
           AND active.status IN ('PENDING', 'ACCEPTED', 'PARTIAL')) AS active_imports_cd41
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
      'pdd_valkimia_import:dc0dd5ef-0973-495f-bdbf-5f1eb837758a'
 WHERE i.valkimia_import_uuid = 'dc0dd5ef-0973-495f-bdbf-5f1eb837758a'::uuid
 ORDER BY tl.codigo_articulo;

COMMIT;
