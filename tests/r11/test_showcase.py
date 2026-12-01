"""The offline baseline, seven signed institutions and four reports agree with independently derived facts."""

import csv
import importlib.util
import json
import os
import tempfile
import unittest
from contextlib import closing
from pathlib import Path, PureWindowsPath
from types import ModuleType

from fastapi import HTTPException

from backend import db, demo_pack
from backend.domains.artifacts import service
from backend.kernel import elements
from backend.security import demo_space, store
from backend.security.context import use_context
from tests.r4b import test_release_actions as fixture


class PackFiles(unittest.TestCase):
    def test_rebuild_and_reference_facts(self) -> None:
        from docx import Document
        from openpyxl import load_workbook

        root = demo_pack.PACK

        def imported(name: str, path: Path) -> ModuleType:
            spec = importlib.util.spec_from_file_location(name, path)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            return module

        generator = imported("synthetic_files", root / "generator" / "generate.py")
        calculator = imported("independent_facts", root / "reference_calc.py")
        with tempfile.TemporaryDirectory() as directory:
            rebuilt = Path(directory)
            generator.generate(rebuilt)
            self.assertEqual((root / "manifest.json").read_bytes(), (rebuilt / "manifest.json").read_bytes())
            self.assertFalse(
                any(
                    PureWindowsPath(part).is_reserved()
                    for file in rebuilt.rglob("*")
                    for part in file.relative_to(rebuilt).parts
                )
            )
            expected = json.loads((root / "expected" / "ledger-facts.json").read_text(encoding="utf-8"))
            self.assertEqual(calculator.expected(rebuilt), expected)
            self.assertEqual(set(expected), {f"PF{i:02}" for i in range(1, 16)})
            for text in rebuilt.glob("materials/*/*.md"):
                self.assertEqual(
                    text.read_text(encoding="utf-8").strip().split("\n\n"),
                    [p.text for p in Document(text.with_suffix(".docx")).paragraphs],
                )
            for path in rebuilt.glob("datasets/*.csv"):
                with path.open(encoding="utf-8", newline="") as stream:
                    csv_rows = list(csv.reader(stream))
                sheet = load_workbook(path.with_suffix(".xlsx"), read_only=True)
                try:
                    self.assertEqual(csv_rows, [[str(v or "") for v in row] for row in sheet.active.values])
                finally:
                    sheet.close()


