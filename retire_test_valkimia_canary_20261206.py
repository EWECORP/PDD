"""Retira el viaje canario de TEST sin borrar sus dos referencias en SGM PROD.

Sin argumentos: preflight de solo lectura. --simulate ejecuta y revierte la
transaccion. --apply requiere reconocer el seguimiento de los canarios PROD.
El script nunca abre una conexion a SGM ni a CONNEXA PROD.
"""

from __future__ import annotations

import argparse
import asyncio
import json
from decimal import Decimal
from pathlib import Path

import asyncpg
from dotenv import dotenv_values


IMPORT_UUID = "736f60f0-0f32-4ddf-9a76-a5148e04f8d0"
TRIP_UUID = "021f5590-887c-4170-a177-35ae3a92a4ef"
PLAN_UUID = "ae61056d-f3b0-4464-893d-9bffdbbf2533"
REMOTE_CANARIES = {
    "99b40124-c796-4061-8287-3d2fbfbd9851": ("10346451", "167154918"),
    "ff8e22e9-622f-4bc6-bef2-d7a722aa4123": ("10346440", "167154907"),
}
ACTOR = "pdd.test.retire.20261206"
REASON = (
    "Retiro de viaje canario TEST: 207 lineas no enviadas canceladas; "
    "2 lineas publicadas en SGM/Valkimia PROD conservan sus referencias "
    "y requieren seguimiento operativo VKM"
)


async def count_updated(conn: asyncpg.Connection, sql: str, *args: object) -> int:
    return int(await conn.fetchval(
        f"WITH changed AS ({sql} RETURNING 1) SELECT count(*) FROM changed", *args
    ))


