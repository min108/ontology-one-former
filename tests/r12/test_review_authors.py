"""Exercise each historic author path from an authenticated write through an independent publication."""

import os
import unittest

from fastapi.testclient import TestClient
from httpx import Response

from tests.r2 import test_build
from tests.r4a2 import test_source_workflow


@unittest.skipUnless(os.getenv("RUN_JOBS_MYSQL_TESTS") == "1", "review author history needs independent MySQL accounts")
class ReviewAuthors(unittest.TestCase):
    setUpClass = classmethod(test_build.BuildMySQL.setUpClass.__func__)
    tearDownClass = classmethod(test_build.BuildMySQL.tearDownClass.__func__)
    login = test_build.BuildMySQL.login
    invoke = test_build.BuildMySQL.invoke
    proposal = test_source_workflow.SourceWorkflow.proposal

    def setUp(self) -> None:
        self.editor, self.builder, self.reviewer = (
            self.login("fixture." + name) for name in ("admin", "builder", "reviewer")
        )

    def ok(self, response: Response) -> dict:
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def decisions(self, entity: dict, author: TestClient) -> None:
        ident = entity["id"]
        url = f"/api/v2/reviews/{ident}:decide"
        decision = {"decision": "approve_publish", "version": entity["version"]}
        for response in (
            author.post(url, json=decision),
            author.post(f"/api/entities/{ident}/action", json={"action": "approve"}),
        ):
            self.assertEqual(response.status_code, 403, response.text)
            self.assertIn("参与", response.text)
        self.assertEqual(self.ok(self.builder.get(f"/api/entities/{ident}"))["status"], "review")
        self.assertEqual(self.ok(self.reviewer.post(url, json=decision))["data"]["entity"]["status"], "published")

    def submit_data(self, draft: dict) -> None:
        fields = {"unit": "份", "grain": "逐笔交接", "definition": "每次交接需要核对和登记的凭据份数"}
        changed = self.invoke(
            self.builder,
            "element.update_draft",
            {"entity_id": draft["id"], "version": draft["version"], "payload_fields": fields},
        )["entity"]
        review = self.invoke(
            self.builder,
            "element.submit_draft",
            {"entity_id": draft["id"], "version": changed["version"], "reason": "逐条核对归档原件"},
        )
        self.decisions(review["entity"], self.editor)

    def test_material_editor_then_other_merger_and_adopter(self) -> None:
        proposal = self.proposal(self.builder, "第一条 接收部门应当核对交接凭据。\n第二条 发送部门应当登记交接份数。")
        first, second = [x["after_data"]["id"] for x in proposal["items"]][:2]
        path = "/api/materials/" + proposal["items"][0]["evidence"][0]["material_id"] + "/candidates"
        self.ok(
            self.editor.patch(f"{path}/{first}", json={"kind": "data", "content": "接收部门逐项登记交接清册上的凭据。"})
        )
        self.ok(self.builder.patch(f"{path}/{second}", json={"kind": "data"}))
        merged = self.ok(
            self.builder.post(path + "/merge", json={"candidate_ids": [first, second], "title": "清册交接凭据数量"})
        )["candidate"]
        self.assertCountEqual(
            merged["content_author_ids"],
            [self.ok(client.get("/api/auth/session"))["user"]["id"] for client in (self.editor, self.builder)],
        )
        draft = self.ok(self.builder.post(path + "/" + merged["id"] + "/adopt"))["entity"]
        self.submit_data(draft)

    def test_special_project_candidate_keeps_previous_editor(self) -> None:
        project = self.ok(
            self.builder.post("/api/special-projects", json={"title": "采购凭据核查", "scope": "核对业务凭据"})
        )["project"]
        path = "/api/special-projects/" + project["id"]
        matter = self.ok(self.builder.post(path + "/matters", json={"title": "逐笔交接凭据"}))["entity"]
        quote = "交接凭据按原始单据逐份核对。"
        material = self.ok(
            self.builder.post("/api/materials/upload", files={"file": ("交接清册.txt", quote.encode(), "text/plain")})
        )
        self.ok(self.builder.post(path + "/materials", json={"material_ids": [material["id"]]}))
        cand = self.ok(
            self.builder.post(
                path + "/candidates",
                json={
                    "kind": "data",
                    "title": "专项交接份数",
                    "content": quote,
                    "matter_ids": [matter["id"]],
                    "source_refs": [{"material_id": material["id"], "quote": quote}],
                },
            )
        )
        source = path + "/candidates/" + cand["id"]
        self.ok(self.editor.patch(source, json={"content": "移交双方清点每张单据的交接记录。"}))
        revised = self.ok(self.builder.patch(source, json={"title": "专项交接原件份数"}))
        self.assertCountEqual(
            revised["content_author_ids"],
            [self.ok(c.get("/api/auth/session"))["user"]["id"] for c in (self.editor, self.builder)],
        )
        draft = self.ok(self.builder.post(source + "/review", json={"action": "adopt", "reason": "核对所引清册"}))[
            "entity"
        ]
        self.submit_data(draft)

    def test_file_facts_and_bulk_confirmation_protect_prior_author(self) -> None:
        text = (
            "第一条 本办法适用于本机构交接工作。\n第二条 移交时应当逐项登记交接凭据。\n"
            "第三条 本制度自2026年1月1日起施行。"
        )
        for field in ("manual", "bulk"):
            with self.subTest(field=field):
                proposal = self.proposal(self.builder, text)
                req = {"changeset_id": proposal["id"]}
                item = next(i for i in proposal["items"] if "逐项登记" in i["after_data"]["content"])
                flags = {"confirm_no_exceptions_item_ids": [item["id"]]}
                if not item["after_data"].get("conditions"):
                    flags["confirm_unconditional_item_ids"] = [item["id"]]
                if field == "manual":
                    self.invoke(self.editor, "changeset.confirm_facts", {**req, "valid_from": "2027-03-18"})
                    self.invoke(self.builder, "changeset.confirm_facts", {**req, "valid_from": "2027-03-19", **flags})
                else:
                    self.invoke(self.editor, "changeset.confirm_facts", {**req, **flags})
                self.invoke(
                    self.builder, "changeset.decide_items", {**req, "item_ids": [item["id"]], "decision": "accepted"}
                )
                applied = self.invoke(self.builder, "changeset.apply_and_submit", req)
                self.assertEqual(applied["submitted_count"], 1, applied)
                ident = applied["submitted_entity_ids"][0]
                self.decisions(self.ok(self.builder.get("/api/entities/" + ident)), self.editor)
