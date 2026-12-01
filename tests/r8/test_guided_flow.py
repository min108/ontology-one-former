"""Signed actors take a narrative, a package and a scoped consultation through the normal gateway."""

import os
import unittest

from fastapi.testclient import TestClient

from tests.r4b import test_release_actions as fixture


@unittest.skipUnless(os.getenv("RUN_JOBS_MYSQL_TESTS") == "1", "signed, isolated tenant")
class GuidedConstruction(unittest.TestCase):
    setUpClass = classmethod(fixture.ReleaseActionsHTTP.setUpClass.__func__)
    login = fixture.ReleaseActionsHTTP.login
    identity = fixture.ReleaseActionsHTTP.identity
    receipt = fixture.ReleaseActionsHTTP.receipt
    business = fixture.ReleaseActionsHTTP.business

    def test_interview_anchors_three_points_and_reads_the_same_changeset(self) -> None:
        owner = self.login("b1.modeler")
        narrative = "先核对每份付款申请的合同编号。\n遇到重复流水时向出纳核对原件。\n退款完成后保留银行回单。"
        doc = self.business(owner, "interview.record", {"mode": "record", "title": "财务复核访谈", "text": narrative})[
            "data"
        ]
        self.assertEqual([v["content"] for v in doc["turns"]], narrative.splitlines())
        args = {"material_id": doc["id"], "version": doc["version"]}
        ready = self.business(owner, "recipe.start", {"recipe": "C", **args})["data"]
        again = self.business(owner, "interview.finish", args)["data"]
        self.assertEqual(again, ready)
        record = self.business(owner, "changeset.get", {"changeset_id": ready["changeset_id"]})["data"]
        self.assertEqual(len(record["items"]), 3)
        for item, line in zip(record["items"], narrative.splitlines(), strict=True):
            self.assertEqual(item["target_kind"], "knowledge")
            self.assertEqual(item["evidence"][0]["quote"], line)
            self.assertEqual(item["evidence"][0]["source_version"], ready["source_version"])
        line = self.business(
            owner, "interview.record", {"title": "现场访谈", "text": "今天核对首笔付款。", "mode": "interview"}
        )["data"]
        self.assertTrue(line["question"].endswith("？"))
        self.assertEqual(
            owner.post(
                "/api/v2/capabilities/interview.record:invoke",
                json={"material_id": line["id"], "version": line["version"] + 1, "text": "新的原话"},
            ).status_code,
            409,
        )

    def test_consultation_is_signed_and_scenario_assistant_cannot_switch_target(self) -> None:
        owner = self.login("b1.modeler")
        member = self.login("b1.analyst")
        outsider = self.login("b1.nonowner")
        ident = self.business(
            owner, "scenario.propose", {"title": "成员请教", "proposition": "核对财务原话与办理依据"}
        )["data"]["scenario_id"]

        def call(person: TestClient, name: str, **body: object) -> dict:
            scene = self.business(owner, "scenario.get", {"scenario_id": ident})["data"]
            return self.business(
                person, "scenario." + name, {"scenario_id": ident, "version": scene["state_version"], **body}
            )["data"]

        mid = self.identity(member).user_id
        call(owner, "member_invite", user_id=mid, role="builder")
        draft = call(
            owner, "ask_draft", assignee_id=mid, items=[{"question": "退款后保留什么？", "why": "核对验收依据"}]
        )
        self.assertFalse(self.business(member, "scenario.ask_inbox", {})["data"]["items"])
        call(owner, "ask_send", ask_id=draft["ask_id"])
        card = self.business(member, "scenario.ask_inbox", {})["data"]["items"][0]
        from contextlib import closing
        from datetime import datetime, timedelta

        from backend import db
        from backend.domains import consultations
        from backend.security.context import use_context

        with use_context(self.identity(owner)), closing(db.connect()) as con, con:
            due = datetime.fromisoformat(card["due_at"])
            consultations.remind(con, due - timedelta(hours=1))
            consultations.remind(con, due + timedelta(minutes=1))
        expired = self.business(member, "scenario.ask_inbox", {})["data"]["items"][0]
        self.assertEqual(expired["status"], "expired")
        self.assertTrue(expired["reminded_at"])
        result = call(
            member, "ask_answer", ask_id=draft["ask_id"], item_id=card["items"][0]["id"], text="我按笔留存银行回单。"
        )
        self.assertFalse(self.business(member, "scenario.ask_inbox", {})["data"]["items"])
        call(member, "statement_withdraw", statement_id=result["statement_id"], reason="需要核对回单类型。")
        state = self.business(owner, "scenario.get", {"scenario_id": ident})["data"]
        self.assertTrue(state["open_items"])
        self.assertNotEqual(
            outsider.get("/api/v2/agent/workspaces/builder", params={"scenario_id": ident}).status_code, 200
        )
        directory = self.receipt(member.get("/api/v2/agent/workspaces/builder", params={"scenario_id": ident}))["data"]
        tools = {t["id"] for t in directory["tools"]}
        self.assertIn("scenario.guide", tools)
        self.assertIn("scenario.create_draft", tools)
        self.assertNotIn("element.create_draft", tools)
        cid = self.receipt(
            member.post("/api/v2/agent/conversations", json={"assistant": "builder", "context": {"scenario_id": ident}})
        )["data"]["id"]
        bad = member.post(
            "/api/v2/agent/turns",
            json={
                "conversation_id": cid,
                "client_token": "scenario-check-bound",
                "text": "查询另一场景",
                "request": {"capability": "scenario.guide", "arguments": {"scenario_id": "other"}},
            },
        )
        self.assertEqual(bad.status_code, 404, bad.text)
        self.assertFalse(self.business(owner, "scenario.merge_check", {"scenario_id": ident})["data"]["passed"])

    def test_skills_and_authority_share_the_versioned_legacy_editor(self) -> None:
        owner = self.login("b1.modeler")
        skill = self.business(
            owner, "recipe.start", {"recipe": "D", "title": "复核退款单", "summary": "按单核对退款依据"}
        )["data"]
        args = {"skill_id": skill["id"], "version": skill["version"]}
        info = self.business(owner, "skill.validate", args)["data"]
        self.assertEqual(info["digest"], skill["digest"])
        self.assertEqual(self.business(owner, "skill.explain_failure", args)["data"]["outcome"], "untested")
        self.assertIn(skill["id"], [s["id"] for s in self.business(owner, "skill.workbench", {})["data"]["items"]])
        authority = self.business(
            owner, "authority.suggest", {"type": "workflow", "text": "经办人提交申请，财务核对回单，主管确认后归档。"}
        )["data"]
        self.assertGreater(len(authority["spec"]["nodes"]), 1)
        saved = self.business(
            owner, "authority.draft", {"draft": {k: authority[k] for k in ("spec", "title", "summary")}}
        )["data"]
        self.assertEqual(saved["status"], "draft")

    def test_inline_page_operation_uses_persistent_worker_and_private_original(self) -> None:
        import asyncio
        from contextlib import closing

        from backend import db, jobs
        from backend.security.context import use_context

        owner = self.login("b1.modeler")
        another = self.login("b1.nonowner")
        body = {
            "operation": "authority_assist",
            "body": {"type": "workflow", "text": "出纳登记付款凭据，财务负责人复核后归档。"},
        }
        submitted = owner.post("/api/harness/tasks", json=body)
        self.assertEqual(submitted.status_code, 202, submitted.text)
        rid = submitted.json()["id"]
        with use_context(self.identity(owner)), closing(db.connect()) as conn:
            row = conn.execute("SELECT kind,conversation_id FROM ag_runs WHERE id=?", (rid,)).fetchone()
            self.assertEqual(row["kind"], "inline")
            raw = conn.execute("SELECT content_enc FROM ag_messages WHERE run_id=?", (rid,)).fetchone()[0]
            self.assertNotIn("出纳".encode(), raw)
        self.assertTrue(asyncio.run(jobs.run_one(agent_only=True)))
        info = owner.get("/api/harness/runs/" + rid)
        self.assertEqual(info.status_code, 200, info.text)
        self.assertEqual(info.json()["status"], "completed", info.text)
        self.assertTrue(info.json()["result"]["spec"]["nodes"])
        self.assertIn(another.get("/api/v2/agent/conversations/" + row["conversation_id"]).status_code, {403, 404})
        self.assertNotIn(rid, str(self.receipt(another.get("/api/v2/agent/activity"))))

    def test_previously_accepted_scene_freezes_reused_object_and_requires_another_reviewer(self) -> None:
        from contextlib import closing

        from backend import db
        from backend.security.context import use_context

        owner = self.login("b1.modeler")
        reviewer = self.login("b1.reviewer")
        person = self.identity(owner)
        ident = self.business(
            owner, "scenario.propose", {"title": "已验收的报销核对场景", "proposition": "复用已发布的核对经验"}
        )["data"]["scenario_id"]
        state = self.business(owner, "scenario.get", {"scenario_id": ident})["data"]
        obj = "KN-" + ident[4:]
        with use_context(person), closing(db.connect()) as conn, conn:
            # Rehydrate a previous signed trial. R5/R6 suites exercise the query execution and trial intake separately.
            now = db.now()
            conn.execute(
                "INSERT INTO entities(id,kind,title,summary,domain,org_id,status,"
                "source_kind,payload,created_at,updated_at,version) VALUES(?,"
                "'knowledge','已核对的回单经验','按银行回单归档','财务',?,'published','demo','{}',?,?,1)",
                (obj, db.current_org_id(), now, now),
            )
            conn.execute(
                "UPDATE scn_scenarios SET lifecycle='building',current_step=5,maintainer_user_id=? WHERE id=?",
                (person.user_id, ident),
            )
            conn.execute(
                "INSERT INTO scn_refs(scenario_id,entity_id,source,created_by,created_at) VALUES(?,?,'manual',?,?)",
                (ident, obj, person.user_id, now),
            )
            conn.execute(
                "INSERT INTO scn_requirements(scenario_id,usage_ids,kind,title,core,"
                "status,entity_id,origin,updated_at) VALUES(?,'[1]','knowledge','回单经验',1,'reuse',?,'user',?)",
                (ident, obj, now),
            )
            conn.execute(
                "INSERT INTO scn_acceptances(scenario_id,cq_results,trials,consistency,"
                "limitations,summary,definition_snapshot,status,created_by,created_at) "
                "VALUES(?,'[]','{}','{}','[]','原试跑已确认','{}','passed',?,?)",
                (ident, person.user_id, now),
            )
            conn.execute(
                "INSERT INTO competency_questions(id,module_id,question,kind,"
                "check_spec,expected,blocking,last_result,last_run_at,created_by,"
                "created_at,updated_at) VALUES(?,?,'是否逐笔可查','count','{}','{}',1,'pass',?,?,?,?)",
                ("CQ-" + ident, state["module_id"], now, person.user_id, now, now),
            )

        def submit() -> dict:
            cur = self.business(owner, "scenario.get", {"scenario_id": ident})["data"]
            return self.business(
                owner,
                "scenario.merge_submit",
                {"scenario_id": ident, "version": cur["state_version"], "summary": "提交独立验收后的版本"},
            )["data"]

        first = submit()
        self.assertEqual(first["status"], "candidate")
        self.assertNotEqual(
            owner.post(
                "/api/v2/capabilities/release.publish:invoke", json={"release_id": first["release_id"]}
            ).status_code,
            200,
        )
        cur = self.business(owner, "scenario.get", {"scenario_id": ident})["data"]
        self.business(
            owner,
            "scenario.merge_reopen",
            {"scenario_id": ident, "version": cur["state_version"], "summary": "补核并入说明"},
        )
        second = submit()
        result = self.business(reviewer, "release.publish", {"release_id": second["release_id"]})
        self.assertEqual(result["status"], "published")
        self.assertEqual(self.business(owner, "scenario.get", {"scenario_id": ident})["data"]["lifecycle"], "online")
        with use_context(person), closing(db.connect()) as conn:
            self.assertEqual(
                conn.execute(
                    "SELECT item_role FROM ont_release_items WHERE release_id=? AND entity_id=?",
                    (second["release_id"], obj),
                ).fetchone()[0],
                "ref",
            )

    def test_contract_skill_edit_test_explain_and_zip_round_trip(self) -> None:
        import base64

        owner = self.login("b1.modeler")
        draft = self.business(
            owner, "skill.draft", {"title": "核对付款单", "summary": "演示办理人核对付款单的输入输出"}
        )["data"]
        full = self.receipt(owner.get("/api/skills/" + draft["id"]))
        manifest = {
            **full["manifest"],
            "applicability": "已取得合同与付款单时使用",
            "steps": [{"title": "核对", "instruction": "比对两个编号并记录一致性"}],
            "inputs": {"type": "object"},
            "outputs": {"type": "object"},
            "test_cases": [
                {"name": "相同编号", "input": {"left": "A", "right": "A"}, "expected_output": {"same": True}}
            ],
            "dependency_note": "本例只核对提交的两个编号，无需连接业务资料。",
        }
        args = {
            "skill_id": draft["id"],
            "edit": {
                "title": draft["title"],
                "expected_version": draft["version"],
                "summary": "逐笔核对编号",
                "manifest": manifest,
                "files": full["files"],
                "reason": "列出办理条件、测试用例和步骤",
            },
        }
        repaired = self.business(owner, "skill.repair", args)["data"]
        ref = {"skill_id": draft["id"], "version": repaired["version"]}
        proof = self.business(owner, "skill.test", ref)["data"]
        self.assertEqual(proof["outcome"], "passed")
        self.assertEqual(self.business(owner, "skill.explain_failure", ref)["data"]["outcome"], "passed")
        link = self.business(owner, "skill.export", ref)["data"]["download"]
        exported = owner.get(link)
        self.assertEqual(exported.status_code, 200, exported.text[:100] if exported.status_code != 200 else "")
        copied = self.business(
            owner,
            "skill.import_package",
            {"title": "独立导入核对包", "zip_base64": base64.b64encode(exported.content).decode()},
        )["data"]
        self.assertNotEqual(copied["id"], draft["id"])
        self.assertIsNone(copied["last_test"])

    def test_isolated_explanation_and_repair(self) -> None:
        from backend.skill_execution import runner_status

        if os.name == "posix" and not os.getenv("ONTOLOGY_SKILL_RUNNER_SOCKET"):
            import tempfile
            import threading
            from pathlib import Path
            from unittest.mock import patch

            from ops.skill_runner import DockerRunner, RunnerServer

            folder = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="r8-skill-")))
            socket = str(folder / "run.sock")
            runner = DockerRunner(socket, namespace="guided-test")
            self.addCleanup(runner.stop.set)
            if runner.image_id:
                self.addCleanup(runner.reconcile)
                server = self.enterContext(RunnerServer(socket, runner))
                thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02})
                thread.start()
                self.addCleanup(thread.join)
                self.addCleanup(server.shutdown)
                self.enterContext(patch.dict(os.environ, {"ONTOLOGY_SKILL_RUNNER_SOCKET": socket}))
        available = runner_status()["available"]
        if os.name == "posix" and (os.getenv("GITHUB_ACTIONS") or os.getenv("ONTOLOGY_SKILL_RUNNER_SOCKET")):
            self.assertTrue(available, "The configured isolated skill runner must be healthy")
        user = self.login("b1.modeler")
        draft = self.business(user, "skill.draft", {"title": "逐笔核对金额", "summary": "校验一笔合成金额"})["data"]
        full = self.receipt(user.get("/api/skills/" + draft["id"]))
        script = 'import json,sys\nvalue=json.load(sys.stdin)\njson.dump({"result":value["value"]+1},sys.stdout)\n'

        def schema(key: str) -> dict:
            return {
                "type": "object",
                "properties": {key: {"type": "integer"}},
                "required": [key],
                "additionalProperties": False,
            }

        spec = dict(
            full["manifest"],
            applicability="核对合成的逐笔整数金额",
            steps=[{"title": "计算", "instruction": "读取整数，对照加一后的预期输出"}],
            dependency_note="仅使用提交的合成金额。",
            inputs=schema("value"),
            outputs=schema("result"),
            entrypoint="scripts/main.py",
            test_cases=[{"name": "逐笔核对", "input": {"value": 2}, "expected_output": {"result": 3}}],
        )

        def edit(version: int, script: str) -> int:
            data = {
                "expected_version": version,
                "title": draft["title"],
                "summary": "在合成整数示例上验证核对规则",
                "files": {**full["files"], "scripts/main.py": script},
                "manifest": spec,
                "reason": "核对期望值与实际输出",
            }
            return self.business(user, "skill.repair", {"skill_id": draft["id"], "edit": data})["data"]["version"]

        ref = {"skill_id": draft["id"], "version": edit(draft["version"], script.replace("+1", "+2"))}
        failed = self.business(user, "skill.test", ref)["data"]
        why = self.business(user, "skill.explain_failure", ref)["data"]
        if not available:
            self.assertEqual(failed["outcome"], "unavailable", failed)
            self.assertEqual(why["failures"][0]["code"], "RUNNER_UNAVAILABLE")
            self.assertGreater(edit(ref["version"], script), ref["version"])
            return
        self.assertEqual(failed["outcome"], "failed", failed)
        self.assertEqual(why["failures"][0]["code"], "ASSERTION_FAILED")
        self.assertIn("预期输出", why["failures"][0]["message"])
        ref["version"] = edit(ref["version"], script)
        result = self.business(user, "skill.test", ref)["data"]
        self.assertEqual(result["outcome"], "passed", result)
        self.assertNotEqual(result["digest"], failed["digest"])