async def preflight(conn: asyncpg.Connection, lock: bool) -> dict:
    if await conn.fetchval("SELECT current_database()") != "connexa_platform_test":
        raise RuntimeError("La conexion no apunta a connexa_platform_test")
    header = await conn.fetchrow("""
        SELECT i.valkimia_import_id, i.valkimia_import_uuid, i.status,
               i.origin_cd, i.line_count, i.total_imported_quantity,
               i.total_prepared_quantity, t.dispatch_trip_id,
               t.dispatch_trip_uuid, t.status AS trip_status,
               p.dispatch_plan_id, p.dispatch_plan_uuid, p.status AS plan_status
        FROM stock_management.pdd_valkimia_import i
        JOIN stock_management.pdd_dispatch_trip t
          ON t.dispatch_trip_id=i.dispatch_trip_id
        JOIN stock_management.pdd_dispatch_plan p
          ON p.dispatch_plan_id=t.dispatch_plan_id
        WHERE i.valkimia_import_uuid=$1::uuid
    """ + (" FOR UPDATE OF i,t,p" if lock else ""), IMPORT_UUID)
    if not header or (
        header["valkimia_import_id"] != 18
        or header["status"] != "PENDING"
        or header["origin_cd"] != 41
        or str(header["dispatch_trip_uuid"]) != TRIP_UUID
        or header["trip_status"] != "PUBLISH_PENDING"
        or str(header["dispatch_plan_uuid"]) != PLAN_UUID
        or header["plan_status"] != "PARTIALLY_PUBLISHED"
        or header["line_count"] != 209
        or header["total_imported_quantity"] != Decimal("20193")
        or header["total_prepared_quantity"] != 0
    ):
        raise RuntimeError("La importacion, el viaje o el plan cambiaron")
    active = await conn.fetchval("""
        SELECT count(*) FROM stock_management.pdd_valkimia_import
        WHERE origin_cd=41 AND status IN ('PENDING','ACCEPTED','PARTIAL')
    """)
    if active != 1:
        raise RuntimeError(f"Hay {active} importaciones activas; se esperaba una")
    trip_count = await conn.fetchval("""
        SELECT count(*) FROM stock_management.pdd_dispatch_trip
        WHERE dispatch_plan_id=$1
    """, header["dispatch_plan_id"])
    import_count = await conn.fetchval("""
        SELECT count(*) FROM stock_management.pdd_valkimia_import
        WHERE dispatch_trip_id=$1
    """, header["dispatch_trip_id"])
    if trip_count != 1 or import_count != 1:
        raise RuntimeError("El plan o viaje estan compartidos")
    lines = await conn.fetch("""
        SELECT l.valkimia_import_line_id, l.valkimia_import_line_uuid,
               l.imported_quantity, l.status_id, l.external_reference,
               l.external_line_reference, l.accepted_quantity,
               l.prepared_quantity, l.dispatched_quantity,
               l.delivered_quantity, l.cancelled_quantity,
               l.rejected_quantity, tl.dispatch_trip_line_id,
               tl.status AS trip_line_status, tl.planned_quantity,
               tl.published_quantity, tl.accepted_quantity AS trip_accepted,
               tl.prepared_quantity AS trip_prepared,
               tl.dispatched_quantity AS trip_dispatched,
               tl.delivered_quantity AS trip_delivered,
               tl.cancelled_quantity AS trip_cancelled,
               tl.rejected_quantity AS trip_rejected
        FROM stock_management.pdd_valkimia_import_line l
        JOIN stock_management.pdd_dispatch_trip_line tl
          ON tl.dispatch_trip_line_id=l.dispatch_trip_line_id
        WHERE l.valkimia_import_id=$1
        ORDER BY l.valkimia_import_line_id
    """ + (" FOR UPDATE OF l,tl" if lock else ""), header["valkimia_import_id"])
    if len(lines) != 209 or sum(
        (line["imported_quantity"] for line in lines), Decimal(0)
    ) != Decimal("20193"):
        raise RuntimeError("Cambiaron las 209 lineas o la cantidad total")
    unsent_ids: list[int] = []
    unsent_trip_ids: list[int] = []
    sent: dict[str, tuple[str, str]] = {}
    for line in lines:
        if line["status_id"] != 1 or any(line[field] != 0 for field in (
            "accepted_quantity", "prepared_quantity", "dispatched_quantity",
            "delivered_quantity", "cancelled_quantity", "rejected_quantity",
            "trip_accepted", "trip_prepared", "trip_dispatched",
            "trip_delivered", "trip_cancelled", "trip_rejected",
        )) or line["planned_quantity"] != line["imported_quantity"]:
            raise RuntimeError(f"Linea con ejecucion o cantidad distinta: {line['valkimia_import_line_uuid']}")
        refs = (line["external_reference"], line["external_line_reference"])
        if refs == (None, None):
            if line["trip_line_status"] != "PUBLISH_PENDING" or line["published_quantity"] not in (
                Decimal(0), line["planned_quantity"]
            ):
                raise RuntimeError("Linea no enviada con estado inesperado")
            unsent_ids.append(line["valkimia_import_line_id"])
            unsent_trip_ids.append(line["dispatch_trip_line_id"])
        elif None not in refs:
            if line["trip_line_status"] != "PUBLISHED" or line["published_quantity"] != line["planned_quantity"]:
                raise RuntimeError("Canario publicado con estado inesperado")
            sent[str(line["valkimia_import_line_uuid"])] = (str(refs[0]), str(refs[1]))
        else:
            raise RuntimeError("Linea con una sola referencia externa")
    if len(unsent_ids) != 207 or sent != REMOTE_CANARIES:
        raise RuntimeError(f"La distribucion 207/2 o los IDs externos cambiaron: {sent}")
    status_rows = await conn.fetch("""
        SELECT id,name FROM stock_management.pdd_valkimia_import_line_status
        WHERE id IN (1,7)
    """)
    if {row["id"]: row["name"] for row in status_rows} != {1: "IMPORTED", 7: "CANCELLED"}:
        raise RuntimeError("Catalogo de estados distinto del esperado")
    for table in ("pdd_execution_event", "pdd_valkimia_batch_event", "pdd_valkimia_dispatch"):
        count = await conn.fetchval(
            f"SELECT count(*) FROM stock_management.{table} WHERE valkimia_import_id=$1",
            header["valkimia_import_id"],
        )
        if count:
            raise RuntimeError(f"Actividad adicional en {table}: {count}")
    messages = await conn.fetch("""
        SELECT integration_message_id,status,attempt_count,processed_at,
               interface_code,direction,message_type
        FROM stock_management.pdd_integration_message
        WHERE payload_reference=$1
    """ + (" FOR UPDATE" if lock else ""), f"pdd_valkimia_import:{IMPORT_UUID}")
    if len(messages) != 1 or (
        messages[0]["status"] != "PENDING" or messages[0]["attempt_count"] != 0
        or messages[0]["processed_at"] is not None
        or messages[0]["interface_code"] != "VALKIMIA_LEGACY"
        or messages[0]["direction"] != "OUTBOUND"
        or messages[0]["message_type"] != "VALKIMIA_IMPORT_REQUESTED"
    ):
        raise RuntimeError("El mensaje de salida cambio")
    stops = await conn.fetch("""
        SELECT dispatch_trip_stop_id,status
        FROM stock_management.pdd_dispatch_trip_stop
        WHERE dispatch_trip_id=$1
    """ + (" FOR UPDATE" if lock else ""), header["dispatch_trip_id"])
    if not stops or any(stop["status"] != "PLANNED" for stop in stops):
        raise RuntimeError("Paradas con estado inesperado")
    alloc = await conn.fetchrow("""
        SELECT count(*) AS n,
               count(*) FILTER (WHERE prepared_allocated_quantity <> 0
                   OR dispatched_allocated_quantity <> 0
                   OR cancelled_allocated_quantity <> 0) AS progressed
        FROM stock_management.pdd_dispatch_line_allocation
        WHERE dispatch_trip_line_id=ANY($1::bigint[])
    """, unsent_trip_ids)
    if alloc["progressed"]:
        raise RuntimeError("Hay asignaciones con avance en lineas no enviadas")
    return {
        "import_id": header["valkimia_import_id"],
        "trip_id": header["dispatch_trip_id"],
        "plan_id": header["dispatch_plan_id"],
        "message_id": messages[0]["integration_message_id"],
        "unsent_ids": unsent_ids,
        "unsent_trip_ids": unsent_trip_ids,
        "stop_ids": [stop["dispatch_trip_stop_id"] for stop in stops],
        "allocation_count": alloc["n"],
    }


