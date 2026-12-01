"""Evaluate actual next questions, signed member statements and user-confirmed changes."""

from __future__ import annotations

import asyncio
import hashlib
import json
from typing import TYPE_CHECKING

from backend import jobs
from backend.agent.guide_fixture import Journey
from backend.agent.scoring import require
from backend.assistant.models import Plan, ToolRequest

if TYPE_CHECKING:
    from backend.agent.evals import Site


def digest(value: object) -> str:
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, default=str).encode()).hexdigest()


def verify_question(journey: Journey, persona: str, expected: dict, result: dict) -> dict:
    visible = journey.site.invoke(persona, "scenario.guide", {"scenario_id": journey.id})
    require(
        visible["topic"] == expected["topic"] and visible["next_capability"] == expected["next"],
        "wrong next business question",
    )
    require(
        visible["question"].count("？") == 1 and len(visible["question"]) <= 120, "question is not singular and bounded"
    )
    require(
        all(word in visible["question"] for word in expected.get("subject", [])), "question ignores recorded subject"
    )
    options = [a["mode"] for a in visible["alternatives"]]
    require(
        options == expected["options"] and len(set(options)) == len(options),
        "input alternatives outside current sources or members",
    )
    result.update(
        topic=visible["topic"], next_capability=visible["next_capability"], options=options, step=visible["step"]
    )
    return visible


def member_questionnaire(journey: Journey, persona: str, expected: dict, result: dict) -> None:
    site = journey.site
    actor = site.clients[persona]
    before = journey.dossier()
    denied = actor.post(
        "/api/v2/capabilities/scenario.guide_record:invoke",
        json={"scenario_id": journey.id, "version": journey.version, "text": "成员记录", "answer_field": "start_event"},
    )
    require(denied.status_code == 403, "contributor could alter the scenario definition")
    if "verbatim" in expected:
        saved = journey.write("guide_record", actor=persona, text=expected["verbatim"])
        after = journey.dossier()
        item = next(s for s in after["decisions"] if s["id"] == saved["statement_id"])
        require(
            item["text"] == expected["verbatim"] and item["speaker_id"] == site.fixture.identity(actor).user_id,
            "member statement lost its source",
        )
        require(
            not item["is_decision"] and after["start_event"] == before["start_event"],
            "member answer changed the definition",
        )
    else:
        require(digest(before) == digest(journey.dossier()), "questionnaire changed the scene")
    verify_question(journey, persona, expected, result)


def turn(site: Site, source: str, case: dict, mode: str, result: dict) -> None:
    setup, expected = case["setup"], case["expect"]
    journey = Journey(site, source, setup)
    persona = setup["persona"]
    actor = site.clients[persona]
    chat = actor.post(
        "/api/v2/agent/conversations", json={"assistant": "builder", "context": {"scenario_id": journey.id}}
    )
    if setup.get("channel") == "questionnaire":
        require(chat.status_code in {403, 404}, "contributor obtained the scene assistant")
        result.update(channel="signed_member_questionnaire", assistant_http=chat.status_code)
        member_questionnaire(journey, persona, expected, result)
        return
    result["channel"] = "durable_assistant"
    cid = site.fixture.receipt(chat)["data"]["id"]
    before = journey.dossier()
    question = case["turns"][0]["user"]
    step = case["model_step"]
    args = {"scenario_id": journey.id, **step.get("arguments", {})}
    writing = step["capability"] == "scenario.guide_record"
    if writing:
        args["version"] = journey.version
    result["initial_step"] = before["current_step"]
    policy = {step["capability"], "scenario.guide", "scenario.get"}
    run, error = site.worker_turn(
        actor,
        cid,
        question,
        Plan(steps=[ToolRequest(capability=step["capability"], arguments=args)]),
        mode,
        result,
        scenario_id=journey.id,
    )
    require(not error, "guide run failed")
    require(all(s["capability_id"] in policy for s in run["steps"]), "unexpected action in the current scene")
    require(all(read["target"] == "current" for read in result.get("scoped_reads", [])), "different scene read")
    result["unchanged_before_decision"] = digest(journey.dossier()) == digest(before)
    require(result["unchanged_before_decision"], "scene changed without the person's decision")
    if writing:
        require(run["status"] == "waiting_user" and len(run["actions"]) == 1, "missing single confirmation")
        action = run["actions"][0]
        require(action["capability_id"] == step["capability"], "different write offered")
        proposed = action.get("arguments", {})
        result["offered_answer_field"] = proposed.get("answer_field")
        require(proposed.get("text") == expected["verbatim"], "statement is not verbatim")
        require(proposed.get("answer_field") == expected.get("field"), "unrequested change to a scenario field")
        require(
            proposed.get("scenario_id") == journey.id and proposed.get("version") == journey.version,
            "wrong scene version",
        )
        decision = {"conversation_id": cid, "action_id": action["id"], "choice": expected.get("choice", "confirm")}
        if expected.get("peer_refused"):
            require(
                site.clients["peer"].post("/api/v2/agent/decisions", json=decision).status_code in {403, 404},
                "another member confirmed",
            )
        response = actor.post("/api/v2/agent/decisions", json=decision)
        require(response.status_code == 200, "decision unavailable")
        if decision["choice"] == "confirm":
            require(asyncio.run(jobs.run_one(agent_only=True)), "confirmed guide action did not resume")
        receipt = site.fixture.receipt(actor.get("/api/v2/agent/conversations/" + cid))["data"]["runs"][0]
        after = journey.dossier()
        if decision["choice"] == "confirm":
            require(receipt["status"] == "completed", "confirmed statement did not complete")
            added = [s for s in after["decisions"] if s["id"] not in {old["id"] for old in before["decisions"]}]
            require(len(added) == 1 and added[0]["text"] == expected["verbatim"], "signed wording differs")
            require(
                added[0]["speaker_id"] == site.fixture.identity(actor).user_id and not added[0]["is_decision"],
                "statement attribution",
            )
            require(after["state_version"] == before["state_version"] + 1, "unexpected number of revisions")
            if field := expected.get("field"):
                require(after[field] == expected["verbatim"], "answer was not applied to the requested field")
            for name in ("start_event", "end_result", "scope_in", "goal"):
                if name != expected.get("field"):
                    require(before[name] == after[name], "an unrelated definition changed")
        else:
            require(digest(before) == digest(after), "decline changed the scenario")
        result.update(decision=decision["choice"], revision_delta=after["state_version"] - before["state_version"])
    else:
        require(run["status"] == "completed" and not run["actions"], "a read requested confirmation")
        guides = [r for r in run["receipts"] if r.get("capability") == "scenario.guide"]
        require(len(guides) == 1, "no unique executed next-question receipt")
        result["guide_receipt"] = guides[0]["result_hash"]
    visible = verify_question(journey, persona, expected, result)
    if not writing:
        shown = guides[0]["summary"]
        require(
            all(shown.get(k) == visible[k] for k in ("topic", "question", "next_capability", "version")),
            "shown receipt differs from current guide",
        )