@unittest.skipUnless(os.getenv("RUN_JOBS_MYSQL_TESTS") == "1", "signed showcase requires disposable MySQL")
class WorldWorkflow(unittest.TestCase):
    setUpClass = classmethod(fixture.ReleaseActionsHTTP.setUpClass.__func__)
    login = fixture.ReleaseActionsHTTP.login
    identity = fixture.ReleaseActionsHTTP.identity

    def test_seven_dossiers_reports_consent_and_live_scope(self) -> None:
        from backend.domains.federation.scope import request_scope

        real = self.identity(self.login("fixture.superadmin"))
        self.assertFalse(demo_pack.invoke(real, "showcase.read", {})["active"])

        def cleanup() -> None:
            for k in demo_space.MIRRORS:
                row = store.get_tenant(k)
                if row and row["status"] != "demo_cleared":
                    self.names[k] = row["db_name"]
                elif row:
                    self.names.pop(k, None)

        self.addCleanup(cleanup)
        self.assertEqual(len(demo_pack.run(real, "world", "load")["items"]), 7)
        from backend.assistant import discovery, retrieval
        from backend.core.errors import ApiError
        from backend.kernel import material_source
        from backend.security import visibility

        with (
            demo_space.baseline_actor(real, "demo-hq", "analyst") as reader,
            use_context(reader),
            closing(db.connect()) as conn,
        ):
            scope = visibility.scope_for(conn, published_only=True)
            selected = discovery.shortlist("集团的经营指标口径手册如何登记新签合同额？")
            card = next(r for r in selected if r["kind"] == "knowledge" and "经营指标口径手册" in r["title"])
            refs = retrieval.cited_passages(
                conn, scope, [card["id"]], [{"kind": "entity", "id": card["id"], "version": card["version"]}]
            )
            clause = retrieval.excerpt(conn, scope, refs[0])
            self.assertIn("缺少税额时保留差异", clause["text"])
            self.assertIn("citing_entity_id=", clause["href"])
            with self.assertRaises(ApiError):
                material_source.read_page(conn, scope, refs[0]["material_id"], offset=0)
        with demo_space.baseline_actor(real, "demo-hq", "viewer") as hq:
            baseline = demo_pack.invoke(hq, "showcase.read", {})
            self.assertEqual(len(baseline["organizations"]), 5)
            self.assertIsNone(baseline["financing_overlap"])
        demo_pack.run(real, "world", "connect_construction")
        with demo_space.baseline_actor(real, "demo-hq", "viewer") as hq:
            result = demo_pack.invoke(hq, "showcase.read", {})
            self.assertEqual((len(result["organizations"]), len(result["scenes"])), (6, 7))
            self.assertTrue(all(s["steps"] == 5 and s["acceptances"] >= 1 for s in result["scenes"]))
            self.assertEqual((result["concentration"], result["financing_overlap"]), (3, 6))
            expected = {"DEMO14-EQP-rule-approval": (2, 6), "DEMO14-CON-rule-refund": (8, 3)}
            for eid, (violate, pending) in expected.items():
                counts = {r["outcome"]: int(r["actual"]) for r in result["questions"] if r["entity"] == eid}
                self.assertEqual((counts["violate"], counts["needs_review"]), (violate, pending))
            self.assertTrue(
                {"UNIT_DIFF", "RULE_CONFLICT", "SYNONYM", "HOMONYM"} <= {v["kind"] for v in result["conflicts"]}
            )
            with request_scope("self"):
                self.assertFalse(demo_pack.invoke(hq, "showcase.read", {})["organizations"])
            with self.assertRaises(HTTPException):
                demo_space.enter(hq, "demo-hq", "core_reviewer")
        with demo_space.baseline_actor(real, "demo-eqp", "viewer") as local:
            limited = demo_pack.invoke(local, "showcase.read", {})
            self.assertIsNone(limited["financing_overlap"])
            self.assertEqual([r["id"] for r in limited["organizations"]], ["demo-eqp"])
            self.assertNotIn("SYN-SH-", json.dumps(limited))
        with demo_space.baseline_actor(real, "demo-con", "viewer"), closing(db.connect()) as conn:
            report = json.loads(
                conn.execute("SELECT value FROM org_settings WHERE setting_key='demo_refund_report'").fetchone()[0]
            )
            current = service.get(report["id"])
            self.assertEqual(current["visibility"], "org")
            for format in ("html", "docx", "xlsx", "md"):
                self.assertGreater(len(service.download(report["id"], report["version"], format)), 100)
        token, _ = demo_space.enter(real, "demo-eqp", "viewer")
        with use_context(real), closing(db.connect()) as conn:
            formal_before = [
                (row["id"], row["version"]) for row in conn.execute("SELECT id,version FROM entities ORDER BY id")
            ]
        with demo_space.baseline_actor(real, "demo-eqp", "modeler") as builder, closing(db.connect()) as conn:
            with conn:
                created = elements.create_draft(
                    conn,
                    {
                        "kind": "term",
                        "title": "现场补充术语",
                        "payload": {"schema": "term/1", "definition": "现场补录的口径，恢复基线时须保留。"},
                    },
                )
                questions = list(
                    conn.execute(
                        "SELECT id,question,check_spec,module_id,updated_at FROM competency_questions ORDER BY id"
                    )
                )
                one, lost = questions[:2]
                conn.execute("DELETE FROM competency_questions WHERE id=?", (lost["id"],))
            spec = json.loads(one["check_spec"])
            demo_pack.invoke(
                builder,
                "cq.save",
                {
                    **spec,
                    "module_id": one["module_id"],
                    "question": one["question"],
                    "expected": "99",
                    "blocking": False,
                    "previous_update": one["updated_at"],
                },
            )
        restored = demo_pack.run(real, "world", "restore")
        retained = {e["item"]: e["change"] for e in restored["items"]["demo-eqp"]["retained"]}
        self.assertEqual(retained["entity/" + created["id"]], "added")
        self.assertEqual(retained["question/" + one["id"]], "modified")
        with demo_space.baseline_actor(real, "demo-eqp", "viewer"), closing(db.connect()) as conn:
            self.assertEqual(
                json.loads(
                    conn.execute("SELECT expected FROM competency_questions WHERE id=?", (one["id"],)).fetchone()[0]
                )["value"],
                "99",
            )
            self.assertTrue(conn.execute("SELECT id FROM competency_questions WHERE id=?", (lost["id"],)).fetchone())
        preview = demo_pack.invoke(real, "demo.clear_preview", {})
        self.assertEqual(len(preview["items"]), 7)
        self.assertGreater(next(i["reports"] for i in preview["items"] if i["tenant"] == "demo-con"), 0)
        cleanup()
        self.assertEqual(demo_pack.run(real, "world", "clear")["institutions"], 7)
        self.assertIsNone(store.authenticate_session(token, real.request_id))
        self.assertTrue(all(store.get_tenant(t)["status"] == "demo_cleared" for t in demo_space.MIRRORS))
        with use_context(real), closing(db.connect()) as conn:
            self.assertEqual(
                [(row["id"], row["version"]) for row in conn.execute("SELECT id,version FROM entities ORDER BY id")],
                formal_before,
            )
        self.assertEqual(demo_pack.run(real, "demo-eqp", "restore")["status"], "ready")
        with demo_space.baseline_actor(real, "demo-eqp", "viewer"), closing(db.connect()) as conn:
            self.assertIsNone(conn.execute("SELECT id FROM entities WHERE id=?", (created["id"],)).fetchone())
