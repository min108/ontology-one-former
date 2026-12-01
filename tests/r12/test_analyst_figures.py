"""Check the visible answer and the exact source through the same signed conversation."""

import asyncio
import json
import os
import unittest
from contextlib import ExitStack, closing
from unittest.mock import AsyncMock, patch

from backend import db, jobs
from backend.agent import analyst_fixture
from backend.agent.evals import Site
from backend.assistant import crypto, figures
from backend.assistant.models import Plan, ToolRequest
from backend.security.context import use_context


class BoundedFigures(unittest.TestCase):
    def test_date_window_counts_pairs_once_and_bounds_examples(self) -> None:
        from backend.capabilities.object_models import PairWindow
        from backend.kernel.object_values import nearby_pairs

        template = PairWindow(same_properties=["code", "amount"], date_property="day", within_days=3)
        entries = [
            ("one", "2026-04-04", 0),
            ("one", "2026-04-01", 0),
            ("two", "2026-04-01", 0),
            ("one", "2026-04-04", 0),
            ("one", "2026-04-08", 0),
            ("one", None, 0),
            ("one", "2026-04-01", None),
        ]
        rows = [
            {
                "input": {"code": "A", "day": day, "amount": amount},
                "object_ref": {"binding_id": binding, "key": {"id": i}},
            }
            for i, (binding, day, amount) in enumerate(entries)
        ]
        count, missing, examples = nearby_pairs(rows, template, 2)
        self.assertEqual((count, missing, len(examples)), (3, 2, 2))
        self.assertEqual({r["days_apart"] for r in examples}, {3})
        self.assertTrue(all(r["left_ref"] != r["right_ref"] for r in examples))
        self.assertEqual(nearby_pairs(rows, template.model_copy(update={"within_days": 0}), 1)[:2], (1, 2))

    def test_hidden_row_fields_long_values_null_and_zero_are_distinct(self) -> None:
        spec = {"measures": [{"as": "n", "agg": "sum", "property": "amount"}], "group_by": ["office"]}
        output = {
            "total": 4,
            "items": [
                {"office": None, "n": None, "private_note": "不随答复保存"},
                {"office": "西站", "n": 0},
                {"office": "甲" * 400, "n": "125.40"},
            ],
        }
        display = figures.project("object.aggregate", spec, output, [])
        self.assertTrue(display["limited"])
        self.assertEqual([f["value"] for f in display["facts"]], ["暂无可核算数值", 0, "125.40"])
        self.assertIn("未填写", display["facts"][0]["label"])
        self.assertNotIn("甲" * 10, str(display))
        self.assertNotIn("不随答复保存", str(display))


