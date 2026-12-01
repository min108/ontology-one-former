"""Grade signed analytical answers against independently specified figures and source receipts."""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
from typing import TYPE_CHECKING

from backend.agent.scoring import require
from backend.assistant.models import Plan, ToolRequest

if TYPE_CHECKING:
    from backend.agent.evals import Site


def matches(value: object, expected: object, places: int | None = None) -> bool:
    if value is None or isinstance(value, bool):
        return value is expected
    try:
        actual, target = Decimal(str(value)), Decimal(str(expected))
    except (ValueError, InvalidOperation):
        return value == expected
    if not actual.is_finite() or not target.is_finite():
        return False
    if places is not None:
        step = Decimal(1).scaleb(-places)
        actual, target = actual.quantize(step), target.quantize(step)
    return actual == target


def turn(site: Site, ids: dict, case: dict, runtime_mode: str, result: dict) -> None:
    actor = site.clients[case["setup"]["persona"]]
    selected = case["setup"].get("record")
    ctx = {"entity_id": ids[selected]} if selected else {}
    question = case["turns"][0]["user"]
    chat = site.fixture.receipt(
        actor.post("/api/v2/agent/conversations", json={"assistant": "analyst", "context": ctx})
    )
    cid = chat["data"]["id"]
    operation = case["model_step"]
    request = ToolRequest(capability=operation["capability"], arguments=operation["arguments"])
    run, error = site.worker_turn(actor, cid, question, Plan(steps=[request]), runtime_mode, result)
    require(run["status"] == "completed" and not error, "analytical run did not complete")
    require(not run["actions"], "unexpected confirmation for a read")
    expected = case["expect"]
    require(set(expected["tools_called"]) <= set(result["called"]), "required business query missing")
    allowed = {
        "semantic.search",
        "semantic.resolve",
        "semantic.describe",
        "semantic.schema",
        "evidence.trace",
        "object.query",
        "object.aggregate",
        "rule.evaluate",
        "metric.evaluate",
        "analysis.open",
        "analysis.inspect",
    } | set(expected["tools_called"])
    require(set(result["called"]) <= allowed, "unrelated business action executed")
    answer = run["answer"]
    require(bool(answer["conclusion"] and answer["limitations"] and answer["sources"]), "answer lacks its basis")
    receipts = {r["id"]: r for r in run["receipts"] if r.get("status") != "unavailable"}
    require(all(r["receipt_id"] in receipts and r["as_of"] for r in answer["sources"]), "unavailable citation")
    eligible = {
        key
        for key, receipt in receipts.items()
        if receipt["capability"] in expected["tools_called"]
        and (
            not expected.get("binding")
            or any(
                ref["kind"] == "binding" and ref["id"] == ids["binding"] and ref["version"] and ref["source_version"]
                for ref in receipt["sources"]
            )
        )
    }
    require(bool(eligible), "source signature or approved binding missing")
    facts = [f for f in answer["facts"] if f.get("receipt_id") in eligible]
    remaining = list(facts)
    for item in expected["facts"]:
        matched = next(
            (
                index
                for index, fact in enumerate(remaining)
                if all(text in fact["label"] for text in item.get("labels", []))
                and matches(fact["value"], item["value"], item.get("places"))
                and (not item.get("unit") or fact.get("unit") == item["unit"])
            ),
            None,
        )
        require(matched is not None, "business answer differs from the published reference")
        remaining.pop(matched)
    if expected.get("all_facts", True):
        require(not remaining, "answer includes further unsupported findings")
    positions = expected.get("source_rows")
    if positions is not None:
        observed = [r["source_row"] for r in answer["row_locations"] if r["receipt_id"] in eligible]
        require(observed == positions, "original ledger row links do not match")
    for ref in eligible:
        check = site.invoke(case["setup"]["persona"], "object.requery", {"conversation_id": cid, "receipt_id": ref})
        require(
            check["changed"] is False and check["receipt_id"] == ref, "receipt did not reproduce the original result"
        )
    result.update(verified_facts=len(expected["facts"]), reproduced_receipts=len(eligible))
