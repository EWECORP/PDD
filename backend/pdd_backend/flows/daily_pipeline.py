from __future__ import annotations

from datetime import date
from uuid import UUID

from prefect import flow, get_run_logger, task

from pdd_backend.clock import business_today
from pdd_backend.config import OperationalSettings, Settings
from pdd_backend.db import (
    build_engine,
    build_operational_engine,
    daily_master_execution_lock,
)
from pdd_backend.execution_limits import hard_process_deadline
from pdd_backend.flows.analytical import pdd_features_flow
from pdd_backend.flows.operational_inputs import (
    daily_decas_task,
    inspect_stock_readiness_task,
    publish_backlog_task,
    publish_item_logistics_task,
)
from pdd_backend.flows.publisher import publish_pdvb_task
from pdd_backend.jobs.daily_pipeline import (
    pipeline_stage_revision,
    pipeline_stage_uuid,
    read_published_pdvb_run,
    read_daily_source_state,
    refresh_open_purchase_orders,
    resolve_daily_pipeline_context,
)
from pdd_backend.jobs.inventory_coverage import (
    InventoryGapPolicy,
    inspect_inventory_coverage,
)
from pdd_backend.jobs.pdvb import calculate_pdvb
from pdd_backend.jobs.scope_maintenance import ensure_daily_scope
from pdd_backend.runtime_registry import resolve_runtime_selection
from pdd_backend.windows import build_pdvb_windows


DEFAULT_CONFIGURATION_VERSION_UUID = "2f916828-c59d-4190-a795-29ac5cfc1a66"
DEFAULT_PIPELINE_REVISION = "DAILY_PIPELINE_V3"


@task(
    name="PDD - Refrescar OC pendientes canonicas",
    retries=2,
    retry_delay_seconds=120,
)
def refresh_open_purchase_orders_task() -> dict:
    settings = Settings.from_env()
    engine = build_engine(settings)
    try:
        return refresh_open_purchase_orders(engine, settings).serializable()
    finally:
        engine.dispose()


@task(name="PDD - Resolver fecha y cierre diario")
def resolve_daily_context_task(
    business_date: date | None,
    scope_version_uuid: str | None,
    model_version_uuid: str | None,
    configuration_version_uuid: str | None,
    pipeline_revision: str | None,
    force: bool,
) -> dict:
    source_settings = Settings.from_env()
    target_settings = OperationalSettings.from_env()
    if source_settings.runtime_environment != target_settings.target_environment:
        raise RuntimeError(
            "Ambiente runtime y destino operativo inconsistentes: "
            f"runtime={source_settings.runtime_environment}, "
            f"target={target_settings.target_environment}"
        )
    source_engine = build_engine(source_settings)
    target_engine = build_operational_engine(target_settings)
    try:
        with source_engine.connect() as connection:
            runtime = resolve_runtime_selection(
                connection,
                source_settings.runtime_environment,
                source_settings.runtime_process_code,
                explicit_scope_uuid=(
                    UUID(scope_version_uuid) if scope_version_uuid else None
                ),
                explicit_model_uuid=(
                    UUID(model_version_uuid) if model_version_uuid else None
                ),
                explicit_configuration_uuid=(
                    UUID(configuration_version_uuid)
                    if configuration_version_uuid else None
                ),
                explicit_pipeline_revision=pipeline_revision,
                legacy_scope_uuid=source_settings.scope_version_uuid,
                legacy_model_uuid=source_settings.model_version_uuid,
                default_configuration_uuid=UUID(
                    DEFAULT_CONFIGURATION_VERSION_UUID
                ),
                default_pipeline_revision=DEFAULT_PIPELINE_REVISION,
            )
        scope_uuid = runtime.scope_version_uuid
        model_uuid = runtime.model_version_uuid
        state = read_daily_source_state(source_engine, target_engine, scope_uuid)
        context = resolve_daily_pipeline_context(
            state,
            requested_business_date=business_date,
            today=business_today(),
            force=force,
        )
        if (
            runtime.effective_business_date is not None
            and context.business_date < runtime.effective_business_date
        ):
            raise RuntimeError(
                "El binding runtime todavia no es efectivo para la fecha solicitada: "
                f"business_date={context.business_date}, "
                f"effective_from={runtime.effective_business_date}"
            )
        return {
            **context.serializable(),
            "scope_version_uuid": str(scope_uuid),
            "model_version_uuid": str(model_uuid),
            "runtime": runtime.serializable(),
        }
    finally:
        target_engine.dispose()
        source_engine.dispose()


