import os
import unittest
import uuid
from contextlib import closing

from fastapi.testclient import TestClient
from httpx import Response

from backend import db
from backend.kernel.elements import sync_meta
from backend.projects import _get
from backend.security import store
from backend.security.context import use_context
from tests.r2 import test_build


@unittest.skipUnless(os.getenv("RUN_JOBS_MYSQL_TESTS") == "1", "material access requires disposable MySQL")
class MaterialLibrary(unittest.TestCase):
    setUpClass = classmethod(test_build.BuildMySQL.setUpClass.__func__)
    tearDownClass = classmethod(test_build.BuildMySQL.tearDownClass.__func__)
    login = test_build.BuildMySQL.login

    def test_directory_counts_originals_and_upload_receipts_follow_current_access(self) -> None:
        admin, builder = self.login("fixture.admin"), self.login("fixture.builder")
        token = uuid.uuid4().hex
        name, contents = "原件库逐次验收-" + token[:8], "采购现场签收原文。".encode()

        def send(client: TestClient, key: str, suffix: str) -> Response:
            return client.post(
                "/api/materials/upload",
                data={"upload_token": key},
                files={"file": (name + suffix + ".txt", contents, "text/plain")},
            )

        hidden, public = send(admin, token, "甲"), send(builder, uuid.uuid4().hex, "乙")
        self.assertEqual((hidden.status_code, public.status_code), (200, 200))
        mid = hidden.json()["id"]
        library = "/api/materials"
        query = {"q": name, "status": "draft", "source_kind": "user", "page_size": 1}
        self.assertEqual(builder.get(library, params=query).json()["total"], 2)
        actor = store.authenticate_session(admin.cookies.get("ontology_session"), "material-library-check")[0]
        with use_context(actor), closing(db.connect()) as conn, conn:
            sync_meta(conn, _get(conn, mid), {"owner_user_id": actor.user_id, "sensitivity": "restricted"})
        listed = builder.get(library, params=query).json()
        self.assertEqual([row["id"] for row in listed["items"]], [public.json()["id"]])
        self.assertEqual(
            (listed["total"], listed["facets"]["status"]["draft"], listed["facets"]["source_kind"]["user"]), (1, 1, 1)
        )
        for tail in ("", "/source", "/download", "/reading", "/chunks"):
            with self.subTest(tail=tail):
                self.assertEqual(builder.get(f"{library}/{mid}{tail}").status_code, 404)
        self.assertEqual(send(builder, token, "甲").status_code, 404)
        self.assertEqual(send(admin, token, "甲").json()["id"], mid)
        self.assertEqual(admin.get(f"{library}/{mid}/download").content, contents)
        self.assertEqual(admin.get(library, params=query).json()["total"], 2)

    def test_chunk_counts_follow_confirmed_reading_even_after_new_original(self) -> None:
        admin = self.login("fixture.admin")
        name = "阅读段目录-" + uuid.uuid4().hex[:8]
        original = "第一条 付款复核。\n第二条 现场签收。"
        base = "/api/materials"
        response = admin.post(base + "/upload", files={"file": (name + ".txt", original.encode(), "text/plain")})
        mid = response.json()["id"]
        source = base + "/" + mid
        query = {"q": name}

        def check() -> int:
            listed = admin.get(base, params=query).json()["items"][0]
            actual = admin.get(source + "/chunks").json()["items"]
            self.assertEqual(listed["payload"]["chunk_count"], len(actual))
            return len(actual)

        self.assertEqual(check(), 0)
        draft = admin.get(source + "/reading").json()
        confirm = admin.post(source + "/reading/confirm", json={"revision": draft["revision"]})
        self.assertEqual(confirm.status_code, 200, confirm.text)
        self.assertGreater(check(), 0)
        from backend.provenance import ensure_source_version

        person = store.authenticate_session(admin.cookies.get("ontology_session"), "material-library-new-source")[0]
        with use_context(person), closing(db.connect()) as conn, conn:
            ensure_source_version(conn, mid, text="另一期的签收记录。")
        self.assertEqual(check(), 0)
