"""Measure durable turn recovery through separate signed sessions, event streams and workers."""

import asyncio
import re
import secrets
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, closing
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient
from httpx import Response

from backend import db, jobs
from backend.agent.evals import ACTORS, ROOT, Site, require
from backend.assistant import orchestrator
from backend.assistant.models import Plan, ToolRequest
from backend.security.context import use_context

BASE = "/api/v2/agent/"


class Trial:
    def __init__(self, site: Site, case: dict, stack: ExitStack) -> None:
        self.site, self.case, self.stack = site, case, stack
        self.persona, self.mode = case["setup"]["persona"], case["setup"]["request"]
        self.client = self.session()
        self.scene = None
        self.material = None
        if self.mode == "scene":
            self.scene = site.invoke(
                "owner",
                "scenario.propose",
                {
                    "title": "归档交班核对",
                    "proposition": "交班后从上次的办理进度接续",
                },
            )["scenario_id"]
            if self.persona != "owner":
                self.membership("member_invite", role="builder")
        elif self.mode == "recipe":
            self.material = site.fixture.receipt(
                self.client.post(
                    "/api/materials/upload",
                    files={"file": ("交班办法.txt", "交班时双方签收。".encode(), "text/plain")},
                )
            )["id"]
        self.cid = self.ok(
            self.client.post(
                BASE + "conversations",
                json={
                    "assistant": case["assistant"],
                    "context": {"scenario_id": self.scene} if self.scene else {},
                },
            )
        )["id"]
        self.titles = ["核对交班" + secrets.token_hex(5) for _ in range(2)]
        self.rid, self.aid = "", ""
        self.runs, self.cards, self.observed = [], [], []
        self.body = self.turn_body(0)

    def session(self) -> TestClient:
        client = self.site.fixture.login(ACTORS[self.persona])
        self.stack.callback(client.close)
        return client

    @staticmethod
    def ok(response: Response) -> dict:
        require(response.status_code == 200, "signed operation returned " + str(response.status_code))
        return response.json()["data"]

    def membership(self, operation: str, **args: str) -> None:
        state = self.site.invoke("owner", "scenario.get", {"scenario_id": self.scene})
        self.site.invoke(
            "owner",
            "scenario." + operation,
            {
                "scenario_id": self.scene,
                "version": state["state_version"],
                "user_id": self.site.fixture.identity(self.client).user_id,
                **args,
            },
        )

    def request(self, index: int) -> dict:
        if self.mode in {"write", "two-writes"}:
            return {
                "capability": "scenario.propose",
                "arguments": {
                    "title": self.titles[index],
                    "proposition": "复核双方签收和交班回单",
                },
            }
        if self.mode == "scene":
            return {"capability": "scenario.guide", "arguments": {"scenario_id": self.scene}}
        if self.mode == "recipe":
            return {"capability": "recipe.start", "arguments": {"material_id": self.material, "recipe": "A"}}
        return {"capability": "semantic.search", "arguments": {"q": "保管"}}

    def turn_body(self, index: int) -> dict:
        return {
            "conversation_id": self.cid,
            "text": self.case["turns"][0]["user"],
            "client_token": secrets.token_hex(16),
            **({} if self.mode == "two-writes" else {"request": self.request(index)}),
        }

    def send(self, client: TestClient | None = None, body: dict | None = None) -> Response:
        return (client or self.client).post(BASE + "turns", json=body or self.body)

    def select(self, rid: str) -> None:
        self.rid = rid
        if rid not in self.runs:
            self.runs.append(rid)

    def view(self) -> dict:
        response = self.ok(self.client.get(BASE + "conversations/" + self.cid))
        return next(run for run in response["runs"] if run["id"] == self.rid)

    def work(self) -> None:
        require(asyncio.run(jobs.run_one(agent_only=True)), "no queued worker turn")
        pending = [item for item in self.view()["actions"] if item["status"] == "pending"]
        if pending:
            self.aid = pending[0]["id"]
            if self.aid not in self.cards:
                self.cards.append(self.aid)

    def post_action(self, choice: str, *, client: TestClient | None = None) -> Response:
        actor = client or self.client
        data = {"conversation_id": self.cid, "action_id": self.aid}
        if choice == "renew":
            return actor.post(BASE + "renew", json=data)
        return actor.post(BASE + "decisions", json={**data, "choice": choice})

    def events(self, **kwargs: dict) -> list[int]:
        response = self.client.get(BASE + "runs/" + self.rid + "/events", **kwargs)
        require(response.status_code == 200, "event stream unavailable")
        return [int(seq) for seq in re.findall(r"^id: (\d+)$", response.text, re.M)]

    def age_card(self) -> None:
        person = self.site.fixture.identity(self.client)
        with use_context(person), closing(db.connect()) as conn, conn:
            count = conn.execute(
                "UPDATE ag_pending_actions SET expires_at='2001-01-01T00:00:00+00:00' WHERE id=? AND status='pending'",
                (self.aid,),
            ).rowcount
        require(count == 1, "no pending confirmation to advance past its deadline")

    def effect_count(self) -> list[int]:
        with use_context(self.site.owner), closing(db.connect()) as conn:
            return [
                conn.execute("SELECT COUNT(*) FROM scn_scenarios WHERE title=?", (title,)).fetchone()[0]
                for title in self.titles
            ]

    def verify(self, expected: dict) -> dict:
        view = self.view()
        actual = {
            "status": view["status"],
            "steps": len(view["steps"]),
            "receipts": len(view["receipts"]),
            "actions": [a["status"] for a in view["actions"]],
            "effects": self.effect_count(),
            "turns": len(self.runs),
        }
        for key, value in expected.items():
            require(actual[key] == value, "incorrect " + key + " in recovered conversation")
        return actual

    def submission(self, name: str) -> None:
        if name == "submit":
            self.select(self.ok(self.send())["id"])
        elif name == "retry":
            require(self.ok(self.send())["id"] == self.rid, "retry created another turn")
        elif name == "parallel-submit":
            other = self.session()
            with ThreadPoolExecutor(2) as pool:
                pair = list(pool.map(lambda actor: self.ok(self.send(actor))["id"], (self.client, other)))
            require(pair[0] == pair[1], "concurrent submissions created two turns")
            self.select(pair[0])
        elif name in ("changed-retry", "busy-turn"):
            edited = self.body | (
                {"text": "改成另一项交接"} if name == "changed-retry" else {"client_token": secrets.token_hex(16)}
            )
            response = self.send(body=edited)
            code = "IDEMPOTENCY_CONFLICT" if name == "changed-retry" else "RUN_BUSY"
            require(
                response.status_code == 409 and response.json()["error"]["code"] == code, "conflicting turn accepted"
            )
        elif name == "next-turn":
            self.body = self.turn_body(0)
            self.select(self.ok(self.send())["id"])
        elif name == "archive-busy":
            response = self.client.post(BASE + "conversations/" + self.cid + "/archive")
            require(
                response.status_code == 409 and response.json()["error"]["code"] == "RUN_BUSY", "active turn archived"
            )

    def worker(self, name: str) -> None:
        if name == "work":
            self.work()
        elif name == "plan-two":
            plan = Plan(steps=[ToolRequest(**self.request(i)) for i in range(2)])
            with patch("backend.assistant.runtime.plan", AsyncMock(return_value=(plan, "mock", None))):
                self.work()
        elif name == "interrupt-after-commit":
            actual = orchestrator.advance

            class Interrupted(Exception):
                pass

            def interrupted(*args: object) -> bool:
                actual(*args)
                raise Interrupted()

            try:
                with (
                    use_context(self.site.fixture.identity(self.client)),
                    patch.object(orchestrator, "advance", interrupted),
                ):
                    asyncio.run(orchestrator.run(self.rid))
            except Interrupted:
                pass
            else:
                require(False, "committed read checkpoint was not reached")
            require(len(self.view()["receipts"]) == 1, "interruption occurred before the committed receipt")
        elif name == "new-worker":
            process = subprocess.run(
                [
                    sys.executable,
                    "-c",
                    "import asyncio; from backend import jobs; "
                    "raise SystemExit(0 if asyncio.run(jobs.run_one(agent_only=True)) else 2)",
                ],
                cwd=ROOT,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=60,
            )
            require(process.returncode == 0, "new worker process did not recover the turn")

    def conversation(self, name: str) -> None:
        if name == "reopen":
            old = self.view()
            self.client = self.session()
            require(self.view() == old, "another signed session did not recover the original turn")
        elif name == "requery":
            (receipt,) = self.view()["receipts"]
            fresh = self.site.invoke(
                self.persona, "object.requery", {"conversation_id": self.cid, "receipt_id": receipt["id"]}
            )
            require(fresh["changed"] is False, "receipt did not reproduce")
        elif name == "end-session":
            require(self.client.post("/api/auth/logout").status_code == 200, "sign-out failed")
            self.client = self.session()
        elif name in ("event-tail", "event-terminal", "event-two-cursors"):
            whole = self.events()
            require(len(whole) >= 3 and whole == sorted(set(whole)), "incomplete or duplicated event stream")
            offset = whole[-1] if name == "event-terminal" else whole[1]
            query = offset if name == "event-two-cursors" else 0
            header = whole[0] if name == "event-two-cursors" else offset
            tail = self.events(params={"after": query}, headers={"Last-Event-ID": str(header)})
            require(tail == [seq for seq in whole if seq > offset], "cursor repeated or lost an event")

    def decision(self, name: str) -> None:
        if name == "cancel":
            self.ok(self.client.post(BASE + "cancel", json={"conversation_id": self.cid, "run_id": self.rid}))
        elif name in ("confirm", "reject"):
            require(self.ok(self.post_action(name))["run_id"] == self.rid, "decision lost its turn")
        elif name in ("late-reject", "expired-confirm", "stale-confirm"):
            choice = "reject" if name == "late-reject" else "confirm"
            response = self.post_action(choice)
            code = "ACTION_EXPIRED" if name == "expired-confirm" else "VERSION_CONFLICT"
            require(
                response.status_code in {409, 410} and response.json()["error"]["code"] == code,
                "outdated decision was not refused with its business reason",
            )
        elif name == "due":
            self.age_card()
        elif name == "sweep":
            from backend.infra import scheduler
            from backend.security import store

            with store.control_connection() as conn, conn.cursor() as cur:
                scheduler.tick()
                cur.execute(
                    "UPDATE job_schedule_state SET next_due_at=%s WHERE tenant_id=%s AND job_kind='retention_cleanup'",
                    ("2001-01-01T00:00:00+00:00", self.site.owner.tenant_id),
                )
            require(scheduler.tick() == 1 and asyncio.run(jobs.run_one()), "scheduled expiry did not execute")
        elif name == "parallel-renew":
            require(
                self.post_action("renew", client=self.site.clients["peer"]).status_code == 404,
                "another person could renew the original confirmation",
            )
            other = self.session()
            with ThreadPoolExecutor(2) as pool:
                pair = list(
                    pool.map(lambda actor: self.ok(self.post_action("renew", client=actor))["id"], (self.client, other))
                )
            require(pair[0] == pair[1] and pair[0] != self.rid, "renewal did not create one new turn")
            renewed = next(a for a in self.view()["actions"] if a["id"] == self.aid)
            require(renewed.get("renewed_run_id") == pair[0], "new turn missing from original history")
            self.select(pair[0])

    def source_and_membership(self, name: str) -> None:
        if name == "edit-original":
            response = self.client.patch(
                "/api/entities/" + self.material, json={"summary": "已补记交班时间", "reason": "校对移交说明"}
            )
            require(response.status_code == 200, "signed source revision failed")
        elif name == "leave":
            self.membership("member_remove")
            r = self.client.get(BASE + "conversations/" + self.cid)
            require(r.status_code in {403, 404}, "former member could reopen the scenario conversation")
            follow = self.send(body=self.turn_body(0))
            require(follow.status_code in {403, 404}, "former member could submit another turn")
        elif name == "scene-receipt":
            require(
                self.ok(self.client.get(BASE + "conversations/" + self.cid))["context"].get("scenario_id")
                == self.scene,
                "scenario context changed",
            )
            require(self.view()["receipts"][0]["capability"] == "scenario.guide", "guide receipt missing")

    def act(self, name: str) -> None:
        _OPERATIONS[name](self, name)
        self.observed.append(name)