@task(name="PDD - Calcular detalle PDVB diario", retries=1, retry_delay_seconds=60)
def daily_pdvb_task(
    business_date: date,
    scope_version_uuid: str,
    model_version_uuid: str,
    calculation_run_uuid: str,
) -> dict:
    settings = Settings.from_env()
    engine = build_engine(settings)
    try:
        result, run_uuid = calculate_pdvb(
            engine,
            settings,
            business_date,
            UUID(scope_version_uuid),
            UUID(model_version_uuid),
            UUID(calculation_run_uuid),
        )
        return {**result.__dict__, "calculation_run_uuid": str(run_uuid)}
    finally:
        engine.dispose()


@task(name="PDD - Verificar cobertura Inventory antes del calculo")
def inspect_inventory_coverage_task(
    scope_version_uuid: str, business_date: date
) -> dict:
    source_settings = Settings.from_env()
    target_settings = OperationalSettings.from_env()
    if source_settings.runtime_environment != target_settings.target_environment:
        raise RuntimeError("Ambiente runtime y destino operativo inconsistentes")
    source_engine = build_engine(source_settings)
    target_engine = build_operational_engine(target_settings)
    try:
        return inspect_inventory_coverage(
            source_engine, target_engine, UUID(scope_version_uuid),
            InventoryGapPolicy.from_env(), business_date,
        )
    finally:
        target_engine.dispose()
        source_engine.dispose()


@task(name="PDD - Validar destino operativo DESA")
def validate_desa_target_task() -> dict:
    settings = OperationalSettings.from_env()
    if settings.target_environment != "DESA":
        raise RuntimeError(
            "PDD_OPERATIONAL_PUBLISH_DESA_DAILY solo puede ejecutarse con "
            "PDD_OPERATIONAL_TARGET_ENV=DESA"
        )
    return {
        "target_environment": settings.target_environment,
        "target_database": settings.pg_database,
    }


@task(
    name="PDD - Esperar corrida PDVB publicada",
    retries=6,
    retry_delay_seconds=600,
)
def require_published_pdvb_task(
    calculation_run_uuid: str,
    business_date: date,
    scope_version_uuid: str,
    model_version_uuid: str,
) -> dict:
    settings = Settings.from_env()
    engine = build_engine(settings)
    try:
        return read_published_pdvb_run(
            source_engine=engine,
            calculation_run_uuid=UUID(calculation_run_uuid),
            business_date=business_date,
            scope_version_uuid=UUID(scope_version_uuid),
            model_version_uuid=UUID(model_version_uuid),
            origin_cd=settings.origin_cd,
        ).serializable()
    finally:
        engine.dispose()


@flow(
    name="PDD - Orquestador diario completo",
    log_prints=True,
    timeout_seconds=9_000,
)
def pdd_operational_daily_flow(
    business_date: date | None = None,
    scope_version_uuid: str | None = None,
    model_version_uuid: str | None = None,
    configuration_version_uuid: str | None = None,
    created_by: str = "pdd.daily.orchestrator",
    pipeline_revision: str | None = None,
    force: bool = False,
) -> dict:
    source_settings = Settings.from_env()
    target_settings = OperationalSettings.from_env()
    if source_settings.runtime_environment != target_settings.target_environment:
        raise RuntimeError("Ambiente runtime y destino operativo inconsistentes")
    logger = get_run_logger()
    logger.info(
        "Adquiriendo turno exclusivo de diarco_data para %s (espera maxima 15 min)",
        source_settings.runtime_environment,
    )
    with hard_process_deadline():
        with daily_master_execution_lock(source_settings):
            logger.info("Turno exclusivo de diarco_data adquirido")
            return _run_operational_daily_flow(
                business_date,
                scope_version_uuid,
                model_version_uuid,
                configuration_version_uuid,
                created_by,
                pipeline_revision,
                force,
            )


