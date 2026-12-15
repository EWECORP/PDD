from __future__ import annotations

from contextlib import nullcontext
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import MagicMock, patch
from uuid import UUID

import yaml

from pdd_backend.jobs import sgm_bridge


def _line(*, quantity: str = "48", factor: str = "6", uom: str = "UNIT") -> sgm_bridge.BridgeLine:
    return sgm_bridge.BridgeLine(
        environment="TEST",
        import_uuid=UUID("11111111-1111-4111-8111-111111111111"),
        line_uuid=UUID("44444444-4444-4444-8444-444444444444"),
        trip_uuid=UUID("22222222-2222-4222-8222-222222222222"),
        trip_line_uuid=UUID("55555555-5555-4555-8555-555555555555"),
        origin_cd=41,
        sucursal=12,
        articulo=62047,
        quantity=Decimal(quantity),
        units_per_package=Decimal(factor),
        uom=uom,
        requested_at=datetime.fromisoformat("2026-11-30T10:00:00-03:00"),
    )


class BridgeContractTests(TestCase):
    def test_trip_package_validates_every_line_before_publication(self) -> None:
        trip = UUID("22222222-2222-4222-8222-222222222222")
        base = {
            "trip_status": "PUBLISH_PENDING", "plan_status": "PARTIALLY_PUBLISHED",
            "dispatch_trip_stop_id": 8, "stop_sucursal": 12,
            "c_proveedor_primario": None, "sucursal": 12, "uom": "UNIT",
            "planned_quantity": Decimal("12"), "published_quantity": Decimal("12"),
            "imported_quantity": Decimal("12"), "units_per_package": Decimal("6"),
            "import_status": "PENDING", "adapter_code": "VALKIMIA",
            "origin_cd": 41, "requested_at": _line().requested_at,
            "import_trip_id": 7, "dispatch_trip_id": 7, "import_stop_id": 8,
            "valkimia_import_uuid": UUID("11111111-1111-4111-8111-111111111111"),
        }
        confirmed = dict(base,
            dispatch_trip_line_uuid=UUID("55555555-5555-4555-8555-555555555555"),
            valkimia_import_line_uuid=UUID("44444444-4444-4444-8444-444444444444"),
            codigo_articulo=62047, trip_line_status="PUBLISHED",
            external_reference="10346451", external_line_reference="167154918",
        )
        pending = dict(base,
            dispatch_trip_line_uuid=UUID("66666666-6666-4666-8666-666666666666"),
            valkimia_import_line_uuid=UUID("77777777-7777-4777-8777-777777777777"),
            codigo_articulo=62048, trip_line_status="PUBLISH_PENDING",
            external_reference=None, external_line_reference=None,
        )
        engine = MagicMock()
        rows = engine.connect.return_value.__enter__.return_value.execute.return_value.mappings.return_value
        rows.all.return_value = [confirmed, pending]
        package = sgm_bridge.load_trip_package(engine, trip, "PROD", None, 1000)
        self.assertEqual((package.total_lines, package.confirmed_lines), (2, 1))
        self.assertEqual(len(package.pending_lines), 1)
        self.assertEqual(package.issues, ())

        rows.all.return_value = [confirmed, dict(pending, valkimia_import_uuid=None)]
        blocked = sgm_bridge.load_trip_package(engine, trip, "PROD", None, 1000)
        self.assertEqual(len(blocked.issues), 1)
        self.assertIn("sin importacion", blocked.issues[0]["reason"])

        rows.all.return_value = [confirmed, pending]
        oversized = sgm_bridge.load_trip_package(engine, trip, "PROD", None, 1)
        self.assertIn("supera max_lines", oversized.issues[0]["reason"])

        rows.all.return_value = [confirmed, pending]
        wrong_branch = sgm_bridge.load_trip_package(
            engine, trip, "PROD", None, 1000,
            allowed_branch_ids=(5, 38),
        )
        self.assertEqual(wrong_branch.branches, (12,))
        self.assertEqual(len(wrong_branch.issues), 2)
        self.assertTrue(all(
            "Sucursal fuera" in issue["reason"] for issue in wrong_branch.issues
        ))

    def test_visible_plan_code_resolves_one_trip_and_rejects_ambiguity(self) -> None:
        trip = UUID("22222222-2222-4222-8222-222222222222")
        engine = MagicMock()
        connection = engine.connect.return_value.__enter__.return_value
        rows = connection.execute.return_value.mappings.return_value
        rows.all.return_value = [{"dispatch_trip_uuid": trip, "trip_code": "PV-ONE"}]
        self.assertEqual(
            sgm_bridge.resolve_plan_trip(engine, "pd-2026-12-10-6114"),
            (trip, "PV-ONE"),
        )
        second = UUID("33333333-3333-4333-8333-333333333333")
        rows.all.return_value = [
            {"dispatch_trip_uuid": trip, "trip_code": "PV-ONE"},
            {"dispatch_trip_uuid": second, "trip_code": "PV-TWO"},
        ]
        with self.assertRaisesRegex(ValueError, "indicar trip_code"):
            sgm_bridge.resolve_plan_trip(engine, "PD-2026-12-10-6114")
        self.assertEqual(
            sgm_bridge.resolve_plan_trip(
                engine, "PD-2026-12-10-6114", "PV-TWO"
            ),
            (second, "PV-TWO"),
        )
        with self.assertRaisesRegex(ValueError, "plan_code invalido"):
            sgm_bridge.resolve_plan_trip(engine, "6114")

    def test_branch_rollout_requires_active_and_sgm_cutover_evidence(self) -> None:
        engine = MagicMock()
        rows = engine.connect.return_value.__enter__.return_value.execute.return_value.mappings.return_value
        rows.all.return_value = [
            {"sucursal": 38, "status": "ACTIVE",
             "sgm_creation_disabled_at": datetime.now(),
             "sgm_disable_evidence": "ticket 123",
             "remote_cleanup_checked_at": datetime.now(),
             "remote_cleanup_evidence": "SGM/VKM sin abiertos"},
            {"sucursal": 5, "status": "PREPARED",
             "sgm_creation_disabled_at": None,
             "sgm_disable_evidence": None,
             "remote_cleanup_checked_at": None,
             "remote_cleanup_evidence": None},
        ]
        with self.assertRaisesRegex(RuntimeError, r"\[5\]"):
            sgm_bridge.assert_active_rollout_branches(engine, (5, 38))
        sgm_bridge.assert_active_rollout_branches(engine, (38,))
        rows.all.return_value[0]["remote_cleanup_checked_at"] = datetime(2020, 1, 1)
        with self.assertRaisesRegex(RuntimeError, r"\[38\]"):
            sgm_bridge.assert_active_rollout_branches(engine, (38,))

    def test_open_vk_debt_blocks_same_branch_and_article(self) -> None:
        engine = MagicMock()
        rows = engine.connect.return_value.__enter__.return_value.execute.return_value.mappings.return_value
        rows.all.return_value = [{"sucursal": 12, "articulo": 62047}]
        self.assertEqual(
            sgm_bridge.find_open_vk_conflicts(engine, [_line()]),
            {(12, 62047)},
        )
        vk_sql = str(engine.connect.return_value.__enter__.return_value.execute.call_args.args[0])
        self.assertIn("INIEst IN ('ACO','PRE')", vk_sql)
        self.assertIn("INIEst NOT IN ('ACO','PRE','REM','ETR')", vk_sql)
        self.assertIn("INICnt1 > ISNULL(INICnt1Rem, 0)", vk_sql)
        self.assertIn(sgm_bridge.VK_SOURCE, vk_sql)
        self.assertEqual(sgm_bridge.find_open_vk_conflicts(engine, []), set())

    def test_legacy_branch_preflight_rejects_open_vk_debt(self) -> None:
        engine = MagicMock()
        connection = engine.connect.return_value.__enter__.return_value
        first = MagicMock()
        first.mappings.return_value.one_or_none.return_value = None
        second = MagicMock()
        second.mappings.return_value.one_or_none.return_value = {
            "sucursal": 38, "ini_id": 167558132,
        }
        connection.execute.side_effect = [first, second]
        with patch.dict("os.environ", {
            "PDD_BRIDGE_SGM_LINKED_SERVER": "DIARCOP001",
        }):
            with self.assertRaisesRegex(RuntimeError, "VKM conserva"):
                sgm_bridge.assert_legacy_branches_clean(engine, (38,))
        vk_sql = str(connection.execute.call_args_list[1].args[0])
        self.assertIn("INIEst IN ('ACO','PRE')", vk_sql)
        self.assertIn("INIEst NOT IN ('ACO','PRE','REM','ETR')", vk_sql)
        self.assertIn("INICnt1 > ISNULL(INICnt1Rem, 0)", vk_sql)
        self.assertIn(sgm_bridge.VK_SOURCE, vk_sql)

    def test_remote_call_sets_query_timeout_on_driver_connection(self) -> None:
        class CursorWithoutTimeout:
            __slots__ = ("description", "executed")

            def __init__(self):
                self.description = [("rc",), ("u_id_sincro",), ("message",)]
                self.executed = False

            def execute(self, _sql, _params):
                self.executed = True

            def fetchone(self):
                return (0, 42, "")

        driver = SimpleNamespace(autocommit=False, timeout=0)
        cursor = CursorWithoutTimeout()

        def new_cursor():
            self.assertEqual(driver.timeout, 120)
            self.assertIsNone(pool_connection.driver_connection)
            return cursor

        pool_connection = SimpleNamespace(
            driver_connection=driver,
            cursor=new_cursor,
            close=lambda: None,
        )
        def detach():
            self.assertIs(pool_connection.driver_connection, driver)
            pool_connection.driver_connection = None
        pool_connection.detach = detach
        engine = SimpleNamespace(raw_connection=lambda: pool_connection)
        result = sgm_bridge._remote_select(
            engine, "SELECT 1", (), {"rc", "u_id_sincro", "message"}
        )
        self.assertEqual(result["u_id_sincro"], 42)
        self.assertTrue(cursor.executed)
        self.assertTrue(driver.autocommit)
        self.assertEqual(driver.timeout, 120)

    def test_dmz_connection_uses_odbc17_tls_and_pyodbc_login_timeout(self) -> None:
        settings = {
            "PDD_BRIDGE_SQL_SERVER": "data-sync",
            "PDD_BRIDGE_SQL_USER": "bridge_user",
            "PDD_BRIDGE_SQL_PASSWORD": "test_only",
            "PDD_BRIDGE_SQL_DRIVER": "ODBC Driver 17 for SQL Server",
            "PDD_BRIDGE_TRUST_SERVER_CERTIFICATE": "yes",
        }
        with patch.dict("os.environ", settings, clear=True):
            with patch.object(sgm_bridge, "create_engine") as create_engine:
                sgm_bridge.build_dmz_engine()
        url = create_engine.call_args.args[0]
        self.assertEqual(url.query["driver"], "ODBC Driver 17 for SQL Server")
        self.assertEqual(url.query["Encrypt"], "yes")
        self.assertEqual(url.query["TrustServerCertificate"], "yes")
        self.assertNotIn("Connection Timeout", url.query)
        self.assertEqual(create_engine.call_args.kwargs["connect_args"], {"timeout": 10})

    def test_sgm_datasource_must_match_prod_route(self) -> None:
        engine = MagicMock()
        connection = engine.connect.return_value.__enter__.return_value
        connection.execute.return_value.scalar_one_or_none.return_value = "192.168.0.11"
        with patch.dict("os.environ", {"PDD_BRIDGE_SGM_LINKED_SERVER": "DIARCOP001"}):
            sgm_bridge.assert_sgm_datasource(engine, "192.168.0.11")
            with self.assertRaisesRegex(RuntimeError, "apunta a"):
                sgm_bridge.assert_sgm_datasource(engine, "192.168.0.12")

    def test_quantity_conversion_preserves_the_approved_amount(self) -> None:
        line = _line()
        sgm_bridge.validate_line(line)
        self.assertEqual(line.q_bultos, Decimal("8"))
        self.assertEqual(line.q_bultos * line.q_factor, line.quantity)
        self.assertEqual(len(line.terminal), 10)
        with self.assertRaisesRegex(ValueError, "sin redondeo"):
            sgm_bridge.validate_line(_line(quantity="1", factor="3"))
        with self.assertRaisesRegex(ValueError, "KG"):
            sgm_bridge.validate_line(_line(uom="KG"))

    def test_candidate_reads_factor_from_import_line_column(self) -> None:
        expected = _line()
        row = {
            "valkimia_import_uuid": expected.import_uuid,
            "valkimia_import_line_uuid": expected.line_uuid,
            "dispatch_trip_uuid": expected.trip_uuid,
            "dispatch_trip_line_uuid": expected.trip_line_uuid,
            "origin_cd": expected.origin_cd,
            "sucursal": expected.sucursal,
            "stop_sucursal": expected.sucursal,
            "codigo_articulo": expected.articulo,
            "c_proveedor_primario": 6295,
            "imported_quantity": expected.quantity,
            "planned_quantity": expected.quantity,
            "published_quantity": expected.quantity,
            "trip_line_status": "PUBLISH_PENDING",
            "units_per_package": Decimal("6"),
            "uom": "UNIT",
            "requested_at": expected.requested_at,
        }

        parameters = {}

        class FakeConnection:
            def __enter__(self):
                return self

            def __exit__(self, *_args):
                pass

            def execute(self, _sql, params):
                parameters.update(params)
                return SimpleNamespace(
                    mappings=lambda: SimpleNamespace(all=lambda: [row])
                )

        engine = SimpleNamespace(connect=lambda: FakeConnection())
        lines, issues = sgm_bridge.load_candidates(
            engine, "TEST", "VALKIMIA", 1, None, None, "PROD"
        )
        self.assertEqual(issues, [])
        self.assertEqual(lines[0].units_per_package, Decimal("6"))
        self.assertEqual(lines[0].supplier_id, 6295)
        self.assertEqual(lines[0].remote_environment, "PROD")
        lines, issues = sgm_bridge.load_candidates(
            engine, "PROD", "VALKIMIA", 1, None, None, "PROD", (6295,)
        )
        self.assertEqual(issues, [])
        self.assertEqual(len(lines), 1)
        self.assertEqual(parameters["supplier_filter"], [6295])
        lines, issues = sgm_bridge.load_candidates(
            engine, "PROD", "VALKIMIA", 1, None, expected.line_uuid,
            "PROD", (9014,),
        )
        self.assertEqual(lines, [])
        self.assertIn("fuera de la lista", issues[0]["reason"])
        self.assertIsNone(parameters["supplier_filter"])
        row["units_per_package"] = None
        lines, issues = sgm_bridge.load_candidates(
            engine, "TEST", "VALKIMIA", 1, None, None, "PROD"
        )
        self.assertEqual(lines, [])
        self.assertIn("units_per_package", issues[0]["reason"])

    def test_ambiguous_sgm_call_is_not_repeated_automatically(self) -> None:
        line = _line()
        ledger = {"status": "RESERVED", "payload_hash": line.payload_hash,
                  "staging_id": 1, "u_id_sincro": None, "ini_id": None}
        calls = 0

        def reserve(*_args):
            return dict(ledger)

        def transition(_engine, _line, expected, next_status, **_kwargs):
            self.assertEqual(ledger["status"], expected)
            ledger["status"] = next_status

        def remote_call(*_args):
            nonlocal calls
            calls += 1
            raise TimeoutError("Respuesta perdida")

        with patch.object(sgm_bridge, "reserve_line", reserve), \
             patch.object(sgm_bridge, "transition", transition), \
             patch.object(sgm_bridge, "assert_no_pending_article", lambda *_: None), \
             patch.object(sgm_bridge, "call_sgm", remote_call):
            first = sgm_bridge.process_line(object(), object(), line)
            second = sgm_bridge.process_line(object(), object(), line)
        self.assertEqual(first["status"], "UNKNOWN")
        self.assertEqual(second["status"], "UNKNOWN")
        self.assertEqual(calls, 1)

    def test_confirmed_sgm_then_vk_is_acknowledged_once(self) -> None:
        line = _line()
        ledger = {"status": "RESERVED", "payload_hash": line.payload_hash,
                  "staging_id": 1, "u_id_sincro": None, "ini_id": None}
        calls = {"sgm": 0, "vk": 0, "pg": 0}

        def transition(_engine, _line, expected, next_status, **kwargs):
            self.assertEqual(ledger["status"], expected)
            ledger.update(status=next_status)
            ledger.update({key: value for key, value in kwargs.items()
                           if key in {"u_id_sincro", "ini_id"} and value is not None})

        def sgm(*_args):
            calls["sgm"] += 1
            return 0, 42, ""

        def vk(*_args):
            calls["vk"] += 1
            return ""

        def acknowledge(*_args):
            calls["pg"] += 1

        vk_row = {"INIId": 77, "INIEst": "ACO"}
        with patch.object(sgm_bridge, "reserve_line", lambda *_: dict(ledger)), \
             patch.object(sgm_bridge, "transition", transition), \
             patch.object(sgm_bridge, "assert_no_pending_article", lambda *_: None), \
             patch.object(sgm_bridge, "call_sgm", sgm), \
             patch.object(sgm_bridge, "call_sgm_native_vk", vk), \
             patch.object(sgm_bridge, "assert_native_vk_scope", lambda *_: None), \
             patch.object(sgm_bridge, "sgm_is_sent", lambda *_: True), \
             patch.object(sgm_bridge, "update_legacy_staging", lambda *a, **k: None), \
             patch.object(sgm_bridge, "bridge_line_status", lambda *_: dict(ledger)), \
             patch.object(sgm_bridge, "read_vk_row", lambda *_: vk_row), \
             patch.object(sgm_bridge, "pg_is_acknowledged", lambda *_: calls["pg"] > 0), \
             patch.object(sgm_bridge, "acknowledge_pg", acknowledge):
            first = sgm_bridge.process_line(object(), object(), line)
            second = sgm_bridge.process_line(object(), object(), line)
        self.assertEqual(first["status"], "VK_OK")
        self.assertEqual(second["status"], "VK_OK")
        self.assertEqual(calls, {"sgm": 1, "vk": 1, "pg": 1})

    def test_existing_pending_article_blocks_sgm_creation(self) -> None:
        line = _line()
        ledger = {"status": "RESERVED"}
        with patch.object(sgm_bridge, "reserve_line", return_value=ledger), \
             patch.object(sgm_bridge, "assert_no_pending_article",
                          side_effect=RuntimeError("otro pendiente")), \
             patch.object(sgm_bridge, "call_sgm") as sgm:
            result = sgm_bridge.process_line(object(), object(), line)
        self.assertEqual(result["status"], "RESERVED")
        self.assertIn("otro pendiente", result["reason"])
        sgm.assert_not_called()

    def test_weight_article_blocks_sgm_creation_for_unit_line(self) -> None:
        line = _line()
        engine = MagicMock()
        connection = engine.connect.return_value.__enter__.return_value
        article = MagicMock()
        article.mappings.return_value.all.return_value = [
            {"M_VENDE_POR_PESO": "S"}
        ]
        pending = MagicMock()
        pending.scalar_one_or_none.return_value = None
        connection.execute.side_effect = [article, pending]
        with self.assertRaisesRegex(RuntimeError, "no es UNIT"):
            sgm_bridge.assert_no_pending_article(engine, line)

    def test_native_vk_uses_article_with_null_terminal(self) -> None:
        line = _line()
        with patch.object(sgm_bridge, "_remote_select",
                          return_value={"message": ""}) as remote:
            sgm_bridge.call_sgm_native_vk(object(), line)
        sql = remote.call_args.args[1]
        params = remote.call_args.args[2]
        self.assertIn("@pC_ARTICULO=?, @pTerminal=NULL", sql)
        self.assertEqual(params, (line.articulo,))

    def test_native_scope_rejects_two_pending_rows_of_same_article(self) -> None:
        line = _line()
        engine = MagicMock()
        connection = engine.connect.return_value.__enter__.return_value
        pending = MagicMock()
        pending.mappings.return_value.all.return_value = [
            {"U_ID_SINCRO": 42}, {"U_ID_SINCRO": 43}
        ]
        existing_vk = MagicMock()
        existing_vk.scalar_one.return_value = 0
        connection.execute.side_effect = [pending, existing_vk]
        with self.assertRaisesRegex(RuntimeError, "cero o varias"):
            sgm_bridge.assert_native_vk_scope(engine, line, 42)

    def test_reconcile_does_not_acknowledge_when_sgm_is_not_sent(self) -> None:
        line = _line()
        ledger = {"status": "VK_CALLING", "u_id_sincro": 42, "ini_id": None}
        with patch.object(sgm_bridge, "bridge_line_status", return_value=ledger), \
             patch.object(sgm_bridge, "read_vk_row",
                          return_value={"INIId": 77}), \
             patch.object(sgm_bridge, "sgm_is_sent", return_value=False), \
             patch.object(sgm_bridge, "acknowledge_pg") as acknowledge:
            result = sgm_bridge.reconcile_line(object(), object(), line)
        self.assertEqual(result["status"], "UNKNOWN")
        acknowledge.assert_not_called()

    def test_reconcile_sgm_ok_when_native_job_already_sent(self) -> None:
        line = _line()
        ledger = {"status": "SGM_OK", "u_id_sincro": 42, "ini_id": None}
        vk_row = {"INIId": 77, "INIEst": "ACO"}

        def transition(_engine, _line, expected, next_status, **kwargs):
            self.assertEqual(ledger["status"], expected)
            ledger.update(status=next_status, ini_id=kwargs["ini_id"])

        with patch.object(sgm_bridge, "bridge_line_status", return_value=ledger), \
             patch.object(sgm_bridge, "read_vk_row", return_value=vk_row), \
             patch.object(sgm_bridge, "sgm_is_sent", return_value=True), \
             patch.object(sgm_bridge, "transition", side_effect=transition), \
             patch.object(sgm_bridge, "update_legacy_staging"), \
             patch.object(sgm_bridge, "pg_is_acknowledged", return_value=False), \
             patch.object(sgm_bridge, "acknowledge_pg") as acknowledge:
            result = sgm_bridge.reconcile_line(object(), object(), line)
        self.assertEqual(result["status"], "VK_OK")
        self.assertEqual(result["ini_id"], "77")
        acknowledge.assert_called_once()

    def test_native_vk_is_not_called_without_unique_matching_sgm_pending(self) -> None:
        line = _line()
        ledger = {"status": "SGM_OK", "u_id_sincro": 42}
        with patch.object(sgm_bridge, "reserve_line", return_value=ledger), \
             patch.object(sgm_bridge, "bridge_line_status", return_value=ledger), \
             patch.object(sgm_bridge, "update_legacy_staging"), \
             patch.object(sgm_bridge, "assert_native_vk_scope",
                          side_effect=RuntimeError("otro pendiente")), \
             patch.object(sgm_bridge, "call_sgm_native_vk") as vk:
            result = sgm_bridge.process_line(object(), object(), line)
        self.assertEqual(result["status"], "SGM_OK")
        self.assertIn("otro pendiente", result["reason"])
        vk.assert_not_called()

    def test_bridge_deployments_start_in_preview_without_active_schedule(self) -> None:
        root = Path(__file__).resolve().parents[1]
        for filename, name in (
            ("prefect.yaml", "PDD_SGM_BRIDGE_TEST"),
            ("prefect.dmz-bridge.yaml", "PDD_SGM_BRIDGE_PROD_MANUAL"),
        ):
            config = yaml.safe_load((root / filename).read_text(encoding="utf-8"))
            deployment = next(
                item for item in config["deployments"] if item["name"] == name
            )
            self.assertFalse(deployment["parameters"]["execute"])
            self.assertEqual(
                deployment["parameters"]["max_lines"],
                1000 if name == "PDD_SGM_BRIDGE_PROD_MANUAL" else 1,
            )
            self.assertEqual(deployment["parameters"]["adapter_code"], "VALKIMIA")
            self.assertFalse(any(
                schedule["active"] for schedule in deployment.get("schedules", [])
            ))

    def test_dmz_deployment_uses_existing_worker_and_its_own_env(self) -> None:
        root = Path(__file__).resolve().parents[1]
        config = yaml.safe_load(
            (root / "prefect.dmz-bridge.yaml").read_text(encoding="utf-8")
        )
        self.assertFalse(any(
            item["name"] == "PDD_SGM_BRIDGE_TEST_TO_PROD_MANUAL"
            for item in config["deployments"]
        ))
        deployment = config["deployments"][0]
        self.assertEqual(deployment["work_pool"]["name"], "dmz-diarco")
        self.assertEqual(
            deployment["work_pool"]["job_variables"]["env"]["PDD_BRIDGE_ENV_PATH"],
            "E:/ETL/ETL_DIARCO/PDD/backend/.env.sgm-bridge-prod",
        )
        prod = next(item for item in config["deployments"]
                    if item["name"] == "PDD_SGM_BRIDGE_PROD_MANUAL")
        self.assertEqual(prod["work_pool"]["name"], "dmz-diarco")
        self.assertEqual(
            prod["work_pool"]["job_variables"]["env"]["PDD_BRIDGE_ENV_PATH"],
            "E:/ETL/ETL_DIARCO/PDD/backend/.env.sgm-bridge-prod",
        )
        prod_env = prod["work_pool"]["job_variables"]["env"]
        self.assertEqual(prod_env["PDD_BRIDGE_DEPLOYMENT_SOURCE_ENV"], "PROD")
        self.assertEqual(prod_env["PDD_BRIDGE_DEPLOYMENT_REMOTE_ENV"], "PROD")
        self.assertEqual(prod_env["PDD_BRIDGE_DEPLOYMENT_PG_HOST"], "186.158.182.127")
        self.assertEqual(prod_env["PDD_BRIDGE_DEPLOYMENT_DMZ_HOST"], "10.54.200.92")
        self.assertEqual(prod_env["PDD_BRIDGE_DEPLOYMENT_SGM_DATASOURCE"], "192.168.0.11")
        linux_config = yaml.safe_load(
            (root / "prefect.prod.yaml").read_text(encoding="utf-8")
        )
        self.assertFalse(any("SGM_BRIDGE" in item["name"]
                             for item in linux_config["deployments"]))

    def test_prod_supplier_scope_is_explicit_and_bounded(self) -> None:
        from pdd_backend.flows import sgm_bridge as flow_module

        with patch.dict("os.environ", {}, clear=True):
            with self.assertRaisesRegex(RuntimeError, "ALLOWED_SUPPLIER_IDS"):
                flow_module._allowed_supplier_ids("PROD")
        with patch.dict("os.environ", {
            "PDD_BRIDGE_ALLOWED_SUPPLIER_IDS": "6295,9014",
        }, clear=True):
            self.assertEqual(flow_module._allowed_supplier_ids("PROD"), (6295, 9014))
        with patch.dict("os.environ", {
            "PDD_BRIDGE_ALLOWED_SUPPLIER_IDS": "6295,6295",
        }, clear=True):
            with self.assertRaisesRegex(ValueError, "duplicados"):
                flow_module._allowed_supplier_ids("PROD")
        with patch.dict("os.environ", {
            "PDD_BRIDGE_ALLOWED_SUPPLIER_IDS": "6295,9014",
            "PDD_BRIDGE_SUPPLIER_LIMIT": "1",
        }, clear=True):
            with self.assertRaisesRegex(ValueError, "SUPPLIER_LIMIT"):
                flow_module._allowed_supplier_ids("PROD")
        with patch.dict("os.environ", {
            "PDD_BRIDGE_ALLOWED_SUPPLIER_IDS": "ALL",
        }, clear=True):
            with self.assertRaisesRegex(RuntimeError, "habilitacion explicita"):
                flow_module._allowed_supplier_ids("PROD")
        with patch.dict("os.environ", {
            "PDD_BRIDGE_ALLOWED_SUPPLIER_IDS": "ALL",
            "PDD_BRIDGE_ALLOW_ALL_SUPPLIERS": "true",
        }, clear=True):
            self.assertIsNone(flow_module._allowed_supplier_ids("PROD"))

    def test_prod_branch_scope_is_explicit_and_bounded(self) -> None:
        from pdd_backend.flows import sgm_bridge as flow_module

        with patch.dict("os.environ", {}, clear=True):
            with self.assertRaisesRegex(RuntimeError, "ALLOWED_BRANCH_IDS"):
                flow_module._allowed_branch_ids("PROD")
        with patch.dict("os.environ", {
            "PDD_BRIDGE_ALLOWED_BRANCH_IDS": "38,5",
        }, clear=True):
            self.assertEqual(flow_module._allowed_branch_ids("PROD"), (38, 5))
        with patch.dict("os.environ", {
            "PDD_BRIDGE_ALLOWED_BRANCH_IDS": "38,38",
        }, clear=True):
            with self.assertRaisesRegex(ValueError, "duplicada"):
                flow_module._allowed_branch_ids("PROD")
        with patch.dict("os.environ", {
            "PDD_BRIDGE_ALLOWED_BRANCH_IDS": "ALL",
        }, clear=True):
            with self.assertRaisesRegex(ValueError, "invalida"):
                flow_module._allowed_branch_ids("PROD")

    def test_preview_does_not_connect_to_dmz_or_publish(self) -> None:
        from pdd_backend.flows import sgm_bridge as flow_module

        class FakeEngine:
            def dispose(self):
                pass

        with patch.object(flow_module.OperationalSettings, "from_env",
                          return_value=SimpleNamespace(target_environment="TEST")), \
             patch.object(flow_module, "build_operational_engine",
                          return_value=FakeEngine()), \
             patch.object(flow_module, "load_candidates",
                          return_value=([_line()], [])), \
             patch.object(flow_module, "build_dmz_engine",
                          side_effect=AssertionError("DMZ no debe abrirse")), \
             patch.object(flow_module, "get_run_logger",
                          return_value=SimpleNamespace(info=lambda *a, **k: None)):
            result = flow_module.pdd_sgm_bridge_flow.fn(adapter_code="VALKIMIA")
        self.assertEqual(result["mode"], "PREVIEW")
        self.assertEqual(result["route_version"], "branch-plan-code-20261215-r9")
        self.assertEqual(result["selected"], 1)
        self.assertEqual(result["lines"][0]["sgm_user"], "CONNEXA")
        self.assertEqual(result["lines"][0]["sgm_terminal"], _line().terminal)

    def test_execute_requires_explicit_write_gate(self) -> None:
        from pdd_backend.flows import sgm_bridge as flow_module

        with patch.dict("os.environ", {"PDD_BRIDGE_ENABLE_WRITES": "false"}), \
             patch.object(flow_module.OperationalSettings, "from_env",
                          return_value=SimpleNamespace(target_environment="TEST")), \
             patch.object(flow_module, "build_operational_engine",
                          side_effect=AssertionError("No debe abrir PostgreSQL")), \
             patch.object(flow_module, "get_run_logger",
                          return_value=SimpleNamespace(info=lambda *a, **k: None)):
            with self.assertRaisesRegex(RuntimeError, "ENABLE_WRITES"):
                flow_module.pdd_sgm_bridge_flow.fn(
                    adapter_code="VALKIMIA", execute=True
                )

    def test_test_to_prod_writes_are_blocked_even_if_legacy_gate_enabled(self) -> None:
        from pdd_backend.flows import sgm_bridge as flow_module

        enabled = {
            "PDD_BRIDGE_ENABLE_WRITES": "true",
            "PDD_BRIDGE_SGM_CALL_CONFIRMED": "true",
            "PDD_BRIDGE_NATIVE_VK_CONFIRMED": "true",
            "PDD_BRIDGE_SGM_ENTRY_DISABLED": "false",
            "PDD_BRIDGE_VKM_MANUAL_CONFLICT_HANDLING_CONFIRMED": "true",
            "PDD_BRIDGE_QUANTITY_MAPPING_CONFIRMED": "true",
            "PDD_BRIDGE_API_PUBLISHER_DISABLED": "true",
            "PDD_BRIDGE_LEGACY_RETURNS_CONFIRMED": "true",
            "PDD_BRIDGE_REMOTE_ENVIRONMENT": "PROD",
            "PDD_BRIDGE_SGM_LINKED_SERVER": "DIARCOP001",
            "PDD_BRIDGE_ALLOW_TEST_TO_PROD": "true",
        }
        with patch.dict("os.environ", enabled), \
             patch.object(flow_module.OperationalSettings, "from_env",
                          return_value=SimpleNamespace(target_environment="TEST")), \
             patch.object(flow_module, "build_operational_engine",
                          side_effect=AssertionError("No debe abrir PostgreSQL")), \
             patch.object(flow_module, "get_run_logger",
                          return_value=SimpleNamespace(info=lambda *a, **k: None)):
            with self.assertRaisesRegex(RuntimeError, "Cruce de ambientes"):
                flow_module.pdd_sgm_bridge_flow.fn(
                    trip_uuid=str(_line().trip_uuid),
                    line_uuid=str(_line().line_uuid),
                    execute=True,
                )

    def test_prod_package_requires_gate_before_database_access(self) -> None:
        from pdd_backend.flows import sgm_bridge as flow_module

        enabled = {
            "PDD_BRIDGE_ALLOWED_SUPPLIER_IDS": "619,33716,14338,35060,7668",
            "PDD_BRIDGE_ALLOWED_BRANCH_IDS": "38,5",
            "PDD_BRIDGE_DEPLOYMENT_SOURCE_ENV": "PROD",
            "PDD_BRIDGE_DEPLOYMENT_REMOTE_ENV": "PROD",
            "PDD_BRIDGE_DEPLOYMENT_PG_HOST": "186.158.182.127",
            "PDD_BRIDGE_DEPLOYMENT_DMZ_HOST": "10.54.200.92",
            "PDD_BRIDGE_DEPLOYMENT_SGM_DATASOURCE": "192.168.0.11",
            "PDD_BRIDGE_SQL_SERVER": "10.54.200.92",
            "PDD_BRIDGE_ENABLE_WRITES": "true",
            "PDD_BRIDGE_SGM_CALL_CONFIRMED": "true",
            "PDD_BRIDGE_NATIVE_VK_CONFIRMED": "true",
            "PDD_BRIDGE_SGM_ENTRY_DISABLED": "false",
            "PDD_BRIDGE_VKM_MANUAL_CONFLICT_HANDLING_CONFIRMED": "true",
            "PDD_BRIDGE_QUANTITY_MAPPING_CONFIRMED": "true",
            "PDD_BRIDGE_API_PUBLISHER_DISABLED": "true",
            "PDD_BRIDGE_LEGACY_RETURNS_CONFIRMED": "true",
            "PDD_BRIDGE_REMOTE_ENVIRONMENT": "PROD",
            "PDD_BRIDGE_SGM_LINKED_SERVER": "DIARCOP001",
        }
        with patch.dict("os.environ", enabled, clear=True), \
             patch.object(flow_module.OperationalSettings, "from_env",
                          return_value=SimpleNamespace(
                              target_environment="PROD", pg_host="186.158.182.127"
                          )), \
             patch.object(flow_module, "build_operational_engine",
                          side_effect=AssertionError("No debe abrir PostgreSQL")), \
             patch.object(flow_module, "get_run_logger",
                          return_value=SimpleNamespace(info=lambda *a, **k: None)):
            with self.assertRaisesRegex(RuntimeError, "ALLOW_TRIP_PACKAGE_PROD"):
                flow_module.pdd_sgm_bridge_flow.fn(
                    trip_uuid=str(_line().trip_uuid), execute=True,
                )

    def test_prod_preview_reports_full_trip_without_dmz_connection(self) -> None:
        from pdd_backend.flows import sgm_bridge as flow_module

        trip = _line().trip_uuid
        settings = {
            "PDD_BRIDGE_ALLOWED_SUPPLIER_IDS": "ALL",
            "PDD_BRIDGE_ALLOW_ALL_SUPPLIERS": "true",
            "PDD_BRIDGE_ALLOWED_BRANCH_IDS": "38,5",
            "PDD_BRIDGE_DEPLOYMENT_SOURCE_ENV": "PROD",
            "PDD_BRIDGE_DEPLOYMENT_REMOTE_ENV": "PROD",
            "PDD_BRIDGE_DEPLOYMENT_PG_HOST": "186.158.182.127",
            "PDD_BRIDGE_DEPLOYMENT_DMZ_HOST": "10.54.200.92",
            "PDD_BRIDGE_DEPLOYMENT_SGM_DATASOURCE": "192.168.0.11",
            "PDD_BRIDGE_SQL_SERVER": "10.54.200.92",
            "PDD_BRIDGE_REMOTE_ENVIRONMENT": "PROD",
        }
        engine = MagicMock()
        package = sgm_bridge.TripPackage(
            trip_uuid=trip, trip_status="APPROVED", total_lines=3,
            confirmed_lines=0, pending_lines=(_line(), _line()),
            issues=({"line_uuid": "third", "reason": "sin importacion"},),
        )
        with patch.dict("os.environ", settings, clear=True), \
             patch.object(flow_module.OperationalSettings, "from_env",
                          return_value=SimpleNamespace(
                              target_environment="PROD", pg_host="186.158.182.127"
                          )), \
             patch.object(flow_module, "build_operational_engine", return_value=engine), \
             patch.object(flow_module, "load_trip_package", return_value=package), \
             patch.object(flow_module, "build_dmz_engine",
                          side_effect=AssertionError("DMZ no debe abrirse")), \
             patch.object(flow_module, "get_run_logger",
                          return_value=SimpleNamespace(info=lambda *a, **k: None)):
            result = flow_module.pdd_sgm_bridge_flow.fn(
                trip_uuid=str(trip), max_lines=1000, execute=False,
            )
        self.assertEqual(result["trip_line_count"], 3)
        self.assertEqual(result["package_status"], "BLOCKED")
        self.assertEqual(result["selected"], 2)
        self.assertEqual(len(result["issues"]), 1)
        self.assertEqual(result["branch_scope"], [38, 5])

    def test_prod_package_remote_conflict_stops_before_any_line_write(self) -> None:
        from pdd_backend.flows import sgm_bridge as flow_module

        trip = _line().trip_uuid
        settings = {
            "PDD_BRIDGE_ALLOWED_SUPPLIER_IDS": "ALL",
            "PDD_BRIDGE_ALLOW_ALL_SUPPLIERS": "true",
            "PDD_BRIDGE_ALLOWED_BRANCH_IDS": "38,5",
            "PDD_BRIDGE_DEPLOYMENT_SOURCE_ENV": "PROD",
            "PDD_BRIDGE_DEPLOYMENT_REMOTE_ENV": "PROD",
            "PDD_BRIDGE_DEPLOYMENT_PG_HOST": "186.158.182.127",
            "PDD_BRIDGE_DEPLOYMENT_DMZ_HOST": "10.54.200.92",
            "PDD_BRIDGE_DEPLOYMENT_SGM_DATASOURCE": "192.168.0.11",
            "PDD_BRIDGE_SQL_SERVER": "10.54.200.92",
            "PDD_BRIDGE_REMOTE_ENVIRONMENT": "PROD",
            "PDD_BRIDGE_SGM_LINKED_SERVER": "DIARCOP001",
            "PDD_BRIDGE_ENABLE_WRITES": "true",
            "PDD_BRIDGE_ALLOW_TRIP_PACKAGE_PROD": "true",
            "PDD_BRIDGE_SGM_CALL_CONFIRMED": "true",
            "PDD_BRIDGE_NATIVE_VK_CONFIRMED": "true",
            "PDD_BRIDGE_VKM_MANUAL_CONFLICT_HANDLING_CONFIRMED": "true",
            "PDD_BRIDGE_QUANTITY_MAPPING_CONFIRMED": "true",
            "PDD_BRIDGE_API_PUBLISHER_DISABLED": "true",
            "PDD_BRIDGE_LEGACY_RETURNS_CONFIRMED": "true",
        }
        package = sgm_bridge.TripPackage(
            trip_uuid=trip, trip_status="APPROVED", total_lines=1,
            confirmed_lines=0, pending_lines=(_line(),), issues=(),
        )
        with patch.dict("os.environ", settings, clear=True), \
             patch.object(flow_module.OperationalSettings, "from_env",
                          return_value=SimpleNamespace(
                              target_environment="PROD", pg_host="186.158.182.127"
                          )), \
             patch.object(flow_module, "build_operational_engine", return_value=MagicMock()), \
             patch.object(flow_module, "build_dmz_engine", return_value=MagicMock()), \
             patch.object(flow_module, "trip_execution_lock", return_value=nullcontext()), \
             patch.object(flow_module, "load_trip_package", return_value=package), \
             patch.object(flow_module, "assert_active_rollout_branches"), \
             patch.object(flow_module, "assert_legacy_branches_clean"), \
             patch.object(flow_module, "find_open_vk_conflicts", return_value=set()), \
             patch.object(flow_module, "preflight_dmz"), \
             patch.object(flow_module, "assert_sgm_datasource"), \
             patch.object(flow_module, "bridge_line_status", return_value=None), \
             patch.object(flow_module, "assert_no_pending_article",
                          side_effect=RuntimeError("articulo competidor")), \
             patch.object(flow_module, "process_line") as process, \
             patch.object(flow_module, "get_run_logger",
                          return_value=SimpleNamespace(info=lambda *a, **k: None)):
            with self.assertRaisesRegex(RuntimeError, "Paquete bloqueado antes"):
                flow_module.pdd_sgm_bridge_flow.fn(
                    trip_uuid=str(trip), max_lines=1000, execute=True,
                )
        process.assert_not_called()

    def test_prod_deployment_rejects_test_source_before_database_access(self) -> None:
        from pdd_backend.flows import sgm_bridge as flow_module

        with patch.dict("os.environ", {
            "PDD_BRIDGE_DEPLOYMENT_SOURCE_ENV": "PROD",
            "PDD_BRIDGE_DEPLOYMENT_REMOTE_ENV": "PROD",
            "PDD_BRIDGE_REMOTE_ENVIRONMENT": "PROD",
        }, clear=True), \
             patch.object(flow_module.OperationalSettings, "from_env",
                          return_value=SimpleNamespace(target_environment="TEST")), \
             patch.object(flow_module, "build_operational_engine",
                          side_effect=AssertionError("No debe abrir PostgreSQL")), \
             patch.object(flow_module, "get_run_logger",
                          return_value=SimpleNamespace(info=lambda *a, **k: None)):
            with self.assertRaisesRegex(RuntimeError, "Origen CONNEXA"):
                flow_module.pdd_sgm_bridge_flow.fn(execute=False)
