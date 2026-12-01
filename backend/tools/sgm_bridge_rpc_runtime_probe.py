"""Prueba de RPC solo lectura del mismo camino pyodbc usado por el puente."""

from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

from pdd_backend.jobs.sgm_bridge import (
    BRIDGE_ROUTE_VERSION,
    _remote_select,
    build_dmz_engine,
    linked_server_name,
)


BACKEND_DIR = Path(__file__).resolve().parents[1]


def main() -> None:
    env_path = Path(os.getenv(
        "PDD_BRIDGE_ENV_PATH", str(BACKEND_DIR / ".env.sgm-bridge")
    ))
    if not env_path.is_file():
        raise RuntimeError(f"No existe el .env del puente: {env_path}")
    load_dotenv(env_path, override=True)

    engine = build_dmz_engine()
    try:
        result = _remote_select(
            engine,
            f"EXEC (N'USE [DiarcoP]; SELECT DB_NAME() AS remote_database') "
            f"AT {linked_server_name()};",
            (),
            {"remote_database"},
        )
    finally:
        engine.dispose()
    if result["remote_database"] != "DiarcoP":
        raise RuntimeError("RPC SGM resolvio una base distinta de DiarcoP")
    print(f"RPC_RUNTIME_OK version={BRIDGE_ROUTE_VERSION} remote_database=DiarcoP")


if __name__ == "__main__":
    main()
