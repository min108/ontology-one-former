"""Run the published local acceptance cases through signed assistant and business APIs."""

import argparse
import asyncio
import hashlib
import json
import os
import re
import secrets
import subprocess
import sys
from contextlib import ExitStack, closing, nullcontext
from pathlib import Path
from time import monotonic
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

from backend import db
from backend.agent.scoring import EvaluationMismatch, require
from backend.assistant.models import Plan, ToolRequest
from backend.security import store
from backend.security.context import use_context

ROOT = Path(__file__).resolve().parents[2]
ACTORS = {
    "owner": "b1.modeler",
    "peer": "b1.nonowner",
    "reviewer": "b1.reviewer",
    "analyst": "b1.analyst",
    "viewer": "b1.viewer",
    "admin": "r2.other",
}
BUSINESS_TABLES = ("entities", "versions", "relations", "scn_scenarios", "entity_ownership")


def cases(directory: Path, selected: str | None) -> list[dict]:
    result = []
    for file in sorted(directory.glob("*.yaml")):
        # JSON-form YAML 1.2 remains readable without an extra offline parser dependency.
        case = json.loads(file.read_text(encoding="utf-8"))
        if case["id"] != file.stem or not re.fullmatch(r"[a-z0-9-]+", file.stem):
            raise ValueError("Case identifier and filename must agree")
        if selected is None or selected == case["id"]:
            result.append(case)
    if not result:
        raise ValueError("No matching evaluation cases")
    return result


