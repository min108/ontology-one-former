"""Current grants cover published mappings, free-text receipts and historic copies."""

import json
import os
import unittest
import uuid
from contextlib import closing
from urllib.parse import quote

from backend import db
from backend.kernel.elements import sync_meta
from backend.projects import _get
from backend.security import store
from backend.security.context import use_context
from tests.r12 import test_dataset_library


@unittest.skipUnless(os.getenv("RUN_JOBS_MYSQL_TESTS") == "1", "field visibility needs a disposable MySQL")
class DatasetStandards(unittest.TestCase):
    setUpClass = classmethod(test_dataset_library.DatasetLibrary.setUpClass.__func__)
    tearDownClass = classmethod(test_dataset_library.DatasetLibrary.tearDownClass.__func__)
    login = test_dataset_library.DatasetLibrary.login
    receive = test_dataset_library.DatasetLibrary.receive
    org = test_dataset_library.DatasetLibrary.org

    def setUp(self) -> None:
        self.owner = self.login("fixture.admin")
        self.peer = self.login("fixture.builder")
        self.person = store.authenticate_session(self.owner.cookies.get("ontology_session"), "mapping-grants")[0]
        received = self.receive(self.owner, self.org(self.owner), uuid.uuid4().hex, "signoff")
        self.assertEqual(received.status_code, 200, received.text)
        self.ledger = received.json()["entity"]["id"]
        self.base = "/api/datasets/" + self.ledger
        detail = self.owner.get(self.base).json()
        self.sheet = detail["sheets"][0]["name"]
        self.columns = [c["column_name"] for c in detail["mappings"]]

    def restrict(self, ident: str) -> None:
        with use_context(self.person), closing(db.connect()) as conn, conn:
            sync_meta(conn, _get(conn, ident), {"owner_user_id": self.person.user_id, "sensitivity": "restricted"})

    def draft_body(self, title: str) -> dict:
        return {
            "column_name": self.columns[1],
            "title": title,
            "definition": "每次签收完成时核对的原始数量。",
            "unit": "份",
            "data_type": "整数",
            "subject_role": "收件经办人",
            "record_grain": "每行一次收件签收",
            "domain": "业务办理",
            "constraints": "按原件份数登记",
            "reason": "签收记录与其他计数需要分别登记",
        }

    def test_private_mapping_keeps_raw_cells_and_projects_candidates_exports_receipts_and_history(self) -> None:
        owner, peer, base = self.owner, self.peer, self.base
        standards = owner.get("/api/entities", params={"kind": "data", "status": "published"}).json()["items"]
        standard, public = standards[:2]
        grain = owner.put(
            base + "/sheets/" + quote(self.sheet, safe="") + "/grain",
            json={"grain": "每行一次收件签收", "confirmed": True},
        )
        self.assertEqual(grain.status_code, 200, grain.text)
        note, audit = "第一份原签专用核对口径", "由字段审核人确认的历史口径"
        confirmed = {
            "column_name": self.columns[0],
            "standard_id": standard["id"],
            "status": "confirmed",
            "transform": "identity",
            "payload": {"reason": note},
        }
        saved = owner.put(base + "/mappings", json={"mappings": [confirmed], "reason": audit})
        self.assertEqual(saved.status_code, 200, saved.text)
        self.assertIn(standard["title"], peer.get(base + "/export", params={"standardized": True}).text)
        rev = owner.get(base).json()["entity"]["version"]
        public_item = {
            "column_name": self.columns[1],
            "standard_id": public["id"],
            "alternatives": [{"id": public["id"]}],
        }
        examples = {
            "known-private": {"dictionary_inputs": [standard["id"], public["id"]], "items": [public_item]},
            "legacy-private": {
                "items": [
                    {
                        "standard_id": None,
                        "alternatives": [{"id": standard["id"]}],
                        "retrieval": {"reviewed_candidates": 1},
                    }
                ]
            },
            "legacy-partial": {"items": [{**public_item, "retrieval": {"reviewed_candidates": 2}}]},
            "known-public": {"dictionary_inputs": [public["id"]], "items": [public_item]},
        }
        with use_context(self.person), closing(db.connect()) as conn, conn:
            for key, receipt in examples.items():
                conn.execute(
                    "INSERT INTO dataset_ai_reviews(id,dataset_id,sheet_name,dataset_version,payload,created_at) "
                    "VALUES(?,?,?,?,?,?)",
                    (key, self.ledger, self.sheet, rev, json.dumps(receipt), db.now()),
                )
        self.assertEqual({r["id"] for r in owner.get(base + "/mapping-recognitions").json()["items"]}, set(examples))
        self.restrict(standard["id"])
        limited = peer.get(base).json()
        col = next(m for m in limited["mappings"] if m["column_name"] == self.columns[0])
        self.assertTrue(col["mapping_restricted"])
        self.assertIsNone(col["standard_id"])
        self.assertEqual(limited["readiness"]["confirmed"], 0)
        private_total = owner.get("/api/datasets").json()["stats"]["confirmed_mappings"]
        public_total = peer.get("/api/datasets").json()["stats"]["confirmed_mappings"]
        self.assertEqual(private_total - public_total, 1)
        profile = peer.post(
            "/api/v2/capabilities/dataset.profile:invoke", json={"entity_id": self.ledger, "sheet": self.sheet}
        )
        self.assertEqual(profile.status_code, 200, profile.text)
        self.assertEqual(profile.json()["data"]["columns"][0]["state"], "restricted")
        query = {"sheet_name": self.sheet, "column_name": self.columns[1], "q": standard["title"]}
        export = peer.get(base + "/export", params={"standardized": True})
        self.assertIn("签收乙", export.text)
        for name, response in {
            "mapping": peer.get(base),
            "profile": profile,
            "quality": peer.get(base + "/quality"),
            "candidates": peer.get(base + "/field-candidates", params=query),
            "export": export,
            "history": peer.get(base + "/versions"),
            "shared history": peer.get("/api/entities/" + self.ledger + "/versions"),
        }.items():
            with self.subTest(route=name):
                self.assertEqual(response.status_code, 200, response.text)
                for secret in (standard["id"], note, audit):
                    self.assertNotIn(secret, response.text)
        self.assertNotIn(standard["title"], export.text.splitlines()[0])
        with use_context(self.person), closing(db.connect()) as conn, conn:
            conn.executemany(
                "INSERT INTO dataset_ai_reviews(id,dataset_id,sheet_name,dataset_version,payload,created_at) "
                "VALUES(?,?,?,?,?,?)",
                [
                    (f"more-private-{i}", self.ledger, self.sheet, rev, json.dumps(examples["known-private"]), db.now())
                    for i in range(21)
                ],
            )
        seen = peer.get(base + "/mapping-recognitions").json()["items"]
        self.assertEqual([r["id"] for r in seen], ["known-public"])
        self.assertNotIn("dictionary_inputs", seen[0])
        reviewer = self.login("fixture.reviewer")
        self.assertEqual(reviewer.post(base + "/publish", json={"acknowledge_unconfirmed": True}).status_code, 404)
        clear = {"column_name": self.columns[0], "status": "unmapped"}
        self.assertEqual(peer.put(base + "/mappings", json={"mappings": [clear]}).status_code, 404)
        duplicate = peer.post(base + "/dictionary-drafts", json=self.draft_body(standard["title"]))
        self.assertEqual(duplicate.status_code, 409, duplicate.text)
        self.assertNotIn(standard["id"], duplicate.text)
        clear["column_name"] = self.columns[1]
        writable = peer.put(base + "/mappings", json={"mappings": [clear]})
        self.assertEqual(writable.status_code, 200, writable.text)
        visible = owner.get(base).json()["mappings"][0]
        self.assertEqual((visible["standard_id"], visible["payload"]["reason"]), (standard["id"], note))
        self.assertIn(audit, owner.get(base + "/versions").text)
        self.assertEqual(peer.get(base + "/rows/2").json()["values"], {"编号": "签收乙", "份数": "5"})

    def test_new_dictionary_draft_activity_follows_current_grants_in_all_three_feeds(self) -> None:
        title = "签收组专用件数" + uuid.uuid4().hex[:6]
        made = self.owner.post(self.base + "/dictionary-drafts", json=self.draft_body(title))
        self.assertEqual(made.status_code, 200, made.text)
        draft = made.json()["entity"]["id"]
        self.restrict(draft)
        for route in (
            self.base + "/versions",
            "/api/entities/" + self.ledger,
            "/api/activity?entity_id=" + self.ledger,
        ):
            with self.subTest(route=route):
                primary, secondary = self.owner.get(route), self.peer.get(route)
                self.assertEqual((primary.status_code, secondary.status_code), (200, 200))
                self.assertIn(draft, primary.text)
                self.assertIn(title, primary.text)
                self.assertNotIn(draft, secondary.text)
                self.assertNotIn(title, secondary.text)
