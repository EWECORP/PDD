"""Publicacion controlada PDD -> SGM -> Valkimia desde importaciones existentes.

El flujo no ejecuta los SP globales de repl.TRANSF_CONNEXA_IN. La tabla se usa
como evidencia legacy con estados PDD_BRIDGE que esos SP no reclaman.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Any, Iterator
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import URL, Engine, bindparam, create_engine, text


BRIDGE_STATE = "PDD_BRIDGE"
BRIDGE_ROUTE_VERSION = "branch-plan-code-20261215-r9"
VK_SOURCE = r"[DIARCO-VKMSQL\SQL2008R2].[VALKIMIA].[dbo].[IntNecIN]"
ART = ZoneInfo("America/Argentina/Buenos_Aires")
LINKED_SERVER_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_-]{0,63}$")
PLAN_CODE_RE = re.compile(r"^PD-\d{4}-\d{2}-\d{2}-\d+$")


@dataclass(frozen=True)
class BridgeLine:
    environment: str
    import_uuid: UUID
    line_uuid: UUID
    trip_uuid: UUID
    trip_line_uuid: UUID
    origin_cd: int
    sucursal: int
    articulo: int
    quantity: Decimal
    units_per_package: Decimal
    uom: str
    requested_at: datetime
    remote_environment: str = "TEST"
    supplier_id: int | None = None

    @property
    def terminal(self) -> str:
        # Diez caracteres: identifica la linea creada en T058 y el staging.
        return "P" + self.line_uuid.hex[:9].upper()

    @property
    def q_bultos(self) -> Decimal:
        return self.quantity / self.units_per_package

    @property
    def q_factor(self) -> int:
        return int(self.units_per_package)

    @property
    def payload_hash(self) -> str:
        payload = {
            "environment": self.environment,
            "remoteEnvironment": self.remote_environment,
            "importUuid": str(self.import_uuid),
            "lineUuid": str(self.line_uuid),
            "tripUuid": str(self.trip_uuid),
            "tripLineUuid": str(self.trip_line_uuid),
            "originCd": self.origin_cd,
            "sucursal": self.sucursal,
            "articulo": self.articulo,
            "quantity": str(self.quantity),
            "unitsPerPackage": str(self.units_per_package),
            "uom": self.uom,
        }
        return hashlib.sha256(
            json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()


@dataclass(frozen=True)
class TripPackage:
    trip_uuid: UUID
    trip_status: str | None
    total_lines: int
    confirmed_lines: int
    pending_lines: tuple[BridgeLine, ...]
    issues: tuple[dict[str, str], ...]
    branches: tuple[int, ...] = ()


def _decimal(value: Any, field: str) -> Decimal:
    try:
        parsed = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise ValueError(f"{field} no es decimal valido") from exc
    if not parsed.is_finite():
        raise ValueError(f"{field} debe ser finito")
    return parsed


def validate_line(line: BridgeLine) -> None:
    if line.environment not in {"TEST", "DESA", "PROD"}:
        raise ValueError("Ambiente de linea invalido")
    if line.remote_environment not in {"TEST", "DESA", "PROD"}:
        raise ValueError("Ambiente remoto invalido")
    if line.origin_cd != 41:
        raise ValueError("El puente solo admite CD 41")
    if not 1 <= line.articulo <= 999999 or not 1 <= line.sucursal <= 999:
        raise ValueError("Articulo o sucursal fuera del rango legacy")
    if line.supplier_id is not None and line.supplier_id <= 0:
        raise ValueError("Proveedor primario invalido")
    if line.uom != "UNIT":
        raise ValueError("El puente legacy aun no admite KG/pesables")
    if line.quantity <= 0 or line.quantity.as_tuple().exponent < -6:
        raise ValueError("Cantidad invalida o con mas de seis decimales")
    if line.quantity >= Decimal("10000000000"):
        raise ValueError("Cantidad fuera de q_requerida DECIMAL(13,3)")
    if line.requested_at.tzinfo is None:
        raise ValueError("requested_at debe tener zona horaria")
    if line.units_per_package != line.units_per_package.to_integral_value():
        raise ValueError("unitsPerPackage debe ser entero para el SP legacy")
    if not 1 <= line.units_per_package <= 999:
        raise ValueError("unitsPerPackage fuera del rango VK DECIMAL(3,0)")
    if line.q_bultos <= 0 or line.q_bultos >= Decimal("10000000000"):
        raise ValueError("q_bultos fuera de DECIMAL(13,3)")
    if line.q_bultos != line.q_bultos.quantize(Decimal("0.001")):
        raise ValueError("La cantidad no se representa sin redondeo en bultos")
    if line.quantity != line.quantity.quantize(Decimal("0.001")):
        raise ValueError("La cantidad no se representa sin redondeo en q_requerida")


SOURCE_SQL = text("""
    SELECT i.valkimia_import_uuid, i.status AS import_status,
           i.origin_cd, i.requested_at, i.adapter_code,
           l.valkimia_import_line_uuid, l.imported_quantity,
           l.units_per_package,
           l.codigo_articulo, l.sucursal,
           tl.dispatch_trip_line_uuid, tl.c_proveedor_primario,
           tl.uom, tl.planned_quantity,
           tl.published_quantity, tl.status AS trip_line_status,
           t.dispatch_trip_uuid, t.status AS trip_status,
           p.status AS plan_status,
           s.sucursal AS stop_sucursal
    FROM stock_management.pdd_valkimia_import_line AS l
    JOIN stock_management.pdd_valkimia_import AS i
      ON i.valkimia_import_id = l.valkimia_import_id
    JOIN stock_management.pdd_dispatch_trip_line AS tl
      ON tl.dispatch_trip_line_id = l.dispatch_trip_line_id
    JOIN stock_management.pdd_dispatch_trip AS t
      ON t.dispatch_trip_id = tl.dispatch_trip_id
     AND t.dispatch_trip_id = i.dispatch_trip_id
    JOIN stock_management.pdd_dispatch_plan AS p
      ON p.dispatch_plan_id = t.dispatch_plan_id
    JOIN stock_management.pdd_dispatch_trip_stop AS s
      ON s.dispatch_trip_stop_id = tl.dispatch_trip_stop_id
     AND (i.dispatch_trip_stop_id IS NULL OR i.dispatch_trip_stop_id = s.dispatch_trip_stop_id)
    WHERE i.status = 'PENDING'
      AND i.adapter_code = :adapter_code
      AND l.external_reference IS NULL
      AND l.external_line_reference IS NULL
      AND (
          (tl.published_quantity = 0 AND tl.status IN ('RESERVED','PUBLISH_PENDING'))
          OR (tl.published_quantity = tl.planned_quantity
              AND tl.status = 'PUBLISH_PENDING')
      )
      AND p.status IN ('APPROVED','PARTIALLY_PUBLISHED')
      AND t.status IN ('APPROVED','PUBLISH_PENDING')
      AND (CAST(:trip_uuid AS uuid) IS NULL
           OR t.dispatch_trip_uuid = CAST(:trip_uuid AS uuid))
      AND (CAST(:line_uuid AS uuid) IS NULL
           OR l.valkimia_import_line_uuid = CAST(:line_uuid AS uuid))
      AND (CAST(:supplier_filter AS integer[]) IS NULL
           OR tl.c_proveedor_primario = ANY(CAST(:supplier_filter AS integer[])))
    ORDER BY i.requested_at, i.valkimia_import_id, l.valkimia_import_line_id
    LIMIT :limit
