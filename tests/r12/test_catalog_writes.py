import os
import unittest
from contextlib import closing
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend import db
from backend.kernel import elements
from backend.security import store
from backend.security.context import Principal, use_context
from tests.r2 import test_build


@unittest.skipUnless(os.getenv("RUN_JOBS_MYSQL_TESTS") == "1", "catalog writes require a disposable MySQL")
class CatalogWrites(unittest.TestCase):
    setUpClass = classmethod(test_build.BuildMySQL.setUpClass.__func__)
    tearDownClass = classmethod(test_build.BuildMySQL.tearDownClass.__func__)
    login = test_build.BuildMySQL.login

    def create(self, client: TestClient, title: str, **fields: object) -> dict:
        result = client.post("/api/entities", json={"kind": "data", "title": title, **fields})
        self.assertEqual(result.status_code, 200, result.text)
        return result.json()

    def principal(self, client: TestClient) -> Principal:
        return store.authenticate_session(client.cookies.get("ontology_session"), "catalog-write-test")[0]

    def test_committed_projection_contains_eligible_parent_and_version(self) -> None:
        admin = self.login("fixture.admin")
        with patch.object(elements, "sync_after_write", wraps=elements.sync_after_write) as sync:
            parent = self.create(admin, "项目归档和签收")
            self.assertEqual(sync.call_count, 1)
            self.assertEqual(parent["relation_counts"], {"incoming": 0, "outgoing": 0})
            sync.reset_mock()
            child = self.create(admin, "本期清单", payload={"related_asset_id": parent["id"]})
            self.assertEqual(sync.call_count, 2)
        self.assertEqual(child["version"], 1)
        self.assertEqual([r["source"] for r in child["relations"]["incoming"]], [parent["id"]])
        self.assertEqual(child["relation_counts"], {"incoming": 1, "outgoing": 0})
        self.assertEqual(admin.get("/api/entities/" + child["id"] + "/versions").json()["items"][0]["version"], 1)
        with use_context(self.principal(admin)), closing(db.connect()) as conn:
            card = conn.execute("SELECT card_text FROM entity_meta WHERE entity_id=?", (child["id"],)).fetchone()[0]
            self.assertIn(parent["title"], card)
            self.assertIn(child["title"], card)

    def test_unavailable_parent_rolls_back_the_entire_draft(self) -> None:
        admin, builder = self.login("fixture.admin"), self.login("fixture.builder")
        parent = self.create(admin, "保密交付", meta={"sensitivity": "restricted"})
        for i, target in enumerate((parent["id"], "absent-record")):
            with self.subTest(target=target):
                ident = f"catalog-denied-{i}"
                response = builder.post(
                    "/api/entities",
                    json={"id": ident, "kind": "data", "title": "签收结果", "payload": {"related_asset_id": target}},
                )
                self.assertEqual(response.status_code, 404, response.text)
                self.assertEqual(admin.get("/api/entities/" + ident).status_code, 404)

    def test_more_than_one_page_of_relations_keeps_the_visible_total(self) -> None:
        admin = self.login("fixture.admin")
        parent = self.create(admin, "历次核对")
        child = self.create(admin, "各期签收")
        with use_context(self.principal(admin)), closing(db.connect()) as conn, conn:
            conn.executemany(
                "INSERT INTO relations(id,source,target,type,label,status,payload) VALUES(?,?,?,?,?,?,?)",
                [
                    (f"period-check-{i:03d}", parent["id"], child["id"], "related_to", f"第{i}期", "confirmed", "{}")
                    for i in range(121)
                ],
            )
        for record, direction in ((parent, "outgoing"), (child, "incoming")):
            with self.subTest(direction=direction):
                view = admin.get("/api/entities/" + record["id"]).json()
                self.assertEqual(
                    [r["id"] for r in view["relations"][direction]], [f"period-check-{i:03d}" for i in range(120)]
                )
                self.assertEqual(view["relation_counts"][direction], 121)

    def test_wire_projection_retains_native_json_business_values(self) -> None:
        from fastapi.encoders import jsonable_encoder

        from backend import graph
        from backend.api.v1 import core
        from backend.domains.federation import legacy as federation

        admin = self.login("fixture.admin")
        value = {"amount": 12.75, "verified": True, "notes": [None, "原件", 0], "office": {"code": "01"}}
        entity = self.create(admin, "逐项核对合计金额", payload=value)
        expected = {key: entity["payload"][key] for key in value}
        self.assertEqual(expected, value)
        ident = entity["id"]
        # Compare the original Python projection with the actual HTTP body, including nested types.
        with use_context(self.principal(admin)):
            calls = (
                ("/api/entities?page_size=4&kind=data", lambda: core.entities(kind="data", page=1, page_size=4)),
                ("/api/entities/" + ident, lambda: core.detail(ident)),
                ("/api/search?q=" + ident, lambda: core.search(ident)),
                (
                    "/api/graph?view=focus&node=" + ident,
                    lambda: graph.graph(view="focus", node=ident, budget=80, limit=80, depth=1),
                ),
            )
            for url, project in calls:
                with self.subTest(url=url):
                    response = admin.get(url)
                    self.assertEqual(response.status_code, 200, response.text[:300])
                    self.assertEqual(response.json(), jsonable_encoder(project()))
        hq = self.login("fixture.superadmin")
        with use_context(self.principal(hq)):
            for path, project in (
                ("overview", federation.overview),
                ("graph", lambda: federation.graph(tenant_id="", kind="", q="", limit=100)),
                ("search", lambda: federation.search(q="", kind="", status="", tenant_id="", page=1, page_size=30)),
            ):
                with self.subTest(path=path):
                    got = hq.get("/api/federation/" + path)
                    self.assertEqual(got.status_code, 200, got.text[:300])
                    self.assertEqual(got.json(), jsonable_encoder(project()))