def _run_operational_daily_flow(
    business_date: date | None,
    scope_version_uuid: str | None,
    model_version_uuid: str | None,
    configuration_version_uuid: str | None,
    created_by: str,
    pipeline_revision: str | None,
    force: bool,
) -> dict:
    logger = get_run_logger()
    if not created_by.strip():
        raise ValueError("created_by es obligatorio")
    if (
        business_date is None
        and scope_version_uuid is None
        and model_version_uuid is None
        and configuration_version_uuid is None
        and pipeline_revision is None
        and not force
    ):
        source_settings = Settings.from_env()
        target_settings = OperationalSettings.from_env()
        if source_settings.runtime_environment != target_settings.target_environment:
            raise RuntimeError("Ambiente runtime y destino operativo inconsistentes")

        def backfill_new_scope(scope_uuid: UUID, target_date: date) -> None:
            windows = build_pdvb_windows(target_date)
            pdd_features_flow(
                windows.seasonal_start,
                windows.seasonal_end,
                str(scope_uuid),
            )
            pdd_features_flow(
                windows.previous_start,
                windows.recent_end,
                str(scope_uuid),
            )

        maintenance = ensure_daily_scope(source_settings, backfill_new_scope)
        logger.info("Mantenimiento de scope diario: %s", maintenance)
        if maintenance["status"] == "BLOCKED_OTHER":
            raise RuntimeError(
                "Fuentes operativas no preparadas: "
                + ", ".join(maintenance["blockers"])
            )
    context = resolve_daily_context_task(
        business_date,
        scope_version_uuid,
        model_version_uuid,
        configuration_version_uuid,
        pipeline_revision,
        force,
    )
    if context["status"] == "SKIPPED":
        logger.info(
            "Pipeline diario omitido: fecha=%s, motivo=%s, backlog_actual=%s",
            context["business_date"],
            context["reason"],
            context["source_state"]["current_backlog_date"],
        )
        return {
            "status": "SKIPPED",
            "context": context,
        }

    target_date = date.fromisoformat(context["business_date"])
    cutoff_date = date.fromisoformat(context["cutoff_date"])
    feature_start = date.fromisoformat(context["feature_start"])
    scope_uuid = UUID(context["scope_version_uuid"])
    model_uuid = UUID(context["model_version_uuid"])
    configuration_uuid = UUID(context["runtime"]["configuration_version_uuid"])
    pipeline_revision = context["runtime"]["pipeline_revision"]

    readiness = inspect_stock_readiness_task(
        target_date,
        str(scope_uuid),
        wait_for=[context],
    )
    if readiness["status"] != "READY":
        raise RuntimeError(
            "Fuentes operativas no preparadas: "
            + ", ".join(readiness["blockers"])
        )
    stock_date = date.fromisoformat(readiness["stock_date"])

    inventory_coverage = inspect_inventory_coverage_task(
        str(scope_uuid), target_date, wait_for=[readiness],
    )
    logger.info(
        "Inventory: %s pares cubiertos de %s; faltantes=%s, limite=%s, "
        "dirigidos=%s, motivos=%s",
        inventory_coverage["covered_pairs"], inventory_coverage["scope_pairs"],
        inventory_coverage["gap_count"],
        inventory_coverage["allowed_gap_count"],
        len(inventory_coverage["active_directed_pairs"]),
        inventory_coverage["reason_counts"],
    )
    if inventory_coverage["status"] == "BLOCKED":
        raise RuntimeError(
            "Cobertura Inventory excede el limite: "
            f"faltantes={inventory_coverage['gap_count']}, "
            f"limite={inventory_coverage['allowed_gap_count']}, "
            f"dirigidos={len(inventory_coverage['active_directed_pairs'])}; "
            f"motivos={inventory_coverage['reason_counts']}"
        )
    if inventory_coverage["gap_count"]:
        logger.warning(
            "Se omitiran hasta %s pares Inventory; ver la corrida anticipada "
            "y el resumen de DAILY_DECAS",
            inventory_coverage["gap_count"],
        )
    if inventory_coverage["active_directed_pairs"]:
        logger.warning(
            "Hay %s pares Inventory excluidos con necesidades dirigidas activas; "
            "quedaran fuera del backlog y se auditaran como excluidos",
            len(inventory_coverage["active_directed_pairs"]),
        )

    run_ids = {
        stage: str(
            pipeline_stage_uuid(
                stage,
                target_date,
                scope_uuid,
                model_uuid,
                configuration_uuid,
                pipeline_stage_revision(
                    stage, pipeline_revision, stock_date,
                    inventory_coverage["coverage_checksum"],
                ),
            )
        )
        for stage in ("PDVB", "ITEM_LOGISTICS", "DAILY_DECAS", "BACKLOG")
    }

    features = pdd_features_flow(
        feature_start,
        cutoff_date,
        str(scope_uuid),
        wait_for=[readiness],
    )
    pdvb = daily_pdvb_task(
        target_date,
        str(scope_uuid),
        str(model_uuid),
        run_ids["PDVB"],
        wait_for=[features],
    )
    pdvb_publication = publish_pdvb_task(
        pdvb["calculation_run_uuid"],
        created_by,
        wait_for=[pdvb],
    )
    logistics = publish_item_logistics_task(
        target_date,
        created_by,
        str(scope_uuid),
        run_ids["ITEM_LOGISTICS"],
        wait_for=[pdvb_publication],
    )
    daily_decas = daily_decas_task(
        target_date,
        stock_date,
        pdvb["calculation_run_uuid"],
        logistics["calculation_run_uuid"],
        str(configuration_uuid),
        created_by,
        str(scope_uuid),
        run_ids["DAILY_DECAS"],
        wait_for=[logistics],
    )
    if daily_decas.get("excluded_inventory_pairs"):
        logger.warning(
            "DAILY_DECAS excluyo %s pares sin politica Inventory; "
            "no generan deuda automatica ni backlog",
            daily_decas["excluded_inventory_pairs"],
        )
    backlog = publish_backlog_task(
        daily_decas["calculation_run_uuid"],
        created_by,
        run_ids["BACKLOG"],
        wait_for=[daily_decas],
    )
    if backlog.get("status") == "HELD_ACTIVE_IMPORTS":
        logger.warning(
            "Pipeline diario DEGRADED: DAILY_DECAS=%s calculado; "
            "backlog anterior conservado por %s importaciones activas",
            daily_decas["calculation_run_uuid"], backlog["active_imports"],
        )
        return {
            "status": "DEGRADED",
            "reason": "BACKLOG_HELD_ACTIVE_IMPORTS",
            "pipeline_revision": pipeline_revision,
            "context": context,
            "run_ids": run_ids,
            "readiness": readiness,
            "inventory_coverage": inventory_coverage,
            "features": features,
            "pdvb": pdvb,
            "pdvb_publication": pdvb_publication,
            "item_logistics": logistics,
            "daily_decas": daily_decas,
            "backlog": backlog,
        }
    if backlog.get("excluded_directed_count"):
        logger.warning(
            "Backlog omitio %s lineas dirigidas sin contexto de planificacion; "
            "ver resumen excluded_directed_lines",
            backlog["excluded_directed_count"],
        )

    logger.info(
        "Pipeline diario completado: fecha=%s, fecha_stock=%s, PDVB=%s, DAILY_DECAS=%s, "
        "backlog=%s, lineas=%s",
        target_date,
        stock_date,
        pdvb["calculation_run_uuid"],
        daily_decas["calculation_run_uuid"],
        backlog["calculation_run_uuid"],
        backlog["backlog_lines"],
    )
    return {
        "status": "COMPLETED",
        "pipeline_revision": pipeline_revision,
        "context": context,
        "run_ids": run_ids,
        "readiness": readiness,
        "inventory_coverage": inventory_coverage,
        "features": features,
        "pdvb": pdvb,
        "pdvb_publication": pdvb_publication,
        "item_logistics": logistics,
        "daily_decas": daily_decas,
        "backlog": backlog,
    }


