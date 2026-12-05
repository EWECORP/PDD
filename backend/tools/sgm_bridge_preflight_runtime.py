"""Preflight de solo lectura del puente PDD desde el runtime Windows DMZ."""

from __future__ import annotations

import os
from pathlib import Path

import pyodbc
import yaml
from dotenv import load_dotenv
from sqlalchemy import text

from pdd_backend.config import OperationalSettings
from pdd_backend.db import build_operational_engine
from pdd_backend.flows.sgm_bridge import _allowed_supplier_ids
from pdd_backend.jobs.sgm_bridge import (
    BRIDGE_ROUTE_VERSION,
    build_dmz_engine,
    linked_server_name,
    preflight_dmz,
)


BACKEND_DIR = Path(__file__).resolve().parents[1]
EXPECTED_PARAMETERS = {
    "SD03_TRANSF_ALTA_DETALLE": {
        "@m_conection": False,
        "@c_accion": False,
        "@c_articulo": False,
        "@c_sucu_dest": False,
        "@c_sucu_orig": False,
        "@q_bultos": False,
        "@q_factor": False,
        "@q_bultos_orig": False,
        "@q_factor_orig": False,
        "@f_alta": False,
        "@m_alta_prioridad": False,
        "@vchusuario": False,
        "@vchterminal": False,
        "@u_id_sincro": True,
        "@vchmensaje": True,
        "@forzartransf": False,
    },
    "SD03_GERENCIA_SINCRO_IDA_VK": {
        "@pc_articulo": False,
        "@pterminal": False,
        "@vchmensaje": True,
    },
}