""")


TRIP_PACKAGE_SQL = text("""
    SELECT t.dispatch_trip_uuid, t.status AS trip_status,
           p.status AS plan_status,
           tl.dispatch_trip_line_uuid, tl.dispatch_trip_stop_id,
           tl.c_proveedor_primario, tl.codigo_articulo, tl.sucursal,
           tl.uom, tl.planned_quantity, tl.published_quantity,
           tl.status AS trip_line_status,
           s.sucursal AS stop_sucursal,
           l.valkimia_import_line_uuid, l.imported_quantity,
           l.units_per_package, l.external_reference,
           l.external_line_reference,
           i.valkimia_import_uuid, i.status AS import_status,
           i.adapter_code, i.origin_cd, i.requested_at,
           i.dispatch_trip_id AS import_trip_id,
           i.dispatch_trip_stop_id AS import_stop_id,
           t.dispatch_trip_id
    FROM stock_management.pdd_dispatch_trip AS t
    JOIN stock_management.pdd_dispatch_plan AS p
      ON p.dispatch_plan_id = t.dispatch_plan_id
    JOIN stock_management.pdd_dispatch_trip_line AS tl
      ON tl.dispatch_trip_id = t.dispatch_trip_id
    LEFT JOIN stock_management.pdd_dispatch_trip_stop AS s
      ON s.dispatch_trip_stop_id = tl.dispatch_trip_stop_id
    LEFT JOIN stock_management.pdd_valkimia_import_line AS l
      ON l.dispatch_trip_line_id = tl.dispatch_trip_line_id
    LEFT JOIN stock_management.pdd_valkimia_import AS i
      ON i.valkimia_import_id = l.valkimia_import_id
    WHERE t.dispatch_trip_uuid = CAST(:trip_uuid AS uuid)
    ORDER BY tl.dispatch_trip_line_id
