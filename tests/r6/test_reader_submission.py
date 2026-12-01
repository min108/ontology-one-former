"""Real provider uploads enter the normal recipe and only expose the submitter's receipt."""

import asyncio
import os
import unittest
from contextlib import closing
from unittest.mock import patch

from fastapi.testclient import TestClient
from httpx import Response

from backend import db, jobs
from backend.core.errors import ApiError
from backend.domains import build
from backend.security import store
from backend.security.context import use_context
from tests.r4b import test_release_actions as fixture


@unittest.skipUnless(os.getenv("RUN_JOBS_MYSQL_TESTS") == "1", "signed contributions on disposable MySQL")
class ReaderSubmission(unittest.TestCase):
    setUpClass = classmethod(fixture.ReleaseActionsHTTP.setUpClass.__func__)
    login = fixture.ReleaseActionsHTTP.login
    identity = fixture.ReleaseActionsHTTP.identity
    invoke = fixture.ReleaseActionsHTTP.invoke

    def test_owner_receipt_survives_reload_and_builder_receives_grounded_proposal(self) -> None:
        reader = self.login("b1.analyst")
        viewer = self.login("b1.viewer")
        builder = self.login("b1.modeler")
        store.create_user(
            self.identity(self.login("r2.other")),
            username="provider.peer",
            display_name="另一位应用人员",
            tenant_id="sub-01",
            role="analyst",
            password="SyntheticFixture9!",
            must_change_password=False,
        )
        peer = self.login("provider.peer")
        foreign = self.login("fixture.superadmin")
        title = "交接清单归档规定"
        instruction = "第一条 接收人须在交接当日核对清单并留存签收原件。"
        raw = instruction + "\n第二条 本制度适用于本机构的材料归档。\n第三条 本制度自2026年12月1日起施行。"
        token = "provider-upload-2026"

        def upload(client: TestClient, content: str = raw) -> Response:
            return client.post(
                "/api/v2/sources/upload",
                data={"kind": "material", "token": token},
                files={"file": (title + ".txt", content.encode(), "text/plain")},
            )

        def work(client: TestClient) -> dict:
            return self.invoke(client, "workflow.next_actions", {})

        self.assertEqual(upload(viewer).status_code, 403)
        for scope in ("group", "org:hq"):
            reader.headers["X-Query-Scope"] = scope
            self.assertEqual(upload(reader).status_code, 403)
        del reader.headers["X-Query-Scope"]
        with patch.object(jobs, "enqueue", side_effect=ApiError("RUN_BUSY")):
            self.assertEqual(upload(reader).status_code, 409)
        self.assertFalse(work(reader)["submissions"])
        with use_context(self.identity(builder)), closing(db.connect()) as conn:
            self.assertFalse(conn.execute("SELECT id FROM entities WHERE title=?", (title,)).fetchone())
        result = upload(reader)
        self.assertEqual(result.status_code, 200, result.text)
        material = result.json()["data"]["id"]
        receipt = work(reader)["submissions"][0]
        self.assertEqual((receipt["title"], receipt["status"]), (title, "queued"))
        for scope in ("group", "org:hq"):
            reader.headers["X-Query-Scope"] = scope
            self.assertEqual(work(reader), {"items": [], "submissions": []})
        del reader.headers["X-Query-Scope"]
        self.assertEqual(upload(reader).json()["data"]["id"], material)
        self.assertEqual(len(work(reader)["submissions"]), 1)
        self.assertEqual(upload(reader, "另一个文件").status_code, 409)
        self.assertEqual(work(viewer)["submissions"], [])
        self.assertEqual(work(peer)["submissions"], [])
        self.assertEqual(work(foreign)["submissions"], [])
        self.assertEqual(work(builder)["submissions"], [])
        self.assertFalse(self.invoke(reader, "source.list", {"q": title})["items"])
        self.assertEqual(
            reader.post("/api/v2/capabilities/recipe.start:invoke", json={"material_id": material}).status_code, 403
        )
        with use_context(self.identity(reader)), closing(db.connect()) as conn:
            job = conn.execute("SELECT id FROM jobs WHERE kind='recipe_run' AND entity_id=?", (material,)).fetchone()
            self.assertEqual(jobs.queue_status(job["id"])["status"], "queued")
            self.assertEqual(
                conn.execute("SELECT subtype FROM entity_meta WHERE entity_id=?", (material,)).fetchone()[0], "other"
            )
            with patch.object(build, "model_available", return_value=False):
                asyncio.run(build.run_recipe(job["id"]))
        check = work(self.login("b1.analyst"))
        self.assertEqual(check["items"], [])
        receipt = check["submissions"][0]
        self.assertEqual((receipt["status"], receipt["published"]), ("checking", 0))
        self.assertGreater(receipt["items"], 0)
        self.assertNotIn(raw, str(receipt))
        self.assertNotIn("changeset_id", receipt)
        assigned = next(i for i in work(builder)["items"] if title in i["title"])
        self.assertFalse(any(title in i["title"] for i in work(foreign)["items"]))
        plan_id = assigned["href"].split("/")[-1]
        proposal = self.invoke(builder, "changeset.get", {"changeset_id": plan_id})
        self.assertEqual(len(proposal["items"]), receipt["items"])
        self.assertTrue(any(instruction in part["evidence"][0]["quote"] for part in proposal["items"]))
        self.assertEqual(reader.get("/api/v2/changesets/" + plan_id).status_code, 403)
        self.assertEqual(self.invoke(reader, "source.list", {"q": title})["total"], 0)
        body = {"changeset_id": plan_id}
        self.invoke(
            builder,
            "changeset.confirm_facts",
            {
                **body,
                "confirm_no_exceptions_item_ids": [
                    x["id"] for x in proposal["items"] if not x["after_data"].get("exceptions")
                ],
                "confirm_unconditional_item_ids": [
                    x["id"] for x in proposal["items"] if not x["after_data"].get("conditions")
                ],
            },
        )
        self.invoke(
            builder,
            "changeset.decide_items",
            {**body, "decision": "accepted", "item_ids": [x["id"] for x in proposal["items"]]},
        )
        self.assertEqual(self.invoke(builder, "changeset.get", body)["assigned_to"], self.identity(builder).user_id)
        self.assertFalse(any(title in i["title"] for i in work(self.login("b1.nonowner"))["items"]))
        assets = self.invoke(builder, "changeset.apply_and_submit", body)
        self.assertEqual(work(reader)["submissions"][0]["published"], 0)
        reviewed = self.login("b1.reviewer").post(
            "/api/v2/reviews/" + assets["submitted_entity_ids"][0] + ":decide",
            json={"decision": "approve_publish", "version": 2},
        )
        self.assertEqual(reviewed.status_code, 200, reviewed.text)
        self.assertEqual(work(reader)["submissions"][0]["published"], 1)
        with use_context(self.identity(builder)), closing(db.connect()) as conn, conn:
            conn.execute("UPDATE entity_meta SET sensitivity='restricted' WHERE entity_id=?", (material,))
        self.assertEqual(work(reader)["submissions"], [])
        self.assertFalse(any(title in i["title"] for i in work(builder)["items"]))

    def test_provider_plan_prefers_the_local_common_module_owner(self) -> None:
        reader, owner = self.login("b1.analyst"), self.login("b1.modeler")
        principal = self.identity(owner)
        with use_context(principal), closing(db.connect()) as conn, conn:
            conn.execute("UPDATE ont_modules SET owner_user_id=? WHERE id='MOD-DEFAULT'", (principal.user_id,))
        document = reader.post(
            "/api/v2/sources/upload",
            data={"kind": "material", "token": "provider-named-owner"},
            files={
                "file": ("项目交接要点.txt", "第一条 经办人须在移交时核对清单并留存签收原件。".encode(), "text/plain")
            },
        )
        self.assertEqual(document.status_code, 200, document.text)
        material = document.json()["data"]["id"]
        with use_context(self.identity(reader)), closing(db.connect()) as conn:
            run = conn.execute("SELECT id FROM jobs WHERE entity_id=? AND kind='recipe_run'", (material,)).fetchone()
            with patch.object(build, "model_available", return_value=False):
                asyncio.run(build.run_recipe(run["id"]))
        work = self.invoke(owner, "workflow.next_actions", {})["items"]
        plan = next(row["href"].split("/")[-1] for row in work if "项目交接要点" in row["title"])
        proposal = self.invoke(owner, "changeset.get", {"changeset_id": plan})
        self.assertEqual(proposal["assigned_to"], principal.user_id)
        other = self.login("b1.nonowner")
        others = self.invoke(other, "workflow.next_actions", {})["items"]
        self.assertFalse(any("项目交接要点" in row["title"] for row in others))
        denied = other.post(
            "/api/v2/capabilities/changeset.decide_items:invoke",
            json={"changeset_id": plan, "item_ids": [proposal["items"][0]["id"]], "decision": "rejected"},
        )
        self.assertEqual(denied.status_code, 403, denied.text)

    def test_sentence_requires_a_writable_local_workspace_and_membership_to_continue(self) -> None:
        reader = self.login("b1.analyst")
        viewer = self.login("b1.viewer")
        path = "/api/v2/capabilities/scenario.propose:invoke"
        sentence = "我想让 AI 帮我们盯住保证金退还。"
        form = {"title": "保证金退还", "proposition": sentence}
        self.assertEqual(viewer.post(path, json=form).status_code, 403)
        self.assertEqual(reader.post(path, json=form, headers={"X-Query-Scope": "org:hq"}).status_code, 403)
        self.assertEqual(reader.post(path, json=form, headers={"X-Workspace-Id": "hq"}).status_code, 409)
        headers = {"Idempotency-Key": "signed-intake-sentence"}
        response = reader.post(path, json=form, headers=headers)
        self.assertEqual(response.status_code, 200, response.text)
        scene = {"scenario_id": response.json()["data"]["scenario_id"]}
        self.assertEqual(
            reader.post(path, json=form, headers=headers).json()["data"]["scenario_id"], scene["scenario_id"]
        )
        dossier = self.invoke(reader, "scenario.get", scene)
        self.assertEqual((dossier["proposition"], dossier["membership"]), (sentence, "owner"))
        self.assertIn("scenario.build", dossier["permissions"])
        self.assertNotIn("build.edit", dossier["permissions"])
        self.assertIn(
            "guide",
            next(
                r["href"]
                for r in self.invoke(reader, "workflow.next_actions", {})["items"]
                if r["title"] == form["title"]
            ),
        )
        self.assertIn(viewer.post("/api/v2/capabilities/scenario.guide:invoke", json=scene).status_code, (403, 404))
