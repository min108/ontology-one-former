import os
import unittest
from contextlib import closing

from fastapi.testclient import TestClient
from httpx import Response

from backend import db
from backend.projects import _get
from backend.security import store
from backend.security.context import use_context
from tests.r2 import test_build


@unittest.skipUnless(os.getenv("RUN_JOBS_MYSQL_TESTS") == "1", "work dossiers require a disposable MySQL")
class WorkDossiers(unittest.TestCase):
    setUpClass = classmethod(test_build.BuildMySQL.setUpClass.__func__)
    tearDownClass = classmethod(test_build.BuildMySQL.tearDownClass.__func__)
    login = test_build.BuildMySQL.login
    invoke = test_build.BuildMySQL.invoke

    def ok(self, response: Response) -> dict:
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def project(self, client: TestClient) -> dict:
        row = self.invoke(
            client,
            "element.create_draft",
            {
                "kind": "project",
                "title": "月度签收复核",
                "summary": "纸质与台账核对",
                "payload": {"project_mode": "co_build"},
            },
        )["entity"]
        return {"entity_id": row["id"], "version": row["version"]}

    def test_original_authors_remain_independent_from_review_and_close(self) -> None:
        editor, builder, reviewer = (self.login(n) for n in ("fixture.admin", "fixture.builder", "fixture.reviewer"))
        project = self.project(builder)
        title = "逐行核对签收"
        create = {**project, "title": title, "task_type": "impact_review", "instruction": "核对本期回执"}
        task = self.invoke(builder, "work.task_create", create)
        self.assertEqual(builder.post("/api/v2/capabilities/work.task_create:invoke", json=create).status_code, 409)
        tid = task["id"]
        base = "/api/tasks/" + tid

        def key() -> dict:
            return {"entity_id": tid, "version": self.ok(builder.get(base + "/workspace"))["entity"]["version"]}

        def act(actor: TestClient, action: str, **fields: str) -> dict:
            return self.invoke(actor, "work.task_act", {**key(), "action": action, **fields})

        def sign(actor: TestClient) -> Response:
            return actor.post(
                "/api/v2/capabilities/work.task_decide:invoke",
                json={**key(), "action": "approve", "reason": "独立签核原件"},
            )

        act(builder, "claim")
        edited = self.ok(editor.patch("/api/entities/" + tid, json={**key(), "instruction": "核对签收日期与原件"}))
        self.assertEqual(edited["entity"]["payload"]["instruction"], "核对签收日期与原件")
        # The pre-upgrade task journal was retained, but old records carried no editor_ids.
        principal = store.authenticate_session(builder.cookies.get("ontology_session"), "legacy-task")[0]
        with use_context(principal), closing(db.connect()) as conn, conn:
            conn.execute("UPDATE entities SET payload=JSON_REMOVE(payload,'$.r2_review') WHERE id=?", (tid,))
        checks = [{"done": True} for _ in edited["entity"]["payload"]["checklist"]]
        note = "三份原始回执与登记一致。"
        self.invoke(builder, "work.task_update", {**key(), "checklist": checks, "delivery_note": note})
        act(builder, "submit")
        self.assertFalse(self.ok(editor.get(base + "/workspace"))["can_review"])
        self.assertEqual(sign(editor).status_code, 403)
        self.assertEqual(
            editor.post(base + "/action", json={**key(), "action": "return", "reason": "退回修改"}).status_code, 403
        )
        self.assertEqual(self.ok(sign(reviewer))["data"]["status"], "approved")
        self.assertEqual(
            builder.post(
                base + "/action", json={**key(), "action": "complete", "reason": "结项", "delivery_note": "另行说明"}
            ).status_code,
            409,
        )
        self.assertEqual(act(builder, "complete", reason="按审核稿交付")["status"], "completed")
        self.assertEqual(self.ok(builder.get(base + "/workspace"))["entity"]["payload"]["delivery_note"], note)
        parent = self.ok(builder.get("/api/projects/" + project["entity_id"] + "/workspace"))
        self.assertEqual((parent["progress"], len(parent["tasks"])), (100, 1))
        archive = self.invoke(
            builder,
            "work.project_act",
            {**project, "version": parent["entity"]["version"], "action": "archive", "reason": "全部办理完成"},
        )
        self.assertEqual(archive["status"], "archived")
        self.invoke(
            builder,
            "work.project_act",
            {**project, "version": archive["version"], "action": "revise", "reason": "核对下一次原件"},
        )
        act(builder, "revise", reason="本月新原件到达")
        act(builder, "submit", delivery_note="本次原始回执已核对。")
        self.assertTrue(self.ok(editor.get(base + "/workspace"))["can_review"])
        self.assertEqual(self.ok(sign(editor))["data"]["status"], "approved")

    def test_work_objects_and_ingress_observe_current_source_and_project_access(self) -> None:
        from backend.kernel.elements import sync_meta

        creator = self.login("fixture.builder")
        admin = self.login("fixture.admin")
        manager = store.authenticate_session(admin.cookies.get("ontology_session"), "work-source")[0]
        store.create_user(
            manager,
            username="r12.work.modeler",
            display_name="另一位专题经办人",
            tenant_id=manager.tenant_id,
            role="modeler",
            password="SyntheticFixture9!",
            must_change_password=False,
        )
        other = self.login("r12.work.modeler")
        project = self.project(creator)
        self.invoke(creator, "work.project_update", {**project, "expected_outputs": ["盖章回执"], "scope": "四月回执"})
        pid = project["entity_id"]
        base = "/api/projects/" + pid + "/workspace"

        def key() -> dict:
            return {"entity_id": pid, "version": self.ok(creator.get(base))["entity"]["version"]}

        def upload(client: TestClient, title: str, **params: str) -> Response:
            return client.post(
                "/api/materials/upload",
                files={"file": (title + ".txt", (title + "原件已签收。").encode(), "text/plain")},
                data=params,
            )

        original = self.ok(upload(creator, "原始交单"))["id"]
        link = self.invoke(
            creator, "work.object_link", {**key(), "role": "source_material", "target_id": original, "required": True}
        )
        rows = self.ok(creator.get(base))["objects"]
        relation = next(x["id"] for x in rows if x["target"] == original)
        updated = self.invoke(
            creator, "work.object_update", {**key(), "relation_id": relation, "done": True, "note": "已逐份查阅"}
        )
        self.assertGreater(updated["version"], link["version"])
        self.assertEqual(self.ok(other.get(base))["objects"][0]["meta"]["note"], "已逐份查阅")
        principal = store.authenticate_session(creator.cookies.get("ontology_session"), "work-source")[0]
        with use_context(principal), closing(db.connect()) as conn, conn:
            sync_meta(conn, _get(conn, original), {"owner_user_id": principal.user_id, "sensitivity": "restricted"})
        self.assertEqual(other.get(base).status_code, 404)
        for url in ("/api/entities/" + pid, "/api/entities/" + pid + "/route", "/api/entities/" + pid + "/versions"):
            with self.subTest(url=url):
                self.assertEqual(other.get(url).status_code, 404)
                self.assertEqual(creator.get(url).status_code, 200)
        self.assertEqual(
            other.post("/api/v2/capabilities/element.get:invoke", json={"entity_id": pid}).status_code, 404
        )
        for filters in ({"kind": "project"}, {"kind": "project", "q": "月度签收复核"}):
            self.assertNotIn(pid, {row["id"] for row in self.ok(other.get("/api/entities", params=filters))["items"]})
            self.assertIn(pid, {row["id"] for row in self.ok(creator.get("/api/entities", params=filters))["items"]})
        self.assertNotIn(pid, {row["id"] for row in self.ok(other.get("/api/work/catalog"))["projects"]})
        for client in (creator, other):
            filters = {"kind": "project"}
            page = self.ok(client.get("/api/entities", params=filters))
            counts = self.ok(client.get("/api/entities/facets", params=filters))
            self.assertEqual(counts["total"], page["total"])
        self.assertFalse(self.ok(other.get("/api/activity", params={"entity_id": pid}))["items"])
        self.assertFalse(self.ok(other.get("/api/relations", params={"node": pid}))["items"])
        self.assertTrue(self.ok(creator.get("/api/relations", params={"node": pid}))["items"])
        denied = other.post(
            "/api/v2/capabilities/work.object_update:invoke", json={**key(), "relation_id": relation, "remove": True}
        )
        self.assertEqual(denied.status_code, 404)
        self.assertEqual(upload(other, "无权调整关联", project_id=pid).status_code, 404)
        self.assertEqual([x["target"] for x in self.ok(creator.get(base))["objects"]], [original])
        self.invoke(creator, "work.object_update", {**key(), "relation_id": relation, "remove": True})
        self.assertFalse(self.ok(creator.get(base))["objects"])
        self.assertEqual(other.get("/api/entities/" + pid + "?version=2").status_code, 404)
