-- Plantilla de activacion individual. Completar variables antes de ejecutar
-- en connexa_platform_ms. No ejecutar mientras existan saldos abiertos legacy.
-- El cierre real en SGM/VKM se valida por separado desde data-sync.
BEGIN;
SET LOCAL lock_timeout = '5s';

DO $activate$
DECLARE
    v_sucursal integer := NULL; -- 5 o 38; 18/10 solo tras elegir la fase 2
    v_sgm_disabled_at timestamptz := NULL; -- hora real del bloqueo de altas
    v_cleanup_checked_at timestamptz := NULL; -- hora real de la consulta final
    v_sgm_evidence text := NULL; -- ticket/cambio que bloquea altas SGM
    v_cleanup_evidence text := NULL; -- consulta y ticket de cierre SGM/VKM
    v_operator text := NULL; -- identificacion del responsable
BEGIN
    IF current_database() <> 'connexa_platform_ms' THEN
        RAISE EXCEPTION 'Conectar a connexa_platform_ms';
    END IF;
    IF v_sucursal IS NULL OR v_sgm_disabled_at IS NULL
       OR v_cleanup_checked_at IS NULL
       OR v_cleanup_checked_at < v_sgm_disabled_at
       OR v_cleanup_checked_at > clock_timestamp()
       OR v_sgm_evidence IS NULL
       OR nullif(btrim(v_sgm_evidence), '') IS NULL
       OR v_cleanup_evidence IS NULL
       OR nullif(btrim(v_cleanup_evidence), '') IS NULL
       OR v_operator IS NULL OR nullif(btrim(v_operator), '') IS NULL THEN
        RAISE EXCEPTION 'Completar sucursal, evidencias y operador';
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM stock_management.pdd_branch_rollout
        WHERE sucursal = v_sucursal AND status IN ('PREPARED','PAUSED')
    ) THEN
        RAISE EXCEPTION 'Sucursal % no preparada o pausada', v_sucursal;
    END IF;

    UPDATE stock_management.pdd_branch_rollout
    SET status = 'ACTIVE',
        sgm_creation_disabled_at = v_sgm_disabled_at,
        sgm_disable_evidence = v_sgm_evidence,
        remote_cleanup_checked_at = v_cleanup_checked_at,
        remote_cleanup_evidence = v_cleanup_evidence,
        activated_at = clock_timestamp(),
        updated_at = clock_timestamp(),
        updated_by = v_operator,
        note = 'Alta SGM bloqueada y saldos legacy SGM/VKM conciliados'
    WHERE sucursal = v_sucursal;
END;
$activate$;

SELECT sucursal, phase, status, sgm_creation_disabled_at,
       remote_cleanup_checked_at, activated_at, updated_by
FROM stock_management.pdd_branch_rollout
WHERE status = 'ACTIVE'
ORDER BY sucursal;

-- Revisar el resultado de SELECT antes de reemplazar ROLLBACK por COMMIT.
ROLLBACK;
