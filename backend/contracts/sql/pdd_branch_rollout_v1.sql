-- Registro compartido de activacion gradual por sucursal.
-- Aplicar en connexa_platform_ms por cambio controlado antes del piloto.
-- No habilita ninguna sucursal automaticamente.

BEGIN;
SET LOCAL lock_timeout = '5s';

DO $guard$
BEGIN
    IF current_database() <> 'connexa_platform_ms' THEN
        RAISE EXCEPTION 'Base incorrecta: %', current_database();
    END IF;
    IF to_regnamespace('stock_management') IS NULL THEN
        RAISE EXCEPTION 'Falta esquema stock_management';
    END IF;
END;
$guard$;

CREATE TABLE IF NOT EXISTS stock_management.pdd_branch_rollout (
    sucursal integer PRIMARY KEY CHECK (sucursal BETWEEN 1 AND 999),
    phase smallint NOT NULL CHECK (phase BETWEEN 1 AND 9),
    status varchar(12) NOT NULL DEFAULT 'PREPARED'
        CHECK (status IN ('PREPARED','ACTIVE','PAUSED','RETIRED')),
    sgm_creation_disabled_at timestamptz,
    sgm_disable_evidence text,
    activated_at timestamptz,
    updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    updated_by varchar(100) NOT NULL,
    note text,
    CONSTRAINT ck_pdd_branch_rollout_active CHECK (
        status <> 'ACTIVE' OR (
            sgm_creation_disabled_at IS NOT NULL
            AND nullif(btrim(sgm_disable_evidence), '') IS NOT NULL
            AND activated_at IS NOT NULL
        )
    )
);

COMMENT ON TABLE stock_management.pdd_branch_rollout IS
'Sucursales autorizadas para crear y publicar planificaciones PDD; PREPARED no habilita altas.';

INSERT INTO stock_management.pdd_branch_rollout
    (sucursal, phase, status, updated_by, note)
VALUES
    (38, 1, 'PREPARED', 'OPERACIONES_PDD', 'Martinez: primer piloto'),
    (5, 1, 'PREPARED', 'OPERACIONES_PDD', 'San Martin: primer piloto')
ON CONFLICT (sucursal) DO NOTHING;

COMMIT;
