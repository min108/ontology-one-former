"""Drive an isolated synthetic institution from original books to the reference findings."""

import os
import unittest
from contextlib import closing

from backend import db, demo_pack
from backend import demo_blueprints as spec
from backend.security import demo_space, store
from tests.r4b import test_release_actions as fixture


@unittest.skipUnless(os.getenv("RUN_JOBS_MYSQL_TESTS") == "1", "demo institution on disposable MySQL")
class DemoWorld(unittest.TestCase):
    setUpClass = classmethod(fixture.ReleaseActionsHTTP.setUpClass.__func__)
    login = fixture.ReleaseActionsHTTP.login
    identity = fixture.ReleaseActionsHTTP.identity

    def test_load_mirrors_and_run_published_rules(self) -> None:
        admin = self.identity(self.login("fixture.superadmin"))
        for org, rules in {
            "eqp": {"overpaid": (4, 0), "approval": (2, 6)},
            "con": {"overpaid": (3, 0), "refund": (8, 3)},
        }.items():
            tenant = "demo-" + org
            loaded = demo_pack.run(admin, tenant, "load")
            record = store.get_tenant(tenant)
            self.assertTrue(record["is_demo"])
            self.assertEqual(record["db_name"], demo_space.database_name(self.namespace + "_control", tenant))
            self.names[tenant] = record["db_name"]
            self.assertEqual(loaded["status"], "ready")
            self.assertEqual(demo_pack.run(admin, tenant, "load"), loaded)
            with demo_space.baseline_actor(admin, tenant, "viewer") as reader:
                for name, (violations, unknown) in rules.items():
                    result = demo_pack.invoke(
                        reader, "rule.evaluate", {"entity_id": spec.ident(org, "rule", name), "as_of": "2026-11-01"}
                    )
                    self.assertEqual(result["counts"]["violate"], violations)
                    self.assertEqual(result["counts"]["needs_review"], unknown)
                    self.assertFalse(result["receipt"]["truncated"])
                with closing(db.connect()) as conn:
                    self.assertTrue(conn.execute("SELECT COUNT(*) FROM dataset_rows").fetchone()[0] > 200)
            with demo_space.baseline_actor(admin, tenant, "analyst") as analyst:
                questions = demo_pack.invoke(analyst, "cq.list", {})["items"]
                self.assertGreaterEqual(len(questions), 5)
                for question in questions:
                    actual = demo_pack.invoke(analyst, "cq.run", {"question_id": question["id"]})
                    self.assertEqual(actual["result"], "pass", question["question"])
                    self.assertTrue(actual["receipt_id"].startswith("QRY-"))
            self.assertEqual(demo_pack.run(admin, tenant, "clear")["status"], "archived")
            self.assertEqual(demo_pack.run(admin, tenant, "load"), loaded)
            with demo_space.baseline_actor(admin, tenant, "viewer") as viewer:
                restored = demo_pack.invoke(viewer, "cq.list", {})["items"]
                self.assertEqual({q["id"] for q in questions}, {q["id"] for q in restored})

        browser = self.login("b1.viewer")
        real = self.identity(browser)
        for path, payload in [("enter", {"tenant": "demo-con", "persona": "modeler"}), ("exit", {})]:
            response = browser.post("/api/v2/demo/" + path, json=payload)
            self.assertEqual(response.status_code, 200, response.text)
            browser.headers.pop("X-Workspace-Id")
            browser.headers.pop("X-CSRF-Token")
            current = browser.get("/api/auth/session")
            self.assertEqual(current.status_code, 200, current.text)
            data = current.json()
            browser.headers.update(
                {"X-CSRF-Token": data["csrf_token"], "X-Workspace-Id": data["workspace"]["tenant_id"]}
            )
            actor = self.identity(browser)
            if path == "enter":
                self.assertEqual((actor.tenant_id, actor.role), ("demo-con", "modeler"))
                self.assertNotEqual(actor.user_id, real.user_id)
                self.assertEqual(data["demo"]["persona"], "modeler")
            else:
                self.assertEqual((actor.user_id, actor.session_id), (real.user_id, real.session_id))