async def apply_retirement(conn: asyncpg.Connection, state: dict) -> dict[str, int]:
    changed = {}
    changed["allocations"] = await count_updated(conn, """
        UPDATE stock_management.pdd_dispatch_line_allocation
           SET cancelled_allocated_quantity=planned_allocated_quantity,
               updated_at=clock_timestamp()
         WHERE dispatch_trip_line_id=ANY($1::bigint[])
           AND prepared_allocated_quantity=0 AND dispatched_allocated_quantity=0
           AND cancelled_allocated_quantity=0
    """, state["unsent_trip_ids"])
    changed["unsent_import_lines"] = await count_updated(conn, """
        UPDATE stock_management.pdd_valkimia_import_line
           SET status_id=7, cancelled_quantity=imported_quantity,
               last_updated_at=clock_timestamp(), row_version=row_version+1
         WHERE valkimia_import_line_id=ANY($1::bigint[])
           AND status_id=1 AND external_reference IS NULL
           AND external_line_reference IS NULL
    """, state["unsent_ids"])
    changed["unsent_trip_lines"] = await count_updated(conn, """
        UPDATE stock_management.pdd_dispatch_trip_line
           SET status='CANCELLED', published_quantity=0,
               cancelled_quantity=planned_quantity,
               updated_at=clock_timestamp(), row_version=row_version+1
         WHERE dispatch_trip_line_id=ANY($1::bigint[])
           AND status='PUBLISH_PENDING'
    """, state["unsent_trip_ids"])
    changed["stops"] = await count_updated(conn, """
        UPDATE stock_management.pdd_dispatch_trip_stop
           SET status='CANCELLED', updated_at=clock_timestamp(),
               row_version=row_version+1
         WHERE dispatch_trip_stop_id=ANY($1::bigint[]) AND status='PLANNED'
    """, state["stop_ids"])
    changed["trip"] = await count_updated(conn, """
        UPDATE stock_management.pdd_dispatch_trip
           SET status='CANCELLED', updated_at=clock_timestamp(),
               row_version=row_version+1
         WHERE dispatch_trip_id=$1 AND status='PUBLISH_PENDING'
    """, state["trip_id"])
    changed["plan"] = await count_updated(conn, """
        UPDATE stock_management.pdd_dispatch_plan
           SET status='CANCELLED', cancelled_by=$2,
               cancelled_at=clock_timestamp(), cancellation_reason=$3,
               updated_at=clock_timestamp(), row_version=row_version+1
         WHERE dispatch_plan_id=$1 AND status='PARTIALLY_PUBLISHED'
    """, state["plan_id"], ACTOR, REASON)
    audit = json.dumps({"test_retirement": {
        "actor": ACTOR, "reason": REASON,
        "remote_prod_canaries_retained": REMOTE_CANARIES,
    }})
    changed["import"] = await count_updated(conn, """
        UPDATE stock_management.pdd_valkimia_import
           SET status='CANCELLED',
               detail=coalesce(detail,'{}'::jsonb) || $2::jsonb
         WHERE valkimia_import_id=$1 AND status='PENDING'
    """, state["import_id"], audit)
    changed["outbox"] = await count_updated(conn, """
        UPDATE stock_management.pdd_integration_message
           SET status='DEAD_LETTER', next_attempt_at=NULL,
               processed_at=clock_timestamp(), error_detail=$2
         WHERE integration_message_id=$1 AND status='PENDING'
           AND attempt_count=0
    """, state["message_id"], REASON)
    expected = {
        "allocations": state["allocation_count"],
        "unsent_import_lines": 207, "unsent_trip_lines": 207,
        "stops": len(state["stop_ids"]), "trip": 1, "plan": 1,
        "import": 1, "outbox": 1,
    }
    if changed != expected:
        raise RuntimeError(f"Conteos de actualizacion inesperados: {changed}")
    active = await conn.fetchval("""
        SELECT count(*) FROM stock_management.pdd_valkimia_import
        WHERE origin_cd=41 AND status IN ('PENDING','ACCEPTED','PARTIAL')
    """)
    if active:
        raise RuntimeError(f"Persisten {active} importaciones activas")
    preserved = await conn.fetch("""
        SELECT l.valkimia_import_line_uuid, l.external_reference,
               l.external_line_reference, tl.status
        FROM stock_management.pdd_valkimia_import_line l
        JOIN stock_management.pdd_dispatch_trip_line tl
          ON tl.dispatch_trip_line_id=l.dispatch_trip_line_id
        WHERE l.valkimia_import_id=$1
          AND l.external_reference IS NOT NULL
    """, state["import_id"])
    if {
        str(row["valkimia_import_line_uuid"]): (
            str(row["external_reference"]), str(row["external_line_reference"])
        ) for row in preserved if row["status"] == "PUBLISHED"
    } != REMOTE_CANARIES:
        raise RuntimeError("Las referencias de los canarios cambiaron")
    return changed


