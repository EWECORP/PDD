"""Preflight de solo lectura del puente PDD desde el runtime Windows DMZ."""

from __future__ import annotations

import os
from pathlib import Path

import pyodbc
from dotenv import load_dotenv
from sqlalchemy import text

from pdd_backend.jobs.sgm_bridge import (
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
    if (source, remote) != ("TEST", "PROD"):
        raise RuntimeError(f"Ambientes inesperados: origen={source}, destino={remote}")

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
            f"origen={source} destino={remote} driver={driver} "
            f"base={identity['database_name']} "
            f"login={identity['login_name']} usuario={identity['database_user']} "
            f"sgm={linked_row['data_source']} rpc_out=1 "
            "permisos=OK procedimientos=OK vista_vk=OK"
        )
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
