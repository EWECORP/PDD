from __future__ import annotations

from datetime import date
from uuid import UUID

from prefect import flow, get_run_logger, task
from prefect.events import emit_event

from pdd_backend.config import OperationalSettings, Settings
from pdd_backend.db import build_engine, build_operational_engine
from pdd_backend.jobs.operational_inputs import (
    inspect_stock_readiness,
    publish_item_logistics,
)
from pdd_backend.jobs.daily_decas import run_daily_decas
from pdd_backend.jobs.backlog import (
    ActiveImportsPreventBacklog,
    publish_current_backlog,
)


@task(name="PDD - Publicar datos logisticos de articulos")
def publish_item_logistics_task(
    business_date: date,
    created_by: str,
    scope_version_uuid: str | None = None,
    calculation_run_uuid: str | None = None,
) -> dict:
    source_settings = Settings.from_env()
    target_settings = OperationalSettings.from_env()
    scope_uuid = source_settings.require_scope_uuid(
        UUID(scope_version_uuid) if scope_version_uuid else None
    )
    source_engine = build_engine(source_settings)
    target_engine = build_operational_engine(target_settings)
    try:
        return publish_item_logistics(
            source_engine=source_engine,
            source_settings=source_settings,
            target_engine=target_engine,
            target_settings=target_settings,
            business_date=business_date,
            scope_version_uuid=scope_uuid,
            created_by=created_by,
            calculation_run_uuid=(
                UUID(calculation_run_uuid) if calculation_run_uuid else None
            ),
        ).serializable()
    finally:
        target_engine.dispose()
        source_engine.dispose()


@flow(name="PDD - Publicar datos logisticos en stock_management", log_prints=True)
def pdd_publish_item_logistics_flow(
    business_date: date,
    created_by: str,
    scope_version_uuid: str | None = None,
    calculation_run_uuid: str | None = None,
) -> dict:
    logger = get_run_logger()
    result = publish_item_logistics_task(
        business_date,
        created_by,
        scope_version_uuid,
        calculation_run_uuid,
    )
    logger.info(
        "Datos logisticos publicados: corrida=%s, registros=%s, calidad=%s",
        result["calculation_run_uuid"],
        result["published_rows"],
        result["quality_counts"],
    )
    return {"item_logistics": result}


@task(name="PDD - Diagnosticar fuente de stock")
def inspect_stock_readiness_task(
    expected_through: date,
    scope_version_uuid: str | None = None,
) -> dict:
    settings = Settings.from_env()
    scope_uuid = settings.require_scope_uuid(
        UUID(scope_version_uuid) if scope_version_uuid else None
    )
    engine = build_engine(settings)
    try:
        return inspect_stock_readiness(
            engine,
            scope_uuid,
            expected_through,
            settings.origin_cd,
        ).serializable()
    finally:
        engine.dispose()


@flow(name="PDD - Diagnosticar preparacion de stock", log_prints=True)
def pdd_stock_readiness_flow(
    expected_through: date,
    scope_version_uuid: str | None = None,
) -> dict:
    logger = get_run_logger()
    result = inspect_stock_readiness_task(expected_through, scope_version_uuid)
    logger.info(
        "Diagnostico stock: estado=%s, fecha=%s, sucursales=%s/%s, CD=%s/%s, "
        "pares_sucursal_excluida=%s, faltantes_no_explicados=%s, "
        "sucursales_excluidas=%s, oc_as_of=%s, oc_positivas=%s, "
        "oc_negativas_excluidas=%s, bloqueos=%s",
        result["status"],
        result["stock_date"],
        result["covered_pairs"],
        result["scope_pairs"],
        result["covered_cd_articles"],
        result["scope_articles"],
        result["excluded_branch_pairs"],
        result["unexplained_missing_pairs"],
        result["excluded_branches"],
        result["open_po_as_of_ts"],
        result["open_po_positive_lines"],
        result["open_po_excluded_negative_lines"],
        result["blockers"],
    )
    return {"stock_readiness": result}


@task(name="PDD - Construir posiciones y necesidades D y S")
def daily_decas_task(
    business_date: date,
    stock_date: date,
    pdvb_calculation_run_uuid: str,
    logistics_calculation_run_uuid: str,
    configuration_version_uuid: str,
    created_by: str,
    scope_version_uuid: str | None = None,
    calculation_run_uuid: str | None = None,
) -> dict:
    source_settings = Settings.from_env()
    target_settings = OperationalSettings.from_env()
    scope_uuid = source_settings.require_scope_uuid(
        UUID(scope_version_uuid) if scope_version_uuid else None
    )
    source_engine = build_engine(source_settings)
    target_engine = build_operational_engine(target_settings)
    try:
        logger = get_run_logger()
        return run_daily_decas(
            source_engine=source_engine,
            source_settings=source_settings,
            target_engine=target_engine,
            target_settings=target_settings,
            business_date=business_date,
            stock_date=stock_date,
            scope_version_uuid=scope_uuid,
            pdvb_calculation_run_uuid=UUID(pdvb_calculation_run_uuid),
            logistics_calculation_run_uuid=UUID(logistics_calculation_run_uuid),
            configuration_version_uuid=UUID(configuration_version_uuid),
            created_by=created_by,
            calculation_run_uuid=(
                UUID(calculation_run_uuid) if calculation_run_uuid else None
            ),
            progress=logger.info,
        ).serializable()
    finally:
        target_engine.dispose()
        source_engine.dispose()


