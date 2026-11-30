import asyncio
import io
import json
import os
import time
import unittest
from unittest.mock import patch

from docx import Document
from fastapi.testclient import TestClient
from httpx import Response

from tests.r2 import test_build


@unittest.skipUnless(os.getenv("RUN_JOBS_MYSQL_TESTS") == "1", "signed delivery needs disposable MySQL")
class SpecialArchives(unittest.TestCase):
    setUpClass = classmethod(test_build.BuildMySQL.setUpClass.__func__)
    tearDownClass = classmethod(test_build.BuildMySQL.tearDownClass.__func__)
    login = test_build.BuildMySQL.login

    def ok(self, response: Response) -> dict:
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def test_signed_frozen_delivery_opens_in_word_and_survives_reopening(self) -> None:
        maker, reviewer, foreign = (self.login(name) for name in ("fixture.builder", "fixture.reviewer", "r2.other"))
        title, conclusion = "验收冻结专项", "交付时的结论与银行原件一致。"
        project = self.ok(
            maker.post(
                "/api/special-projects",
                json={
                    "title": title,
                    "scope": "以本期回执为范围",
                    "original_work_conclusion": conclusion,
                },
            )
        )["project"]
        base = "/api/special-projects/" + project["id"]
        material = self.ok(
            maker.post(
                "/api/materials/upload",
                files={
                    "file": ("签收回执.txt", "核对一份签收回执。".encode(), "text/plain"),
                },
            )
        )
        self.ok(
            maker.post(
                base + "/materials",
                json={
                    "material_ids": [material["id"]],
                    "registration": {
                        "category": "working_paper",
                        "disposition": "usable",
                        "reviewed": True,
                        "classification_confirmed": True,
                    },
                },
            )
        )
        matter = self.ok(maker.post(base + "/matters", json={"title": "本期签收核对"}))["entity"]
        pending = reviewer.post(base + "/deliveries", json={"note": "核对交付时账面与签收凭据"})
        self.assertEqual(pending.status_code, 409)
        self.ok(
            reviewer.patch(
                base + "/matters/" + matter["id"],
                json={
                    "review_state": "excluded",
                    "review_note": "本期范围以外，留待来期核对。",
                },
            )
        )
        delivery = self.ok(
            reviewer.post(base + "/deliveries", json={"note": "另行核对过事项范围及原件", "archive": True})
        )
        edition = base + "/deliveries/" + delivery["id"]
        self.assertEqual(self.ok(maker.get(edition))["snapshot"], delivery["snapshot"])
        raw = maker.get(edition + "/export?format=docx")
        self.assertEqual(raw.status_code, 200)
        self.assertIn("wordprocessingml", raw.headers["content-type"])
        self.assertIn("special-delivery-v1.docx", raw.headers["content-disposition"])
        doc = Document(io.BytesIO(raw.content))
        text = "\n".join(item.text for item in doc.paragraphs)
        for phrase in (title, conclusion, "本期签收核对", "工作底稿", delivery["snapshot"]["boundary"]):
            self.assertIn(phrase, text)
        self.assertAlmostEqual(doc.sections[0].top_margin.cm, 3.7, places=1)
        self.assertIn(conclusion, maker.get(edition + "/export").text)
        self.assertEqual(self.ok(maker.get(edition + "/export?format=json")), delivery["snapshot"])
        self.ok(
            maker.post(
                "/api/projects/" + project["id"] + "/action",
                json={"action": "revise", "reason": "依照新收凭据复核范围"},
            )
        )
        self.ok(maker.patch(base + "/scope", json={"original_work_conclusion": "下一版正在核对。"}))
        self.assertEqual(maker.get(edition + "/export?format=docx").content, raw.content)
        for suffix in ("", "/export", "/export?format=json", "/export?format=docx"):
            self.assertEqual(foreign.get(edition + suffix).status_code, 404)

    def test_shared_capabilities_gate_review_and_reuse_original_records(self) -> None:
        maker, reviewer, foreign = (self.login(name) for name in ("fixture.builder", "fixture.reviewer", "r2.other"))

        def call(person: TestClient, name: str, **body: object) -> Response:
            return person.post("/api/v2/capabilities/special." + name + ":invoke", json=body)

        saved = self.ok(call(maker, "save", title="上期票据回访", scope="核对原件签收时间"))["data"]
        key = {"project_id": saved["id"]}
        original = "/api/special-projects/" + saved["id"]
        self.assertEqual(self.ok(call(maker, "list", search="上期票据回访"))["data"]["items"][0]["id"], saved["id"])
        self.assertEqual(call(foreign, "check_delivery", **key).status_code, 404)
        self.assertEqual(call(maker, "save", **key, version=245, scope="过期修改").status_code, 409)
        source = self.ok(
            maker.post(
                "/api/materials/upload", files={"file": ("签收.txt", "本期货物已经签收。".encode(), "text/plain")}
            )
        )
        self.ok(
            call(
                maker,
                "collect",
                **key,
                material_ids=[source["id"]],
                registration={
                    "category": "working_paper",
                    "disposition": "usable",
                    "reviewed": True,
                    "classification_confirmed": True,
                },
            )
        )
        matter = self.ok(call(maker, "save_matter", **key, title="到货签收"))["data"]["id"]
        evidence = self.ok(
            call(
                maker,
                "save_evidence",
                **key,
                matter_id=matter,
                source_ref={"source_id": source["id"], "quote": "本期货物已经签收"},
                stance="supports",
                note="以本期签收单为准",
            )
        )["data"]["id"]
        self.assertEqual(
            call(
                maker,
                "review_evidence",
                **key,
                evidence_id=evidence,
                version=1,
                review_state="confirmed",
                note="原件已查",
            ).status_code,
            403,
        )
        self.ok(
            call(
                reviewer,
                "review_evidence",
                **key,
                evidence_id=evidence,
                version=1,
                review_state="confirmed",
                note="原件已查",
            )
        )
        current = self.ok(maker.get(original + "/workspace"))
        data = {
            **key,
            "matter_id": matter,
            "version": current["matters"][0]["version"],
            "review_state": "checked",
            "review_note": "确认签收原件",
        }
        self.assertEqual(call(maker, "review_matter", **data).status_code, 403)
        self.ok(call(reviewer, "review_matter", **data))
        check = self.ok(call(reviewer, "check_delivery", **key))["data"]
        self.assertTrue(check["ready"], check)
        version = self.ok(maker.get(original + "/workspace"))["project"]["version"]
        delivery = {**key, "version": version, "note": "逐项核对本期签收单"}
        self.assertEqual(call(maker, "deliver", **delivery).status_code, 403)
        archived = self.ok(call(reviewer, "deliver", **delivery))["data"]
        downloaded = self.ok(call(maker, "export", **key, delivery_id=archived["id"], format="docx"))["data"]["href"]
        self.assertEqual(
            maker.get(downloaded).content,
            maker.get(original + "/deliveries/" + archived["id"] + "/export?format=docx").content,
        )
        self.assertEqual(call(foreign, "export", **key, delivery_id=archived["id"]).status_code, 404)
        current = self.ok(maker.get(original + "/workspace"))["project"]["version"]
        reopen = {**key, "reason": "收到下期补充原件", "version": current}
        self.assertEqual(call(foreign, "reopen", **reopen).status_code, 404)
        self.assertEqual(call(maker, "reopen", **{**reopen, "version": current - 1}).status_code, 409)
        self.assertEqual(self.ok(call(maker, "reopen", **reopen))["data"]["status"], "active")
        self.assertEqual(call(maker, "reopen", **reopen).status_code, 409)
        self.assertEqual(
            self.ok(call(maker, "export", **key, delivery_id=archived["id"], format="docx"))["data"]["href"], downloaded
        )

    def test_original_inspector_pages_ledger_cells_and_observes_changed_source_grants(self) -> None:
        from contextlib import closing

        from backend import db
        from backend.kernel.metadata import sync_meta
        from backend.projects import _get
        from backend.security import store
        from backend.security.context import use_context

        maker, reviewer = (self.login(x) for x in ("fixture.builder", "fixture.reviewer"))

        def call(name: str, **body: object) -> dict:
            return self.ok(maker.post("/api/v2/capabilities/special." + name + ":invoke", json=body))["data"]

        pid = call("save", title="本期分批入库", scope="依据原表逐行核对")["id"]
        base = "/api/special-projects/" + pid
        org = self.ok(maker.get("/api/entities", params={"kind": "organization", "page_size": 1}))["items"][0]["id"]
        content = "事项,保管单位\n" + "\n".join(f"入库第{i}笔,第{i}库房" for i in range(1, 36))
        dataset = self.ok(
            maker.post(
                "/api/datasets/upload",
                files={"file": ("原始账册.csv", content.encode("utf-8-sig"), "text/csv")},
                data={
                    "org_id": org,
                    "title": "原始账册",
                    "header_start": "1",
                    "header_rows": "1",
                    "import_group_id": "专项行列复核",
                    "import_item_id": "本月原件",
                },
            )
        )["entity"]["id"]
        call("collect", project_id=pid, material_ids=[dataset], registration={"category": "ledger"})
        mid = call("save_matter", project_id=pid, title="核对第三十一笔")["id"]
        source = base + "/source/" + dataset
        self.assertEqual(len(self.ok(maker.get(source))["rows"]), 30)
        page = self.ok(maker.get(source, params={"offset": 30}))
        self.assertEqual(page["total"], 35)
        row = page["rows"][0]
        column = next(k for k, v in row["values"].items() if v == "第31库房")
        call(
            "save_evidence",
            project_id=pid,
            matter_id=mid,
            stance="supports",
            source_ref={
                "source_id": dataset,
                "row_no": row["row_no"],
                "column_name": column,
                "quote": row["values"][column],
            },
        )
        task = self.ok(
            maker.post(
                "/api/projects/" + pid + "/tasks",
                json={"title": "核对原表", "instruction": "逐行比对签收", "task_type": "material"},
            )
        )["entity"]["id"]
        workspace = self.ok(maker.get(base + "/workspace"))
        reference = workspace["evidence"][0]["payload"]["source_ref"]
        audit = workspace["audit"]
        self.assertEqual(audit["missing"], [item["message"] for item in audit["checks"]])
        self.assertIn(("task", task), {(item["panel"], item.get("task_id")) for item in audit["checks"]})
        self.assertEqual(
            (reference["quote"], reference["row_no"], reference["column_name"]), ("第31库房", row["row_no"], column)
        )
        identity = store.authenticate_session(maker.cookies.get("ontology_session"), "source-inspection")[0]
        with use_context(identity), closing(db.connect()) as connection, connection:
            sync_meta(
                connection, _get(connection, dataset), {"owner_user_id": identity.user_id, "sensitivity": "restricted"}
            )
        self.assertEqual(reviewer.get(source, params={"offset": 30}).status_code, 404)
        self.assertEqual(reviewer.get(base + "/workspace").status_code, 404)
        self.assertEqual(reviewer.get("/api/projects/" + pid + "/workspace").status_code, 404)
        self.assertEqual(reviewer.get("/api/tasks/" + task + "/workspace").status_code, 404)
        catalog = self.ok(reviewer.get("/api/work/catalog"))
        self.assertNotIn(pid, {p["id"] for p in catalog["projects"]})
        self.assertNotIn(task, {t["id"] for t in catalog["tasks"]})
        self.assertIn(pid, {p["id"] for p in self.ok(maker.get("/api/work/catalog"))["projects"]})
        self.assertEqual(self.ok(maker.get(source, params={"offset": 30}))["rows"], page["rows"])

    def test_leased_refinement_opens_one_proposal_and_excludes_an_unverified_quote(self) -> None:
        from backend import jobs

        maker = self.login("fixture.builder")
        call = test_build.BuildMySQL.invoke
        pid = call(self, maker, "special.save", {"title": "仓库盘点复核", "scope": "核对本次盘点与交接记录"})["id"]
        base = "/api/special-projects/" + pid + "/workspace"
        quotes = ["三号仓库于本期完成原材料盘点。", "交接单已经由主管当场复核并签收。"]
        ids = [
            self.ok(maker.post("/api/materials/upload", files={"file": ("现场记录.txt", q.encode(), "text/plain")}))[
                "id"
            ]
            for q in quotes
        ]
        call(
            self,
            maker,
            "special.collect",
            {
                "project_id": pid,
                "material_ids": ids,
                "registration": {
                    "category": "working_paper",
                    "disposition": "usable",
                    "classification_confirmed": True,
                    "reviewed": True,
                },
            },
        )
        matter = call(self, maker, "special.save_matter", {"project_id": pid, "title": "核验两处签收"})["id"]
        with patch("backend.ai.config", return_value={"api_key": "test-provider"}):
            queued = call(
                self, maker, "special.refine", {"project_id": pid, "material_ids": ids, "matter_ids": [matter]}
            )

        async def provider(messages: list[dict[str, str]], structured: bool) -> str:
            self.assertTrue(structured)
            packet = json.loads(messages[-1]["content"])
            if "原材料" in packet:
                self.assertEqual({r["material_id"] for r in packet["原材料"]}, set(ids))
                candidate = {
                    "kind": "knowledge",
                    "title": "现场交接核对",
                    "content": "以盘点与签收的两份原始记录核对本期物料交接。",
                    "matter_ids": [matter],
                    "source_refs": [{"source_id": sid, "quote": q} for sid, q in zip(ids, quotes, strict=True)],
                }
                invented = {
                    **candidate,
                    "title": "待排除的引句",
                    "source_refs": [{"source_id": ids[0], "quote": "未记载的金额"}],
                }
                return json.dumps({"candidates": [candidate, invented]})
            return json.dumps({"candidates": packet["candidates"]})

        with patch("backend.ai.complete", side_effect=provider) as generation:
            deadline = time.monotonic() + 25
            while time.monotonic() < deadline:
                if not asyncio.run(jobs.run_one()):
                    time.sleep(0.1)
                    continue
                workspace = self.ok(maker.get(base))
                record = next(j for j in workspace["jobs"] if j["id"] == queued["id"])
                if record["status"] in {"failed", "completed"}:
                    break
            else:
                self.fail("已提交的任务在租约期限内未完成")
        self.assertEqual(record["status"], "completed", record)
        generation.assert_awaited()
        self.assertEqual(generation.await_count, 2)
        result = record["result"]
        self.assertEqual([item["title"] for item in result["invalid_candidates"]], ["待排除的引句"])
        self.assertEqual(len(result["candidate_ids"]), 1)
        self.assertEqual(set(result["coverage"]), set(ids))
        self.assertEqual(workspace["outputs"], [])
        view = self.ok(maker.get("/api/v2/changesets/" + result["changeset_id"]))["data"]
        self.assertEqual(view["special_project_id"], pid)
        self.assertEqual([item["after_data"]["id"] for item in view["items"]], result["candidate_ids"])
        self.assertEqual({r["quote"] for r in view["items"][0]["evidence"]}, set(quotes))

    def test_project_proposal_records_multi_source_decision_and_historical_ids(self) -> None:
        maker, foreign = (self.login(name) for name in ("fixture.builder", "r2.other"))
        cap = "/api/v2/capabilities/special."

        def call(name: str, **args: object) -> dict:
            return self.ok(maker.post(cap + name + ":invoke", json=args))["data"]

        saved = call("save", title="两地签收专项", scope="核对两份原始签收凭据")
        pid = saved["id"]
        base = "/api/special-projects/" + pid

        def version() -> int:
            return self.ok(maker.get(base + "/workspace"))["project"]["version"]

        quotes = ["东部仓库已按单据签收。", "西部仓库已按原件交接。"]
        mats = [
            self.ok(maker.post("/api/materials/upload", files={"file": ("签收.txt", q.encode(), "text/plain")}))["id"]
            for q in quotes
        ]
        call(
            "collect",
            project_id=pid,
            material_ids=mats,
            registration={
                "category": "working_paper",
                "disposition": "usable",
                "reviewed": True,
                "classification_confirmed": True,
            },
        )
        matter = call("save_matter", project_id=pid, title="核对两处原件")["id"]
        refs = [{"source_id": sid, "quote": q, "matter_id": matter} for sid, q in zip(mats, quotes, strict=True)]
        args = {
            "title": "仓库交接方法",
            "kind": "knowledge",
            "content": "分别核对两处签收凭据。",
            "matter_ids": [matter],
            "source_refs": refs,
        }
        cid = call("save_candidate", project_id=pid, version=version(), **args)["id"]
        proposal = call("form_proposal", project_id=pid, version=version(), candidate_ids=[cid])["changeset_id"]
        path = "/api/v2/changesets/" + proposal
        initial = self.ok(maker.get(path))["data"]
        self.assertEqual(initial["special_project_id"], pid)
        item = initial["items"][0]
        self.assertEqual(item["after_data"]["id"], cid)
        self.assertEqual([r["quote"] for r in item["evidence"]], quotes)
        self.assertEqual(foreign.get(path).status_code, 404)
        stale = version()
        call(
            "decide_candidate",
            project_id=pid,
            version=stale,
            candidate_id=cid,
            action="defer",
            reason="月底补充签收件",
            followup_owner="本期经办人",
        )
        self.assertEqual(self.ok(maker.get(path))["data"]["items"][0]["decision"], "deferred")
        self.assertEqual(
            maker.post(
                cap + "decide_candidate:invoke",
                json={
                    "project_id": pid,
                    "version": stale,
                    "candidate_id": cid,
                    "action": "restore",
                    "reason": "已收齐",
                },
            ).status_code,
            409,
        )
        self.ok(
            maker.post(base + "/candidates/" + cid + "/review", json={"action": "restore", "reason": "签收件已补充"})
        )
        self.assertEqual(self.ok(maker.get(path))["data"]["items"][0]["decision"], "pending")
        result = call(
            "decide_candidate",
            project_id=pid,
            version=version(),
            candidate_id=cid,
            action="adopt",
            reason="两处签收原件已复核",
        )
        final = self.ok(maker.get(path))["data"]["items"][0]
        self.assertEqual(final["applied_entity_id"], result["entity_id"])
        asset = self.ok(maker.get("/api/entities/" + result["entity_id"]))
        self.assertEqual(asset["status"], "draft")
        self.assertEqual({r["quote"] for r in asset["payload"]["source_refs"]}, set(quotes))
        self.assertEqual(
            self.ok(
                maker.post(base + "/candidates/" + cid + "/review", json={"action": "adopt", "reason": "幂等复核"})
            )["entity"]["id"],
            result["entity_id"],
        )