@unittest.skipUnless(os.getenv("RUN_JOBS_MYSQL_TESTS") == "1", "signed analytical ledger on MySQL")
class LedgerAnswer(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        stack = ExitStack()
        cls.addClassCleanup(stack.close)
        cls.site = Site(stack)
        cls.ids = analyst_fixture.install(cls.site)

    def run_read(self, name: str, arguments: dict) -> tuple[str, dict]:
        actor = self.site.clients["analyst"]
        receipt = self.site.fixture.receipt
        cid = receipt(actor.post("/api/v2/agent/conversations", json={"assistant": "analyst"}))["data"]["id"]
        receipt(
            actor.post(
                "/api/v2/agent/turns",
                json={
                    "conversation_id": cid,
                    "text": "请按签收原表出具办理回执。",
                    "client_token": "test-receipt-figures",
                    "request": {"capability": name, "arguments": arguments},
                },
            )
        )
        self.assertTrue(asyncio.run(jobs.run_one(agent_only=True)))
        run = receipt(actor.get("/api/v2/agent/conversations/" + cid))["data"]["runs"][0]
        self.assertEqual(run["status"], "completed")
        return cid, run

    def test_visible_conversation_uses_only_the_executed_amount(self) -> None:
        reader = self.site.clients["analyst"]
        read = self.site.fixture.receipt
        cid = read(reader.post("/api/v2/agent/conversations", json={"assistant": "analyst"}))["data"]["id"]
        read(
            reader.post(
                "/api/v2/agent/turns",
                json={
                    "conversation_id": cid,
                    "text": "这批签收记录的金额合计是多少？",
                    "client_token": "verified-amount-before-answer",
                },
            )
        )
        planned = Plan(
            reply="我估算总金额是 999999 元。",
            steps=[
                ToolRequest(
                    capability="object.aggregate",
                    arguments={
                        "object_type": self.ids["object"],
                        "measures": [
                            {"as": "intake_sum", "agg": "sum", "property": "amount"},
                        ],
                    },
                )
            ],
        )
        with patch("backend.assistant.runtime.plan", new=AsyncMock(return_value=(planned, "harness", {}))):
            self.assertTrue(asyncio.run(jobs.run_one(agent_only=True)))
        conversation = read(reader.get("/api/v2/agent/conversations/" + cid))["data"]
        run = conversation["runs"][0]
        self.assertEqual(run["status"], "completed")
        (fact,) = run["answer"]["facts"]
        self.assertEqual((str(fact["value"]), fact["receipt_id"]), ("690.00", run["receipts"][0]["id"]))
        self.assertNotIn("我估算总金额", json.dumps(conversation, ensure_ascii=False))

    def test_report_leads_with_verified_measure_and_current_source(self) -> None:
        from io import BytesIO

        from docx import Document

        cid, run = self.run_read("metric.evaluate", {"entity_id": self.ids["metric"]})
        receipt = run["receipts"][0]
        read = self.site.invoke
        handle = read("analyst", "analysis.open", {"conversation_id": cid, "receipt_id": receipt["id"]})["handle"]
        created = read(
            "analyst", "artifact.compose", {"conversation_id": cid, "handle": handle, "title": "签收总额多少元"}
        )
        path = "/api/v2/artifacts/" + created["id"]
        actor = self.site.clients["analyst"]
        spec = actor.get(path).json()["data"]["spec"]
        self.assertIn("690.00元", spec["blocks"][0]["text"])
        self.assertIn("来源第", spec["citations"]["c1"]["locator"])
        self.assertIn(self.ids["metric"], spec["citations"]["c1"]["path"])
        read("analyst", "artifact.finalize", {"artifact_id": created["id"], "expected_version": 1})
        word = actor.get(path + "/versions/1/files/docx")
        self.assertEqual(word.status_code, 200)
        self.assertIn("690.00元", " ".join(p.text for p in Document(BytesIO(word.content)).paragraphs[:6]))

    def test_rule_report_preserves_scope_and_identifies_rows_requiring_action(self) -> None:
        cid, run = self.run_read("rule.evaluate", {"entity_id": self.ids["rule"]})
        basis = run["receipts"][0]
        read = self.site.invoke
        handle = read("analyst", "analysis.open", {"conversation_id": cid, "receipt_id": basis["id"]})["handle"]
        args = {"conversation_id": cid, "handle": handle, "title": "有多少条签收记录满足适用条件"}
        actor = self.site.clients["analyst"]

        def report(options: dict) -> dict:
            draft = read("analyst", "artifact.compose", options)
            return actor.get("/api/v2/artifacts/" + draft["id"]).json()["data"]["spec"]

        spec = report(args)
        met = basis["summary"]["rule_scope"]["met"]
        self.assertIn(f"满足适用条件的记录有 {met} 条", spec["blocks"][0]["text"])
        urgent = next(b for b in spec["blocks"] if b["type"] == "checklist")
        self.assertEqual({r[0] for r in urgent["rows"]}, {"不符", "待核实"})
        self.assertTrue(any("ledger_row=" in s["path"] for s in spec["citations"].values()))
        limited = report(args | {"columns": ["核对说明"]})
        self.assertNotIn("满足适用条件的记录有", limited["blocks"][0]["text"])
        self.assertFalse(any("ledger_row=" in s["path"] for s in limited["citations"].values()))

    def test_grouped_metric_is_exact_in_answer_history_and_recalculation(self) -> None:
        cid, run = self.run_read("metric.evaluate", {"entity_id": self.ids["metric"], "group_by": ["office"]})
        receipt = run["receipts"][0]

        def check(answer: dict) -> None:
            self.assertEqual(
                {(f["label"], str(f["value"]), f["unit"], f["receipt_id"]) for f in answer["facts"]},
                {
                    (f"收件站 · {office} / 指标值", value, "元", receipt["id"])
                    for office, value in [("东站", "424.67"), ("西站", "200.33"), ("南站", "65")]
                },
            )
            self.assertIn("424.67元", answer["conclusion"])

        check(run["answer"])
        fresh = self.site.invoke("analyst", "object.requery", {"conversation_id": cid, "receipt_id": receipt["id"]})
        self.assertFalse(fresh["changed"])
        self.assertEqual(receipt["summary"]["aggregation"], fresh["summary"]["aggregation"])
        # Earlier 2.0.0 receipts stored the full original checksum, but not these groups.
        principal = self.site.fixture.identity(self.site.clients["analyst"])
        with use_context(principal), closing(db.connect()) as conn, conn:
            data = conn.execute("SELECT spec_enc FROM ag_receipts WHERE id=?", (receipt["id"],)).fetchone()
            old = crypto.unseal(principal.tenant_id, receipt["id"], "receipt", data[0])
            del old["summary"]["aggregation"]
            conn.execute(
                "UPDATE ag_receipts SET spec_enc=? WHERE id=?",
                (crypto.seal(principal.tenant_id, receipt["id"], "receipt", old), receipt["id"]),
            )
        path = "/api/v2/agent/conversations/" + cid
        check(self.site.clients["analyst"].get(path).json()["data"]["runs"][0]["answer"])
        self.assertEqual(self.site.clients["peer"].get(path).status_code, 404)
        with use_context(principal), closing(db.connect()) as conn, conn:
            conn.execute("UPDATE ag_receipts SET result_hash=? WHERE id=?", ("0" * 64, receipt["id"]))
        history = self.site.clients["analyst"].get(path).json()["data"]["runs"][0]
        self.assertEqual(history["receipts"], [{"id": receipt["id"], "status": "unavailable"}])
        self.assertNotIn("424.67", json.dumps(history["answer"]))

    def test_custom_measure_names_keep_values_missing_zeroes_and_source(self) -> None:
        _, run = self.run_read(
            "object.aggregate",
            {
                "object_type": self.ids["object"],
                "measures": [
                    {"as": "intake_sum", "agg": "sum", "property": "amount"},
                    {"as": "priced", "agg": "count", "property": "amount"},
                    {"as": "all_records", "agg": "count"},
                ],
            },
        )
        receipt = run["receipts"][0]
        self.assertEqual(
            {(r["label"], str(r["value"]), r["receipt_id"]) for r in run["answer"]["facts"]},
            {
                ("签收金额合计", "690.00", receipt["id"]),
                ("签收金额计数", "7", receipt["id"]),
                ("计数", "8", receipt["id"]),
            },
        )
        self.assertIn(self.ids["binding"], [r["id"] for r in receipt["sources"]])

    def test_missing_and_present_filters_keep_zero_and_negative_declarations(self) -> None:
        for operator, flag, expected in [
            ("is_null", None, [6]),
            ("is_null", True, [6]),
            ("is_null", False, [2, 3, 4, 5, 7, 8, 9]),
            ("is_not_null", None, [2, 3, 4, 5, 7, 8, 9]),
        ]:
            with self.subTest(operator=operator, flag=flag):
                condition = {"property": "amount", "op": operator}
                if flag is not None:
                    condition["value"] = flag
                result = self.site.invoke(
                    "analyst", "object.query", {"object_type": self.ids["object"], "where": [condition]}
                )
                self.assertEqual([row["object_ref"]["row_ref"]["source_row"] for row in result["items"]], expected)

    def test_inclusive_amount_range_returns_the_exact_signed_lines(self) -> None:
        params = {"object_type": self.ids["object"], "select": ["amount"]}
        for bounds, expected in [([-9, 0], [5, 9]), ([0, "16.40"], [4, 5]), (["16.4", "16.40"], [4])]:
            with self.subTest(bounds=bounds):
                rows = self.site.invoke(
                    "analyst",
                    "object.query",
                    {**params, "where": [{"property": "amount", "op": "between", "value": bounds}]},
                )
                self.assertEqual([r["object_ref"]["row_ref"]["source_row"] for r in rows["items"]], expected)
                self.assertEqual(rows["total"], len(expected))

    def test_rule_exceptions_and_incomplete_rows_link_to_their_own_uploaded_lines(self) -> None:
        from urllib.parse import parse_qs, urlsplit

        _, run = self.run_read("rule.evaluate", {"entity_id": self.ids["rule"]})
        summary = run["receipts"][0]["summary"]["rule_scope"]
        self.assertEqual(summary["met"] + summary["not_met"] + summary["unknown"], 8)
        self.assertIn(summary["title"], run["answer"]["conclusion"])
        self.assertTrue(
            any(f["label"].startswith("满足适用条件") and f["value"] == summary["met"] for f in run["answer"]["facts"])
        )
        rows = run["answer"]["row_locations"]
        issues = {(r["outcome"], r["source_row"]) for r in rows[:3]}
        self.assertEqual(issues, {("不符", 3), ("待核实", 6), ("不符", 7)})
        for row in rows:
            url = urlsplit(row["href"])
            self.assertEqual(url.path, "/ontology/objects/" + self.ids["object"])
            q = parse_qs(url.query)
            position = {
                "row_no": int(q["ledger_row"][0]),
                "binding_version": int(q["binding_version"][0]),
                "source_version": int(q["source_version"][0]),
            }
            self.assertEqual(position["row_no"], row["source_row"] - 1)
            args = {"object_type": self.ids["object"], "binding_id": q["binding"][0], "position": position}
            fresh = self.site.invoke("analyst", "object.query", args)
            self.assertEqual(fresh["total"], 1)
            item = fresh["items"][0]
            self.assertEqual(item["object_ref"]["row_ref"]["source_row"], row["source_row"])
            self.assertEqual(item["values"]["code"], f"A{row['source_row'] - 1:02d}")
            self.assertEqual(row["receipt_id"], run["receipts"][0]["id"])
        actor = self.site.clients["analyst"]
        self.assertEqual(actor.get("/api/datasets/" + self.ids["source"] + "/source").status_code, 403)
        path = "/api/v2/capabilities/object.query:invoke"
        wrong = actor.post(
            path, json=args | {"position": position | {"source_version": position["source_version"] + 1}}
        )
        self.assertEqual((wrong.status_code, wrong.json()["error"]["code"]), (409, "VERSION_CONFLICT"))
        self.assertEqual(actor.post(path, json=args | {"binding_id": None}).status_code, 422)
        with use_context(self.site.owner), closing(db.connect()) as conn, conn:
            conn.execute(
                "UPDATE dataset_rows SET values_json=JSON_SET(values_json,'$.private_note','不在已发布字段中') "
                "WHERE dataset_id=? AND row_no=?",
                (self.ids["source"], position["row_no"]),
            )
        self.assertNotIn(
            "private_note", json.dumps(self.site.invoke("analyst", "object.query", args), ensure_ascii=False)
        )