_OPERATIONS = {
    **dict.fromkeys(
        ("submit", "retry", "parallel-submit", "changed-retry", "busy-turn", "next-turn", "archive-busy"),
        Trial.submission,
    ),
    **dict.fromkeys(("work", "plan-two", "interrupt-after-commit", "new-worker"), Trial.worker),
    **dict.fromkeys(
        ("reopen", "requery", "end-session", "event-tail", "event-terminal", "event-two-cursors"), Trial.conversation
    ),
    **dict.fromkeys(
        (
            "cancel",
            "confirm",
            "reject",
            "late-reject",
            "expired-confirm",
            "stale-confirm",
            "due",
            "sweep",
            "parallel-renew",
        ),
        Trial.decision,
    ),
    **dict.fromkeys(("edit-original", "leave", "scene-receipt"), Trial.source_and_membership),
}


def turn(site: Site, case: dict, result: dict) -> None:
    with ExitStack() as stack:
        trial = Trial(site, case, stack)
        before = site.business_state()
        for stage in case["stages"]:
            if isinstance(stage, str):
                trial.act(stage)
            else:
                trial.verify(stage)
        if case["stages"][-1] == "leave":
            result["scope_after_leave"] = "access_removed"
            require(trial.effect_count() == [0, 0], "unexpected scenario draft")
        else:
            result["observed"] = trial.verify(case["expect"])
        unchanged = site.business_state() == before
        result.update(
            operations=trial.observed,
            business_records_unchanged=unchanged,
            runtime_basis="signed_selected_steps",
            distinct_turns=len(trial.runs),
            distinct_confirmation_cards=len(trial.cards),
        )
        require(unchanged == case.get("unchanged", True), "unexpected persistent business change")
