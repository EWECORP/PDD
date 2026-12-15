"""Camino temporal Prefect para publicar importaciones PDD en SGM/Valkimia."""

from __future__ import annotations

import os
from contextlib import ExitStack
from pathlib import Path
from uuid import UUID

from dotenv import load_dotenv
from prefect import flow, get_run_logger

from pdd_backend.config import OperationalSettings
from pdd_backend.db import build_operational_engine
from pdd_backend.jobs.sgm_bridge import (
    BRIDGE_ROUTE_VERSION,
    assert_no_pending_article,
    assert_active_rollout_branches,
    assert_legacy_branches_clean,
    assert_sgm_datasource,
    bridge_line_status,
    build_dmz_engine,
    find_open_vk_conflicts,
    load_candidates,
    load_trip_package,
    preflight_dmz,
    process_line,
    reconcile_line,
    resolve_plan_trip,
    trip_execution_lock,
)


def _enabled(name: str) -> bool:
    return os.getenv(name, "").strip().lower() in {"true", "1", "yes", "on"}


def _allowed_supplier_ids(environment: str) -> tuple[int, ...] | None:
    """El alcance productivo se administra en el entorno del worker."""
    if environment != "PROD":
        return None
    raw = os.getenv("PDD_BRIDGE_ALLOWED_SUPPLIER_IDS", "").strip()
    if raw.upper() == "ALL":
        if not _enabled("PDD_BRIDGE_ALLOW_ALL_SUPPLIERS"):
            raise RuntimeError("Todos los proveedores requieren habilitacion explicita")
        return None
    if not raw:
        raise RuntimeError("PROD requiere PDD_BRIDGE_ALLOWED_SUPPLIER_IDS")
    parts = [part.strip() for part in raw.split(",")]
    if any(not part.isdecimal() or int(part) <= 0 for part in parts):
        raise ValueError("Lista de proveedores invalida: usar codigos enteros positivos")
    ids = tuple(int(part) for part in parts)
    if len(ids) != len(set(ids)):
        raise ValueError("Lista de proveedores con codigos duplicados")
    limit = int(os.getenv("PDD_BRIDGE_SUPPLIER_LIMIT", "5"))
    if not 1 <= limit <= 1000 or len(ids) > limit:
        raise ValueError("La lista supera PDD_BRIDGE_SUPPLIER_LIMIT")
    return ids


def _allowed_branch_ids(environment: str) -> tuple[int, ...] | None:
    if environment != "PROD":
        return None
    raw = os.getenv("PDD_BRIDGE_ALLOWED_BRANCH_IDS", "").strip()
    if not raw:
        raise RuntimeError("PROD requiere PDD_BRIDGE_ALLOWED_BRANCH_IDS")
    parts = [part.strip() for part in raw.split(",")]
    if any(not part.isdecimal() or not 1 <= int(part) <= 999 for part in parts):
        raise ValueError("Lista de sucursales invalida: usar codigos 1..999")
    ids = tuple(int(part) for part in parts)
    if len(ids) != len(set(ids)) or len(ids) > 20:
        raise ValueError("Lista de sucursales duplicada o mayor que 20")
    return ids


def _load_bridge_environment() -> None:
    path_value = os.getenv("PDD_BRIDGE_ENV_PATH")
    if not path_value:
        return
    path = Path(path_value)
    if not path.is_file():
        raise RuntimeError(f"No existe PDD_BRIDGE_ENV_PATH: {path}")
    load_dotenv(path, override=True)