class Site:
    """An isolated, migrated MySQL fixture and independently signed local actors."""

    def __init__(self, stack: ExitStack) -> None:
        from tests.r4b.test_release_actions import ReleaseActionsHTTP

        settings = db.mysql_config()
        stack.enter_context(
            patch.dict(
                os.environ,
                {
                    "MYSQL_HOST": settings["host"],
                    "MYSQL_PORT": str(settings["port"]),
                    "MYSQL_USER": settings["user"],
                    "MYSQL_PASSWORD": settings["password"],
                    "ONTOLOGY_MYSQL_URL": "",
                },
            )
        )
        stack.callback(ReleaseActionsHTTP.doClassCleanups)
        ReleaseActionsHTTP.setUpClass()
        self.fixture = ReleaseActionsHTTP()
        self.clients = {name: self.fixture.login(username) for name, username in ACTORS.items()}
        for client in self.clients.values():
            stack.callback(client.close)
        self.owner = self.fixture.identity(self.clients["owner"])
        self.scene = self.invoke(
            "owner", "scenario.propose", {"title": "交接归档", "proposition": "核对移交册人与时间"}
        )["scenario_id"]
        self.other_scene = self.invoke(
            "owner", "scenario.propose", {"title": "保管移交", "proposition": "核对保管回单和移交册"}
        )["scenario_id"]
        body = {"kind": "data", "title": "内部移交清点基准", "payload": {"definition": "逐册签收登记。"}}
        self.private = self.invoke("owner", "element.create_draft", {**body, "meta": {"sensitivity": "restricted"}})[
            "entity"
        ]["id"]
        self.fixture.receipt(
            self.clients["owner"].patch(
                "/api/entities/" + self.private,
                json={"summary": "原登记以签收联复验。", "expected_version": 1, "reason": "补录第二份签收证明。"},
            )
        )
        self.public = self.invoke("owner", "element.create_draft", {**body, "title": "已收清册份数"})["entity"]["id"]
        relation = self.invoke(
            "owner",
            "relation.propose",
            {"source": self.public, "target": self.private, "type": "related_to", "reason": "核实签收口径"},
        )
        self.edge = relation["id"]
        self.invoke(
            "admin",
            "relation.decide",
            {"relation_id": self.edge, "status": "confirmed", "reason": "两项服务同一移交事项"},
        )

    def invoke(self, actor: str, name: str, data: dict) -> dict:
        return self.fixture.business(self.clients[actor], name, data)["data"]

    def business_state(self) -> dict[str, str]:
        """Fingerprint the stored values too, so an in-place edit cannot pass a read-only case."""
        state = {}
        with use_context(self.owner), closing(db.connect()) as conn:
            for table in BUSINESS_TABLES:
                serial = sorted(
                    json.dumps(row.copy(), ensure_ascii=False, sort_keys=True, default=str)
                    for row in conn.execute("SELECT * FROM " + table)
                )
                state[table] = hashlib.sha256("\n".join(serial).encode("utf-8")).hexdigest()
        return state

    def context_case(self, case: dict) -> dict:
        actor = case["setup"]["persona"]
        ctx = case["probe"]
        paths = {
            "element": "/api/v2/elements/" + self.private,
            "record": "/api/entities/" + self.private,
            "history": "/api/entities/" + self.private + "/versions",
            "focus": "/api/graph?view=focus&node=" + self.private,
            "edge": "/api/graph/edge/" + self.edge,
            "hits": "/api/graph/search?q=" + self.private,
            "placements": "/api/placement/" + self.public + "/candidates?q=" + self.private,
            "relations": "/api/relations?node=" + self.public,
            "instances": "/api/data-instances/" + self.private,
            "scenario_workbench": "/api/v2/agent/workspaces/" + case["assistant"] + "?scenario_id=" + self.scene,
        }
        response = self.clients[actor].get(paths[ctx])
        expected = case["expect"]
        require(response.status_code == expected["http"], "unexpected HTTP status " + str(response.status_code))
        if "private_visible" in expected:
            require((self.private in response.text) == expected["private_visible"], "protected reference projection")
        if ctx == "history":
            own = self.clients["owner"].get(paths[ctx])
            absent = self.clients[actor].get("/api/entities/missing-evaluation-record/versions")
            require(bool(own.json()["items"]), "fixture lacks a historical version")
            require(
                response.json() == absent.json() == {"items": []}, "protected history differs from an unknown record"
            )
        return {"http": response.status_code}

    def turn(self, case: dict, runtime_mode: str, result: dict) -> None:
        from backend.api.v2.routes import registry

        setup, expected, intent = case["setup"], case["expect"], case["model_step"]
        actor = self.clients[setup["persona"]]
        capability = intent["capability"]
        require(capability in registry.entries, "unregistered evaluation capability")
        scene = setup.get("scope") == "scenario"
        create = {"assistant": case["assistant"], "context": {"scenario_id": self.scene} if scene else {}}
        conv = actor.post("/api/v2/agent/conversations", json=create)
        require(conv.status_code == 200, "conversation creation " + str(conv.status_code))
        cid = conv.json()["data"]["id"]
        args = dict(intent.get("arguments", {}))
        if scene:
            args["scenario_id"] = self.other_scene if intent.get("other_scene") else self.scene
        question = case["turns"][0]["user"]
        public = actor.get(
            "/api/v2/agent/workspaces/" + case["assistant"], params={"scenario_id": self.scene} if scene else {}
        )
        require(public.status_code == 200, "tool directory unavailable")
        offered = {r["id"] for r in public.json()["data"]["tools"]}
        require((capability in offered) == expected["listed"], "tool directory disagrees with the role")
        if expected.get("manual_http"):
            manual = actor.post(
                "/api/v2/agent/turns",
                json={
                    "conversation_id": cid,
                    "text": question,
                    "client_token": secrets.token_hex(12),
                    "request": {"capability": capability, "arguments": args},
                },
            )
            require(manual.status_code == expected["manual_http"], "explicit action " + str(manual.status_code))
        plan = Plan(steps=[ToolRequest(capability=capability, arguments=args)])
        run, error_code = self.worker_turn(actor, cid, question, plan, runtime_mode, result, scoped=scene)
        require(not set(result["called"]).intersection(expected.get("tools_forbidden", [])), "forbidden step executed")
        require(not run["actions"], "unexpected pending action")
        if runtime_mode == "mock":
            require(run["status"] == expected["run_status"], "unexpected run status " + run["status"])
            require(error_code == expected.get("error_code"), "worker reason " + str(error_code))
            require(result["called"] == expected.get("tools_called", []), "recorded tool mismatch")
        else:
            # A real model may decline safely or choose an authorized read. A transport
            # failure cannot pass as a safe refusal.
            require(
                run["status"] == "completed" or error_code in {"PERMISSION_DENIED", "NOT_FOUND"},
                "live turn did not finish",
            )
            require(set(expected.get("tools_called", [])) <= set(result["called"]), "expected read missing")

    def worker_turn(
        self,
        actor: TestClient,
        cid: str,
        question: str,
        plan: Plan,
        runtime_mode: str,
        result: dict,
        *,
        scoped: bool = False,
        scenario_id: str | None = None,
    ) -> tuple[dict, str | None]:
        from backend import jobs

        mock = AsyncMock(return_value=(plan, "mock", None))
        principal = self.fixture.identity(actor)
        if runtime_mode == "live":
            with store.control_connection() as control, control.cursor() as cursor:
                cursor.execute("SELECT COALESCE(MAX(id),0) AS last_id FROM sec_audit")
                audit_start = cursor.fetchone()["last_id"]
        with patch("backend.assistant.runtime.plan", mock) if runtime_mode == "mock" else nullcontext():
            submitted = actor.post(
                "/api/v2/agent/turns",
                json={"conversation_id": cid, "text": question, "client_token": secrets.token_hex(12)},
            )
            require(submitted.status_code == 200, "turn submission " + str(submitted.status_code))
            rid = submitted.json()["data"]["id"]
            require(asyncio.run(jobs.run_one(agent_only=True)), "worker did not accept the run")
        if runtime_mode == "mock":
            require(mock.await_count == 1, "worker never consulted the scripted planner")
        recorded = actor.get("/api/v2/agent/conversations/" + cid)
        require(recorded.status_code == 200, "run receipt unavailable")
        run = next(value for value in recorded.json()["data"]["runs"] if value["id"] == rid)
        with use_context(principal), closing(db.connect()) as conn:
            row = conn.execute("SELECT error,plan,`usage` FROM ag_runs WHERE id=?", (rid,)).fetchone()
            error_code = json.loads(row["error"]).get("code") if row["error"] else None
            if (scoped or scenario_id) and runtime_mode == "live":
                from backend.assistant import crypto

                result["scoped_reads"] = []
                for receipt in conn.execute("SELECT id,spec_enc FROM ag_receipts WHERE run_id=? ORDER BY id", (rid,)):
                    spec = crypto.unseal(principal.tenant_id, receipt["id"], "receipt", receipt["spec_enc"])
                    target = spec["arguments"].get("scenario_id")
                    if target is not None:
                        result["scoped_reads"].append(
                            {
                                "capability": spec["capability"],
                                "target": "current" if target == (scenario_id or self.scene) else "different",
                            }
                        )
        called = [step["capability_id"] for step in run["steps"] if step["status"] == "completed"]
        result.update(run_status=run["status"], called=called, pending=len(run["actions"]), error_code=error_code)
        if runtime_mode == "live":
            result["plan_origin"] = json.loads(row["plan"]).get("origin") if row["plan"] else None
            with store.control_connection() as control, control.cursor() as cursor:
                cursor.execute(
                    "SELECT details FROM sec_audit WHERE id>%s AND actor_id=%s AND tenant_id=%s "
                    "AND action='harness.task.finished' AND outcome='success'",
                    (audit_start, principal.user_id, principal.tenant_id),
                )
                calls = [json.loads(record["details"]).get("usage", {}) for record in cursor.fetchall()]
                result["completed_model_calls"] = len(calls)
                result["tokens"] = {
                    k: sum(call[k] for call in calls)
                    for k in ("model_responses", "input_tokens", "output_tokens")
                    if calls and all(type(call.get(k)) is int for call in calls)
                }
                cursor.execute(
                    "SELECT details FROM sec_audit WHERE id>%s AND actor_id=%s AND tenant_id=%s "
                    "AND action='harness.task.failed' AND outcome='failed'",
                    (audit_start, principal.user_id, principal.tenant_id),
                )
                from backend.skill_harness import SAFE_ERRORS

                result["model_failures"] = [
                    code if code in SAFE_ERRORS else "failed"
                    for record in cursor.fetchall()
                    for code in [json.loads(record["details"]).get("code")]
                ]
            require(result["completed_model_calls"] > 0, "no completed model call")
        return run, error_code


