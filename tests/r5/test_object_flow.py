"""Exercise instance reads and independent binding review through signed HTTP and MySQL."""

import json
import os
import unittest
from contextlib import closing
from unittest.mock import patch

from fastapi import HTTPException
from fastapi.testclient import TestClient

from backend import db, mcp_tools
from backend.core.errors import ApiError
from backend.infra import search_index
from backend.mcp_contracts import safe_failure
from backend.security import applications
from backend.security.context import use_context
from tests.r4b import test_release_actions as fixture


@unittest.skipUnless(os.getenv("RUN_JOBS_MYSQL_TESTS") == "1", "signed instance fixture with MySQL")
class ObjectFlow(unittest.TestCase):
    setUpClass = classmethod(fixture.ReleaseActionsHTTP.setUpClass.__func__)
    login = fixture.ReleaseActionsHTTP.login
    identity = fixture.ReleaseActionsHTTP.identity
    receipt = fixture.ReleaseActionsHTTP.receipt
    business = fixture.ReleaseActionsHTTP.business

    def test_confirmed_columns_to_reviewed_binding_rule_and_amount(self) -> None:
        builder = self.login("b1.modeler")
        reviewer = self.login("b1.reviewer")
        reader = self.login("b1.viewer")
        ids = {
            "number": "R5-D-NO",
            "amount": "R5-D-AMT",
            "object": "R5-OT",
            "dataset": "R5-DS",
            "rule": "R5-RU",
            "metric": "R5-MT",
        }
        stamp = db.now()
        with use_context(self.identity(builder)), closing(db.connect()) as conn, conn:

            def seed(ident: str, kind: str, title: str, payload: dict) -> None:
                conn.execute(
                    "INSERT INTO entities(id,kind,title,summary,domain,org_id,status,"
                    "source_kind,payload,created_at,updated_at,version) "
                    "VALUES(?,?,?,'','采购','sub-01','published','demo',?,?,?,1)",
                    (ident, kind, title, json.dumps(payload, ensure_ascii=False), stamp, stamp),
                )

            seed(ids["number"], "data", "合同编号", {"definition": "已签合同编号"})
            seed(ids["amount"], "data", "合同金额", {"definition": "签订时的人民币金额", "unit": "元"})
            seed(
                ids["object"],
                "object_type",
                "合同",
                {
                    "identity": {"properties": ["number"]},
                    "properties": [
                        {"key": "number", "name": "合同编号", "datatype": "string", "data_id": ids["number"]},
                        {"key": "amount", "name": "合同金额", "datatype": "decimal", "data_id": ids["amount"]},
                    ],
                },
            )
            seed(ids["dataset"], "dataset", "合同台账", {"published_for_analysis": True, "mapping_version": 1})
            seed(
                ids["rule"],
                "rule",
                "合同额度核对",
                {
                    "judgement": {
                        "applies_to": {"object_type": ids["object"]},
                        "condition": {"oxl": "true"},
                        "requirement": {"oxl": "amount <= 200"},
                        "exceptions": [],
                    }
                },
            )
            seed(
                ids["metric"],
                "metric",
                "合同总金额",
                {
                    "object_type": ids["object"],
                    "formula": {"oxl": "amount"},
                    "default_aggregation": "sum",
                    "unit": "元",
                },
            )
            conn.execute(
                "INSERT INTO dataset_sheets VALUES(?,'合同',1,?)",
                (
                    ids["dataset"],
                    json.dumps({"columns": ["编号", "金额"], "grain_confirmed": True}, ensure_ascii=False),
                ),
            )
            for standard, col in [(ids["number"], "编号"), (ids["amount"], "金额")]:
                conn.execute(
                    "INSERT INTO mappings(dataset_id,column_name,standard_id,transform,"
                    "status,payload) VALUES(?,?,?,'identity','confirmed',?)",
                    (ids["dataset"], col, standard, '{"confirmed_standard_version":1}'),
                )
            for i, amount in enumerate(["108.21", "209.33", "16.40"], 1):
                conn.execute(
                    "INSERT INTO dataset_rows VALUES(?,?,?,'sub-01')",
                    (
                        ids["dataset"],
                        i,
                        json.dumps(
                            {"编号": "C" + str(i), "金额": amount, "未映射私有备注": "不能出现在查询回执里"},
                            ensure_ascii=False,
                        ),
                    ),
                )
                conn.execute("INSERT INTO dataset_row_sources VALUES(?,?,'合同',?)", (ids["dataset"], i, i + 1))
            search_index.rebuild_index(conn)
        spec = {
            "object_type": ids["object"],
            "source_kind": "dataset",
            "source_id": ids["dataset"],
            "sheet_name": "合同",
        }

        def call(user: TestClient, capability: str, body: dict) -> dict:
            return self.business(user, capability, body)["data"]

        proposed = call(builder, "binding.derive", spec)
        self.assertEqual(proposed["key_columns"], ["number"])
        draft = call(builder, "binding.save_draft", spec)

        def action(record: dict) -> dict:
            return {"binding_id": record["id"], "version": record["version"]}

        check = call(builder, "binding.validate", action(draft))
        self.assertTrue(check["validated"]["passed"])
        submitted = call(builder, "binding.submit", {**action(check), "reason": "逐行核对合同与金额"})
        live = call(
            reviewer, "binding.decide", {**action(submitted), "decision": "publish", "reason": "登记表与字段相符"}
        )
        self.assertEqual(live["status"], "published")
        param = {"object_type": ids["object"], "binding_id": live["id"]}
        queried = call(
            reader,
            "object.query",
            {
                **param,
                "where": [{"property": "amount", "op": "gt", "value": 100}],
                "order_by": [{"property": "amount", "dir": "desc"}],
                "limit": 1,
            },
        )
        self.assertEqual(queried["total"], 2)
        self.assertEqual(queried["items"][0]["object_ref"]["row_ref"]["source_row"], 3)
        self.assertNotIn("私有备注", json.dumps(queried, ensure_ascii=False))
        totals = call(
            reader,
            "object.aggregate",
            {**param, "measures": [{"as": "total", "agg": "sum", "property": "amount"}, {"as": "n", "agg": "count"}]},
        )
        self.assertEqual(totals["items"], [{"total": "333.94", "n": 3}])
        findings = call(reader, "rule.evaluate", {"entity_id": ids["rule"], "binding_id": live["id"]})
        self.assertEqual(findings["counts"], {"pass": 2, "violate": 1, "not_applicable": 0, "needs_review": 0})
        with patch("backend.kernel.rules.monotonic", side_effect=[0.0, float("inf")]):
            partial = call(reader, "rule.evaluate", {"entity_id": ids["rule"], "binding_id": live["id"]})
        self.assertTrue(partial["receipt"]["truncated"])
        self.assertEqual(partial["receipt"]["scanned_rows"], 3)
        self.assertEqual(partial["evaluated_rows"], 1)
        self.assertEqual(partial["receipt"]["evaluated_rows"], sum(partial["counts"].values()))
        self.assertEqual(len(partial["items"]), 1)
        metric = call(reader, "metric.evaluate", {"entity_id": ids["metric"], "binding_id": live["id"]})
        self.assertEqual((metric["items"], metric["unit"]), ([{"value": "333.94"}], "元"))
        self.assertEqual(metric["receipt"]["scanned_rows"], 3)
        snapshot = call(reader, "semantic.schema", {"object_type": ids["object"]})
        self.assertEqual(snapshot["bindings"][0]["id"], live["id"])
        manager = self.identity(self.login("r2.other"))
        with use_context(manager):
            issued = applications.create_application(
                applications.ApplicationCreate(
                    name="下属机构经批准的本体查阅应用",
                    delegate_user_id=self.identity(reader).user_id,
                    tool_scopes=["ontology_schema", "ontology_object_query"],
                )
            )
        actor = applications.authenticate_application(issued["credential"]["token"])
        self.assertIsNotNone(actor)
        with use_context(actor):
            schema = mcp_tools.dispatch_tool("ontology_schema", {"object_type": ids["object"]}, "r5-mcp-schema")
            self.assertEqual(schema.status, "ok")
            self.assertEqual(schema.data["bindings"], [])
            with self.assertRaises((ApiError, HTTPException)) as denied:
                mcp_tools.dispatch_tool("ontology_object_query", param, "r5-mcp-local-ledger")
            self.assertIn(safe_failure(denied.exception, "r5-denied").error.code, {"INVALID_ARGUMENT", "FORBIDDEN"})
            with self.assertRaises(HTTPException):
                mcp_tools.dispatch_tool("ontology_search", {}, "r5-mcp-ungranted")
        with use_context(manager):
            applications.revoke_application(
                issued["application"]["id"],
                applications.ApplicationRevoke(
                    expected_version=issued["application"]["version"], reason="结束合成核对"
                ),
            )
        self.assertIsNone(applications.authenticate_application(issued["credential"]["token"]))