""")


def resolve_plan_trip(
    pg_engine: Engine, plan_code: str, trip_code: str | None = None,
) -> tuple[UUID, str]:
    """Resuelve el identificador visible del plan sin elegir un viaje ambiguo."""
    code = plan_code.strip().upper()
    if not PLAN_CODE_RE.fullmatch(code):
        raise ValueError("plan_code invalido; usar PD-AAAA-MM-DD-NNNN")
    with pg_engine.connect() as connection:
        rows = connection.execute(text("""
            SELECT t.dispatch_trip_uuid, t.trip_code
            FROM stock_management.pdd_dispatch_plan AS p
            JOIN stock_management.pdd_dispatch_trip AS t
              ON t.dispatch_plan_id = p.dispatch_plan_id
            WHERE p.plan_code = :plan_code AND p.origin_cd = 41
            ORDER BY t.trip_code
        """), {"plan_code": code}).mappings().all()
    if not rows:
        raise ValueError(f"Plan {code} sin viajes o inexistente")
    if trip_code:
        selected = [row for row in rows if row["trip_code"] == trip_code.strip().upper()]
        if len(selected) != 1:
            raise ValueError(f"trip_code {trip_code!r} no pertenece al plan {code}")
    elif len(rows) == 1:
        selected = rows
    else:
        choices = ", ".join(str(row["trip_code"]) for row in rows)
        raise ValueError(
            f"Plan {code} tiene {len(rows)} viajes; indicar trip_code: {choices}"
        )
    return UUID(str(selected[0]["dispatch_trip_uuid"])), str(selected[0]["trip_code"])


def assert_active_rollout_branches(
    pg_engine: Engine, branches: tuple[int, ...],
) -> None:
    """Exige corte SGM registrado para todas las sucursales del viaje."""
    if not branches:
        raise RuntimeError("Viaje sin sucursales para validar despliegue")
    with pg_engine.connect() as connection:
        rows = connection.execute(text("""
            SELECT sucursal, status, sgm_creation_disabled_at,
                   sgm_disable_evidence, remote_cleanup_checked_at,
                   remote_cleanup_evidence
            FROM stock_management.pdd_branch_rollout
            WHERE sucursal = ANY(CAST(:branches AS integer[]))
        """), {"branches": list(branches)}).mappings().all()
    active = {
        int(row["sucursal"]) for row in rows
        if row["status"] == "ACTIVE"
        and row["sgm_creation_disabled_at"] is not None
        and str(row["sgm_disable_evidence"] or "").strip()
        and row["remote_cleanup_checked_at"] is not None
        and str(row["remote_cleanup_evidence"] or "").strip()
        and row["remote_cleanup_checked_at"] >= row["sgm_creation_disabled_at"]
    }
    missing = sorted(set(branches) - active)
    if missing:
        raise RuntimeError(
            f"Sucursales sin corte SGM y activacion PDD: {missing}"
        )


def load_trip_package(
    pg_engine: Engine,
    trip_uuid: UUID,
    remote_environment: str,
    allowed_supplier_ids: tuple[int, ...] | None,
    max_lines: int,
    inspected_line_uuid: UUID | None = None,
    allowed_branch_ids: tuple[int, ...] | None = None,
) -> TripPackage:
    """Valida el viaje completo antes de cualquier alta remota."""
    with pg_engine.connect() as connection:
        rows = connection.execute(
            TRIP_PACKAGE_SQL, {"trip_uuid": str(trip_uuid)}
        ).mappings().all()
    issues: list[dict[str, str]] = []
    pending: list[BridgeLine] = []
    confirmed = 0
    seen_pairs: set[tuple[int, int]] = set()
    found_inspected_line = inspected_line_uuid is None
    if not rows:
        issues.append({"line_uuid": "", "reason": "Viaje sin lineas o inexistente"})
    if len(rows) > max_lines:
        issues.append({
            "line_uuid": "",
            "reason": f"Viaje con {len(rows)} lineas supera max_lines={max_lines}",
        })
    for row in rows:
        line_id = str(row["valkimia_import_line_uuid"] or "")
        label = line_id or str(row["dispatch_trip_line_uuid"])
        if inspected_line_uuid is not None and line_id == str(inspected_line_uuid):
            found_inspected_line = True
        try:
            pair = (int(row["sucursal"]), int(row["codigo_articulo"]))
            if pair in seen_pairs:
                raise ValueError("Viaje contiene articulo/sucursal repetido")
            seen_pairs.add(pair)
            if row["valkimia_import_line_uuid"] is None or row["valkimia_import_uuid"] is None:
                raise ValueError("Linea del viaje sin importacion Valkimia")
            if row["stop_sucursal"] is None:
                raise ValueError("Linea del viaje sin parada valida")
            if row["adapter_code"] != "VALKIMIA":
                raise ValueError("Importacion con adapter distinto de VALKIMIA")
            if row["import_trip_id"] != row["dispatch_trip_id"]:
                raise ValueError("Importacion vinculada a otro viaje")
            if (row["import_stop_id"] is not None
                    and row["import_stop_id"] != row["dispatch_trip_stop_id"]):
                raise ValueError("Importacion vinculada a otra parada")
            if row["sucursal"] != row["stop_sucursal"]:
                raise ValueError("Sucursal de linea y parada difieren")
            if (allowed_branch_ids is not None
                    and int(row["sucursal"]) not in allowed_branch_ids):
                raise ValueError("Sucursal fuera de la lista habilitada")
            if _decimal(row["imported_quantity"], "imported_quantity") != _decimal(row["planned_quantity"], "planned_quantity"):
                raise ValueError("Cantidad importada difiere de la linea aprobada")
            line = BridgeLine(
                environment="PROD",
                import_uuid=UUID(str(row["valkimia_import_uuid"])),
                line_uuid=UUID(line_id),
                trip_uuid=trip_uuid,
                trip_line_uuid=UUID(str(row["dispatch_trip_line_uuid"])),
                origin_cd=int(row["origin_cd"]),
                sucursal=int(row["sucursal"]),
                articulo=int(row["codigo_articulo"]),
                quantity=_decimal(row["imported_quantity"], "imported_quantity"),
                units_per_package=_decimal(row["units_per_package"], "units_per_package"),
                uom=str(row["uom"]),
                requested_at=row["requested_at"],
                remote_environment=remote_environment,
                supplier_id=(
                    int(row["c_proveedor_primario"])
                    if row["c_proveedor_primario"] is not None else None
                ),
            )
            validate_line(line)
            if allowed_supplier_ids is not None and line.supplier_id not in allowed_supplier_ids:
                raise ValueError("Proveedor fuera de la lista habilitada")
            references = (
                row["external_reference"] is not None,
                row["external_line_reference"] is not None,
            )
            published = _decimal(row["published_quantity"], "published_quantity")
            planned = _decimal(row["planned_quantity"], "planned_quantity")
            if references == (True, True):
                if row["trip_line_status"] != "PUBLISHED" or published != planned:
                    raise ValueError("Linea con IDs externos pero estado/cantidad no publicados")
                confirmed += 1
                continue
            if references != (False, False):
                raise ValueError("Linea con una sola referencia externa")
            if row["import_status"] != "PENDING":
                raise ValueError("Importacion pendiente de envio no esta PENDING")
            if row["trip_status"] not in {"APPROVED", "PUBLISH_PENDING"}:
                raise ValueError("Viaje pendiente de envio no esta aprobado")
            if row["plan_status"] not in {"APPROVED", "PARTIALLY_PUBLISHED"}:
                raise ValueError("Plan pendiente de envio no esta aprobado")
            if not (
                (published == 0 and row["trip_line_status"] in {"RESERVED", "PUBLISH_PENDING"})
                or (published == planned and row["trip_line_status"] == "PUBLISH_PENDING")
            ):
                raise ValueError("Cantidad o estado de linea no publicable")
            pending.append(line)
        except (ValueError, TypeError, KeyError) as exc:
            issues.append({"line_uuid": label, "reason": str(exc)})
    if not found_inspected_line:
        issues.append({
            "line_uuid": str(inspected_line_uuid),
            "reason": "La linea inspeccionada no pertenece al viaje",
        })
    if rows and confirmed == len(rows) and rows[0]["trip_status"] != "PUBLISHED":
        issues.append({
            "line_uuid": "",
            "reason": "Todas las lineas tienen IDs pero el viaje no esta PUBLISHED",
        })
    return TripPackage(
        trip_uuid=trip_uuid,
        trip_status=str(rows[0]["trip_status"]) if rows else None,
        total_lines=len(rows),
        confirmed_lines=confirmed,
        pending_lines=tuple(pending),
        issues=tuple(issues),
        branches=tuple(sorted({int(row["sucursal"]) for row in rows})),
    )


@contextmanager
def trip_execution_lock(pg_engine: Engine, trip_uuid: UUID) -> Iterator[None]:
    """Impide dos corridas del puente sobre el mismo viaje en paralelo."""
    params = {"trip_uuid": str(trip_uuid)}
    with pg_engine.connect() as connection:
        acquired = connection.scalar(text("""
            SELECT pg_try_advisory_lock(741205, hashtext(:trip_uuid))
        """), params)
        connection.commit()
        if not acquired:
            raise RuntimeError("Otro envio del mismo viaje sigue en ejecucion")
        try:
            yield
        finally:
            connection.scalar(text("""
                SELECT pg_advisory_unlock(741205, hashtext(:trip_uuid))
            """), params)
            connection.commit()


def load_candidates(
    pg_engine: Engine,
    environment: str,
    adapter_code: str,
    limit: int,
    trip_uuid: UUID | None,
    line_uuid: UUID | None,
    remote_environment: str = "TEST",
    allowed_supplier_ids: tuple[int, ...] | None = None,
    allowed_branch_ids: tuple[int, ...] | None = None,
) -> tuple[list[BridgeLine], list[dict[str, str]]]:
    with pg_engine.connect() as connection:
        rows = connection.execute(SOURCE_SQL, {
            "adapter_code": adapter_code,
            "trip_uuid": str(trip_uuid) if trip_uuid else None,
            "line_uuid": str(line_uuid) if line_uuid else None,
            # Una linea explicita se lee aun si esta fuera de la lista, para
            # informar el rechazo en vez de terminar con selected=0.
            "supplier_filter": (
                list(allowed_supplier_ids)
                if allowed_supplier_ids is not None and line_uuid is None else None
            ),
            "limit": limit,
        }).mappings().all()
    lines: list[BridgeLine] = []
    issues: list[dict[str, str]] = []
    for row in rows:
        line_id = str(row["valkimia_import_line_uuid"])
        try:
            if row["sucursal"] != row["stop_sucursal"]:
                raise ValueError("Sucursal de linea y parada difieren")
            if (allowed_branch_ids is not None
                    and int(row["sucursal"]) not in allowed_branch_ids):
                raise ValueError("Sucursal fuera de la lista habilitada")
            if _decimal(row["imported_quantity"], "importedQuantity") != _decimal(
                row["planned_quantity"], "plannedQuantity"
            ):
                raise ValueError("Cantidad importada difiere de la linea aprobada")
            if _decimal(row["published_quantity"], "publishedQuantity") not in {
                Decimal("0"), _decimal(row["planned_quantity"], "plannedQuantity")
            }:
                raise ValueError("Cantidad publicada parcialmente; requiere conciliacion")
            line = BridgeLine(
                environment=environment,
                import_uuid=UUID(str(row["valkimia_import_uuid"])),
                line_uuid=UUID(line_id),
                trip_uuid=UUID(str(row["dispatch_trip_uuid"])),
                trip_line_uuid=UUID(str(row["dispatch_trip_line_uuid"])),
                origin_cd=int(row["origin_cd"]),
                sucursal=int(row["sucursal"]),
                articulo=int(row["codigo_articulo"]),
                quantity=_decimal(row["imported_quantity"], "importedQuantity"),
                units_per_package=_decimal(
                    row["units_per_package"], "units_per_package"
                ),
                uom=str(row["uom"]),
                requested_at=row["requested_at"],
                remote_environment=remote_environment,
                supplier_id=(
                    int(row["c_proveedor_primario"])
                    if row["c_proveedor_primario"] is not None else None
                ),
            )
            validate_line(line)
            if environment == "PROD" and line.supplier_id is None:
                raise ValueError("Proveedor primario faltante en linea aprobada")
            if allowed_supplier_ids is not None and line.supplier_id not in allowed_supplier_ids:
                raise ValueError("Proveedor fuera de la lista habilitada")
            lines.append(line)
        except (ValueError, TypeError, KeyError) as exc:
            issues.append({"line_uuid": line_id, "reason": str(exc)})
    return lines, issues


def build_dmz_engine() -> Engine:
    required = (
        "PDD_BRIDGE_SQL_SERVER", "PDD_BRIDGE_SQL_USER", "PDD_BRIDGE_SQL_PASSWORD"
    )
    missing = [name for name in required if not os.getenv(name)]
    if missing:
        raise RuntimeError(f"Faltan variables SQL del puente: {', '.join(missing)}")
    driver = os.getenv("PDD_BRIDGE_SQL_DRIVER", "ODBC Driver 18 for SQL Server")
    url = URL.create(
        "mssql+pyodbc",
        username=os.environ["PDD_BRIDGE_SQL_USER"],
        password=os.environ["PDD_BRIDGE_SQL_PASSWORD"],
        host=os.environ["PDD_BRIDGE_SQL_SERVER"],
        port=int(os.getenv("PDD_BRIDGE_SQL_PORT", "1433")),
        database="data-sync",
        query={
            "driver": driver,
            "Encrypt": "yes",
            "TrustServerCertificate": os.getenv(
                "PDD_BRIDGE_TRUST_SERVER_CERTIFICATE", "no"
            ),
        },
    )
    return create_engine(
        url, pool_pre_ping=True, future=True, connect_args={"timeout": 10}
    )


def linked_server_name() -> str:
    name = os.getenv("PDD_BRIDGE_SGM_LINKED_SERVER", "DIARCOP001")
    if not LINKED_SERVER_RE.fullmatch(name):
        raise RuntimeError("Nombre de linked server SGM invalido")
    return f"[{name}]"


def preflight_dmz(engine: Engine) -> None:
    with engine.connect() as connection:
        row = connection.execute(text("""
            SELECT DB_NAME() AS database_name,
                   OBJECT_ID(N'repl.PDD_BRIDGE_LINE', N'U') AS bridge_table,
                   COL_LENGTH(N'repl.PDD_BRIDGE_LINE', N'remote_environment') AS remote_environment_column,
                   OBJECT_ID(N'repl.TRANSF_CONNEXA_IN', N'U') AS staging_table,
                   OBJECT_ID(N'repl.V_VALKIMIA_ESTADO_TRANFERENCIAS', N'V') AS vk_view,
                   (SELECT COUNT(*) FROM sys.indexes
                    WHERE object_id=OBJECT_ID(N'repl.PDD_BRIDGE_LINE')
                      AND name IN (N'ux_pdd_bridge_sgm_id',
                                   N'ux_pdd_bridge_ini_id')) AS identity_indexes
        """)).mappings().one()
    if row["database_name"] != "data-sync" or not all(
        row[key] is not None for key in (
            "bridge_table", "remote_environment_column", "staging_table", "vk_view"
        )
    ) or row["identity_indexes"] != 2:
        raise RuntimeError("Preflight DMZ incompleto: revisar base, DDL y vista VK")


def assert_sgm_datasource(engine: Engine, expected: str) -> None:
    """Comprueba el destino real del linked server antes de un RPC productivo."""
    linked = linked_server_name()[1:-1]
    with engine.connect() as connection:
        actual = connection.execute(text("""
            SELECT data_source FROM sys.servers WHERE name=:name
        """), {"name": linked}).scalar_one_or_none()
    if str(actual or "").strip().lower() != expected.strip().lower():
        raise RuntimeError(
            f"Linked server {linked} apunta a {actual!r}; esperado {expected!r}"
        )


def reserve_line(engine: Engine, line: BridgeLine) -> dict[str, Any]:
    """Reserva una identidad antes de cualquier alta remota."""
    with engine.begin() as connection:
        existing = connection.execute(text("""
            SELECT status, payload_hash, staging_id, u_id_sincro, ini_id,
                   remote_environment
            FROM repl.PDD_BRIDGE_LINE WITH (UPDLOCK, HOLDLOCK)
            WHERE environment = :environment
              AND valkimia_import_line_uuid = CONVERT(uniqueidentifier, :line_uuid)
        """), {
            "environment": line.environment, "line_uuid": str(line.line_uuid)
        }).mappings().one_or_none()
        if existing is not None:
            if (existing["payload_hash"].strip() != line.payload_hash
                    or existing["remote_environment"] != line.remote_environment):
                raise RuntimeError(
                    f"IDEMPOTENCY_CONFLICT: payload distinto para {line.line_uuid}"
                )
            return dict(existing)

        stage_id = connection.execute(text("""
            INSERT INTO repl.TRANSF_CONNEXA_IN (
                c_articulo, c_sucu_dest, c_sucu_orig,
                q_requerida, q_bultos, q_factor, f_alta,
                m_alta_prioridad, vchUsuario, vchTerminal, forzarTransf,
                estado, estado_vk, mensaje_error, mensaje_error_vk
            ) OUTPUT inserted.id VALUES (
                :articulo, :sucursal, :origin_cd,
                :quantity, :q_bultos, :q_factor, :f_alta,
                'N', 'CONNEXA', :terminal, 'N',
                :bridge_state, :bridge_state, '', ''
            )
        """), {
            "articulo": line.articulo,
            "sucursal": line.sucursal,
            "origin_cd": line.origin_cd,
            "quantity": line.quantity,
            "q_bultos": line.q_bultos,
            "q_factor": line.q_factor,
            "f_alta": line.requested_at.astimezone(ART).replace(tzinfo=None),
            "terminal": line.terminal,
            "bridge_state": BRIDGE_STATE,
        }).scalar_one()
        connection.execute(text("""
            INSERT INTO repl.PDD_BRIDGE_LINE (
                environment, remote_environment,
                valkimia_import_uuid, valkimia_import_line_uuid,
                dispatch_trip_uuid, dispatch_trip_line_uuid, staging_id,
                terminal, payload_hash, status
            ) VALUES (
                :environment, :remote_environment,
                CONVERT(uniqueidentifier, :import_uuid),
                CONVERT(uniqueidentifier, :line_uuid),
                CONVERT(uniqueidentifier, :trip_uuid),
                CONVERT(uniqueidentifier, :trip_line_uuid),
                :stage_id, :terminal, :payload_hash, 'RESERVED'
            )
        """), {
            "environment": line.environment,
            "remote_environment": line.remote_environment,
            "import_uuid": str(line.import_uuid),
            "line_uuid": str(line.line_uuid),
            "trip_uuid": str(line.trip_uuid),
            "trip_line_uuid": str(line.trip_line_uuid),
            "stage_id": stage_id,
            "terminal": line.terminal,
            "payload_hash": line.payload_hash,
        })
    return {
        "status": "RESERVED", "payload_hash": line.payload_hash,
        "staging_id": stage_id, "u_id_sincro": None, "ini_id": None,
    }


def transition(
    engine: Engine, line: BridgeLine, expected: str, next_status: str,
    *, u_id_sincro: int | None = None, ini_id: int | None = None,
    error_code: str | None = None, error_message: str | None = None,
) -> None:
    with engine.begin() as connection:
        result = connection.execute(text("""
            UPDATE repl.PDD_BRIDGE_LINE
               SET status = :next_status,
                   u_id_sincro = COALESCE(:u_id_sincro, u_id_sincro),
                   ini_id = COALESCE(:ini_id, ini_id),
                   error_code = :error_code,
                   error_message = :error_message,
                   updated_at = sysdatetime()
             WHERE environment = :environment
               AND valkimia_import_line_uuid = CONVERT(uniqueidentifier, :line_uuid)
               AND status = :expected
        """), {
            "next_status": next_status, "u_id_sincro": u_id_sincro,
            "ini_id": ini_id, "error_code": error_code,
            "error_message": (error_message or "")[:255] or None,
            "environment": line.environment, "line_uuid": str(line.line_uuid),
            "expected": expected,
        })
        if result.rowcount != 1:
            raise RuntimeError(
                f"Transicion concurrente o invalida {line.line_uuid}: "
                f"{expected} -> {next_status}"
            )


def update_legacy_staging(
    engine: Engine, line: BridgeLine, *, sgm_id: int | None = None,
    ini_id: int | None = None,
) -> None:
    with engine.begin() as connection:
        if sgm_id is not None:
            connection.execute(text("""
                UPDATE s SET estado='PROCESADO', u_id_sincro=:sgm_id,
                             f_procesado=sysdatetime()
                FROM repl.TRANSF_CONNEXA_IN s
                JOIN repl.PDD_BRIDGE_LINE b ON b.staging_id=s.id
                WHERE b.environment=:environment
                  AND b.valkimia_import_line_uuid=CONVERT(uniqueidentifier,:line_uuid)
                  AND s.estado=:bridge_state
                  AND s.estado_vk=:bridge_state
            """), {
                "sgm_id": sgm_id, "environment": line.environment,
                "line_uuid": str(line.line_uuid), "bridge_state": BRIDGE_STATE,
            })
        if ini_id is not None:
            connection.execute(text("""
                UPDATE s SET estado_vk='PROCESADO', f_procesado_vk=sysdatetime()
                FROM repl.TRANSF_CONNEXA_IN s
                JOIN repl.PDD_BRIDGE_LINE b ON b.staging_id=s.id
                WHERE b.environment=:environment
                  AND b.valkimia_import_line_uuid=CONVERT(uniqueidentifier,:line_uuid)
                  AND s.estado='PROCESADO'
                  AND s.estado_vk=:bridge_state
                  AND b.ini_id=:ini_id
            """), {
                "environment": line.environment, "line_uuid": str(line.line_uuid),
                "bridge_state": BRIDGE_STATE, "ini_id": ini_id,
            })
        stage = connection.execute(text("""
            SELECT s.estado, s.estado_vk, s.u_id_sincro
            FROM repl.TRANSF_CONNEXA_IN AS s
            JOIN repl.PDD_BRIDGE_LINE AS b ON b.staging_id=s.id
            WHERE b.environment=:environment
              AND b.valkimia_import_line_uuid=CONVERT(uniqueidentifier,:line_uuid)
        """), {
            "environment": line.environment, "line_uuid": str(line.line_uuid),
        }).mappings().one_or_none()
        if (stage is None
                or (sgm_id is not None and (
                    stage["estado"] != "PROCESADO"
                    or int(stage["u_id_sincro"] or 0) != sgm_id
                ))
                or (ini_id is not None and (
                    stage["estado"] != "PROCESADO"
                    or stage["estado_vk"] != "PROCESADO"
                ))):
            raise RuntimeError(
                f"Staging legacy inconsistente para {line.line_uuid}; "
                "detener y conciliar antes de continuar"
            )


def _remote_select(engine: Engine, sql: str, params: tuple[Any, ...],
                   expected_columns: set[str]) -> dict[str, Any]:
    """Consume resultsets auxiliares de SP remotos hasta el SELECT final."""
    connection = engine.raw_connection()
    try:
        # La llamada remota modifica autocommit/timeout; no devolver esta
        # conexion al pool para consultas SQLAlchemy posteriores.
        driver_connection = connection.driver_connection
        if driver_connection is None:
            raise RuntimeError("No se obtuvo la conexion pyodbc del puente")
        # detach() deja driver_connection inaccesible desde el proxy, pero
        # la referencia capturada sigue valida hasta connection.close().
        connection.detach()
        driver_connection.autocommit = True
        driver_connection.timeout = int(os.getenv(
            "PDD_BRIDGE_RPC_TIMEOUT_SECONDS", "120"
        ))
        cursor = connection.cursor()
        cursor.execute(sql, params)
        while True:
            if cursor.description:
                columns = [column[0].lower() for column in cursor.description]
                if expected_columns <= set(columns):
                    row = cursor.fetchone()
                    if row is None:
                        raise RuntimeError("SP remoto no devolvio fila de resultado")
                    return dict(zip(columns, row))
            if not cursor.nextset():
                raise RuntimeError("SP remoto no devolvio el resultado esperado")
    finally:
        connection.close()


def call_sgm(engine: Engine, line: BridgeLine) -> tuple[int, int, str]:
    linked = linked_server_name()
    sql = f"""
        SET NOCOUNT ON;
        DECLARE @rc int = -1, @u_id int = 0, @msg varchar(255) = '';
        EXEC @rc = {linked}.[DiarcoP].[dbo].[SD03_TRANSF_ALTA_DETALLE]
            @M_CONECTION='N', @c_accion='A', @c_articulo=?,
            @c_sucu_dest=?, @c_sucu_orig=?, @q_bultos=?, @q_factor=?,
            @Q_BULTOS_ORIG=0, @Q_FACTOR_ORIG=0, @f_alta=?,
            @M_ALTA_PRIORIDAD='N', @vchUsuario='CONNEXA',
            @vchTerminal=?, @U_ID_SINCRO=@u_id OUTPUT,
            @vchMensaje=@msg OUTPUT, @ForzarTransf='N';
        SELECT @rc AS rc, @u_id AS u_id_sincro, @msg AS message;
    """
    result = _remote_select(engine, sql, (
        line.articulo, line.sucursal, line.origin_cd,
        line.q_bultos, line.q_factor,
        line.requested_at.astimezone(ART).replace(tzinfo=None), line.terminal,
    ), {"rc", "u_id_sincro", "message"})
    return int(result["rc"]), int(result["u_id_sincro"] or 0), str(result["message"] or "")


def call_sgm_native_vk(engine: Engine, line: BridgeLine) -> str:
    linked = linked_server_name()
    sql = f"""
        SET NOCOUNT ON;
        DECLARE @msg varchar(255) = '';
        EXEC {linked}.[DiarcoP].[dbo].[SD03_GERENCIA_SINCRO_IDA_VK]
            @pC_ARTICULO=?, @pTerminal=NULL, @vchMensaje=@msg OUTPUT;
        SELECT @msg AS message;
    """
    result = _remote_select(
        engine, sql, (line.articulo,), {"message"}
    )
    return str(result["message"] or "")


def assert_no_pending_article(engine: Engine, line: BridgeLine) -> None:
    """Evita crear T058 si la ruta VK por articulo ya alcanzaria otra fila."""
    linked = linked_server_name()
    with engine.connect() as connection:
        article = connection.execute(text(f"""
            SELECT TOP (2) M_VENDE_POR_PESO
            FROM {linked}.[DiarcoP].[dbo].[T050_ARTICULOS]
            WHERE C_ARTICULO=:articulo
        """), {"articulo": line.articulo}).mappings().all()
        existing = connection.execute(text(f"""
            SELECT TOP (1) U_ID_SINCRO
            FROM {linked}.[DiarcoP].[dbo].[T058_ARTICULOS_TRANSF_PEND]
            WHERE C_ARTICULO=:articulo AND C_SUCU_ORIG=:origin_cd
              AND M_ENVIADO='N'
        """), {
            "articulo": line.articulo, "origin_cd": line.origin_cd,
        }).scalar_one_or_none()
    if len(article) != 1 or str(article[0]["M_VENDE_POR_PESO"] or "").strip() != "N":
        raise RuntimeError("El articulo SGM no es UNIT sin venta por peso")
    if existing is not None:
        raise RuntimeError(
            "SGM ya tiene otra transferencia pendiente del articulo; "
            "no crear la linea PDD"
        )


def find_open_vk_conflicts(
    engine: Engine, lines: tuple[BridgeLine, ...] | list[BridgeLine],
) -> set[tuple[int, int]]:
    """Detecta necesidades VKM activas para el mismo destino/articulo."""
    if not lines:
        return set()
    branches = sorted({line.sucursal for line in lines})
    articles = sorted({line.articulo for line in lines})
    query = text(f"""
        SELECT DISTINCT INIEntId AS sucursal, INIArtId AS articulo
        FROM {VK_SOURCE}
        WHERE INIDepId = 41
          AND INIEntId IN :branches
          AND INIArtId IN :articles
          AND (
                (INIEst IN ('ACO','PRE')
                 AND INICnt1 > ISNULL(INICnt1Rem, 0))
                OR INIEst IS NULL
                OR INIEst NOT IN ('ACO','PRE','REM','ETR')
              )
    """).bindparams(
        bindparam("branches", expanding=True),
        bindparam("articles", expanding=True),
    )
    with engine.connect() as connection:
        rows = connection.execute(query, {
            "branches": branches, "articles": articles,
        }).mappings().all()
    return {
        (int(row["sucursal"]), int(row["articulo"]))
        for row in rows
    }


def assert_legacy_branches_clean(
    engine: Engine, branches: tuple[int, ...],
) -> None:
    """No abrir el piloto mientras sigan transferencias legacy sin resolver."""
    if not branches:
        raise RuntimeError("Falta sucursal para el control SGM/VKM")
    linked = linked_server_name()
    pending_sgm = text(f"""
        SELECT TOP (1) C_SUCU_DEST AS sucursal, U_ID_SINCRO AS sgm_id
        FROM {linked}.[DiarcoP].[dbo].[T058_ARTICULOS_TRANSF_PEND]
        WHERE C_SUCU_ORIG = 41
          AND C_SUCU_DEST IN :branches
          AND M_ENVIADO = 'N'
        ORDER BY U_ID_SINCRO
    """).bindparams(bindparam("branches", expanding=True))
    open_vk = text(f"""
        SELECT TOP (1) INIEntId AS sucursal, INIId AS ini_id
        FROM {VK_SOURCE}
        WHERE INIDepId = 41
          AND INIEntId IN :branches
          AND (
                (INIEst IN ('ACO','PRE')
                 AND INICnt1 > ISNULL(INICnt1Rem, 0))
                OR INIEst IS NULL
                OR INIEst NOT IN ('ACO','PRE','REM','ETR')
              )
          AND RTRIM(ISNULL(INIUsuReg, '')) <> 'CONNEXA'
        ORDER BY INIId
    """).bindparams(bindparam("branches", expanding=True))
    with engine.connect() as connection:
        sgm_row = connection.execute(
            pending_sgm, {"branches": list(branches)}
        ).mappings().one_or_none()
        vk_row = connection.execute(
            open_vk, {"branches": list(branches)}
        ).mappings().one_or_none()
    if sgm_row is not None:
        raise RuntimeError(
            f"SGM conserva transferencia sin enviar en sucursal "
            f"{sgm_row['sucursal']}: {sgm_row['sgm_id']}"
        )
    if vk_row is not None:
        raise RuntimeError(
            f"VKM conserva transferencia legacy activa o con estado no reconocido en sucursal "
            f"{vk_row['sucursal']}: {vk_row['ini_id']}"
        )


def assert_native_vk_scope(engine: Engine, line: BridgeLine, sgm_id: int) -> None:
    """La ruta nativa selecciona por articulo; exigir un unico pendiente propio."""
    linked = linked_server_name()
    with engine.connect() as connection:
        pending = connection.execute(text(f"""
            SELECT TOP (2) U_ID_SINCRO, C_SUCU_DEST, Q_BULTOS,
                   Q_FACTOR, C_TERMINAL, C_USUARIO
            FROM {linked}.[DiarcoP].[dbo].[T058_ARTICULOS_TRANSF_PEND]
            WHERE C_ARTICULO=:articulo AND C_SUCU_ORIG=:origin_cd
              AND M_ENVIADO='N'
            ORDER BY U_ID_SINCRO
        """), {
            "articulo": line.articulo, "origin_cd": line.origin_cd,
        }).mappings().all()
        existing_vk = connection.execute(text("""
            SELECT COUNT_BIG(*)
            FROM repl.V_VALKIMIA_ESTADO_TRANFERENCIAS
            WHERE INIIdSincro=:sgm_id
        """), {"sgm_id": sgm_id}).scalar_one()
    if len(pending) != 1:
        raise RuntimeError(
            "SGM tiene cero o varias transferencias pendientes del articulo; "
            "la ruta nativa no puede aislar esta linea"
        )
    row = pending[0]
    if (int(row["U_ID_SINCRO"]) != sgm_id
            or int(row["C_SUCU_DEST"]) != line.sucursal
            or _decimal(row["Q_BULTOS"], "Q_BULTOS") != line.q_bultos
            or int(row["Q_FACTOR"]) != line.q_factor
            or str(row["C_TERMINAL"] or "").strip() != line.terminal
            or str(row["C_USUARIO"] or "").strip() != "CONNEXA"):
        raise RuntimeError("El unico pendiente SGM no coincide con la linea PDD")
    if int(existing_vk) != 0:
        raise RuntimeError("Ya existe IntNecIN para U_ID_SINCRO; conciliar sin reenvio")


def sgm_is_sent(engine: Engine, sgm_id: int) -> bool:
    linked = linked_server_name()
    with engine.connect() as connection:
        rows = connection.execute(text(f"""
            SELECT TOP (2) M_ENVIADO
            FROM {linked}.[DiarcoP].[dbo].[T058_ARTICULOS_TRANSF_PEND]
            WHERE U_ID_SINCRO=:sgm_id
        """), {"sgm_id": sgm_id}).mappings().all()
    return len(rows) == 1 and str(rows[0]["M_ENVIADO"]).strip() == "S"


def read_vk_row(engine: Engine, line: BridgeLine, sgm_id: int) -> dict[str, Any] | None:
    with engine.connect() as connection:
        rows = connection.execute(text("""
            SELECT TOP (2) INIId, INIIdSincro, INIEst, INIDepId,
                   INIEntId, INIArtId, INIUxB, INICnt1, INICnt2,
                   INICnt1Pre, INICnt1Rem
            FROM repl.V_VALKIMIA_ESTADO_TRANFERENCIAS
            WHERE INIIdSincro=:sgm_id
            ORDER BY INIId
        """), {"sgm_id": sgm_id}).mappings().all()
    if len(rows) != 1:
        return None
    row = dict(rows[0])
    if (
        int(row["INIDepId"]) != line.origin_cd
        or int(row["INIEntId"]) != line.sucursal
        or int(row["INIArtId"]) != line.articulo
        or _decimal(row["INICnt1"], "INICnt1") != line.quantity
        or _decimal(row["INICnt2"], "INICnt2") != 0
        or int(row["INIUxB"]) != line.q_factor
    ):
        return None
    return row


def acknowledge_pg(pg_engine: Engine, line: BridgeLine, sgm_id: int,
                   vk_row: dict[str, Any]) -> None:
    """Registra la publicacion confirmada; no infiere preparacion ni remito."""
    with pg_engine.begin() as connection:
        result = connection.execute(text("""
            UPDATE stock_management.pdd_valkimia_import_line AS l
               SET external_reference=:sgm_id,
                   external_line_reference=:ini_id,
                   last_external_status=:external_status,
                   last_external_updated_at=clock_timestamp(),
                   last_polled_at=clock_timestamp(),
                   last_updated_at=clock_timestamp(),
                   row_version=l.row_version+1
              FROM stock_management.pdd_valkimia_import AS i
             WHERE l.valkimia_import_id=i.valkimia_import_id
               AND l.valkimia_import_line_uuid=CAST(:line_uuid AS uuid)
               AND i.valkimia_import_uuid=CAST(:import_uuid AS uuid)
               AND i.status='PENDING'
               AND (l.external_reference IS NULL OR l.external_reference=:sgm_id)
               AND (l.external_line_reference IS NULL OR l.external_line_reference=:ini_id)
        """), {
            "sgm_id": str(sgm_id), "ini_id": str(vk_row["INIId"]),
            "external_status": str(vk_row["INIEst"]),
            "line_uuid": str(line.line_uuid), "import_uuid": str(line.import_uuid),
        })
        if result.rowcount != 1:
            raise RuntimeError("No se pudo conciliar referencia SGM/VK en PDD")
        result = connection.execute(text("""
            UPDATE stock_management.pdd_dispatch_trip_line
               SET published_quantity=planned_quantity,
                   status='PUBLISHED', row_version=row_version+1,
                   updated_at=clock_timestamp()
             WHERE dispatch_trip_line_uuid=CAST(:trip_line_uuid AS uuid)
               AND planned_quantity=:quantity
               AND published_quantity IN (0, planned_quantity)
               AND status IN ('RESERVED','PUBLISH_PENDING','PUBLISHED')
        """), {
            "trip_line_uuid": str(line.trip_line_uuid), "quantity": line.quantity,
        })
        if result.rowcount != 1:
            raise RuntimeError("Linea de viaje PDD cambio durante la publicacion")
        connection.execute(text("""
            UPDATE stock_management.pdd_valkimia_import
               SET imported_at=COALESCE(imported_at,clock_timestamp())
             WHERE valkimia_import_uuid=CAST(:import_uuid AS uuid)
        """), {"import_uuid": str(line.import_uuid)})
        connection.execute(text("""
            UPDATE stock_management.pdd_dispatch_trip AS t
               SET status=CASE WHEN NOT EXISTS (
                       SELECT 1 FROM stock_management.pdd_dispatch_trip_line AS x
                       LEFT JOIN stock_management.pdd_valkimia_import_line AS il
                         ON il.dispatch_trip_line_id=x.dispatch_trip_line_id
                       WHERE x.dispatch_trip_id=t.dispatch_trip_id
                         AND (il.external_reference IS NULL
                              OR il.external_line_reference IS NULL)
                   ) THEN 'PUBLISHED' ELSE 'PUBLISH_PENDING' END,
                   row_version=t.row_version+1,
                   updated_at=clock_timestamp()
             WHERE t.dispatch_trip_uuid=CAST(:trip_uuid AS uuid)
               AND t.status IN ('APPROVED','PUBLISH_PENDING')
        """), {"trip_uuid": str(line.trip_uuid)})
        connection.execute(text("""
            UPDATE stock_management.pdd_dispatch_plan AS p
               SET status=CASE WHEN NOT EXISTS (
                       SELECT 1 FROM stock_management.pdd_dispatch_trip AS t
                       JOIN stock_management.pdd_dispatch_trip_line AS x
                         ON x.dispatch_trip_id=t.dispatch_trip_id
                       LEFT JOIN stock_management.pdd_valkimia_import_line AS il
                         ON il.dispatch_trip_line_id=x.dispatch_trip_line_id
                       WHERE t.dispatch_plan_id=p.dispatch_plan_id
                         AND (il.external_reference IS NULL
                              OR il.external_line_reference IS NULL)
                   ) THEN 'PUBLISHED' ELSE 'PARTIALLY_PUBLISHED' END,
                   row_version=p.row_version+1,
                   updated_at=clock_timestamp()
              FROM stock_management.pdd_dispatch_trip AS current_trip
             WHERE current_trip.dispatch_trip_uuid=CAST(:trip_uuid AS uuid)
               AND current_trip.dispatch_plan_id=p.dispatch_plan_id
               AND p.status IN ('APPROVED','PARTIALLY_PUBLISHED')
        """), {"trip_uuid": str(line.trip_uuid)})


def pg_is_acknowledged(pg_engine: Engine, line: BridgeLine,
                       sgm_id: int, ini_id: int) -> bool:
    with pg_engine.connect() as connection:
        row = connection.execute(text("""
            SELECT l.external_reference, l.external_line_reference,
                   tl.published_quantity, tl.planned_quantity
            FROM stock_management.pdd_valkimia_import_line AS l
            JOIN stock_management.pdd_dispatch_trip_line AS tl
              ON tl.dispatch_trip_line_id=l.dispatch_trip_line_id
            WHERE l.valkimia_import_line_uuid=CAST(:line_uuid AS uuid)
        """), {"line_uuid": str(line.line_uuid)}).mappings().one_or_none()
    return bool(row and str(row["external_reference"]) == str(sgm_id)
                and str(row["external_line_reference"]) == str(ini_id)
                and row["published_quantity"] == row["planned_quantity"])


def bridge_line_status(engine: Engine, line: BridgeLine) -> dict[str, Any] | None:
    with engine.connect() as connection:
        row = connection.execute(text("""
            SELECT status, payload_hash, staging_id, u_id_sincro, ini_id
            FROM repl.PDD_BRIDGE_LINE
            WHERE environment=:environment
              AND valkimia_import_line_uuid=CONVERT(uniqueidentifier,:line_uuid)
        """), {
            "environment": line.environment, "line_uuid": str(line.line_uuid),
        }).mappings().one_or_none()
    return dict(row) if row else None


def process_line(dmz_engine: Engine, pg_engine: Engine,
                 line: BridgeLine) -> dict[str, str]:
    ledger = reserve_line(dmz_engine, line)
    status = str(ledger["status"])
    if status in {"SGM_CALLING", "VK_CALLING", "UNKNOWN"}:
        return {"line_uuid": str(line.line_uuid), "status": status,
                "reason": "Resultado remoto ambiguo; requiere conciliacion"}

    if status == "RESERVED":
        try:
            assert_no_pending_article(dmz_engine, line)
        except Exception as exc:
            return {"line_uuid": str(line.line_uuid), "status": "RESERVED",
                    "reason": f"Preflight SGM bloqueado: {exc}"}
        transition(dmz_engine, line, "RESERVED", "SGM_CALLING")
        try:
            rc, sgm_id, message = call_sgm(dmz_engine, line)
        except Exception as exc:
            transition(dmz_engine, line, "SGM_CALLING", "UNKNOWN",
                       error_code="SGM_CALL_UNKNOWN", error_message=str(exc))
            return {"line_uuid": str(line.line_uuid), "status": "UNKNOWN",
                    "reason": "La respuesta SGM es ambigua"}
        if rc != 0 or sgm_id <= 0:
            transition(dmz_engine, line, "SGM_CALLING", "UNKNOWN",
                       error_code=f"SGM_RC_{rc}", error_message=message)
            return {"line_uuid": str(line.line_uuid), "status": "UNKNOWN",
                    "reason": f"SGM RC={rc}: {message}"}
        transition(dmz_engine, line, "SGM_CALLING", "SGM_OK",
                   u_id_sincro=sgm_id)
        status = "SGM_OK"

    if status == "SGM_OK":
        sgm_id = bridge_line_status(dmz_engine, line)["u_id_sincro"]
        update_legacy_staging(dmz_engine, line, sgm_id=int(sgm_id))
        try:
            assert_native_vk_scope(dmz_engine, line, int(sgm_id))
        except Exception as exc:
            return {"line_uuid": str(line.line_uuid), "status": "SGM_OK",
                    "reason": f"Sin aislamiento para VK: {exc}"}
        transition(dmz_engine, line, "SGM_OK", "VK_CALLING")
        try:
            call_sgm_native_vk(dmz_engine, line)
            vk_row = read_vk_row(dmz_engine, line, int(sgm_id))
            sent = sgm_is_sent(dmz_engine, int(sgm_id))
        except Exception as exc:
            transition(dmz_engine, line, "VK_CALLING", "UNKNOWN",
                       error_code="VK_CALL_UNKNOWN", error_message=str(exc))
            return {"line_uuid": str(line.line_uuid), "status": "UNKNOWN",
                    "reason": "La respuesta VK es ambigua"}
        if vk_row is None or not sent:
            transition(dmz_engine, line, "VK_CALLING", "UNKNOWN",
                       error_code="VK_NOT_VERIFIED",
                       error_message="IntNecIN o marca M_ENVIADO no coincidente")
            return {"line_uuid": str(line.line_uuid), "status": "UNKNOWN",
                    "reason": "Alta VK o marca SGM no verificada"}
        transition(dmz_engine, line, "VK_CALLING", "VK_OK",
                   ini_id=int(vk_row["INIId"]))
        status = "VK_OK"

    if status == "VK_OK":
        ledger = bridge_line_status(dmz_engine, line)
        update_legacy_staging(dmz_engine, line, ini_id=int(ledger["ini_id"]))
        if not sgm_is_sent(dmz_engine, int(ledger["u_id_sincro"])):
            return {"line_uuid": str(line.line_uuid), "status": "UNKNOWN",
                    "reason": "SGM no confirma M_ENVIADO=S"}
        if pg_is_acknowledged(pg_engine, line, int(ledger["u_id_sincro"]),
                              int(ledger["ini_id"])):
            return {"line_uuid": str(line.line_uuid), "status": "VK_OK",
                    "sgm_id": str(ledger["u_id_sincro"]),
                    "ini_id": str(ledger["ini_id"])}
        vk_row = read_vk_row(dmz_engine, line, int(ledger["u_id_sincro"]))
        if vk_row is None or int(vk_row["INIId"]) != int(ledger["ini_id"]):
            return {"line_uuid": str(line.line_uuid), "status": "UNKNOWN",
                    "reason": "La evidencia VK ya no coincide con la registrada"}
        acknowledge_pg(pg_engine, line, int(ledger["u_id_sincro"]), vk_row)
    return {"line_uuid": str(line.line_uuid), "status": status,
            "sgm_id": str(ledger["u_id_sincro"]),
            "ini_id": str(ledger["ini_id"])}


def reconcile_line(dmz_engine: Engine, pg_engine: Engine,
                   line: BridgeLine) -> dict[str, str]:
    """Reconcilia solo con lectura externa; nunca repite altas remotas."""
    ledger = bridge_line_status(dmz_engine, line)
    if ledger is None:
        return {"line_uuid": str(line.line_uuid), "status": "NOT_STAGED"}
    status = str(ledger["status"])
    sgm_id = ledger["u_id_sincro"]
    if not sgm_id or status not in {"SGM_OK", "UNKNOWN", "VK_CALLING", "VK_OK"}:
        return {"line_uuid": str(line.line_uuid), "status": status,
                "reason": "Sin identidad SGM verificable; revision manual"}
    vk_row = read_vk_row(dmz_engine, line, int(sgm_id))
    if vk_row is None:
        return {"line_uuid": str(line.line_uuid), "status": "UNKNOWN",
                "reason": "IntNecIN no coincide de forma unica"}
    if not sgm_is_sent(dmz_engine, int(sgm_id)):
        return {"line_uuid": str(line.line_uuid), "status": "UNKNOWN",
                "reason": "SGM no confirma M_ENVIADO=S"}
    ini_id = int(vk_row["INIId"])
    if ledger["ini_id"] is not None and int(ledger["ini_id"]) != ini_id:
        return {"line_uuid": str(line.line_uuid), "status": "UNKNOWN",
                "reason": "INIId distinto del registrado"}
    if status != "VK_OK":
        transition(dmz_engine, line, status, "VK_OK", ini_id=ini_id)
    update_legacy_staging(dmz_engine, line, ini_id=ini_id)
    if not pg_is_acknowledged(pg_engine, line, int(sgm_id), ini_id):
        acknowledge_pg(pg_engine, line, int(sgm_id), vk_row)
    return {"line_uuid": str(line.line_uuid), "status": "VK_OK",
            "sgm_id": str(sgm_id), "ini_id": str(ini_id)}