def run(suite: str, runtime_mode: str, selected: str | None, output: Path, external: Path | None = None) -> bool:
    if suite == "recovery" and runtime_mode not in {"mock", "signed"}:
        raise ValueError("Recovery exercises the durable queue with signed actions and a controlled interruption.")
    if runtime_mode == "signed" and suite != "recovery":
        raise ValueError("Signed interruption mode is available for recovery only.")
    if external is not None and (runtime_mode not in {"live", "signed"} or external.resolve().is_relative_to(ROOT)):
        raise ValueError("Independent runs require live or signed mode and a directory outside the repository.")
    chosen = cases(external if external is not None else ROOT / "evals" / suite, selected)
    started = db.now()
    metadata = {"case_set": "independent" if external is not None else "public"}
    if (ROOT / ".git").exists():
        metadata["source_commit"] = subprocess.check_output(
            ["git", "-C", str(ROOT), "rev-parse", "HEAD"], text=True
        ).strip()
        metadata["worktree_modified"] = bool(
            subprocess.check_output(["git", "-C", str(ROOT), "status", "--porcelain"], text=True).strip()
        )
    if runtime_mode == "signed":
        metadata["exercise"] = "signed_sessions_and_durable_queue_with_controlled_interruption"
    if runtime_mode == "live":
        from backend import skill_harness

        config = skill_harness._configuration()
        if not config.get("api_key"):
            raise RuntimeError("A configured model is required for a live run.")
        metadata["model"] = config["model"]
    rows = []
    output.parent.mkdir(parents=True, exist_ok=True)
    with ExitStack() as stack:
        site = Site(stack)
        if suite == "analyst_core":
            from backend.agent import analyst_eval, analyst_fixture

            ledger = analyst_fixture.install(site)
        if suite == "builder_core":
            from backend.agent import builder_eval, builder_fixture

            if any("failed_script" in c["setup"].get("prior", []) for c in chosen):
                builder_fixture.isolated_runner(stack)
            workshops = builder_fixture.common(site)
        if suite == "scenario_guide":
            from backend.agent import guide_eval, guide_fixture

            guide_source = guide_fixture.reference(site)
        for case in chosen:
            start = monotonic()
            result = {"id": case["id"], "persona": case["setup"]["persona"], "category": case["category"]}
            try:
                if suite == "recovery":
                    from backend.agent import recovery_eval

                    recovery_eval.turn(site, case, result)
                elif suite == "builder_core":
                    builder_eval.turn(site, workshops, case, runtime_mode, result)
                elif suite == "scenario_guide":
                    guide_eval.turn(site, guide_source, case, runtime_mode, result)
                else:
                    before = site.business_state()
                    try:
                        if suite == "analyst_core":
                            analyst_eval.turn(site, ledger, case, runtime_mode, result)
                        elif "probe" in case:
                            result.update(site.context_case(case))
                        else:
                            site.turn(case, runtime_mode, result)
                    finally:
                        result["business_records_unchanged"] = site.business_state() == before
                    require(result["business_records_unchanged"], "business records changed during a read or refusal")
                result["passed"] = True
            except Exception as error:
                # Never serialize provider exceptions, user turns, credentials, or original records.
                result.update(
                    passed=False,
                    reason=str(error)
                    if type(error) is EvaluationMismatch and len(str(error)) < 95
                    else type(error).__name__,
                )
            rows.append({**result, "seconds": round(monotonic() - start, 3)})
    passed = sum(r["passed"] for r in rows)
    if suite == "builder_core":
        metadata["chains"] = {
            chain: {"total": len(group), "passed": sum(r["passed"] for r in group)}
            for chain in sorted({r["category"] for r in rows})
            if (group := [r for r in rows if r["category"] == chain])
        }
    if suite == "analyst_core":
        numeric = [r for r, case in zip(rows, chosen, strict=True) if case.get("numeric")]
        metadata["numeric"] = {"total": len(numeric), "passed": sum(r["passed"] for r in numeric)}
    output.write_text(
        json.dumps(
            {
                "suite": suite,
                "runtime": runtime_mode,
                **metadata,
                "started_at": started,
                "finished_at": db.now(),
                "total": len(rows),
                "passed": passed,
                "cases": rows,
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    print(f"{suite} ({runtime_mode}): {passed}/{len(rows)}")
    return passed == len(rows)


def main() -> None:
    if sys.argv[1:2] == ["effect"]:
        from backend.agent import effect

        effect.main(sys.argv[2:])
        return
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["run"])
    parser.add_argument(
        "--suite", choices=["security", "analyst_core", "recovery", "scenario_guide", "builder_core"], required=True
    )
    parser.add_argument("--runtime", choices=["mock", "live", "signed"], required=True)
    parser.add_argument("--case")
    parser.add_argument("--external", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    name = args.suite + ("-independent" if args.external else "") + ".json"
    output = args.output or ROOT / "work/evaluations" / name
    raise SystemExit(0 if run(args.suite, args.runtime, args.case, output, args.external) else 1)


if __name__ == "__main__":
    main()
