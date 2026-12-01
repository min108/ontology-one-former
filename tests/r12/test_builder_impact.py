"""An independent construction edit can change dependencies without changing an object's own version."""

import asyncio
import os
import unittest
from contextlib import ExitStack

from backend import jobs
from backend.agent import builder_fixture
from backend.agent.evals import Site


@unittest.skipUnless(os.getenv("RUN_JOBS_MYSQL_TESTS") == "1", "signed construction checkpoints on MySQL")
class RevisionImpact(unittest.TestCase):
    def test_new_incoming_metric_invalidates_reviewed_effect_before_revision(self) -> None:
        with ExitStack() as stack:
            site = Site(stack)
            shop = builder_fixture.Workshop(
                site,
                builder_fixture.common(site),
                {
                    "title": "纸质回执",
                    "original": "逐张核对纸质回执并登记。",
                    "category": "object",
                    "setup": {},
                },
            )
            v = shop.values
            actor = shop.actor
            chat = site.fixture.receipt(
                actor.post(
                    "/api/v2/agent/conversations", json={"assistant": "builder", "context": {"entity_id": v["entity"]}}
                )
            )["data"]["id"]
            args = {"entity_id": v["entity"], "version": v["version"], "reason": "原联新增属性，已阅读当前影响范围"}
            site.fixture.receipt(
                actor.post(
                    "/api/v2/agent/turns",
                    json={
                        "conversation_id": chat,
                        "text": "准备修订这份已发布的原联对象",
                        "client_token": "review-graph-before",
                        "request": {"capability": "element.start_revision", "arguments": args},
                    },
                )
            )
            self.assertTrue(asyncio.run(jobs.run_one(agent_only=True)))

            def card() -> dict:
                return site.fixture.receipt(actor.get("/api/v2/agent/conversations/" + chat))["data"]["runs"][0][
                    "actions"
                ][0]

            first = card()
            self.assertFalse(first["impact_changed"])
            shop.call(
                "element.create_draft",
                {
                    "kind": "metric",
                    "title": "有回执的笔数",
                    "payload": {"schema": "metric/1", "object_type": v["entity"], "formula": {"oxl": "1"}},
                },
                actor="peer",
            )
            changed = card()
            self.assertTrue(changed["impact_changed"])
            self.assertGreater(changed["impact"]["direct"], first["impact"]["direct"])
            decision = {"conversation_id": chat, "action_id": first["id"], "choice": "confirm"}
            response = actor.post("/api/v2/agent/decisions", json=decision)
            self.assertEqual(response.status_code, 409, response.text)
            self.assertEqual(response.json()["error"]["code"], "VERSION_CONFLICT")
            entity = site.fixture.receipt(actor.get("/api/entities/" + v["entity"]))
            self.assertEqual((entity["status"], entity["version"]), ("published", v["version"]))
            site.fixture.receipt(actor.post("/api/v2/agent/decisions", json=decision | {"choice": "reject"}))
