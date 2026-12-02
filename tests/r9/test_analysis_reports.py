"""Actual signed gateways, private workbook replay, office files and a separate feedback handler."""

import io
import os
import unittest
from unittest.mock import patch

from docx import Document
from fastapi.testclient import TestClient
from openpyxl import Workbook, load_workbook

from backend.domains.analysis_tables import Operation, compute, grid
from tests.r4b import test_release_actions as fixture


class Operations(unittest.TestCase):
    def test_declarative_operations_preserve_identity_and_missing_values(self) -> None:
        left = grid(
            ["单位", "供应商", "金额"],
            [
                {"单位": "甲", "供应商": "001", "金额": 3},
                {"单位": "甲", "供应商": "002", "金额": 8},
                {"单位": "乙", "供应商": "001", "金额": 6},
            ],
        )

        def run(**plan: object) -> list[dict]:
            return compute(left, Operation.model_validate(plan))["rows"]

        self.assertEqual([r["金额"] for r in run(op="filter", column="金额", comparison="gt", value=4)], [8, 6])
        self.assertEqual(run(op="select", columns=["供应商"])[0], {"供应商": "001"})
        self.assertEqual([r["金额"] for r in run(op="sort", column="金额", descending=True)], [8, 6, 3])
        metric = {"name": "合计", "column": "金额", "function": "sum"}
        self.assertEqual(
            run(op="group_aggregate", columns=["单位"], measures=[metric]),
            [{"单位": "甲", "合计": 11}, {"单位": "乙", "合计": 6}],
        )
        self.assertEqual(
            run(op="pivot", columns=["单位"], column="供应商", measures=[metric])[1],
            {"单位": "乙", "001": 6, "002": None},
        )
        right = grid(["编号", "名称"], [{"编号": "001", "名称": "机构甲"}])
        joined = compute(left, Operation(op="join", column="供应商", right_key="编号"), right)
        self.assertEqual([r["金额"] for r in joined["rows"]], [3, 6])


