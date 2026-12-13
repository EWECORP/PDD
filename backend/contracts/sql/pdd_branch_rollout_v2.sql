-- Exigir evidencia de cierre de transferencias legacy por sucursal.
-- Aplicar en connexa_platform_ms despues de pdd_branch_rollout_v1.sql.
BEGIN;
SET LOCAL lock_timeout = '5s';

DO $guard$
BEGIN
    IF current_database() <> 'connexa_platform_ms'
       OR to_regclass('stock_management.pdd_branch_rollout') IS NULL THEN
        RAISE EXCEPTION 'Destino o version previa de rollout incorrectos';
    END IF;
END;
$guard$;

ALTER TABLE stock_management.pdd_branch_rollout
    ADD COLUMN IF NOT EXISTS remote_cleanup_checked_at timestamptz;
ALTER TABLE stock_management.pdd_branch_rollout
    ADD COLUMN IF NOT EXISTS remote_cleanup_evidence text;

DO $constraint$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname = 'ck_pdd_branch_rollout_clean'
          AND conrelid =
              'stock_management.pdd_branch_rollout'::regclass
    ) THEN
        ALTER TABLE stock_management.pdd_branch_rollout
            ADD CONSTRAINT ck_pdd_branch_rollout_clean CHECK (
                status <> 'ACTIVE' OR (
                    remote_cleanup_checked_at IS NOT NULL
                    AND nullif(btrim(remote_cleanup_evidence), '') IS NOT NULL
                )
            );
    END IF;
END;
$constraint$;

COMMIT;
