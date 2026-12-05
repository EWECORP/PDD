"""Camino temporal Prefect para publicar importaciones PDD en SGM/Valkimia."""

from __future__ import annotations

import os
from pathlib import Path
from uuid import UUID

from dotenv import load_dotenv
from prefect import flow, get_run_logger

from pdd_backend.config import OperationalSettings
from pdd_backend.db import build_operational_engine
from pdd_backend.jobs.sgm_bridge import (
    BRIDGE_ROUTE_VERSION,
    assert_sgm_datasource,
    build_dmz_engine,
    load_candidates,
    preflight_dmz,
    process_line,
    reconcile_line,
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
    if not 1 <= max_lines <= 20:
        raise ValueError("max_lines debe estar entre 1 y 20")
    if execute and reconcile_only:
        raise ValueError("execute y reconcile_only son excluyentes")
    trip_id = UUID(trip_uuid) if trip_uuid else None
    line_id = UUID(line_uuid) if line_uuid else None
    source_adapter = adapter_code.strip()
    if source_adapter != "VALKIMIA":
        raise ValueError("El puente actual solo admite adapter_code=VALKIMIA")

    settings = OperationalSettings.from_env()
    environment = settings.target_environment
    allowed_supplier_ids = _allowed_supplier_ids(environment)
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
        if environment == "PROD" and not _enabled("PDD_BRIDGE_ALLOW_BATCH_PROD"):
            if trip_id is None or line_id is None or max_lines != 1:
                raise RuntimeError(
                    "Piloto PROD exige trip_uuid, line_uuid y max_lines=1; "
                    "lotes requieren PDD_BRIDGE_ALLOW_BATCH_PROD=true"
                )
        if environment == "PROD" and trip_id is None:
            if not _enabled("PDD_BRIDGE_ALLOW_UNSCOPED_PROD"):
                raise RuntimeError(
                    "PROD exige trip_uuid; el intervalo necesita habilitar "
                    "PDD_BRIDGE_ALLOW_UNSCOPED_PROD tras el piloto"
                )
            if max_lines > 5:
                raise RuntimeError("El intervalo PROD admite como maximo 5 lineas")
    if reconcile_only and line_id is None:
        raise RuntimeError("La conciliacion manual exige line_uuid explicito")

    pg_engine = build_operational_engine(settings)
    dmz_engine = None
    try:
        lines, issues = load_candidates(
            pg_engine, environment, source_adapter, max_lines,
            trip_id, line_id, remote_environment, allowed_supplier_ids,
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
            "supplier_scope": (
                list(allowed_supplier_ids)
                if allowed_supplier_ids is not None else "ALL" if environment == "PROD" else "UNRESTRICTED_TEST"
            ),
            "selected": len(lines),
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
            "Puente %s version=%s: ambiente=%s, importaciones=%s, lineas=%s, incidencias=%s",
            result["mode"], BRIDGE_ROUTE_VERSION, environment,
            source_adapter, len(lines), len(issues),
        )
        if not execute and not reconcile_only:
            return result
        if issues:
            raise RuntimeError(f"Preflight de lineas fallido: {issues}")
        if not lines:
            return result

        dmz_engine = build_dmz_engine()
        preflight_dmz(dmz_engine)
        if environment == "PROD":
            assert_sgm_datasource(
                dmz_engine,
                deployment_route["PDD_BRIDGE_DEPLOYMENT_SGM_DATASOURCE"],
            )
        for line in lines:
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
        return result
    finally:
        if dmz_engine is not None:
            dmz_engine.dispose()
        pg_engine.dispose()
