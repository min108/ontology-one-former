"""An offline analyst follows a verified passage and loses it when its source changes visibility."""

import asyncio
import json
import os
import unittest
from contextlib import ExitStack, closing
from unittest.mock import AsyncMock, patch
from urllib.parse import parse_qs, urlsplit

from backend import db, jobs, skill_harness
from backend.agent.evals import Site
from backend.assistant import crypto
from backend.security.context import use_context


@unittest.skipUnless(os.getenv("RUN_JOBS_MYSQL_TESTS") == "1", "signed offline MySQL conversations")
class LocalSources(unittest.TestCase):
    def test_signed_published_excerpt_original_link_and_legacy_projection(self) -> None:
        with ExitStack() as stack:
            site = Site(stack)
            owner, reviewer, reader = (site.clients[k] for k in ("owner", "reviewer", "analyst"))
            read = site.fixture.receipt
            text = "第三条 联签清册由收件人与保管员共同核对，签收日期应与交接凭证相同。"
            ident = read(
                owner.post("/api/materials/upload", files={"file": ("收件复核要求.txt", text.encode(), "text/plain")})
            )["id"]
            base = "/api/materials/" + ident
            preview = read(owner.post(base + "/segment-preview", json={"mode": "default"}))
            read(owner.post(base + "/segment-confirm", json={"preview_id": preview["id"]}))
            for client, action in ((owner, "submit"), (reviewer, "approve"), (reviewer, "publish")):
                read(
                    client.post("/api/entities/" + ident + "/action", json={"action": action, "reason": "复核签收出处"})
                )
            chats = "/api/v2/agent/conversations"
            cid = read(reader.post(chats, json={"assistant": "analyst"}))["data"]["id"]
            remote = AsyncMock(side_effect=AssertionError("Offline questions must use the local index"))
            before = site.business_state()
            with (
                patch("backend.skill_harness._configuration", return_value={"api_key": ""}),
                patch("backend.agent_tasks.execute_controlled", remote),
            ):
                rid = read(
                    reader.post(
                        "/api/v2/agent/turns",
                        json={
                            "conversation_id": cid,
                            "text": "请查找“联签清册”的原文出处。",
                            "client_token": "local-signed-sources",
                        },
                    )
                )["data"]["id"]
                self.assertTrue(asyncio.run(jobs.run_one(agent_only=True)))
            remote.assert_not_awaited()
            self.assertEqual(site.business_state(), before)

            def answer() -> dict:
                return read(reader.get(chats + "/" + cid))["data"]["runs"][0]

            run = answer()
            self.assertEqual((run["id"], run["status"]), (rid, "completed"))
            receipt = run["receipts"][0]
            self.assertEqual(receipt["capability"], "semantic.search")
            (excerpt,) = run["answer"]["excerpts"]
            self.assertEqual(excerpt["text"], text)
            link = urlsplit(excerpt["href"])
            position = parse_qs(link.query)
            self.assertEqual(link.path, "/materials/" + ident)
            source = read(
                reader.get(
                    "/api/v2/materials/" + ident + "/source",
                    params={
                        "chunk_id": position["chunk"][0],
                        "anchor_id": position["anchor"][0],
                        "source_version": position["source_version"][0],
                    },
                )
            )
            self.assertEqual(source["text"], excerpt["text"])
            self.assertIn(excerpt["href"], [item.get("href") for item in receipt["summary"]["items"]])
            self.assertIn("/materials/" + ident, [ref.get("href") for ref in receipt["sources"]])
            actor = site.fixture.identity(reader)
            with use_context(actor), closing(db.connect()) as conn, conn:
                plan = json.loads(conn.execute("SELECT plan FROM ag_runs WHERE id=?", (rid,)).fetchone()[0])
                self.assertEqual(plan["origin"], "retrieval")
                row = conn.execute("SELECT sources,spec_enc FROM ag_receipts WHERE id=?", (receipt["id"],)).fetchone()
                self.assertNotIn("共同核对", row["sources"])
                saved = crypto.unseal(actor.tenant_id, receipt["id"], "receipt", row["spec_enc"])
                self.assertNotIn("共同核对", str(saved["summary"]))
                saved.pop("search_sources_recorded")
                conn.execute(
                    "UPDATE ag_receipts SET sources='[]',spec_enc=? WHERE id=?",
                    (crypto.seal(actor.tenant_id, receipt["id"], "receipt", saved), receipt["id"]),
                )
            self.assertEqual(answer()["answer"]["excerpts"], [excerpt])
            with use_context(site.owner), closing(db.connect()) as conn, conn:
                conn.execute(
                    "UPDATE entity_meta SET sensitivity='restricted',owner_user_id=? WHERE entity_id=?",
                    (site.owner.user_id, ident),
                )
            after = answer()
            self.assertEqual(after["receipts"], [{"id": receipt["id"], "status": "unavailable"}])
            self.assertNotIn("共同核对", json.dumps(after, ensure_ascii=False))

    def test_transient_model_outage_uses_local_search_and_keeps_authorization_failures(self) -> None:
        from types import SimpleNamespace

        from fastapi import HTTPException

        from backend.assistant import runtime

        tools = [SimpleNamespace(id="semantic.search")]
        args = (None, "analyst", {"text": "查阅签收制度"}, {}, [], tools, "fast")
        with patch("backend.skill_harness._configuration", return_value={"api_key": "test"}):
            for code in ["HARNESS_PROVIDER_UNAVAILABLE", "HARNESS_PROVIDER_RATE_LIMIT", "HARNESS_TIMEOUT"]:
                with (
                    self.subTest(code=code),
                    patch.object(runtime.HarnessRuntime, "plan", side_effect=skill_harness._error(code)),
                ):
                    plan, origin, usage = asyncio.run(runtime.plan(*args))
                    self.assertEqual((origin, usage), ("retrieval", None))
                    self.assertEqual([step.capability for step in plan.steps], ["semantic.search"])
                    self.assertIn("连接", plan.reply)
            for code in ["HARNESS_CONFIG_CHANGED", "HARNESS_PROVIDER_AUTH", "HARNESS_CANCELLED", "HARNESS_NO_PROPOSAL"]:
                with (
                    self.subTest(code=code),
                    patch.object(runtime.HarnessRuntime, "plan", side_effect=skill_harness._error(code)),
                    self.assertRaises(HTTPException),
                ):
                    asyncio.run(runtime.plan(*args))
