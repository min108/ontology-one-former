import os
import unittest
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from threading import Barrier
from urllib.parse import quote

from fastapi.testclient import TestClient
from httpx import Response

from backend import db
from backend.kernel.elements import sync_meta
from backend.projects import _get
from backend.security import store
from backend.security.context import use_context
from tests.r2 import test_build


@unittest.skipUnless(os.getenv("RUN_JOBS_MYSQL_TESTS") == "1", "ledger directory requires a disposable MySQL")
class DatasetLibrary(unittest.TestCase):
    setUpClass = classmethod(test_build.BuildMySQL.setUpClass.__func__)
    tearDownClass = classmethod(test_build.BuildMySQL.tearDownClass.__func__)
    login = test_build.BuildMySQL.login
    invoke = test_build.BuildMySQL.invoke

    def org(self, client: TestClient) -> str:
        return client.get("/api/entities", params={"kind": "organization", "page_size": 1}).json()["items"][0]["id"]

    def receive(self, client: TestClient, org: str, group: str, item: str, **fields: str) -> Response:
        return client.post(
            "/api/datasets/upload",
            files={"file": ("收件.csv", "编号,份数\n签收甲,3\n签收乙,5\n".encode(), "text/csv")},
            data={"org_id": org, "import_group_id": group, "import_item_id": item, **fields},
        )

    def test_simultaneous_retries_commit_one_original_and_one_receipt(self) -> None:
        clients = [self.login("fixture.admin"), self.login("fixture.admin")]
        org, group, name = self.org(clients[0]), uuid.uuid4().hex, "并发收件" + uuid.uuid4().hex
        gate = Barrier(2)

        def upload(client: TestClient) -> dict:
            gate.wait(timeout=10)
            result = self.receive(client, org, group, "one-file", title=name)
            self.assertEqual(result.status_code, 200, result.text)
            return result.json()

        with ThreadPoolExecutor(2) as workers:
            left, right = workers.map(upload, clients)
        self.assertEqual(left["entity"]["id"], right["entity"]["id"])
        self.assertEqual(sum(bool(row.get("reused")) for row in (left, right)), 1)
        self.assertEqual(clients[0].get("/api/datasets", params={"q": name}).json()["total"], 1)
        ident = left["entity"]["id"]
        self.assertEqual(clients[0].get(f"/api/datasets/{ident}/rows").json()["total"], 2)
        self.assertEqual(clients[0].get(f"/api/datasets/{ident}/source").content.decode().splitlines()[-1], "签收乙,5")

    def test_directory_parent_totals_download_and_history_follow_the_signed_reader(self) -> None:
        admin, builder = self.login("fixture.admin"), self.login("fixture.builder")
        group, org = uuid.uuid4().hex, self.org(admin)
        project = self.invoke(admin, "element.create_draft", {"kind": "project", "title": "签收专题"})["entity"]["id"]
        old = self.receive(admin, org, group, "first", project_id=project)
        self.assertEqual(old.status_code, 200, old.text)
        prior = old.json()["entity"]["id"]
        new = self.receive(admin, org, group, "next", previous_id=prior, project_id=project).json()["entity"]["id"]
        current = self.receive(builder, org, group, "outside").json()["entity"]["id"]
        base = "/api/datasets"
        public_scope = {"project_id": project}
        before = admin.get(base, params=public_scope).json()
        self.assertEqual(before["total"], 2)
        self.assertEqual(before["stats"]["rows"], 4)
        self.assertEqual({row["id"] for row in before["items"]}, {prior, new})
        self.assertNotIn(current, {row["id"] for row in before["items"]})
        self.assertEqual(admin.get(base, params={"project_id": "absent"}).status_code, 404)
        actor = store.authenticate_session(admin.cookies.get("ontology_session"), "ledger-library")[0]
        with use_context(actor), closing(db.connect()) as conn, conn:
            sync_meta(conn, _get(conn, prior), {"owner_user_id": actor.user_id, "sensitivity": "restricted"})
        full, visible = (c.get(base).json() for c in (admin, builder))
        self.assertEqual(full["stats"]["datasets"] - visible["stats"]["datasets"], 1)
        self.assertEqual(full["stats"]["rows"] - visible["stats"]["rows"], 2)
        self.assertEqual(full["total"] - visible["total"], 1)
        self.assertEqual(
            sum(o["count"] for o in full["organizations"]) - sum(o["count"] for o in visible["organizations"]), 1
        )
        for route in ("", "/source", "/rows", "/rows/1", "/quality", "/versions", "/export"):
            with self.subTest(route=route):
                self.assertEqual(builder.get(f"{base}/{prior}" + route).status_code, 404)
        self.assertEqual(self.receive(builder, org, group, "first", project_id=project).status_code, 404)
        self.assertEqual(builder.get(base, params=public_scope).status_code, 404)
        self.assertNotIn("previous_id", builder.get(f"{base}/{new}").json()["entity"]["payload"])
        self.assertEqual(admin.get(f"{base}/{new}").json()["entity"]["payload"]["previous_id"], prior)
        self.assertNotIn("previous_id", next(row for row in visible["items"] if row["id"] == new)["payload"])
        batches = builder.get(f"{base}/{new}/versions").json()["batches"]
        self.assertNotIn(prior, {row["id"] for row in batches})
        self.assertIn(prior, {row["id"] for row in admin.get(f"{base}/{new}/versions").json()["batches"]})

    def test_standard_and_source_rows_keep_current_batch_readable_when_its_predecessor_is_restricted(self) -> None:
        owner, peer = self.login("fixture.admin"), self.login("fixture.builder")
        org, group = self.org(owner), uuid.uuid4().hex
        prior = self.receive(owner, org, group, "original").json()["entity"]["id"]
        latest = self.receive(owner, org, group, "following", previous_id=prior).json()["entity"]["id"]
        standard = owner.get("/api/entities", params={"kind": "data", "status": "published"}).json()["items"][0]["id"]
        detail = owner.get("/api/datasets/" + latest).json()
        sheet = detail["sheets"][0]["name"]
        grain = owner.put(
            f"/api/datasets/{latest}/sheets/{quote(sheet, safe='')}/grain",
            json={"grain": "每行一次经办签收", "confirmed": True},
        )
        self.assertEqual(grain.status_code, 200, grain.text)
        mapping = owner.put(
            f"/api/datasets/{latest}/mappings",
            json={
                "mappings": [
                    {
                        "column_name": detail["mappings"][0]["column_name"],
                        "standard_id": standard,
                        "status": "confirmed",
                        "transform": "identity",
                        "payload": {"reason": "原值逐行核对"},
                    }
                ],
                "reason": "已核验原表",
            },
        )
        self.assertEqual(mapping.status_code, 200, mapping.text)
        actor = store.authenticate_session(owner.cookies.get("ontology_session"), "row-projection")[0]
        with use_context(actor), closing(db.connect()) as conn, conn:
            sync_meta(conn, _get(conn, prior), {"owner_user_id": actor.user_id, "sensitivity": "restricted"})
        url = "/api/data-instances/" + standard
        for person, expected in ((owner, prior), (peer, None)):
            directory = person.get(url, params={"dataset_id": latest})
            self.assertEqual(directory.status_code, 200, directory.text)
            source = directory.json()["sources"][0]
            self.assertEqual(source.get("previous_id"), expected)
            self.assertEqual(source["records"], 2)
            graph = person.get(url + "/graph", params={"dataset_id": latest})
            self.assertEqual(graph.status_code, 200, graph.text)
            self.assertEqual(graph.json()["sources"][0].get("previous_id"), expected)
            if expected is None:
                self.assertNotIn(prior, graph.text)
            self.assertEqual(
                {n["level"] for n in graph.json()["nodes"]},
                {"standard", "organization", "dataset", "sheet", "field", "row"},
            )
            self.assertEqual([r["raw_value"] for r in graph.json()["sources"][0]["samples"]], ["签收甲", "签收乙"])
            page = person.get(url + "/rows", params={"source_id": source["source_id"]})
            self.assertEqual(page.status_code, 200, page.text)
            self.assertEqual(page.json()["source"].get("previous_id"), expected)
            self.assertEqual([r["values"]["编号"] for r in page.json()["items"]], ["签收甲", "签收乙"])
