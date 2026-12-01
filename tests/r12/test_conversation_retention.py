"""Owner erasure, interrupted disk cleanup and scheduled retention on signed, disposable records."""

import asyncio
import os
import unittest
from contextlib import ExitStack, closing
from datetime import UTC, datetime, timedelta
from unittest.mock import patch

from backend import db, jobs
from backend.agent.evals import Site
from backend.assistant import attachments
from backend.infra import scheduler
from backend.security import store
from backend.security.context import use_context


@unittest.skipUnless(os.getenv("RUN_JOBS_MYSQL_TESTS") == "1", "signed retention on MySQL")
class ConversationRetention(unittest.TestCase):
    def setUp(self) -> None:
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.site = Site(stack)
        self.actor = self.site.clients["analyst"]
        self.check = self.site.fixture.receipt
        self.person = self.site.fixture.identity(self.actor)

    def chat(self) -> str:
        return self.check(self.actor.post("/api/v2/agent/conversations", json={"assistant": "analyst"}))["data"]["id"]

    def sweep(self) -> None:
        scheduler.tick()
        with store.control_connection() as conn, conn.cursor() as cur:
            cur.execute(
                "UPDATE job_schedule_state SET next_due_at=%s WHERE tenant_id=%s AND job_kind='retention_cleanup'",
                ("2001-01-01T00:00:00+00:00", self.person.tenant_id),
            )
        self.assertEqual(scheduler.tick(), 1)
        self.assertTrue(asyncio.run(jobs.run_one()))

    def test_private_content_removed_even_when_cleanup_has_to_retry(self) -> None:
        cid = self.chat()
        path = "/api/v2/agent/conversations/" + cid
        file = self.check(
            self.actor.post(path + "/attachments", files={"file": ("交班事项.txt", "门钥匙已签交".encode())})
        )["data"]["id"]
        rid = self.check(
            self.actor.post(
                "/api/v2/agent/turns",
                json={
                    "conversation_id": cid,
                    "text": "请查交班。",
                    "client_token": "signed-handover-lookup",
                    "request": {"capability": "semantic.search", "arguments": {"q": "交班"}},
                },
            )
        )["data"]["id"]
        self.assertTrue(asyncio.run(jobs.run_one(agent_only=True)))
        run = self.check(self.actor.get(path))["data"]["runs"][0]
        self.assertEqual(run["status"], "completed")
        self.assertTrue(run["receipts"])
        self.assertEqual(self.actor.post(path + "/erase", json={"confirm": True}).status_code, 409)
        self.check(self.actor.post(path + "/archive"))
        self.assertEqual(self.site.clients["peer"].post(path + "/erase", json={"confirm": True}).status_code, 404)
        with use_context(self.person):
            original = attachments.location(file)
        self.assertTrue(original.is_file())
        with patch("backend.assistant.retention.attachments.location", side_effect=OSError("fixture busy")):
            failed = self.actor.post(path + "/erase", json={"confirm": True})
            self.assertEqual(failed.status_code, 503)
            self.assertIn("后台将重试", failed.json()["error"]["message"])
        self.assertEqual(self.actor.get(path).status_code, 404)
        items = self.check(self.actor.get("/api/v2/agent/workspaces/analyst"))["data"]["items"]
        self.assertNotIn(cid, [i["id"] for i in items])
        self.assertTrue(original.is_file())
        with use_context(self.person), closing(db.connect()) as conn:
            self.assertFalse(conn.execute("SELECT id FROM ag_messages WHERE conversation_id=?", (cid,)).fetchone())
            self.assertFalse(
                conn.execute("SELECT id FROM ag_analysis_handles WHERE conversation_id=?", (cid,)).fetchone()
            )
            step = conn.execute(
                "SELECT capability_id,result_enc,duration_ms FROM ag_steps WHERE run_id=?", (rid,)
            ).fetchone()
            self.assertEqual(step["capability_id"], "semantic.search")
            self.assertIsNone(step["result_enc"])
            self.assertIsNotNone(step["duration_ms"])
            proof = conn.execute(
                "SELECT result_hash,spec_enc,sources FROM ag_receipts WHERE run_id=?", (rid,)
            ).fetchone()
            self.assertTrue(proof["result_hash"])
            self.assertEqual((proof["spec_enc"], proof["sources"]), (b"", "[]"))
        self.sweep()
        self.assertFalse(original.exists())
        with use_context(self.person), closing(db.connect()) as conn, conn:
            self.assertFalse(conn.execute("SELECT id FROM ag_conversations WHERE id=?", (cid,)).fetchone())
            self.assertTrue(conn.execute("SELECT id FROM ag_runs WHERE id=?", (rid,)).fetchone())
            conn.execute(
                "UPDATE ag_runs SET finished_at=? WHERE id=?",
                ((datetime.now(UTC) - timedelta(days=366)).isoformat(), rid),
            )
        self.sweep()
        with use_context(self.person), closing(db.connect()) as conn:
            for table, key in (
                ("ag_runs", "id"),
                ("ag_steps", "run_id"),
                ("ag_receipts", "run_id"),
                ("ag_events", "run_id"),
            ):
                self.assertFalse(conn.execute(f"SELECT 1 FROM {table} WHERE {key}=?", (rid,)).fetchone())

    def test_open_chat_keeps_the_message_but_a_year_old_request_cannot_run_again(self) -> None:
        cid = self.chat()
        turn = {
            "conversation_id": cid,
            "text": "核对签收",
            "client_token": "same-expired-work-order",
            "request": {"capability": "semantic.search", "arguments": {"q": "签收"}},
        }
        post = "/api/v2/agent/turns"
        rid = self.check(self.actor.post(post, json=turn))["data"]["id"]
        self.assertTrue(asyncio.run(jobs.run_one(agent_only=True)))
        self.assertEqual(self.check(self.actor.post(post, json=turn))["data"]["id"], rid)
        with use_context(self.person), closing(db.connect()) as conn, conn:
            conn.execute(
                "UPDATE ag_runs SET finished_at=? WHERE id=?",
                ((datetime.now(UTC) - timedelta(days=366)).isoformat(), rid),
            )
        self.sweep()
        history = self.check(self.actor.get("/api/v2/agent/conversations/" + cid))["data"]
        self.assertEqual(history["runs"], [])
        self.assertIn(turn["text"], [message["text"] for message in history["messages"]])
        self.assertEqual(self.actor.post(post, json=turn).status_code, 410)
        with use_context(self.person):
            self.assertIsNone(jobs.queue_status(rid))
        next_id = self.check(self.actor.post(post, json={**turn, "client_token": "new-work-order-token"}))["data"]["id"]
        self.assertNotEqual(rid, next_id)

    def test_idle_deadline_honors_live_runs_and_explicit_retention(self) -> None:
        old, active, extended, recent = [self.chat() for _ in range(4)]
        self.check(
            self.actor.post(
                "/api/v2/agent/turns",
                json={"conversation_id": active, "text": "待查", "client_token": "still-queued-in-fixture"},
            )
        )
        yesterday = (datetime.now(UTC) - timedelta(days=2)).isoformat()
        next_week = (datetime.now(UTC) + timedelta(days=7)).isoformat()
        with use_context(self.person), closing(db.connect()) as conn, conn:
            conn.execute(
                "UPDATE ag_conversations SET updated_at=? WHERE id IN (?,?,?)", (yesterday, old, active, extended)
            )
            conn.execute("UPDATE ag_conversations SET retention_until=? WHERE id=?", (next_week, extended))
        with patch.dict(os.environ, {"ONTOLOGY_CONVERSATION_RETENTION_DAYS": "1"}):
            self.sweep()
        self.assertEqual(self.actor.get("/api/v2/agent/conversations/" + old).status_code, 404)
        for cid in (active, extended, recent):
            self.assertEqual(self.actor.get("/api/v2/agent/conversations/" + cid).status_code, 200)