@flow(name="PDD - Publicacion operativa diaria DESA", log_prints=True)
def pdd_operational_publish_desa_flow(
    business_date: date | None = None,
    scope_version_uuid: str | None = None,
    model_version_uuid: str | None = None,
    configuration_version_uuid: str | None = None,
    created_by: str = "pdd.operational.publisher.desa",
    pipeline_revision: str | None = None,
    source_calculation_run_uuid: str | None = None,
    force: bool = False,
) -> dict:
    """Materializa en DESA una corrida analítica ya calculada y publicada por TEST."""
    logger = get_run_logger()
    if not created_by.strip():
        raise ValueError("created_by es obligatorio")
    target = validate_desa_target_task()
    context = resolve_daily_context_task(
        business_date,
        scope_version_uuid,
        model_version_uuid,
        configuration_version_uuid,
        pipeline_revision,
        force,
        wait_for=[target],
    )
    if context["status"] == "SKIPPED":
        logger.info(
            "Publicacion diaria DESA omitida: fecha=%s, motivo=%s, backlog_actual=%s",
            context["business_date"],
            context["reason"],
            context["source_state"]["current_backlog_date"],
        )
        return {
            "status": "SKIPPED",
            "context": context,
            "target": target,
        }

    target_date = date.fromisoformat(context["business_date"])
    scope_uuid = UUID(context["scope_version_uuid"])
    model_uuid = UUID(context["model_version_uuid"])
    configuration_uuid = UUID(context["runtime"]["configuration_version_uuid"])
    pipeline_revision = context["runtime"]["pipeline_revision"]
    expected_pdvb_uuid = pipeline_stage_uuid(
        "PDVB",
        target_date,
        scope_uuid,
        model_uuid,
        configuration_uuid,
        pipeline_revision,
    )
    pdvb_uuid = (
        UUID(source_calculation_run_uuid)
        if source_calculation_run_uuid
        else expected_pdvb_uuid
    )

    analytical_pdvb = require_published_pdvb_task(
        str(pdvb_uuid),
        target_date,
        str(scope_uuid),
        str(model_uuid),
        wait_for=[context],
    )
    readiness = inspect_stock_readiness_task(
        target_date,
        str(scope_uuid),
        wait_for=[analytical_pdvb],
    )
    if readiness["status"] != "READY":
        raise RuntimeError(
            "Fuentes operativas no preparadas: "
            + ", ".join(readiness["blockers"])
        )
    stock_date = date.fromisoformat(readiness["stock_date"])

    run_ids = {
        stage: str(
            pipeline_stage_uuid(
                stage,
                target_date,
                scope_uuid,
                model_uuid,
                configuration_uuid,
                pipeline_stage_revision(stage, pipeline_revision, stock_date),
            )
        )
        for stage in ("ITEM_LOGISTICS", "DAILY_DECAS", "BACKLOG")
    }
    run_ids["PDVB"] = str(pdvb_uuid)

    pdvb_publication = publish_pdvb_task(
        analytical_pdvb["calculation_run_uuid"],
        created_by,
        wait_for=[readiness],
    )
    logistics = publish_item_logistics_task(
        target_date,
        created_by,
        str(scope_uuid),
        run_ids["ITEM_LOGISTICS"],
        wait_for=[pdvb_publication],
    )
    daily_decas = daily_decas_task(
        target_date,
        stock_date,
        analytical_pdvb["calculation_run_uuid"],
        logistics["calculation_run_uuid"],
        str(configuration_uuid),
        created_by,
        str(scope_uuid),
        run_ids["DAILY_DECAS"],
        wait_for=[logistics],
    )
    backlog = publish_backlog_task(
        daily_decas["calculation_run_uuid"],
        created_by,
        run_ids["BACKLOG"],
        wait_for=[daily_decas],
    )
    if backlog.get("status") == "HELD_ACTIVE_IMPORTS":
        logger.warning(
            "Pipeline DESA DEGRADED: DAILY_DECAS=%s calculado; "
            "backlog anterior conservado por %s importaciones activas",
            daily_decas["calculation_run_uuid"], backlog["active_imports"],
        )
        return {
            "status": "DEGRADED",
            "reason": "BACKLOG_HELD_ACTIVE_IMPORTS",
            "pipeline_revision": pipeline_revision,
            "context": context,
            "target": target,
            "run_ids": run_ids,
            "analytical_pdvb": analytical_pdvb,
            "readiness": readiness,
            "pdvb_publication": pdvb_publication,
            "item_logistics": logistics,
            "daily_decas": daily_decas,
            "backlog": backlog,
        }

    logger.info(
        "Publicacion diaria DESA completada: fecha=%s, fecha_stock=%s, PDVB=%s, "
        "DAILY_DECAS=%s, backlog=%s, lineas=%s",
        target_date,
        stock_date,
        analytical_pdvb["calculation_run_uuid"],
        daily_decas["calculation_run_uuid"],
        backlog["calculation_run_uuid"],
        backlog["backlog_lines"],
    )
    return {
        "status": "COMPLETED",
        "pipeline_revision": pipeline_revision,
        "context": context,
        "target": target,
        "run_ids": run_ids,
        "analytical_pdvb": analytical_pdvb,
        "readiness": readiness,
        "pdvb_publication": pdvb_publication,
        "item_logistics": logistics,
        "daily_decas": daily_decas,
        "backlog": backlog,
    }
