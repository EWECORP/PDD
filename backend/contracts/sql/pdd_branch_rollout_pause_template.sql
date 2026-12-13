-- Pausa de nuevas aprobaciones y publicaciones PDD para una sucursal.
-- No revierte transferencias ya visibles en SGM/VKM.
BEGIN;
SET LOCAL lock_timeout = '5s';

DO $pause$
DECLARE
    v_sucursal integer := NULL; -- completar
    v_reason text := NULL; -- incidente/ticket
    v_operator text := NULL; -- responsable
BEGIN
    IF current_database() <> 'connexa_platform_ms' THEN
        RAISE EXCEPTION 'Conectar a connexa_platform_ms';
    END IF;
    IF v_sucursal IS NULL OR v_reason IS NULL OR v_operator IS NULL
       OR nullif(btrim(v_reason), '') IS NULL
       OR nullif(btrim(v_operator), '') IS NULL THEN
        RAISE EXCEPTION 'Completar sucursal, motivo y operador';
    END IF;
    UPDATE stock_management.pdd_branch_rollout
    SET status = 'PAUSED', updated_at = clock_timestamp(),
        updated_by = v_operator, note = v_reason
    WHERE sucursal = v_sucursal AND status = 'ACTIVE';
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Sucursal % no esta ACTIVE', v_sucursal;
    END IF;
END;
$pause$;

SELECT sucursal, status, note, updated_at, updated_by
FROM stock_management.pdd_branch_rollout
WHERE status = 'PAUSED'
ORDER BY sucursal;

-- Revisar el resultado antes de reemplazar ROLLBACK por COMMIT.
ROLLBACK;