@flow(name="PDD - Puente controlado Connexa SGM Valkimia", log_prints=True)
def pdd_sgm_bridge_flow(
    trip_uuid: str | None = None,
    plan_code: str | None = None,
    trip_code: str | None = None,
    line_uuid: str | None = None,
    adapter_code: str = "VALKIMIA",
    max_lines: int = 1,
    execute: bool = False,
    reconcile_only: bool = False,
) -> dict:
    """Vista previa por defecto; el envio exige gates de ambiente independientes.

    `execute=True` habilita escritura solo si la configuracion de despliegue
    valida expresamente el camino SGM y la sincronizacion nativa a Valkimia.
    `reconcile_only=True` consulta evidencia y no invoca altas remotas.
    """
    logger = get_run_logger()
    # Estas identidades vienen del deployment y se capturan antes de cargar
    # el .env del puente, que puede sobreescribir otras variables del worker.
    deployment_route = {
        name: os.getenv(name, "").strip()
        for name in (
            "PDD_BRIDGE_DEPLOYMENT_SOURCE_ENV",
            "PDD_BRIDGE_DEPLOYMENT_REMOTE_ENV",
            "PDD_BRIDGE_DEPLOYMENT_PG_HOST",
            "PDD_BRIDGE_DEPLOYMENT_DMZ_HOST",
            "PDD_BRIDGE_DEPLOYMENT_SGM_DATASOURCE",
        )
    }
    _load_bridge_environment()
    if not 1 <= max_lines <= 1000:
        raise ValueError("max_lines debe estar entre 1 y 1000")
    if execute and reconcile_only:
        raise ValueError("execute y reconcile_only son excluyentes")
    trip_id = UUID(trip_uuid) if trip_uuid else None
    line_id = UUID(line_uuid) if line_uuid else None
    if trip_code and not plan_code:
        raise ValueError("trip_code requiere plan_code")
    source_adapter = adapter_code.strip()
    if source_adapter != "VALKIMIA":
        raise ValueError("El puente actual solo admite adapter_code=VALKIMIA")

    settings = OperationalSettings.from_env()
    environment = settings.target_environment
    if environment != "PROD" and max_lines > 20:
        raise ValueError("Fuera de PROD max_lines no puede superar 20")
    allowed_supplier_ids = _allowed_supplier_ids(environment)
    allowed_branch_ids = _allowed_branch_ids(environment)
    remote_environment = os.getenv(
        "PDD_BRIDGE_REMOTE_ENVIRONMENT", environment
    ).strip().upper()
    if remote_environment not in {"TEST", "DESA", "PROD"}:
        raise RuntimeError("PDD_BRIDGE_REMOTE_ENVIRONMENT invalido")
    if (deployment_route["PDD_BRIDGE_DEPLOYMENT_SOURCE_ENV"]
            and deployment_route["PDD_BRIDGE_DEPLOYMENT_SOURCE_ENV"] != environment):
        raise RuntimeError("Origen CONNEXA distinto del deployment")
    if (deployment_route["PDD_BRIDGE_DEPLOYMENT_REMOTE_ENV"]
            and deployment_route["PDD_BRIDGE_DEPLOYMENT_REMOTE_ENV"] != remote_environment):
        raise RuntimeError("Destino SGM distinto del deployment")
    if environment == "PROD":
        if trip_id is None and not plan_code:
            raise RuntimeError("El puente PROD requiere plan_code o trip_uuid")
        if (deployment_route["PDD_BRIDGE_DEPLOYMENT_SOURCE_ENV"] != "PROD"
                or deployment_route["PDD_BRIDGE_DEPLOYMENT_REMOTE_ENV"] != "PROD"
                or remote_environment != "PROD"):
            raise RuntimeError("Ruta PROD exige CONNEXA PROD -> SGM PROD")
        if (not deployment_route["PDD_BRIDGE_DEPLOYMENT_PG_HOST"]
                or settings.pg_host.strip().lower()
                != deployment_route["PDD_BRIDGE_DEPLOYMENT_PG_HOST"].lower()):
            raise RuntimeError("Host PostgreSQL PROD distinto del deployment")
        if (not deployment_route["PDD_BRIDGE_DEPLOYMENT_DMZ_HOST"]
                or os.getenv("PDD_BRIDGE_SQL_SERVER", "").strip().lower()
                != deployment_route["PDD_BRIDGE_DEPLOYMENT_DMZ_HOST"].lower()):
            raise RuntimeError("Host data-sync PROD distinto del deployment")
        if not deployment_route["PDD_BRIDGE_DEPLOYMENT_SGM_DATASOURCE"]:
            raise RuntimeError("Falta identidad SGM PROD en el deployment")
    if execute:
        if not _enabled("PDD_BRIDGE_ENABLE_WRITES"):
            raise RuntimeError("Publicacion deshabilitada: PDD_BRIDGE_ENABLE_WRITES")
        if not _enabled("PDD_BRIDGE_SGM_CALL_CONFIRMED"):
            raise RuntimeError("Falta validar SP de alta SGM en este ambiente")
        if not _enabled("PDD_BRIDGE_NATIVE_VK_CONFIRMED"):
            raise RuntimeError("Falta validar sincronizacion SGM -> VK por articulo")
        if not (
            _enabled("PDD_BRIDGE_SGM_ENTRY_DISABLED")
            or _enabled("PDD_BRIDGE_VKM_MANUAL_CONFLICT_HANDLING_CONFIRMED")
        ):
            raise RuntimeError(
                "Falta confirmar pausa de altas SGM o resolucion manual VKM "
                "de transferencias competidoras identificadas por CONNEXA"
            )
        if not _enabled("PDD_BRIDGE_QUANTITY_MAPPING_CONFIRMED"):
            raise RuntimeError("Falta validar conversion UNIT -> bultos/factor con SGM")
        if not _enabled("PDD_BRIDGE_API_PUBLISHER_DISABLED"):
            raise RuntimeError(
                "El publicador API/outbox debe estar desactivado para este adapter "
                "antes de usar el puente Prefect"
            )
        if not _enabled("PDD_BRIDGE_LEGACY_RETURNS_CONFIRMED"):
            raise RuntimeError(
                "Falta confirmar que los retornos legacy ignoran filas sin "
                "connexa_header_uuid/connexa_detail_uuid"
            )
        if remote_environment != environment:
            raise RuntimeError(
                "Cruce de ambientes deshabilitado para escrituras: "
                "CONNEXA y SGM deben ser del mismo entorno"
            )
        if not os.getenv("PDD_BRIDGE_SGM_LINKED_SERVER"):
            raise RuntimeError("Informar linked server SGM validado para este ambiente")
        if environment == "PROD":
            if line_id is not None:
                raise RuntimeError(
                    "PROD publica el viaje completo: omitir line_uuid en execute"
                )
            if not _enabled("PDD_BRIDGE_ALLOW_TRIP_PACKAGE_PROD"):
                raise RuntimeError(
                    "El envio del viaje completo requiere "
                    "PDD_BRIDGE_ALLOW_TRIP_PACKAGE_PROD=true"
                )
    if reconcile_only and line_id is None:
        raise RuntimeError("La conciliacion manual exige line_uuid explicito")

    pg_engine = build_operational_engine(settings)
    dmz_engine = None
    stack = ExitStack()
    try:
        resolved_trip_code = None
        if plan_code:
            resolved_trip_id, resolved_trip_code = resolve_plan_trip(
                pg_engine, plan_code, trip_code,
            )
            if trip_id is not None and trip_id != resolved_trip_id:
                raise ValueError("trip_uuid no pertenece al plan_code indicado")
            trip_id = resolved_trip_id
        if environment == "PROD" and execute:
            stack.enter_context(trip_execution_lock(pg_engine, trip_id))
        package = None
        if environment == "PROD" and not reconcile_only:
            package = load_trip_package(
                pg_engine, trip_id, remote_environment, allowed_supplier_ids,
                max_lines, line_id, allowed_branch_ids,
            )
            lines = list(package.pending_lines)
            issues = list(package.issues)
        else:
            lines, issues = load_candidates(
                pg_engine, environment, source_adapter, max_lines,
                trip_id, line_id, remote_environment, allowed_supplier_ids,
                allowed_branch_ids,
            )
            seen_pairs: set[tuple[int, int, int]] = set()
            for line in lines:
                pair = (line.origin_cd, line.sucursal, line.articulo)
                if pair in seen_pairs:
                    issues.append({
                        "line_uuid": str(line.line_uuid),
                        "reason": "El lote contiene dos lineas del mismo articulo/sucursal; "
                                  "SGM podria consolidarlas",
                    })
                seen_pairs.add(pair)
        result = {
            "route_version": BRIDGE_ROUTE_VERSION,
            "environment": environment,
            "remote_environment": remote_environment,
            "mode": "RECONCILE" if reconcile_only else "EXECUTE" if execute else "PREVIEW",
            "adapter_code": source_adapter,
            "plan_code": plan_code.strip().upper() if plan_code else None,
            "trip_code": resolved_trip_code,
            "trip_uuid": str(trip_id) if trip_id else None,
            "branch_scope": list(allowed_branch_ids) if allowed_branch_ids else None,
            "supplier_scope": (
                list(allowed_supplier_ids)
                if allowed_supplier_ids is not None else "ALL" if environment == "PROD" else "UNRESTRICTED_TEST"
            ),
            "selected": len(lines),
            "trip_line_count": package.total_lines if package else None,
            "already_confirmed": package.confirmed_lines if package else None,
            "package_status": (
                "BLOCKED" if package and issues else
                "PUBLISHED" if package and not lines else
                "READY" if package else None
            ),
            "issues": issues,
            "lines": [
                {
                    "import_uuid": str(line.import_uuid),
                    "line_uuid": str(line.line_uuid),
                    "trip_uuid": str(line.trip_uuid),
                    "articulo": line.articulo,
                    "supplier_id": line.supplier_id,
                    "sucursal": line.sucursal,
                    "quantity": str(line.quantity),
                    "q_bultos": str(line.q_bultos),
                    "q_factor": line.q_factor,
                    "sgm_user": "CONNEXA",
                    "sgm_terminal": line.terminal,
                }
                for line in lines
            ],
            "outcomes": [],
        }
        logger.info(
            "Puente %s version=%s: ambiente=%s, viaje=%s, total=%s, "
            "confirmadas=%s, pendientes=%s, incidencias=%s, paquete=%s",
            result["mode"], BRIDGE_ROUTE_VERSION, environment, trip_id,
            result["trip_line_count"], result["already_confirmed"],
            len(lines), len(issues), result["package_status"],
        )
        if not execute and not reconcile_only:
            return result
        if issues:
            raise RuntimeError(f"Preflight de lineas fallido: {issues}")
        if not lines:
            return result

        if environment == "PROD" and execute:
            assert_active_rollout_branches(pg_engine, package.branches)
        dmz_engine = build_dmz_engine()
        preflight_dmz(dmz_engine)
        if environment == "PROD":
            assert_sgm_datasource(
                dmz_engine,
                deployment_route["PDD_BRIDGE_DEPLOYMENT_SGM_DATASOURCE"],
            )
        if environment == "PROD" and execute:
            assert_legacy_branches_clean(dmz_engine, package.branches)
            remote_issues = []
            vk_conflicts = find_open_vk_conflicts(dmz_engine, lines)
            for line in lines:
                if (line.sucursal, line.articulo) in vk_conflicts:
                    remote_issues.append({
                        "line_uuid": str(line.line_uuid),
                        "reason": (
                            "VKM ya tiene una necesidad activa o con estado no reconocido para "
                            f"sucursal {line.sucursal}, articulo {line.articulo}"
                        ),
                    })
                    continue
                ledger = bridge_line_status(dmz_engine, line)
                status = str(ledger["status"]) if ledger else None
                if status in {"UNKNOWN", "SGM_CALLING", "VK_CALLING"}:
                    remote_issues.append({
                        "line_uuid": str(line.line_uuid),
                        "reason": f"Ledger remoto ambiguo: {status}",
                    })
                elif status in {None, "RESERVED"}:
                    try:
                        assert_no_pending_article(dmz_engine, line)
                    except Exception as exc:
                        remote_issues.append({
                            "line_uuid": str(line.line_uuid),
                            "reason": f"Preflight SGM: {exc}",
                        })
            if remote_issues:
                raise RuntimeError(
                    f"Paquete bloqueado antes del primer alta: {remote_issues}"
                )
        for line in lines:
            if environment == "PROD" and execute:
                assert_active_rollout_branches(pg_engine, (line.sucursal,))
            outcome = (
                reconcile_line(dmz_engine, pg_engine, line)
                if reconcile_only else process_line(dmz_engine, pg_engine, line)
            )
            result["outcomes"].append(outcome)
            logger.info(
                "Linea %s: estado=%s, u_id_sincro=%s, INIId=%s",
                outcome["line_uuid"], outcome["status"],
                outcome.get("sgm_id"), outcome.get("ini_id"),
            )
            if outcome["status"] not in {"VK_OK", "NOT_STAGED"}:
                raise RuntimeError(
                    f"Puente detenido en {line.line_uuid}: {outcome['status']}; "
                    f"{outcome.get('reason', '')}; consultar ledger DMZ y "
                    "reconciliar antes de continuar"
                )
        if environment == "PROD" and execute:
            final_package = load_trip_package(
                pg_engine, trip_id, remote_environment, allowed_supplier_ids,
                max_lines, allowed_branch_ids=allowed_branch_ids,
            )
            if (final_package.issues or final_package.pending_lines
                    or final_package.confirmed_lines != final_package.total_lines):
                raise RuntimeError(
                    "El viaje no quedo completamente publicado; "
                    f"confirmadas={final_package.confirmed_lines}, "
                    f"total={final_package.total_lines}, "
                    f"incidencias={list(final_package.issues)}"
                )
            result["package_status"] = "PUBLISHED"
            result["already_confirmed"] = final_package.confirmed_lines
            logger.info(
                "Viaje %s publicado completo: %s/%s lineas confirmadas",
                trip_id, final_package.confirmed_lines, final_package.total_lines,
            )
        return result
    finally:
        try:
            stack.close()
        finally:
            if dmz_engine is not None:
                dmz_engine.dispose()
            pg_engine.dispose()