@unittest.skipUnless(os.getenv("RUN_JOBS_MYSQL_TESTS") == "1", "requires signed disposable tenant")
class ReportWorkflow(unittest.TestCase):
    setUpClass = classmethod(fixture.ReleaseActionsHTTP.setUpClass.__func__)
    identity = fixture.ReleaseActionsHTTP.identity
    invoke = fixture.ReleaseActionsHTTP.invoke
    evidence = fixture.ReleaseActionsHTTP.evidence
    get = fixture.ReleaseActionsHTTP.get
    asset = fixture.ReleaseActionsHTTP.asset
    publish_asset = fixture.ReleaseActionsHTTP.publish_asset
    login = fixture.ReleaseActionsHTTP.login
    receipt = fixture.ReleaseActionsHTTP.receipt
    business = fixture.ReleaseActionsHTTP.business

    def test_table_to_four_files_draft_revision_and_handoff(self) -> None:
        analyst = self.login("b1.analyst")
        other = self.login("b1.nonowner")

        def call(name: str, payload: dict, client: TestClient | None = None) -> dict:
            return self.business(client or analyst, name, payload)["data"]

        chat = self.receipt(
            analyst.post("/api/v2/agent/conversations", json={"assistant": "analyst", "title": "核对到账"})
        )["data"]
        cid = chat["id"]
        shared = {"conversation_id": cid}
        book = Workbook()
        sheet = book.active
        sheet.title = "收款"
        for r in [["编号", "供应商", "到账金额"], ["0001", "甲", 132.5], ["0002", "乙", 215], ["0003", "甲", 102.5]]:
            sheet.append(r)
        raw = io.BytesIO()
        book.save(raw)
        source = self.receipt(
            analyst.post(
                "/api/v2/agent/conversations/" + cid + "/attachments", files={"file": ("样表.xlsx", raw.getvalue())}
            )
        )["data"]
        table = call("analysis.open", shared | {"attachment_id": source["id"]})
        self.assertEqual(table["preview"][0], {"编号": "0001", "供应商": "甲", "到账金额": 132.5})
        self.assertEqual(table["sources"][0]["kind"], "attachment")
        handle = shared | {"handle": table["handle"]}
        self.assertEqual(other.post("/api/v2/capabilities/analysis.inspect:invoke", json=handle).status_code, 404)
        field = next(key for key, label in table["formula_fields"].items() if label == "到账金额")
        multiplied = call(
            "analysis.compute",
            handle
            | {
                "operation": {"op": "derive", "name": "到账两倍", "expression": field + " * 2"},
            },
        )
        self.assertEqual([r["到账两倍"] for r in multiplied["preview"]], [265, 430, 205])
        second_handle = shared | {"handle": multiplied["handle"]}
        replay = call("analysis.inspect", second_handle)
        self.assertEqual((replay["result_hash"], replay["sources"]), (multiplied["result_hash"], table["sources"]))
        self.assertEqual(
            other.post("/api/v2/capabilities/analysis.inspect:invoke", json=second_handle).status_code, 404
        )
        summary = call(
            "analysis.compute",
            handle
            | {
                "operation": {
                    "op": "group_aggregate",
                    "columns": ["供应商"],
                    "measures": [{"function": "sum", "name": "到账金额", "column": "到账金额"}],
                }
            },
        )
        self.assertEqual(summary["preview"], [{"供应商": "甲", "到账金额": 235}, {"供应商": "乙", "到账金额": 215}])
        # Version 1 represents a saved pre-upgrade draft.
        with patch("backend.domains.artifacts.editions.CURRENT_OFFICE_LAYOUT", 4):
            asset = call("artifact.compose", handle | {"title": "到账核对清单", "template": "ledger_export"})
        aid = asset["id"]
        path = "/api/v2/artifacts/" + aid
        old_files = {}
        for fmt in ("html", "docx", "xlsx", "md"):
            response = analyst.get(f"{path}/versions/1/files/{fmt}")
            self.assertEqual(response.status_code, 200)
            old_files[fmt] = response.content
        v = {"artifact_id": aid, "expected_version": 1}
        bad = analyst.post(
            "/api/v2/capabilities/artifact.add_blocks:invoke",
            json=v | {"title": "核对", "text": "另有 999 元。", "citations": ["c1"]},
        )
        self.assertEqual(bad.status_code, 422, bad.text)
        self.assertEqual(bad.json()["error"]["code"], "NUMERIC_CHECK_FAILED")
        unknown = analyst.post(
            "/api/v2/capabilities/artifact.add_blocks:invoke",
            json=v | {"title": "字段检查", "text": "{{v:result[0].未授权字段}}", "citations": ["c1"]},
        )
        self.assertEqual(unknown.json()["error"]["code"], "NUMERIC_CHECK_FAILED")
        change = call(
            "artifact.add_blocks",
            v
            | {
                "title": "经办说明",
                "text": "共 {{v:result.total}} 条，首笔 {{v:result[0].到账金额|number:2}} 元。",
                "citations": ["c1"],
            },
        )
        v["expected_version"] = change["version"]
        self.assertEqual(v["expected_version"], 2)
        current = self.receipt(analyst.get(path))["data"]
        self.assertEqual({i["format"] for i in current["files"]}, {"html", "docx", "xlsx", "md"})
        folder = path + "/versions/2/files/"

        def download(fmt: str) -> bytes:
            res = analyst.get(folder + fmt)
            self.assertEqual(res.status_code, 200, res.text[:100] if res.status_code != 200 else "")
            return res.content

        web = download("html").decode()
        self.assertIn("Content-Security-Policy", web)
        self.assertIn("到账金额", web)
        self.assertIn("共 3 条，首笔 132.50 元。", web)
        self.assertEqual(current["spec"]["meta"]["classification"], "个人")
        doc = Document(io.BytesIO(download("docx")))
        self.assertTrue(doc.tables)
        reference = next(p for p in doc.paragraphs if p.text.startswith("[c1]") and "\n" in p.text)
        self.assertTrue(reference.paragraph_format.keep_together)
        for fmt, raw in old_files.items():
            self.assertEqual(analyst.get(f"{path}/versions/1/files/{fmt}").content, raw)
        self.assertAlmostEqual(doc.sections[0].top_margin.cm, 3.7, places=1)
        xlsx = load_workbook(io.BytesIO(download("xlsx")))
        self.assertEqual(xlsx.sheetnames[:2], ["说明", "汇总"])
        data = xlsx["查询明细"]
        self.assertEqual(data["A2"].value, "0001")
        self.assertEqual(data["C2"].data_type, "n")
        self.assertEqual(data["C5"].value, "=SUBTOTAL(109,C2:C4)")
        self.assertIn("[^c1]:", download("md").decode())
        with patch.dict(os.environ, {"ONTOLOGY_TABLE_ANALYSIS": "off", "ONTOLOGY_SKILL_SCRIPTS": "off"}):
            self.assertEqual(call("analysis.inspect", handle)["preview"], table["preview"])
            self.assertEqual(download("html").decode(), web)
            denied = analyst.post(
                "/api/v2/capabilities/analysis.compute:invoke",
                json=handle | {"operation": {"op": "select", "columns": ["编号"]}},
            )
            self.assertEqual((denied.status_code, denied.json()["error"]["code"]), (503, "SANDBOX_UNAVAILABLE"))
        self.assertEqual(other.get(folder + "xlsx").status_code, 404)
        self.assertEqual(call("artifact.finalize", v)["status"], "final")
        self.assertEqual(analyst.post("/api/v2/capabilities/artifact.share:invoke", json=v).status_code, 403)
        feedback = {
            "artifact_id": aid,
            "kind": "gap_definition",
            "title": "请明确退款回单保管期",
            "detail": "经办人需要一条有制度出处的期限说明。",
        }
        first = call("feedback.report_gap", feedback)
        second = call("feedback.report_gap", feedback)
        self.assertEqual(first["id"], second["id"])
        item = next(i for i in call("feedback.list", {})["items"] if i["id"] == first["id"])
        self.assertEqual(item["times_reported"], 2)
        handled = call(
            "feedback.convert", {"id": item["id"], "version": item["version"], "reason": "交建设人员核对依据"}, other
        )
        self.assertTrue(handled["changeset_id"].startswith("CS-"))
        proposal = call("changeset.get", {"changeset_id": handled["changeset_id"]}, other)
        self.assertTrue(proposal["items"])
        self.assertIn("converted", {e["result"].get("status") for e in call("event.list", {})["items"]})

        frozen = {fmt: download(fmt) for fmt in ("html", "docx", "xlsx", "md")}
        self.receipt(analyst.post("/api/v2/agent/conversations/" + cid + "/archive"))
        self.receipt(analyst.post("/api/v2/agent/conversations/" + cid + "/erase", json={"confirm": True}))
        self.assertEqual(analyst.get("/api/v2/agent/conversations/" + cid).status_code, 404)
        after = self.receipt(analyst.get(path))["data"]
        self.assertTrue(after["source_conversation_erased"])
        self.assertFalse(after["can_share"])
        self.assertEqual(after["spec"]["citations"]["c1"]["path"], "")
        self.assertEqual({fmt: download(fmt) for fmt in frozen}, frozen)
        self.assertEqual(other.get(folder + "xlsx").status_code, 404)
        self.assertEqual(analyst.get(path + "/versions/1/files/xlsx").status_code, 404)
        self.assertEqual(call("artifact.archive", v)["status"], "archived")
        self.assertEqual(download("xlsx"), frozen["xlsx"])

    def test_shared_public_result_checks_current_grants_and_frozen_versions(self) -> None:
        import asyncio
        from contextlib import closing

        from backend import db, jobs
        from backend.security.context import use_context

        builder = self.login("b1.modeler")
        reviewer = self.login("b1.reviewer")
        reader = self.login("b1.viewer")
        element = self.asset(builder, reviewer, "独立复核交接份数", self.evidence(builder))
        cid = self.receipt(
            builder.post("/api/v2/agent/conversations", json={"assistant": "analyst", "title": "保证金复核"})
        )["data"]["id"]
        self.receipt(
            builder.post(
                "/api/v2/agent/turns",
                json={
                    "conversation_id": cid,
                    "text": "查询独立复核交接份数",
                    "client_token": "analysis-public-receipt",
                    "request": {"capability": "semantic.search", "arguments": {"q": "独立复核交接份数"}},
                },
            )
        )
        self.assertTrue(asyncio.run(jobs.run_one(agent_only=True)))
        states = self.receipt(builder.get("/api/v2/agent/conversations/" + cid))["data"]["runs"]
        self.assertEqual(states[0]["status"], "completed", states[0])
        basis = states[0]["receipts"][0]
        self.assertTrue(states[0]["answer"]["sources"])
        self.assertIn(element["id"], [r["id"] for r in basis["sources"]])
        first = self.business(builder, "analysis.open", {"conversation_id": cid, "receipt_id": basis["id"]})["data"]
        asset = self.business(
            builder, "artifact.compose", {"conversation_id": cid, "handle": first["handle"], "title": "共享核对记录"}
        )["data"]
        path = "/api/v2/artifacts/" + asset["id"]
        ver = {"artifact_id": asset["id"], "expected_version": 1}
        self.assertEqual(reader.get(path).status_code, 404)
        self.business(
            builder,
            "artifact.add_blocks",
            ver | {"title": "口径核对", "text": "仅供本机构复核使用。", "citations": ["c1"]},
        )
        ver["expected_version"] = 2
        self.business(builder, "artifact.finalize", ver)
        self.business(builder, "artifact.share", ver)
        public = self.receipt(reader.get(path))["data"]
        self.assertEqual(public["visibility"], "org")
        self.assertEqual([v["version"] for v in public["versions"]], [2])
        self.assertNotIn(cid, str(public))
        self.assertEqual(reader.get(path + "/versions/1/files/xlsx").status_code, 404)
        self.assertEqual(reader.get(path + "/versions/2/files/xlsx").status_code, 200)
        self.assertEqual(reader.post("/api/v2/capabilities/artifact.archive:invoke", json=ver).status_code, 404)
        with use_context(self.identity(builder)), closing(db.connect()) as conn, conn:
            conn.execute("UPDATE entities SET version=version+1 WHERE id=?", (element["id"],))
        stale = reader.get(path + "/versions/2/files/xlsx")
        self.assertIn(stale.status_code, (404, 409))
        self.assertNotIn(asset["id"], [i["id"] for i in self.receipt(reader.get("/api/v2/artifacts"))["data"]["items"]])