def main() -> None:
    env_path = Path(
        os.getenv("PDD_BRIDGE_ENV_PATH", str(BACKEND_DIR / ".env.sgm-bridge"))
    )
    if not env_path.is_file():
        raise RuntimeError(f"No existe el archivo de configuracion: {env_path}")
    load_dotenv(env_path, override=True)

    driver = os.getenv("PDD_BRIDGE_SQL_DRIVER", "").strip()
    if not driver:
        raise RuntimeError("Falta configurar PDD_BRIDGE_SQL_DRIVER")
    if driver not in pyodbc.drivers():
        raise RuntimeError(f"No esta instalado el controlador ODBC configurado: {driver}")
    source = os.getenv("PDD_OPERATIONAL_TARGET_ENV", "").upper()
    remote = os.getenv("PDD_BRIDGE_REMOTE_ENVIRONMENT", "").upper()
    if (source, remote) not in {("TEST", "PROD"), ("PROD", "PROD")}:
        raise RuntimeError(f"Ambientes inesperados: origen={source}, destino={remote}")
    supplier_ids = _allowed_supplier_ids(source)
    settings = OperationalSettings.from_env()
    if settings.target_environment != source:
        raise RuntimeError("Entorno PostgreSQL distinto del origen del puente")
    prod_route = None
    if source == "PROD":
        manifest = yaml.safe_load(
            (BACKEND_DIR / "prefect.dmz-bridge.yaml").read_text(encoding="utf-8")
        )
        deployment = next(
            item for item in manifest["deployments"]
            if item["name"] == "PDD_SGM_BRIDGE_PROD_MANUAL"
        )
        prod_route = deployment["work_pool"]["job_variables"]["env"]
        if (prod_route["PDD_BRIDGE_DEPLOYMENT_SOURCE_ENV"] != source
                or prod_route["PDD_BRIDGE_DEPLOYMENT_REMOTE_ENV"] != remote
                or prod_route["PDD_BRIDGE_DEPLOYMENT_PG_HOST"].lower()
                != settings.pg_host.lower()
                or prod_route["PDD_BRIDGE_DEPLOYMENT_DMZ_HOST"].lower()
                != os.getenv("PDD_BRIDGE_SQL_SERVER", "").strip().lower()):
            raise RuntimeError("Ruta PROD del .env difiere del deployment DMZ")
    pg_engine = build_operational_engine(settings)
    try:
        with pg_engine.connect() as connection:
            pg_database = connection.scalar(text("SELECT current_database()"))
        if pg_database != settings.pg_database:
            raise RuntimeError("El origen PostgreSQL resolvio una base inesperada")
    finally:
        pg_engine.dispose()

    engine = build_dmz_engine()
    try:
        preflight_dmz(engine)
        with engine.connect() as connection:
            identity = connection.execute(text("""
                SELECT DB_NAME() AS database_name,
                       ORIGINAL_LOGIN() AS login_name,
                       USER_NAME() AS database_user
            """)).mappings().one()
            permissions = connection.execute(text("""
                SELECT HAS_PERMS_BY_NAME(N'repl.TRANSF_CONNEXA_IN', N'OBJECT', N'SELECT') AS stage_select,
                       HAS_PERMS_BY_NAME(N'repl.TRANSF_CONNEXA_IN', N'OBJECT', N'INSERT') AS stage_insert,
                       HAS_PERMS_BY_NAME(N'repl.TRANSF_CONNEXA_IN', N'OBJECT', N'UPDATE') AS stage_update,
                       HAS_PERMS_BY_NAME(N'repl.PDD_BRIDGE_LINE', N'OBJECT', N'SELECT') AS ledger_select,
                       HAS_PERMS_BY_NAME(N'repl.PDD_BRIDGE_LINE', N'OBJECT', N'INSERT') AS ledger_insert,
                       HAS_PERMS_BY_NAME(N'repl.PDD_BRIDGE_LINE', N'OBJECT', N'UPDATE') AS ledger_update,
                       HAS_PERMS_BY_NAME(N'repl.V_VALKIMIA_ESTADO_TRANFERENCIAS', N'OBJECT', N'SELECT') AS vk_select
            """)).mappings().one()
            if any(value != 1 for value in permissions.values()):
                raise RuntimeError(f"Permisos SQL incompletos: {dict(permissions)}")

            linked = linked_server_name()
            linked_row = connection.execute(text("""
                SELECT data_source, is_data_access_enabled, is_rpc_out_enabled
                FROM sys.servers WHERE name = :name
            """), {"name": linked[1:-1]}).mappings().one_or_none()
            if linked_row is None or linked_row["is_data_access_enabled"] != 1 or linked_row["is_rpc_out_enabled"] != 1:
                raise RuntimeError(f"Linked server no disponible para lectura/RPC: {linked}")
            if (prod_route is not None
                    and str(linked_row["data_source"] or "").strip().lower()
                    != prod_route["PDD_BRIDGE_DEPLOYMENT_SGM_DATASOURCE"].lower()):
                raise RuntimeError("Linked server apunta a otro SGM")

            procedures = connection.execute(text(f"""
                SELECT p.name AS procedure_name, s.name AS schema_name,
                       prm.name AS parameter_name, prm.is_output
                FROM {linked}.[DiarcoP].[sys].[procedures] AS p
                JOIN {linked}.[DiarcoP].[sys].[schemas] AS s
                  ON s.schema_id = p.schema_id
                JOIN {linked}.[DiarcoP].[sys].[parameters] AS prm
                  ON prm.object_id = p.object_id
                WHERE p.name IN (N'SD03_TRANSF_ALTA_DETALLE',
                                 N'SD03_GERENCIA_SINCRO_IDA_VK')
            """)).mappings().all()
            found: dict[str, dict[str, bool]] = {}
            for row in procedures:
                if row["schema_name"].lower() != "dbo":
                    continue
                name = row["procedure_name"].upper()
                found.setdefault(name, {})[row["parameter_name"].lower()] = bool(row["is_output"])
            for name, expected in EXPECTED_PARAMETERS.items():
                if any(found.get(name, {}).get(parameter) is not is_output
                       for parameter, is_output in expected.items()):
                    missing = {
                        parameter: is_output
                        for parameter, is_output in expected.items()
                        if found.get(name, {}).get(parameter) is not is_output
                    }
                    raise RuntimeError(f"Firma remota incompatible en {name}: {missing}")

            connection.execute(text("""
                SELECT TOP (1) INIId
                FROM repl.V_VALKIMIA_ESTADO_TRANFERENCIAS
            """)).all()

        print(
            "PREFLIGHT_OK "
            f"version={BRIDGE_ROUTE_VERSION} origen={source} destino={remote} "
            f"pg={pg_database} proveedores="
            f"{','.join(map(str, supplier_ids)) if supplier_ids is not None else 'ALL' if source == 'PROD' else 'TEST'} "
            f"driver={driver} "
            f"base={identity['database_name']} "
            f"login={identity['login_name']} usuario={identity['database_user']} "
            f"sgm={linked_row['data_source']} rpc_out=1 "
            "permisos=OK procedimientos=OK vista_vk=OK"
        )
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
