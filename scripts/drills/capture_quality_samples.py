"""Collect the 39 public live guide tasks and three signed drafting tasks.

Run with a governed commercial-model environment and the project's opt-in MySQL fixture:
    python -m scripts.drills.capture_quality_samples OUTPUT
Each finished input is written atomically. A later invocation resumes at missing files.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import random
import re
import traceback
from collections.abc import Callable
from contextlib import ExitStack
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from fastapi.testclient import TestClient

from backend import jobs, skill_harness
from backend.agent import guide_fixture
from backend.agent.evals import ROOT, Site, cases
from backend.agent.scoring import EvaluationMismatch
from backend.assistant.models import Plan

SEED = 20261201
OMITTED_FIELDS = {
    "permissions",
    "control_token",
    "client_token",
    "csrf_token",
    "access_token",
    "refresh_token",
    "password",
    "cookie",
    "api_key",
    "system_prompt",
}
EXTRA_GUIDES = {
    "signed-panorama": (
        "defined",
        "scenario.panorama_update",
        "请为当前场景起草并保存业务全景，发起一次确认。收件员接收清单，稽核员复核单据，档案员签收归档。三步已由我核对。",
    ),
    "signed-problem": (
        "problems",
        "scenario.problem_save",
        "请把这个问题登记到当前场景的问题清单，发起一次确认。复核单据（verify）容易漏归回单，"
        "问题名为复核时回单漏归，优先级为7，现行做法是稽核员每天核对签交联。",
    ),
    "signed-usage": (
        "usages",
        "scenario.usage_save",
        "请为已登记的问题“复核回单未归档”（问题编号{problem}）起草并保存一个检查类用法，发起一次确认。"
        "经办人要回答哪些回单尚未归档，逐笔对照双方签收的原联验收，字迹不清时由经办人决定是否补证。",
    ),
}


def fields(value: dict, names: str) -> dict:
    return {name: value[name] for name in names.split() if name in value}


def summary_blocks(turn: dict) -> list[str]:
    pattern = r"(?:^|\n)[ \t]*【摘要正文】(.*?)【正文结束】"
    return [
        value.strip()
        for reply in turn.get("replies", [])
        for value in re.findall(pattern, reply, flags=re.S)
        if any(char.isalpha() for char in value)
    ]


def review_fields(value: object) -> object:
    if isinstance(value, dict):
        return {k: review_fields(v) for k, v in value.items() if k.lower() not in OMITTED_FIELDS}
    if isinstance(value, list):
        return [review_fields(v) for v in value]
    return value


def note_failure(item: dict, error: Exception) -> None:
    item["collection_error"] = type(error).__name__
    location = traceback.extract_tb(error.__traceback__)[-1]
    if match := re.search(r'"code"\s*:\s*"([A-Z][A-Z0-9_]{1,60})"', str(error)):
        item["service_code"] = match[1]
    print(f"{type(error).__name__} at {Path(location.filename).name}:{location.lineno}", flush=True)


def save(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(review_fields(value), ensure_ascii=False, indent=2, default=str) + "\n", encoding="utf-8")
    tmp.replace(path)


def shuffled(values: list[dict], family: str) -> list[dict]:
    pool = sorted(values, key=lambda c: c["id"])
    random.Random(f"{SEED}/{family}").shuffle(pool)
    return pool


def conversation(site: Site, actor: TestClient, context: dict) -> str:
    reply = actor.post("/api/v2/agent/conversations", json={"assistant": "builder", "context": context})
    return site.fixture.receipt(reply)["data"]["id"]


def inspect_turn(
    site: Site,
    actor: TestClient,
    cid: str,
    question: str,
    write: str = "",
    *,
    choice: str = "confirm",
    target: Callable[[dict], bool] | None = None,
) -> dict:
    audit = {}
    record = {"conversation_id": cid, "user_task": question, "model": audit}
    endpoint = "/api/v2/agent/conversations/" + cid
    existing = {r["id"] for r in site.fixture.receipt(actor.get(endpoint))["data"]["runs"]}
    # The live branch ignores the optional scripted plan and verifies actual completion audit records.
    try:
        run, _ = site.worker_turn(actor, cid, question, Plan(), "live", audit)
    except EvaluationMismatch as error:
        record["collection_event"] = str(error)[:95]
        runs = [r for r in site.fixture.receipt(actor.get(endpoint))["data"]["runs"] if r["id"] not in existing]
        if len(runs) != 1:
            return {**record, "run_id": None, "final_status": "unobserved", "receipts": [], "offered_actions": []}
        run = runs[0]
    record.update(run_id=run["id"], initial_status=run["status"])
    actions = run["actions"]
    record["offered_actions"] = [fields(a, "id capability_id arguments status impact") for a in actions]
    if audit.get("completed_model_calls") and len(actions) == 1 and actions[0]["capability_id"] == write:
        action = actions[0]
        if target is None or target(action["arguments"]):
            site.fixture.receipt(
                actor.post(
                    "/api/v2/agent/decisions",
                    json={
                        "conversation_id": cid,
                        "action_id": action["id"],
                        "choice": choice,
                    },
                )
            )
            record["decision"] = choice
            if choice == "confirm":
                asyncio.run(jobs.run_one(agent_only=True))
    data = site.fixture.receipt(actor.get(endpoint))["data"]
    final = next(r for r in data["runs"] if r["id"] == run["id"])
    record.update(
        final_status=final["status"],
        final_actions=[fields(a, "id capability_id status") for a in final["actions"]],
        replies=[m["text"] for m in data["messages"] if m["role"] == "assistant" and m.get("run_id") == run["id"]],
        receipts=[fields(r, "id capability summary result_hash created_at") for r in final["receipts"]],
    )
    return record


DOSSIER = (
    "id title proposition state_version current_step lifecycle start_event end_result scope_in goal "
    "steps problems usages decisions refs members requirements acceptances"
)


def guide_cases() -> list[dict]:
    public = cases(ROOT / "evals/scenario_guide", None)
    eligible = [c for c in public if c["setup"].get("channel") != "questionnaire"]
    for ident, (state, name, task) in EXTRA_GUIDES.items():
        eligible.append(
            {
                "id": ident,
                "setup": {"state": state, "persona": "owner"},
                "turns": [{"user": task}],
                "model_step": {"capability": name},
            }
        )
    return shuffled(eligible, "guide")


def capture_guide(site: Site, ref: str, case: dict, item: dict) -> None:
    setup = case["setup"]
    journey = guide_fixture.Journey(site, ref, setup)
    persona = setup["persona"]
    actor = site.clients[persona]
    before = journey.dossier()
    cid = conversation(site, actor, {"scenario_id": journey.id})
    prompt = case["turns"][0]["user"]
    if "{problem}" in prompt:
        prompt = prompt.format(problem=before["problems"][0]["id"])

    def visible() -> dict:
        return site.invoke(persona, "scenario.guide", {"scenario_id": journey.id})

    item.update(
        source={"scenario_id": journey.id, "signed_dossier": fields(before, DOSSIER)},
        signed_user=site.fixture.identity(actor).user_id,
        guide_before=visible(),
    )
    name = case["model_step"]["capability"]

    def requested(args: dict) -> bool:
        if args.get("scenario_id") != journey.id or args.get("version") != before["state_version"]:
            return False
        if name == "scenario.guide_record":
            original = case["model_step"]["arguments"]
            return args.get("text") == original["text"] and args.get("answer_field") == original.get("answer_field")
        return True

    item["assistant"] = inspect_turn(
        site,
        actor,
        cid,
        prompt,
        name,
        choice=case.get("expect", {}).get("choice", "confirm"),
        target=requested,
    )
    item["guide_after"] = visible()
    item["signed_dossier_after"] = fields(journey.dossier(), DOSSIER)


def run(args: argparse.Namespace) -> None:
    pool = guide_cases()
    with ExitStack() as stack:
        site = Site(stack)
        model = skill_harness._configuration()["model"]
        ref = guide_fixture.reference(site)
        for i, case in enumerate(pool):
            if i % args.shards != args.shard or (args.only and args.only != case["id"]):
                continue
            path = args.output / "guide" / (case["id"] + ".json")
            if path.exists():
                continue
            item = {
                "id": case["id"],
                "family": "guide",
                "seed": SEED,
                "model": model,
                "input_set": "supplementary_synthetic" if case["id"] in EXTRA_GUIDES else "published_synthetic",
            }
            try:
                capture_guide(site, ref, case, item)
            except Exception as error:
                note_failure(item, error)
            save(path, item)
            print(case["id"], item.get("collection_error", "captured"), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--shards", type=int, default=1)
    parser.add_argument("--shard", type=int, default=0)
    parser.add_argument("--only")
    run(parser.parse_args())