@flow(name="PDD - Calcular posiciones y necesidades D y S", log_prints=True)
def pdd_daily_decas_flow(
    business_date: date,
    stock_date: date,
    pdvb_calculation_run_uuid: str,
    logistics_calculation_run_uuid: str,
    configuration_version_uuid: str,
    created_by: str,
    scope_version_uuid: str | None = None,
    calculation_run_uuid: str | None = None,
) -> dict:
    logger = get_run_logger()
    result = daily_decas_task(
        business_date,
        stock_date,
        pdvb_calculation_run_uuid,
        logistics_calculation_run_uuid,
        configuration_version_uuid,
        created_by,
        scope_version_uuid,
        calculation_run_uuid,
    )
    logger.info(
        "DAILY_DECAS completado: corrida=%s, fecha_stock=%s, posiciones=%s, necesidades=%s, "
        "stock_cd=%s, pdvb_bloqueados_excluidos=%s",
        result["calculation_run_uuid"],
        result["stock_date"],
        result["branch_positions"],
        result["need_rows"],
        result["cd_positions"],
        result["excluded_blocked_pdvb"],
    )
    return {"daily_decas": result}


@task(name="PDD - Consolidar y publicar backlog DECAS")
def publish_backlog_task(
    daily_calculation_run_uuid: str,
    created_by: str,
    calculation_run_uuid: str | None = None,
) -> dict:
    target_settings = OperationalSettings.from_env()
    target_engine = build_operational_engine(target_settings)
    try:
        try:
            result = publish_current_backlog(
                target_engine=target_engine,
                target_settings=target_settings,
                source_daily_run_uuid=UUID(daily_calculation_run_uuid),
                created_by=created_by,
                calculation_run_uuid=(
                    UUID(calculation_run_uuid) if calculation_run_uuid else None
                ),
            ).serializable()
        except ActiveImportsPreventBacklog as exc:
            get_run_logger().warning(
                "DAILY_DECAS quedo calculado, pero el backlog no se reemplazo: %s",
                exc,
            )
            try:
                emit_event(
                    event="pdd.backlog.held_active_imports",
                    resource={"prefect.resource.id": "pdd.backlog.active_imports"},
                    payload={
                        "target_database": target_settings.pg_database,
                        "source_daily_run_uuid": daily_calculation_run_uuid,
                        "active_imports": exc.count,
                    },
                )
            except Exception as event_exc:
                get_run_logger().warning(
                    "No se pudo emitir alerta de backlog retenido: %s", event_exc
                )
            return {
                "status": "HELD_ACTIVE_IMPORTS",
                "active_imports": exc.count,
                "source_daily_run_uuid": daily_calculation_run_uuid,
                "target_database": target_settings.pg_database,
            }
        if result["excluded_directed_count"]:
            logger = get_run_logger()
            logger.warning(
                "Backlog publicado con %s lineas E/C/A omitidas (%s unidades) "
                "sin contexto DAILY_DECAS; necesidades abiertas para correccion. "
                "Detalle en pdd_calculation_run.summary.excluded_directed_lines; "
                "muestra=%s",
                result["excluded_directed_count"],
                result["excluded_directed_open_quantity"],
                result["excluded_directed_sample"],
            )
            try:
                emit_event(
                    event="pdd.backlog.directed_lines_excluded",
                    resource={"prefect.resource.id": "pdd.backlog.directed_coverage"},
                    payload={
                        "target_database": result["target_database"],
                        "calculation_run_uuid": result["calculation_run_uuid"],
                        "excluded_directed_count": result["excluded_directed_count"],
                        "excluded_directed_open_quantity": result["excluded_directed_open_quantity"],
                    },
                )
            except Exception as exc:
                logger.warning("No se pudo emitir alerta de backlog: %s", exc)
        return result
    finally:
        target_engine.dispose()


@flow(name="PDD - Publicar backlog DECAS vigente", log_prints=True)
def pdd_publish_backlog_flow(
    daily_calculation_run_uuid: str,
    created_by: str,
    calculation_run_uuid: str | None = None,
) -> dict:
    logger = get_run_logger()
    result = publish_backlog_task(
        daily_calculation_run_uuid,
        created_by,
        calculation_run_uuid,
    )
    logger.info(
        "Backlog DECAS publicado: corrida=%s, snapshot=%s, lineas=%s, "
        "fuentes=%s, totales=%s, frescura=%s",
        result["calculation_run_uuid"],
        result["snapshot_version"],
        result["backlog_lines"],
        result["allocation_rows"],
        result["type_totals"],
        result["freshness_counts"],
    )
    return {"backlog": result}
