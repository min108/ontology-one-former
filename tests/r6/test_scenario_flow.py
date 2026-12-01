"""Two distinct signed identities use the five-step workspace and keep an outsider outside the draft."""

import os
import unittest

from fastapi.testclient import TestClient

from tests.r4b import test_release_actions as fixture


@unittest.skipUnless(os.getenv("RUN_JOBS_MYSQL_TESTS") == "1", "signed scenario on disposable MySQL")
class ScenarioFlow(unittest.TestCase):
    setUpClass = classmethod(fixture.ReleaseActionsHTTP.setUpClass.__func__)
    login = fixture.ReleaseActionsHTTP.login
    identity = fixture.ReleaseActionsHTTP.identity
    receipt = fixture.ReleaseActionsHTTP.receipt
    business = fixture.ReleaseActionsHTTP.business

    def test_manual_dossier_from_proposition_to_followup(self) -> None:
        owner = self.login("b1.modeler")
        outsider = self.login("b1.nonowner")
        member = self.login("b1.analyst")
        started = self.business(
            owner, "scenario.propose", {"title": "保证金归还", "proposition": "按合同跟进到期履约保证金"}
        )["data"]
        ident = started["scenario_id"]

        def get(user: TestClient) -> dict:
            return self.business(user, "scenario.get", {"scenario_id": ident})["data"]

        def act(name: str, body: dict, user: TestClient = owner) -> dict:
            v = get(user)["state_version"]
            return self.business(user, "scenario." + name, {"scenario_id": ident, "version": v, **body})["data"]

        self.assertEqual(
            outsider.post("/api/v2/capabilities/scenario.get:invoke", json={"scenario_id": ident}).status_code, 404
        )
        project_id = get(owner)["project_id"]
        self.assertNotIn(project_id, [p["id"] for p in outsider.get("/api/work/catalog").json()["projects"]])
        self.assertIn(project_id, [p["id"] for p in owner.get("/api/work/catalog").json()["projects"]])
        member_id = self.identity(member).user_id
        act("member_invite", {"user_id": member_id, "role": "builder"})
        act(
            "save",
            {
                "proposition": "按合同跟进到期保证金",
                "scope_in": "履约保证金",
                "scope_out": "投标保证金",
                "start_event": "合同签订",
                "end_result": "退还完成",
                "goal": "逐笔查明办理状态",
                "maintainer_user_id": member_id,
            },
        )
        steps = [
            {"key": k, "name": v, "actor": a, "confirmed": True}
            for k, v, a in [
                ("sign", "登记合同", "采购经办"),
                ("check", "核对到期日", "合同经办"),
                ("pay", "确认退款", "财务经办"),
            ]
        ]
        act("panorama_update", {"steps": steps}, member)
        act("panorama_update", {"steps": steps}, member)
        process = get(owner)["process_id"]
        changed = outsider.post(
            "/api/v2/capabilities/element.update_draft:invoke",
            json={"entity_id": process, "version": 2, "title": "未受委托修改业务全景", "reason": "校验工作室归属"},
        )
        self.assertIn(changed.status_code, {403, 404}, changed.text)
        act("advance", {"next_step": 2})
        act("problem_save", {"title": "哪笔保证金已到期？", "step_keys": ["check"], "priority": 1})
        act("advance", {"next_step": 3})
        pid = get(owner)["problems"][0]["id"]
        question = "列出需核对的保证金行，" + "说明合同、签收、到期与归还各环节的凭证和经办岗位。" * 6
        act(
            "usage_save",
            {
                "problem_ids": [pid],
                "question": question,
                "usage_type": "check",
                "acceptance": "列出合同号与到期日",
                "human_decisions": "经办人决定是否需要催办",
            },
        )
        self.assertEqual(
            member.post(
                "/api/v2/capabilities/scenario.advance:invoke",
                json={"scenario_id": ident, "version": get(owner)["state_version"], "next_step": 4, "confirm": True},
            ).status_code,
            403,
        )
        act("advance", {"next_step": 4, "confirm": True})
        gap = self.business(owner, "scenario.gap_analyze", {"scenario_id": ident})["data"]["items"][0]
        self.assertTrue(gap["title"].endswith("…"))
        self.assertTrue(gap["can_create_draft"])
        self.assertEqual(get(owner)["usages"][0]["question"], question)
        target = {"scenario_id": ident, "version": get(owner)["state_version"], "usage_id": gap["usage_ids"][0]}
        draft = {"title": "履约保证金签收条件", "kind": "rule", "scenario": target}
        path = "/api/v2/capabilities/element.create_draft:invoke"
        self.assertEqual(owner.post(path, json={**draft, "kind": "knowledge"}).status_code, 409)
        asset = self.business(
            member,
            "scenario.create_draft",
            {**target, "kind": "rule", "title": draft["title"], "content": "核对合同签收日期。"},
        )["data"]
        self.assertEqual((asset["scenario_id"], asset["version"]), (ident, target["version"] + 1))
        linked = self.business(member, "scenario.gap_analyze", {"scenario_id": ident})["data"]["items"][0]
        self.assertEqual(
            (
                linked["status"],
                linked["entity_id"],
                linked["entity_title"],
                linked["usage_ids"],
                linked["can_create_draft"],
            ),
            ("drafting", asset["entity_id"], draft["title"], gap["usage_ids"], False),
        )
        self.assertIn(asset["title"], [r["title"] for r in get(member)["refs"]])
        self.assertEqual(owner.post(path, json=draft).status_code, 409)
        private_rule = self.receipt(
            owner.post(
                path,
                json={
                    "kind": "rule",
                    "title": "限场景负责人核对的条件",
                    "meta": {"sensitivity": "restricted"},
                    "scenario": {"scenario_id": ident, "version": get(owner)["state_version"]},
                },
            )
        )["data"]["entity"]
        act(
            "requirement_update",
            {
                "requirement_id": linked["id"],
                "kind": "rule",
                "usage_ids": linked["usage_ids"],
                "title": linked["title"],
                "status": "drafting",
                "entity_id": private_rule["id"],
            },
        )
        hidden = self.business(member, "scenario.gap_analyze", {"scenario_id": ident})["data"]["items"][0]
        self.assertEqual(
            (
                hidden["status"],
                hidden["entity_id"],
                hidden["entity_title"],
                hidden["can_create_draft"],
                hidden["candidates"],
            ),
            ("verify", None, None, False, []),
        )
        self.assertNotIn(private_rule["id"], [r["id"] for r in get(member)["refs"]])
        fresh = {"scenario_id": ident, "version": get(owner)["state_version"], "requirement_id": linked["id"]}
        replacement = member.post(
            "/api/v2/capabilities/scenario.create_draft:invoke",
            json={**fresh, "kind": "rule", "title": "另行起草的条件", "content": "核对签收。"},
        )
        self.assertEqual(replacement.status_code, 409, replacement.text)
        self.assertEqual(
            owner.post(path, json={"kind": "rule", "title": "另行起草的条件", "scenario": fresh}).status_code, 409
        )
        retained = self.business(owner, "scenario.gap_analyze", {"scenario_id": ident})["data"]
        self.assertEqual(
            (retained["version"], retained["items"][0]["entity_id"]), (fresh["version"], private_rule["id"])
        )
        # An authorized explicit decision can reopen the requirement, then either builder may fill it.
        change = act(
            "requirement_update",
            {
                "requirement_id": linked["id"],
                "kind": "rule",
                "usage_ids": linked["usage_ids"],
                "title": linked["title"],
                "status": "missing",
            },
        )
        filled = self.business(
            member,
            "scenario.create_draft",
            {**fresh, "version": change["version"], "kind": "rule", "title": "另行起草的条件", "content": "核对签收。"},
        )["data"]
        self.assertEqual(
            self.business(owner, "scenario.gap_analyze", {"scenario_id": ident})["data"]["items"][0]["entity_id"],
            filled["entity_id"],
        )
        from contextlib import closing

        from backend import db
        from backend.security.context import use_context

        with use_context(self.identity(owner)), closing(db.connect()) as conn:
            for title in (draft["title"], "另行起草的条件"):
                self.assertEqual(conn.execute("SELECT COUNT(*) FROM entities WHERE title=?", (title,)).fetchone()[0], 1)
        act("decide", {"context": "催办条件", "text": "联系合同经办人后确认是否催办。"})
        act("advance", {"next_step": 5, "pending_reason": "履约台账还需经办人确认数据范围。"})
        act("followup_save", {"owner_user_id": member_id, "title": "核对台账范围", "due_date": "2026-12-15"})
        receipt = act(
            "record_acceptance", {"trial": "人工核对了三步办理过程", "limitations": "未取得已核实的真实台账。"}
        )
        self.assertEqual(receipt["result"], "partial")
        task = act(
            "task_create",
            {
                "title": "联系经办人",
                "instruction": "核对项目负责人提供的交付资料",
                "owner_user_id": member_id,
                "task_type": "material",
            },
        )["task_id"]
        ref = {"scenario_id": ident, "task_id": task}
        record = self.business(member, "scenario.task_get", ref)["data"]
        self.assertTrue(record["can_edit"])
        self.assertTrue(record["checklist"])
        self.business(member, "scenario.task_act", {**ref, "version": record["version"], "action": "claim"})
        self.assertEqual(self.business(owner, "scenario.task_get", ref)["data"]["status"], "active")
        self.assertEqual(outsider.post("/api/v2/capabilities/scenario.task_get:invoke", json=ref).status_code, 404)
        dossier = get(member)
        self.assertTrue(dossier["usages"][0]["cq_id"])
        self.assertEqual(dossier["acceptances"][0]["status"], "partial")
        self.assertIn(member_id, {p["id"] for p in dossier["people"]})
        self.assertEqual((dossier["current_step"], dossier["lifecycle"]), (5, "building"))
        self.assertEqual(dossier["usages"][0]["acceptance"]["text"], "列出合同号与到期日")
        self.assertEqual(dossier["open_items"][0]["status"], "open")
        self.assertEqual(dossier["followups"][0]["owner_user_id"], member_id)
        self.assertEqual(dossier["steps"][0]["actors"], [{"note": "采购经办"}])
        stale = owner.post(
            "/api/v2/capabilities/scenario.advance:invoke", json={"scenario_id": ident, "version": 1, "next_step": 3}
        )
        self.assertEqual(stale.status_code, 409)

    def test_draft_and_scenario_membership_share_one_write(self) -> None:
        from contextlib import closing

        from backend import db
        from backend.security.context import use_context

        owner = self.login("b1.modeler")
        outsider = self.login("b1.nonowner")
        contributor = self.login("b1.analyst")
        scene = self.business(owner, "scenario.propose", {"title": "回单签收", "proposition": "核对签收原件"})["data"][
            "scenario_id"
        ]

        def dossier() -> dict:
            return self.business(owner, "scenario.get", {"scenario_id": scene})["data"]

        self.business(
            owner,
            "scenario.member_invite",
            {
                "scenario_id": scene,
                "version": dossier()["state_version"],
                "user_id": self.identity(contributor).user_id,
                "role": "contributor",
            },
        )
        state = dossier()
        path = "/api/v2/capabilities/element.create_draft:invoke"
        body = {
            "kind": "data",
            "title": "场景内签收登记",
            "scenario": {"scenario_id": scene, "version": state["state_version"]},
        }
        self.assertIn(outsider.post(path, json=body).status_code, {403, 404})
        self.assertEqual(contributor.post(path, json=body).status_code, 403)
        missing = {**body, "scenario": {**body["scenario"], "requirement_id": 99999999}}
        self.assertEqual(owner.post(path, json=missing).status_code, 404)
        self.assertEqual(dossier()["state_version"], state["state_version"])
        saved = self.receipt(owner.post(path, json=body))["data"]["entity"]
        self.assertEqual(saved["_meta"]["module_id"], state["module_id"])
        self.assertEqual(owner.post(path, json=body).status_code, 409)
        after = dossier()
        self.assertEqual(after["state_version"], state["state_version"] + 1)
        self.assertEqual([r["id"] for r in after["refs"] if r["title"] == body["title"]], [saved["id"]])
        with use_context(self.identity(owner)), closing(db.connect()) as conn:
            self.assertEqual(
                conn.execute("SELECT COUNT(*) FROM entities WHERE title=?", (body["title"],)).fetchone()[0], 1
            )
        generic = self.receipt(owner.post(path, json={"kind": "data", "title": "常规签收登记"}))["data"]["entity"]
        self.assertNotEqual(generic["_meta"]["module_id"], state["module_id"])
        self.assertEqual(dossier()["state_version"], after["state_version"])

    def test_delegated_creation_uses_only_the_current_scenario_membership(self) -> None:
        from concurrent.futures import ThreadPoolExecutor
        from contextlib import closing

        from backend import db
        from backend.security.context import use_context

        owner = self.login("b1.modeler")
        analyst = self.login("b1.analyst")
        outsider = self.login("b1.nonowner")
        ident = self.business(owner, "scenario.propose", {"title": "到账办理", "proposition": "按合同核对到账"})[
            "data"
        ]["scenario_id"]
        target = {"scenario_id": ident}
        path = "/api/v2/capabilities/scenario.create_draft:invoke"
        unit = {"kind": "metric", "title": "本次到账金额", "content": "按合同逐笔合计到账金额。"}

        def snapshot() -> dict:
            return self.business(owner, "scenario.get", target)["data"]

        def body() -> dict:
            return {**target, "version": snapshot()["state_version"], **unit}

        member = {"user_id": self.identity(analyst).user_id}
        self.assertIn(outsider.post(path, json=body()).status_code, {403, 404})
        self.business(
            owner,
            "scenario.member_invite",
            {**target, "version": snapshot()["state_version"], **member, "role": "contributor"},
        )
        self.assertEqual(analyst.post(path, json=body()).status_code, 403)
        self.business(
            owner,
            "scenario.member_invite",
            {**target, "version": snapshot()["state_version"], **member, "role": "builder"},
        )
        generic = "/api/v2/capabilities/element.create_draft:invoke"
        self.assertEqual(analyst.post(generic, json={"kind": "data", "title": unit["title"]}).status_code, 403)
        self.assertEqual(
            analyst.post(
                generic,
                json={
                    "kind": "data",
                    "title": unit["title"],
                    "scenario": {**target, "version": snapshot()["state_version"]},
                },
            ).status_code,
            403,
        )
        current = body()
        for invalid in (
            {"kind": "dataset"},
            {"content": "   "},
            {"payload": {"unit": "元"}},
            {"usage_id": 1, "requirement_id": 1},
        ):
            self.assertEqual(analyst.post(path, json={**current, **invalid}).status_code, 422)
        self.assertEqual(analyst.post(path, json={**current, "requirement_id": 99999999}).status_code, 404)
        self.assertEqual(snapshot()["state_version"], current["version"])
        # Two authorized tabs start from the same version. Only one new draft and reference can commit.
        second_tab = self.login("b1.analyst")
        with ThreadPoolExecutor(max_workers=2) as workers:
            posted = list(workers.map(lambda client: client.post(path, json=current), (analyst, second_tab)))
        self.assertCountEqual([response.status_code for response in posted], [200, 409])
        saved = next(response.json()["data"] for response in posted if response.status_code == 200)
        sig = saved["entity_id"]
        self.assertEqual(
            saved,
            {**target, "version": current["version"] + 1, "entity_id": sig, "title": unit["title"], "kind": "metric"},
        )
        self.assertIn(sig, [r["id"] for r in self.business(analyst, "scenario.get", target)["data"]["refs"]])
        self.assertEqual(analyst.get("/api/v2/elements/" + sig).status_code, 404)
        with use_context(self.identity(owner)), closing(db.connect()) as conn:
            rows = conn.execute(
                "SELECT e.id,m.module_id,e.status FROM entities e "
                "JOIN entity_meta m ON m.entity_id=e.id WHERE e.title=?",
                (unit["title"],),
            ).fetchall()
            self.assertEqual(
                [(r["id"], r["module_id"], r["status"]) for r in rows], [(sig, snapshot()["module_id"], "draft")]
            )
        self.business(owner, "scenario.member_remove", {**target, "version": saved["version"], **member})
        self.assertIn(analyst.post(path, json=body()).status_code, {403, 404})
        self.assertIn(analyst.post("/api/v2/capabilities/scenario.get:invoke", json=target).status_code, {403, 404})

    def test_historical_project_keeps_its_tasks_and_submitted_work_has_one_inbox(self) -> None:
        import json
        from contextlib import closing

        from backend import db
        from backend.security.context import use_context

        member = self.login("b1.modeler")
        person = self.identity(member)
        with use_context(person), closing(db.connect()) as conn, conn:
            for ident, kind, payload in (
                ("HIST-R6", "project", {"project_mode": "asset_build"}),
                ("HIST-R6-T", "task", {"project_id": "HIST-R6", "owner_user_id": person.user_id}),
            ):
                conn.execute(
                    "INSERT INTO entities(id,kind,title,summary,domain,org_id,status,"
                    "source_kind,payload,created_at,updated_at,version) "
                    "VALUES(?,?,?,'原专题','采购','sub-01',?,'demo',?,?,?,1)",
                    (
                        ident,
                        kind,
                        "原有共建" if kind == "project" else "资料核对",
                        "draft" if kind == "project" else "review",
                        json.dumps(payload),
                        db.now(),
                        db.now(),
                    ),
                )
        choices = self.business(member, "scenario.historical", {})["data"]["items"]
        self.assertIn("HIST-R6", [v["id"] for v in choices])
        body = {"project_id": "HIST-R6", "version": 1}
        scenario = self.business(member, "scenario.migrate_project", body)["data"]["scenario_id"]
        self.assertEqual(self.business(member, "scenario.migrate_project", body)["data"]["scenario_id"], scenario)
        info = self.business(member, "scenario.get", {"scenario_id": scenario})["data"]
        self.assertEqual(info["project_id"], "HIST-R6")
        self.assertEqual([t["id"] for t in info["tasks"]], ["HIST-R6-T"])
        reviewer = self.login("b1.reviewer")
        receipt = self.business(reviewer, "review.work", {})["data"]
        self.assertIn("HIST-R6-T", [t["id"] for t in receipt["tasks"]])
        catalog = reviewer.get("/api/work/catalog").json()
        self.assertIn("HIST-R6-T", [t["id"] for t in catalog["tasks"]])
        self.assertNotIn("HIST-R6", [p["id"] for p in catalog["projects"]])
        self.assertIsNone(reviewer.get("/api/tasks/HIST-R6-T/workspace").json()["project"])
        dossier = reviewer.get("/api/entities/HIST-R6-T").json()
        self.assertNotIn("project_id", dossier["payload"])
        self.assertNotIn("HIST-R6", [edge["source"] for edge in dossier["relations"]["incoming"]])
        self.assertFalse(reviewer.get("/api/entities/HIST-R6-T/route").json()["project_id"])
        self.assertFalse(reviewer.get("/api/activity", params={"entity_id": "HIST-R6"}).json()["items"])
        private = reviewer.get("/api/entities/HIST-R6")
        self.assertEqual(private.status_code, 404)
        self.assertEqual(
            self.business(reviewer, "scenario.task_get", {"task_id": "HIST-R6-T", "scenario_id": scenario})["data"][
                "title"
            ],
            "资料核对",
        )
