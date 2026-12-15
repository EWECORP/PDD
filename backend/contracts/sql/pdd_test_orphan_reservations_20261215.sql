-- Limpieza TEST de reservas sin plan aprobado tras retirar la unica importacion
-- activa. No altera necesidades DECAS ni elimina planes. Simular con ROLLBACK.
BEGIN;
SET TRANSACTION ISOLATION LEVEL SERIALIZABLE;
SET LOCAL lock_timeout = '5s';
SET LOCAL statement_timeout = '90s';

DO $cleanup$
DECLARE
    v_rows bigint;
    v_units numeric;
    v_changed bigint;
BEGIN
    IF current_database() <> 'connexa_platform_test' THEN
        RAISE EXCEPTION 'Base incorrecta: %', current_database();
    END IF;
    PERFORM pg_advisory_xact_lock(hashtext('pdd.publish.backlog'));

    IF (SELECT count(*) FROM stock_management.pdd_valkimia_import
         WHERE origin_cd = 41 AND status IN ('PENDING','ACCEPTED','PARTIAL')) <> 0 THEN
        RAISE EXCEPTION 'Hay importaciones activas; no limpiar reservas';
    END IF;
    IF (SELECT count(*) FROM stock_management.pdd_dispatch_plan
         WHERE origin_cd = 41 AND status IN
               ('APPROVED','PARTIALLY_PUBLISHED','PUBLISHED','IN_EXECUTION')) <> 0 THEN
        RAISE EXCEPTION 'Hay planes activos; no limpiar reservas';
    END IF;
    IF (SELECT count(*) FROM stock_management.pdd_current_backlog_line
         WHERE active_imported_quantity <> 0) <> 0 THEN
        RAISE EXCEPTION 'Hay cantidades importadas activas';
    END IF;
    IF (SELECT count(DISTINCT business_date)
        FROM stock_management.pdd_current_backlog_line) <> 1 OR
       (SELECT max(business_date)
        FROM stock_management.pdd_current_backlog_line) <> DATE '2026-12-13' THEN
        RAISE EXCEPTION 'La foto de backlog cambio';
    END IF;

    SELECT count(*), coalesce(sum(active_planned_quantity),0)
      INTO v_rows, v_units
      FROM stock_management.pdd_current_backlog_line
     WHERE origin_cd = 41 AND active_planned_quantity > 0;
    IF v_rows <> 1245 OR v_units <> 95070 THEN
        RAISE EXCEPTION 'Reservas cambiaron: % filas, % unidades', v_rows, v_units;
    END IF;
    IF EXISTS (
        SELECT 1 FROM stock_management.pdd_current_backlog_line b
        WHERE b.origin_cd = 41 AND b.active_planned_quantity > 0
          AND EXISTS (
              SELECT 1 FROM stock_management.pdd_dispatch_trip_line tl
              JOIN stock_management.pdd_dispatch_trip t
                ON t.dispatch_trip_id = tl.dispatch_trip_id
              JOIN stock_management.pdd_dispatch_plan p
                ON p.dispatch_plan_id = t.dispatch_plan_id
              WHERE tl.backlog_line_uuid = b.backlog_line_uuid
                AND p.status IN ('APPROVED','PARTIALLY_PUBLISHED')
                AND tl.status IN ('RESERVED','PUBLISH_PENDING')
          )
    ) THEN
        RAISE EXCEPTION 'Alguna reserva tiene un plan aprobado vigente';
    END IF;

    UPDATE stock_management.pdd_current_backlog_line
       SET active_planned_quantity = 0, row_version = row_version + 1
     WHERE origin_cd = 41 AND active_planned_quantity > 0;
    GET DIAGNOSTICS v_changed = ROW_COUNT;
    IF v_changed <> v_rows THEN
        RAISE EXCEPTION 'Filas modificadas: %, esperado %', v_changed, v_rows;
    END IF;

    INSERT INTO stock_management.pdd_business_event_log
        (entity_type, entity_id, event_type, actor_type, actor_id,
         reason, before_state, after_state, metadata)
    VALUES (
        'pdd_current_backlog_line', 'TEST:CD41:2026-12-13',
        'TEST_ORPHAN_RESERVATIONS_RELEASED', 'USER', 'OPERACIONES_PDD_TEST',
        'TEST sin planes aprobados ni importaciones activas; liberar reservas heredadas sin respaldo.',
        jsonb_build_object('reserved_rows',v_rows,'reserved_units',v_units),
        jsonb_build_object('reserved_rows',0,'reserved_units',0),
        jsonb_build_object('business_date','2026-12-13',
                           'validated_plans_preserved',true));
    RAISE NOTICE 'RESERVAS_LIBERADAS: % filas, % unidades', v_rows, v_units;
END;
$cleanup$;

SELECT count(*) FILTER (WHERE active_planned_quantity > 0) AS reserved_rows,
       coalesce(sum(active_planned_quantity),0) AS reserved_units,
       coalesce(sum(active_imported_quantity),0) AS active_imported_units
FROM stock_management.pdd_current_backlog_line
WHERE origin_cd = 41;

COMMIT;