async def verify_retirement(conn: asyncpg.Connection) -> None:
    if await conn.fetchval("SELECT current_database()") != "connexa_platform_test":
        raise RuntimeError("La conexion no apunta a connexa_platform_test")
    row = await conn.fetchrow("""
        SELECT i.status AS import_status, t.status AS trip_status,
               p.status AS plan_status,
               count(l.valkimia_import_line_id) AS lines,
               count(*) FILTER (WHERE l.status_id=7 AND l.external_reference IS NULL
                   AND l.external_line_reference IS NULL AND
                   l.cancelled_quantity=l.imported_quantity) AS cancelled_unsent,
               count(*) FILTER (WHERE l.status_id=1 AND tl.status='PUBLISHED'
                   AND l.external_reference IS NOT NULL
                   AND l.external_line_reference IS NOT NULL) AS preserved_canaries
        FROM stock_management.pdd_valkimia_import i
        JOIN stock_management.pdd_dispatch_trip t
          ON t.dispatch_trip_id=i.dispatch_trip_id
        JOIN stock_management.pdd_dispatch_plan p
          ON p.dispatch_plan_id=t.dispatch_plan_id
        JOIN stock_management.pdd_valkimia_import_line l
          ON l.valkimia_import_id=i.valkimia_import_id
        JOIN stock_management.pdd_dispatch_trip_line tl
          ON tl.dispatch_trip_line_id=l.dispatch_trip_line_id
        WHERE i.valkimia_import_uuid=$1::uuid
        GROUP BY i.status,t.status,p.status
    """, IMPORT_UUID)
    if not row or (
        row["import_status"], row["trip_status"], row["plan_status"],
        row["lines"], row["cancelled_unsent"], row["preserved_canaries"],
    ) != ("CANCELLED", "CANCELLED", "CANCELLED", 209, 207, 2):
        raise RuntimeError(f"Retiro incompleto: {dict(row) if row else None}")
    active = await conn.fetchval("""
        SELECT count(*) FROM stock_management.pdd_valkimia_import
        WHERE origin_cd=41 AND status IN ('PENDING','ACCEPTED','PARTIAL')
    """)
    outbox = await conn.fetchval("""
        SELECT status FROM stock_management.pdd_integration_message
        WHERE payload_reference=$1
    """, f"pdd_valkimia_import:{IMPORT_UUID}")
    if active != 0 or outbox != "DEAD_LETTER":
        raise RuntimeError(f"Persisten bloqueos: importaciones={active}, outbox={outbox}")
    print("VERIFY_OK TEST: 0 importaciones activas; 207 lineas canceladas; "
          "2 canarios PROD conservados; outbox desactivado")


