"""Signed as-of definitions, calculations, replacement chains and historic source restrictions."""

import asyncio
import json
import os
import unittest
from contextlib import ExitStack, closing
from decimal import Decimal

from httpx import Response

from backend import db, jobs
from backend.agent import analyst_fixture
from backend.agent.evals import Site
from backend.assistant import receipts
from backend.kernel import elements, metadata
from backend.security.context import use_context


@unittest.skipUnless(os.getenv("RUN_JOBS_MYSQL_TESTS") == "1", "signed editions on MySQL")
class PublishedEditions(unittest.TestCase):
    def setUp(self) -> None:
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.site = Site(stack)
        self.ids = analyst_fixture.install(self.site)
        self.actor = self.site.clients["analyst"]

    def editions(self, key: str) -> str:
        ident = self.ids[key]
        with use_context(self.site.owner), closing(db.connect()) as conn, conn:
            record = db.entity_json(conn.execute("SELECT * FROM entities WHERE id=?", (ident,)).fetchone())
            metadata.sync_meta(conn, record, {"valid_from": "2025-01-01", "valid_to": "2026-01-01"})
            old = elements.snapshot(conn, record, "已发布版本的留档")
            self.assertEqual(old["_meta"]["valid_to"], "2026-01-01")
            if key == "metric":
                record["payload"]["formula"]["oxl"] = "amount * 2"
            else:
                record["payload"]["judgement"]["requirement"]["oxl"] = "amount <= 100"
            conn.execute(
                "UPDATE entities SET title=?,version=version+1,payload=? WHERE id=?",
                ("新的" + record["title"], json.dumps(record["payload"], ensure_ascii=False), ident),
            )
            metadata.sync_meta(conn, record, {"valid_from": "2026-01-01", "valid_to": None})
        return ident

    def definition(self, key: str, day: str) -> Response:
        return self.actor.get("/api/v2/elements/" + key + "/edition", params={"as_of": day})

    def test_exclusive_end_versions_calculations_and_old_frozen_checksums(self) -> None:
        metric, rule = self.editions("metric"), self.editions("rule")
        for key, expected_old, expected_new in [(metric, "690", "1380"), (rule, 2, 3)]:
            name = "metric.evaluate" if key == metric else "rule.evaluate"
            for day, expected, version in [("2025-12-31", expected_old, 1), ("2026-01-01", expected_new, 2)]:
                with self.subTest(kind=name, day=day):
                    data = self.site.invoke("analyst", name, {"entity_id": key, "as_of": day})
                    self.assertEqual((data["edition"]["version"], data["edition"]["entity_id"]), (version, key))
                    if key == metric:
                        self.assertEqual(Decimal(data["items"][0]["value"]), Decimal(expected))
                    else:
                        self.assertEqual(data["counts"]["violate"], expected)
                    card = self.site.fixture.receipt(self.definition(key, day))
                    self.assertEqual(card["edition"], data["edition"])
                    self.assertEqual(card["citation"], f"[[cite:el:{key}@{version}]]")
                    self.assertEqual(str(card["card"]["header"]["title"]).startswith("新的"), version == 2)
                    legacy = {k: v for k, v in data.items() if k != "edition"}
                    checksum = receipts.fingerprint(legacy)
                    self.assertFalse(
                        receipts.matches_fingerprint(
                            name, data, checksum, [{"kind": "entity", "id": key, "version": version + 1}]
                        )
                    )
                    self.assertTrue(
                        receipts.matches_fingerprint(
                            name, data, checksum, [{"kind": "entity", "id": key, "version": version}]
                        )
                    )
        self.assertEqual(self.definition(metric, "2024-12-31").status_code, 404)
        self.assertEqual(self.definition(metric, "错误日期").status_code, 422)
        self.assertNotIn("edition", self.site.invoke("analyst", "metric.evaluate", {"entity_id": metric}))
        ordinary = self.site.fixture.business(self.actor, "semantic.describe", {"entity_id": metric})
        self.assertNotIn("edition", ordinary)

    def test_archived_predecessor_pending_links_cycle_and_restricted_snapshot(self) -> None:
        old = self.editions("metric")
        successor = "EVAL-SUCCESSOR"
        with use_context(self.site.owner), closing(db.connect()) as conn, conn:
            record = db.entity_json(conn.execute("SELECT * FROM entities WHERE id=?", (old,)).fetchone())
            metadata.sync_meta(conn, record, {"valid_to": "2026-07-01"})
            elements.snapshot(conn, record, "替代前的已发布档案")
            conn.execute("UPDATE entities SET status='archived',version=3 WHERE id=?", (old,))
            clone = dict(record, id=successor, title="七月收件口径", version=1)
            conn.execute(
                "INSERT INTO entities(id,kind,title,summary,domain,org_id,status,source_kind,payload,created_at,"
                "updated_at,version) SELECT ?,kind,?,summary,domain,org_id,'published',source_kind,payload,created_at,"
                "updated_at,1 FROM entities WHERE id=?",
                (successor, clone["title"], old),
            )
            metadata.sync_meta(conn, clone, {"valid_from": "2026-07-01", "valid_to": None})
            conn.execute(
                "INSERT INTO relations(id,source,target,type,label,status,payload) "
                "VALUES('era-1',?,?,'supersedes','替代','candidate','{}')",
                (successor, old),
            )
        self.assertEqual(self.definition(successor, "2025-12-31").status_code, 404)
        with use_context(self.site.owner), closing(db.connect()) as conn, conn:
            conn.execute("UPDATE relations SET status='confirmed' WHERE id='era-1'")
        historical = self.site.fixture.receipt(self.definition(successor, "2025-12-31"))
        self.assertEqual((historical["entity_id"], historical["version"]), (old, 1))
        self.assertEqual(self.site.fixture.receipt(self.definition(old, "2026-07-01"))["entity_id"], successor)
        with use_context(self.site.owner), closing(db.connect()) as conn, conn:
            conn.execute(
                "UPDATE versions SET snapshot=JSON_SET(snapshot,'$._meta.sensitivity','restricted') "
                "WHERE entity_id=? AND version=1",
                (old,),
            )
        restricted = self.definition(successor, "2025-12-31")
        self.assertEqual(restricted.status_code, 404)
        self.assertNotIn("签收总金额", restricted.text)
        with use_context(self.site.owner), closing(db.connect()) as conn, conn:
            conn.execute(
                "INSERT INTO relations(id,source,target,type,label,status,payload) "
                "VALUES('era-2',?,?,'supersedes','替代','source_verified','{}')",
                (old, successor),
            )
        self.assertEqual(self.definition(successor, "2026-07-01").status_code, 409)

    def test_conversation_reopens_the_selected_edition_under_live_authorization(self) -> None:
        metric = self.editions("metric")
        read = self.site.fixture.receipt
        chats = "/api/v2/agent/conversations"
        cid = read(self.actor.post(chats, json={"assistant": "analyst"}))["data"]["id"]
        read(
            self.actor.post(
                "/api/v2/agent/turns",
                json={
                    "conversation_id": cid,
                    "text": "按去年规定核算金额",
                    "client_token": "dated-metric-calculation",
                    "request": {
                        "capability": "metric.evaluate",
                        "arguments": {"entity_id": metric, "as_of": "2025-12-31"},
                    },
                },
            )
        )
        self.assertTrue(asyncio.run(jobs.run_one(agent_only=True)))

        def current() -> dict:
            return read(self.actor.get(chats + "/" + cid))["data"]["runs"][0]

        run = current()
        self.assertEqual(run["status"], "completed")
        self.assertEqual(Decimal(run["answer"]["facts"][0]["value"]), Decimal("690"))
        receipt = run["receipts"][0]
        source = next(ref for ref in receipt["sources"] if ref["kind"] == "edition")
        self.assertEqual(source["version"], 1)
        self.assertEqual(source["href"], "/ontology/elements/" + metric + "?as_of=2025-12-31")
        self.assertFalse(
            self.site.invoke("analyst", "object.requery", {"conversation_id": cid, "receipt_id": receipt["id"]})[
                "changed"
            ]
        )
        with use_context(self.site.owner), closing(db.connect()) as conn, conn:
            conn.execute(
                "UPDATE versions SET snapshot=JSON_SET(snapshot,'$._meta.sensitivity','restricted') "
                "WHERE entity_id=? AND version=1",
                (metric,),
            )
        withheld = current()
        self.assertEqual(withheld["receipts"], [{"id": receipt["id"], "status": "unavailable"}])
        self.assertEqual(withheld["answer"]["facts"], [])
        self.assertNotIn("690", json.dumps(withheld["answer"], ensure_ascii=False))

    def test_undated_current_edition_and_missing_old_metadata_are_explicit(self) -> None:
        original = self.ids["metric"]
        current = self.site.fixture.receipt(self.definition(original, "2025-01-01"))
        self.assertIn("未登记有效期", current["edition"]["notice"])
        self.assertEqual(current["version"], 1)
        self.editions("metric")
        with use_context(self.site.owner), closing(db.connect()) as conn, conn:
            conn.execute(
                "UPDATE versions SET snapshot=JSON_REMOVE(snapshot,'$._meta') WHERE entity_id=? AND version=1",
                (original,),
            )
        self.assertEqual(self.definition(original, "2025-01-01").status_code, 404)
        current = self.site.fixture.receipt(self.definition(original, "2026-05-01"))
        self.assertEqual(current["version"], 2)
