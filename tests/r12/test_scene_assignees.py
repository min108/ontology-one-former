"""A named colleague stays bound to the signed scene when drafting, sending and handing over work."""

import asyncio
import json
import os
import unittest
from contextlib import ExitStack, closing
from unittest.mock import AsyncMock, patch
from uuid import uuid4

from httpx import Response

from backend import db, jobs
from backend.agent.evals import Site
from backend.security.context import use_context


@unittest.skipUnless(os.getenv("RUN_JOBS_MYSQL_TESTS") == "1", "signed scenario participants on isolated MySQL")
class SceneAssignees(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.stack = ExitStack()
        cls.addClassCleanup(cls.stack.close)
        cls.site = Site(cls.stack)

    def setUp(self) -> None:
        self.owner = self.site.clients["owner"]
        self.scene = self.site.invoke(
            "owner", "scenario.propose", {"title": "保证金退还", "proposition": "核对审批规定"}
        )["scenario_id"]
        self.finance = self.site.fixture.identity(self.site.clients["analyst"]).user_id
        self.peer = self.site.fixture.identity(self.site.clients["peer"]).user_id
        from backend.security import store

        with store.control_connection() as con, con.cursor() as cursor:
            cursor.execute(
                "UPDATE sec_users SET display_name=%s WHERE id IN (%s,%s)", ("财务部王某", self.finance, self.peer)
            )
            con.commit()
        self.write("member_invite", user_id=self.finance, role="contributor")

    def state(self) -> dict:
        return self.site.invoke("owner", "scenario.get", {"scenario_id": self.scene})

    def write(self, name: str, **fields: object) -> dict:
        return self.site.invoke(
            "owner", "scenario." + name, {"scenario_id": self.scene, "version": self.state()["state_version"], **fields}
        )

    def test_scoped_assistant_resolves_name_then_uses_formal_send(self) -> None:
        ok = self.site.fixture.receipt
        roster = ok(self.owner.get("/api/v2/agent/workspaces/builder", params={"scenario_id": self.scene}))["data"][
            "scene"
        ]
        self.assertEqual([m["id"] for m in roster["consultation_members"]], [self.finance])
        chat = ok(
            self.owner.post(
                "/api/v2/agent/conversations", json={"assistant": "builder", "context": {"scenario_id": self.scene}}
            )
        )["data"]["id"]
        question = "请财务部的王某帮忙确认退还审批的规定。"
        items = [{"question": "退还需要哪个岗位审批？", "why": "核实退还办理口径。"}]
        output = {
            "reply": "请核对请教内容。",
            "steps": [{"capability": "scenario.ask_draft", "arguments": {"assignee_id": "财务部王某", "items": items}}],
        }
        with (
            patch("backend.skill_harness._configuration", return_value={"api_key": "synthetic"}),
            patch(
                "backend.agent_tasks.execute_controlled",
                new=AsyncMock(return_value={"text": json.dumps(output), "usage": {}}),
            ) as model,
        ):

            def turn() -> dict:
                ok(
                    self.owner.post(
                        "/api/v2/agent/turns",
                        json={"conversation_id": chat, "text": question, "client_token": uuid4().hex},
                    )
                )
                self.assertTrue(asyncio.run(jobs.run_one(agent_only=True)))
                return ok(self.owner.get("/api/v2/agent/conversations/" + chat))["data"]["runs"][0]

            unique = turn()
            self.assertEqual(unique["status"], "waiting_user", unique)
            self.assertEqual(unique["actions"][0]["arguments"]["assignee_id"], self.finance)
            self.assertNotIn(self.peer, str(model.await_args.kwargs["metadata"]["messages"]))
            self.assertFalse(self.state()["asks"])
            ok(
                self.owner.post(
                    "/api/v2/agent/decisions",
                    json={"conversation_id": chat, "action_id": unique["actions"][0]["id"], "choice": "confirm"},
                )
            )
            self.assertTrue(asyncio.run(jobs.run_one(agent_only=True)))
            draft = self.state()["asks"][0]
            self.assertEqual(draft["status"], "draft")
            self.assertNotIn(
                draft["id"], [a["id"] for a in self.site.invoke("analyst", "scenario.ask_inbox", {})["items"]]
            )
            self.write("ask_send", ask_id=draft["id"])
            inbox = self.site.invoke("analyst", "scenario.ask_inbox", {})["items"]
            recipient_card = next(a for a in inbox if a["id"] == draft["id"])
            self.site.invoke(
                "analyst",
                "scenario.ask_answer",
                {
                    "scenario_id": self.scene,
                    "version": self.state()["state_version"],
                    "ask_id": draft["id"],
                    "item_id": recipient_card["items"][0]["id"],
                    "text": "核对合同、验收单与财务审批记录。",
                },
            )
            self.assertEqual(self.state()["asks"][0]["status"], "answered")
            self.assertTrue(
                any(
                    item["speaker_id"] == self.finance and item["text"] == "核对合同、验收单与财务审批记录。"
                    for item in self.state()["decisions"]
                )
            )
            self.write("member_invite", user_id=self.peer, role="builder")
            ambiguous = turn()
            self.assertEqual(ambiguous["actions"], [])
            self.assertEqual(len(self.state()["asks"]), 1)
        roster = ok(self.owner.get("/api/v2/agent/workspaces/builder", params={"scenario_id": self.scene}))["data"][
            "scene"
        ]["consultation_members"]
        self.assertEqual(len({m["label"] for m in roster}), 2)
        selected = self.write("ask_draft", assignee_id=self.peer, items=items)
        self.write("member_remove", user_id=self.peer)
        denied = self.owner.post(
            "/api/v2/capabilities/scenario.ask_send:invoke",
            json={"scenario_id": self.scene, "version": self.state()["state_version"], "ask_id": selected["ask_id"]},
        )
        self.assertEqual((denied.status_code, denied.json()["error"]["code"]), (403, "NOT_SCENARIO_MEMBER"))
        self.assertNotIn(
            self.peer,
            str(
                ok(self.owner.get("/api/v2/agent/workspaces/builder", params={"scenario_id": self.scene}))["data"][
                    "scene"
                ]
            ),
        )
        self.assertEqual(
            self.site.clients["peer"]
            .get("/api/v2/agent/workspaces/builder", params={"scenario_id": self.scene})
            .status_code,
            404,
        )
        self.assertEqual(
            self.owner.post(
                "/api/v2/agent/turns",
                json={
                    "conversation_id": chat,
                    "text": "另一场景",
                    "client_token": uuid4().hex,
                    "request": {
                        "capability": "scenario.ask_draft",
                        "arguments": {
                            "scenario_id": self.site.other_scene,
                            "version": 1,
                            "assignee_id": self.finance,
                            "items": items,
                        },
                    },
                },
            ).status_code,
            404,
        )

    def test_only_owner_or_builder_can_receive_a_task_and_historical_assignee_can_be_replaced(self) -> None:
        self.write("member_invite", user_id=self.peer, role="builder")
        state = self.state()
        common = {"title": "核对退还依据", "task_type": "rule", "instruction": "核对现行制度"}
        direct = self.owner.post(
            "/api/v2/capabilities/scenario.task_create:invoke",
            json={
                **common,
                "scenario_id": self.scene,
                "version": state["state_version"],
                "owner_user_id": self.finance,
            },
        )
        self.assertEqual((direct.status_code, direct.json()["error"]["code"]), (422, "VALIDATION_FAILED"))
        pid = state["project_id"]
        project = self.site.fixture.receipt(self.owner.get(f"/api/projects/{pid}/workspace"))
        self.assertEqual({p["id"] for p in project["task_assignees"]}, {self.site.owner.user_id, self.peer})
        bad = self.owner.post(
            f"/api/projects/{pid}/tasks",
            json={**common, "version": project["entity"]["version"], "owner": self.finance},
        )
        self.assertEqual(bad.status_code, 422)
        tid = self.write("task_create", **common, owner_user_id=self.peer)["task_id"]
        with use_context(self.site.owner), closing(db.connect()) as con, con:
            con.execute(
                "UPDATE entities SET payload=JSON_SET(payload,'$.owner_user_id',?,'$.owner',?) WHERE id=?",
                (self.finance, "财务部王某", tid),
            )
            con.execute("DELETE FROM relations WHERE source=? AND target=? AND type='contains'", (pid, tid))
        ref = {"scenario_id": self.scene, "task_id": tid}
        old = self.site.invoke("analyst", "scenario.task_get", ref)
        self.assertEqual(old["owner"], "财务部王某")
        self.assertFalse(old["can_edit"])
        self.assertEqual(old["task_assignees"], [])
        fields = {"checklist": [r["done"] for r in old["checklist"]], "delivery_note": ""}

        def scene_save(actor: str, recipient: str) -> Response:
            return self.site.clients[actor].post(
                "/api/v2/capabilities/scenario.task_save:invoke",
                json={**ref, **fields, "version": old["version"], "owner_user_id": recipient},
            )

        self.assertEqual(scene_save("analyst", self.peer).status_code, 403)
        self.assertEqual(scene_save("owner", self.finance).status_code, 422)
        # The raw legacy editor also accepts stable account references. A conflicting name
        # cannot switch the assignment, and an ineligible account cannot create a phantom success.
        for aliases in (
            {"owner_user_id": self.finance},
            {"owner_user_id": self.peer, "owner": self.site.owner.username},
        ):
            denied_alias = self.owner.patch(f"/api/tasks/{tid}/workspace", json={"version": old["version"], **aliases})
            self.assertEqual(denied_alias.status_code, 422)
        # Existing clients echo the old display name while changing unrelated notes.
        self.site.fixture.receipt(
            self.owner.patch(
                f"/api/tasks/{tid}/workspace",
                json={"version": old["version"], "owner": old["owner"], "delivery_note": "待补凭证。"},
            )
        )
        old = self.site.invoke("owner", "scenario.task_get", ref)
        self.assertEqual(old["owner_user_id"], self.finance)
        self.assertEqual({m["id"] for m in old["task_assignees"]}, {self.peer, self.site.owner.user_id})

        def update(actor: str, recipient: str) -> Response:
            return self.site.clients[actor].post(
                "/api/v2/capabilities/work.task_update:invoke",
                json={"entity_id": tid, "version": old["version"], "owner": recipient},
            )

        self.assertEqual(update("analyst", self.peer).status_code, 403)
        self.assertEqual(update("owner", self.finance).status_code, 422)
        self.site.fixture.receipt(update("owner", self.peer))
        changed = self.site.fixture.receipt(self.owner.get(f"/api/tasks/{tid}/workspace"))["entity"]
        self.assertEqual(changed["payload"]["owner_user_id"], self.peer)
        self.assertEqual((changed["id"], changed["payload"]["owner"]), (tid, "财务部王某"))
        old = self.site.invoke("owner", "scenario.task_get", ref)
        self.site.fixture.receipt(scene_save("peer", self.site.owner.user_id))
        self.assertEqual(self.site.invoke("owner", "scenario.task_get", ref)["owner_user_id"], self.site.owner.user_id)

    def test_current_membership_is_checked_at_proposal_confirmation_and_formal_send(self) -> None:
        ok = self.site.fixture.receipt
        other = self.site.invoke("owner", "scenario.get", {"scenario_id": self.site.other_scene})
        self.site.invoke(
            "owner",
            "scenario.member_invite",
            {
                "scenario_id": self.site.other_scene,
                "version": other["state_version"],
                "user_id": self.peer,
                "role": "builder",
            },
        )
        chat = ok(
            self.owner.post(
                "/api/v2/agent/conversations", json={"assistant": "builder", "context": {"scenario_id": self.scene}}
            )
        )["data"]["id"]
        items = [{"question": "如何审批退还？", "why": "核对本场景规定。"}]

        def propose(target: str) -> Response:
            return self.owner.post(
                "/api/v2/agent/turns",
                json={
                    "conversation_id": chat,
                    "text": "核对审批",
                    "client_token": uuid4().hex,
                    "request": {
                        "capability": "scenario.ask_draft",
                        "arguments": {
                            "scenario_id": self.scene,
                            "version": self.state()["state_version"],
                            "assignee_id": target,
                            "items": items,
                        },
                    },
                },
            )

        task_denied = self.owner.post(
            "/api/v2/capabilities/scenario.task_create:invoke",
            json={
                "scenario_id": self.scene,
                "version": self.state()["state_version"],
                "owner_user_id": self.peer,
                "task_type": "rule",
                "title": "核对退还依据",
                "instruction": "核实现行规定。",
            },
        )
        self.assertEqual((task_denied.status_code, task_denied.json()["error"]["code"]), (403, "NOT_SCENARIO_MEMBER"))
        off_scene = propose(self.peer)
        self.assertEqual((off_scene.status_code, off_scene.json()["error"]["code"]), (403, "NOT_SCENARIO_MEMBER"))
        ok(propose(self.finance))
        self.assertTrue(asyncio.run(jobs.run_one(agent_only=True)))
        action = ok(self.owner.get("/api/v2/agent/conversations/" + chat))["data"]["runs"][0]["actions"][0]
        self.write("member_remove", user_id=self.finance)
        confirm = self.owner.post(
            "/api/v2/agent/decisions", json={"conversation_id": chat, "action_id": action["id"], "choice": "confirm"}
        )
        self.assertEqual((confirm.status_code, confirm.json()["error"]["code"]), (403, "NOT_SCENARIO_MEMBER"))
        self.assertFalse(self.state()["asks"])