async def main(mode: str) -> None:
    env = dotenv_values(Path(__file__).parent / "backend" / ".env")
    conn = await asyncpg.connect(
        host=env["PGP_TEST_HOST"], port=int(env.get("PGP_TEST_PORT") or 5432),
        database=env["PGP_TEST_DB"], user=env["PGP_TEST_USER"],
        password=env["PGP_TEST_PASSWORD"], timeout=10, command_timeout=30,
    )
    transaction = conn.transaction(readonly=mode in {"check", "verify"})
    finished = False
    try:
        await transaction.start()
        if mode == "verify":
            await verify_retirement(conn)
            await transaction.rollback()
            finished = True
            return
        state = await preflight(conn, lock=mode != "check")
        print(f"PREFLIGHT_OK import={IMPORT_UUID} sin_enviar=207 canarios_prod=2 ")
        if mode == "check":
            await transaction.rollback()
            finished = True
            return
        changed = await apply_retirement(conn, state)
        print("Cambios validados:", changed)
        if mode == "apply":
            await transaction.commit()
            finished = True
            print("TEST_RETIREMENT_COMMITTED; referencias remotas PROD conservadas")
        else:
            await transaction.rollback()
            finished = True
            print("SIMULACION_OK; transaccion revertida")
    except BaseException:
        if not finished:
            await transaction.rollback()
        raise
    finally:
        await conn.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--simulate", action="store_true")
    group.add_argument("--apply", action="store_true")
    group.add_argument("--verify", action="store_true")
    parser.add_argument("--acknowledge-prod-canaries", action="store_true")
    args = parser.parse_args()
    if args.apply and not args.acknowledge_prod_canaries:
        parser.error("--apply requiere --acknowledge-prod-canaries")
    mode = "apply" if args.apply else "simulate" if args.simulate else "verify" if args.verify else "check"
    asyncio.run(main(mode))
