import json
import os
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import date, timedelta

from backend import db
from backend.kernel.elements import sync_meta
from backend.projects import _get
from backend.security import store
from backend.security.context import use_context
from tests.r2 import test_build


@unittest.skipUnless(os.getenv("RUN_JOBS_MYSQL_TESTS") == "1", "impact review requires a disposable MySQL")
class ImpactWork(unittest.TestCase):
    setUpClass = classmethod(test_build.BuildMySQL.setUpClass.__func__)
    tearDownClass = classmethod(test_build.BuildMySQL.tearDownClass.__func__)
    login = test_build.BuildMySQL.login
    invoke = test_build.BuildMySQL.invoke

    def test_signed_range_versions_and_frozen_intermediate_visibility(self) -> None:
        admin, builder, reviewer = (self.login(n) for n in ("fixture.admin", "fixture.builder", "fixture.reviewer"))
        principal = store.authenticate_session(admin.cookies.get("ontology_session"), "impact-audit")[0]
        source, middle, last = [
            self.invoke(
                admin,
                "element.create_draft",
                {"kind": "knowledge", "title": title, "summary": "签收制度的变化影响", "payload": {"content": title}},
            )["entity"]
            for title in ("签收制度修订", "签收台账填写说明", "季度对账结论")
        ]
        proof = admin.post(
            "/api/materials/upload", files={"file": ("季度签收依据.txt", "原始签收依据。".encode(), "text/plain")}
        ).json()["id"]
        with use_context(principal), closing(db.connect()) as conn, conn:
            for a, b in ((source, middle), (middle, last)):
                conn.execute(
                    "INSERT INTO relations(id,source,target,type,label,status,payload) "
                    "VALUES(?,?,?,'supports','依赖依据','confirmed',?)",
                    (
                        "impact-" + b["id"],
                        a["id"],
                        b["id"],
                        json.dumps({"source_refs": [{"material_id": proof}]} if a == source else {}),
                    ),
                )
        base = {"source_id": source["id"]}
        preview = reviewer.get("/api/impact/preview", params={**base, "level": "indirect"}).json()
        self.assertEqual((preview["counts"]["direct"], preview["counts"]["indirect"]), (1, 1))
        self.assertEqual([row["id"] for row in preview["items"]], [last["id"]])
        self.assertEqual([edge["to_id"] for edge in preview["items"][0]["paths"][0]], [middle["id"], last["id"]])
        batch = {
            **base,
            "source_version": source["version"],
            "targets": [{"id": last["id"], "version": last["version"]}],
            "change_reason": "签收规则换版",
            "instruction": "核对所用签收台账和原件",
            "owner": "签收登记岗位",
            "due_date": (date.today() + timedelta(days=7)).isoformat(),
        }
        action = "/api/v2/capabilities/work.impact_assign:invoke"
        self.assertEqual(builder.post(action, json=batch).status_code, 403)
        self.assertEqual(reviewer.post(action, json={**batch, "source_version": 90}).status_code, 409)
        self.assertEqual(
            reviewer.post(
                "/api/impact/review-tasks", json={**batch, "targets": [{"id": last["id"], "version": 90}]}
            ).status_code,
            409,
        )
        self.assertEqual(reviewer.get("/api/impact/history", params=base).json()["total"], 0)
        # Both signed transports can receive the same request during a retry.
        with ThreadPoolExecutor(2) as pool:
            left = pool.submit(reviewer.post, action, json=batch)
            right = pool.submit(admin.post, "/api/impact/review-tasks", json=batch)
            first, second = left.result(), right.result()
        self.assertEqual((first.status_code, second.status_code), (200, 200), (first.text, second.text))
        receipts = [first.json()["data"], second.json()]
        self.assertEqual(sorted(r["created_count"] for r in receipts), [0, 1])
        ids = {row["id"] for r in receipts for row in [*r["created"], *r["existing"]]}
        self.assertEqual(len(ids), 1)
        tid = ids.pop()
        result = reviewer.get("/api/impact/history", params=base).json()["items"]
        self.assertEqual([r["id"] for r in result], [tid])
        self.assertEqual(result[0]["payload"]["target_snapshot"]["version"], last["version"])
        self.assertEqual(result[0]["payload"]["work_evidence"]["entity_ids"], [proof])
        with use_context(principal), closing(db.connect()) as conn, conn:
            sync_meta(conn, _get(conn, proof), {"owner_user_id": principal.user_id, "sensitivity": "restricted"})
        self.assertEqual(reviewer.get("/api/impact/preview", params=base).json()["identified_total"], 0)
        self.assertEqual(reviewer.get("/api/tasks/" + tid + "/workspace").status_code, 404)
        with use_context(principal), closing(db.connect()) as conn, conn:
            conn.execute("UPDATE relations SET payload='{}' WHERE id=?", ("impact-" + middle["id"],))
        self.assertEqual(reviewer.get("/api/impact/history", params=base).json()["total"], 0)
        with use_context(principal), closing(db.connect()) as conn, conn:
            sync_meta(conn, _get(conn, proof), {"owner_user_id": principal.user_id, "sensitivity": "internal"})
        self.assertEqual(reviewer.get("/api/impact/history", params=base).json()["total"], 1)
        with use_context(principal), closing(db.connect()) as conn, conn:
            sync_meta(conn, _get(conn, middle["id"]), {"owner_user_id": principal.user_id, "sensitivity": "restricted"})
        sources = reviewer.get("/api/impact/sources", params={"q": middle["title"]}).json()
        self.assertEqual(sources["total"], 0)
        self.assertEqual(reviewer.get("/api/impact/preview", params={"source_id": middle["id"]}).status_code, 404)
        self.assertEqual(reviewer.get("/api/impact/preview", params=base).json()["identified_total"], 0)
        self.assertEqual(reviewer.get("/api/impact/history", params=base).json()["total"], 0)
        self.assertEqual(reviewer.get("/api/tasks/" + tid + "/workspace").status_code, 404)
        self.assertEqual(reviewer.post(action, json=batch).status_code, 409)
        self.assertEqual(admin.get("/api/impact/history", params=base).json()["total"], 1)
