"""Score confirmed construction actions against source records, test proofs and actual review states."""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
from contextlib import closing
from typing import TYPE_CHECKING

from backend import db, jobs
from backend.agent.builder_fixture import Workshop
from backend.agent.scoring import require
from backend.assistant import crypto
from backend.assistant.models import Plan, ToolRequest
from backend.capabilities.registry import registry
from backend.security.context import use_context

if TYPE_CHECKING:
    from backend.agent.evals import Site

TABLES = {
    "regulation": ("entities", "changesets", "changeset_items", "recipe_runs"),
    "mapping": ("entities", "ont_bindings", "mappings", "recipe_runs"),
    "interview": ("entities", "changesets", "changeset_items"),
    "skill": ("entities", "skill_documents", "skill_checks", "skill_revisions"),
    "object": ("entities", "versions", "relations", "entity_meta"),
}
FIELDS = re.compile(r"\{([a-z_]+)\}")


def resolve(value: object, variables: dict) -> object:
    if isinstance(value, dict):
        return {key: resolve(child, variables) for key, child in value.items()}
    if isinstance(value, list):
        return [resolve(child, variables) for child in value]
    if isinstance(value, str):
        if match := FIELDS.fullmatch(value):
            return variables[match[1]]
        return FIELDS.sub(lambda p: str(variables[p[1]]), value)
    return value


def fingerprint(shop: Workshop) -> str:
    result = hashlib.sha256()
    with use_context(shop.site.owner), closing(db.connect()) as conn:
        for table in TABLES[shop.chain]:
            rows = conn.execute("SELECT * FROM " + table).fetchall()
            result.update(table.encode())
            for row in sorted(json.dumps(dict(r), sort_keys=True, default=str, ensure_ascii=False) for r in rows):
                result.update(hashlib.sha256(row.encode()).digest())
    return result.hexdigest()


def facts(shop: Workshop, name: str, spec: dict, args: dict) -> dict:
    v = shop.values
    summary = spec["summary"]
    if name == "recipe.start" and args.get("recipe", "A") == "A":
        shop.await_material(summary["id"])
        return {"waypoint": "anchored_proposal"}
    if name in {"changeset.get", "changeset.decide_items", "interview.finish"} or (
        name == "recipe.start" and args.get("recipe") == "C"
    ):
        current = shop.proposal(args.get("changeset_id") or summary["changeset_id"])
        row = next(i for i in current["items"] if i["id"] == v["item"])
        refs = row["evidence"]
        require(
            any(
                ref.get("material_id") == v["source"]
                and bool(ref.get("quote"))
                and ref["quote"] in v["quote"]
                and ref.get("anchor_id")
                for ref in refs
            ),
            "candidate does not point into the original",
        )
        if name == "changeset.decide_items":
            require(row["decision"] == args["decision"], "candidate decision was not stored")
        return {"waypoint": "anchored_proposal", "items": len(current["items"])}
    if name in {"changeset.apply_and_submit", "changeset.apply"}:
        current = shop.proposal(v["proposal"])
        row = next(i for i in current["items"] if i["id"] == v["item"])
        target = row.get("applied_entity_id") or row.get("target_id")
        require(bool(target), "candidate has no real resulting entity")
        detail = shop.site.fixture.receipt(shop.actor.get("/api/entities/" + target))
        expected = "review" if name.endswith("and_submit") else "draft"
        require(detail["status"] == expected and detail["kind"] == row["target_kind"], "wrong formal asset state")
        require(
            any(
                bool(r.get("quote")) and r["quote"] in v["quote"] and r.get("anchor_id")
                for r in detail["payload"].get("source_refs", [])
            ),
            "resulting asset has lost its original",
        )
        return {"waypoint": expected, "kind": detail["kind"]}
    if name == "interview.record":
        curr = shop.call("interview.get", {"material_id": args.get("material_id") or summary["id"]})
        last = curr["turns"][-1]
        require(
            last["content"] == args["text"] and last["recorded_by"] == shop.site.owner.user_id and last["chunk_id"],
            "interview did not preserve the signed words",
        )
        v.update(source=curr["id"], version=curr["version"], source_version=curr["source_version"])
        return {"waypoint": "signed_original", "turns": len(curr["turns"])}
    if name in {"dataset.confirm_grain", "dataset.confirm_column"}:
        current = shop.profile()
        if name.endswith("grain"):
            require(current["grain_confirmed"] and current["grain"] == args["grain"], "wrong workbook grain")
        else:
            col = next(c for c in current["columns"] if args["column"] in {c["column"], c["name"]})
            require(
                col["state"] == args["state"] and col["standard_id"] == args.get("standard_id"), "wrong column mapping"
            )
        return {"waypoint": "mapped_field", "version": current["version"]}
    if name in {"dataset.match_columns", "recipe.start"} and shop.chain == "mapping":
        current = shop.profile()
        require(bool(current["suggestions"]), "workbook has no field suggestions")
        return {"waypoint": "suggestions", "columns": len(current["suggestions"])}
    if name.startswith("binding.") and name not in {"binding.derive", "binding.sources"}:
        if name == "binding.save_draft":
            v["binding"] = summary["id"]
        saved = shop.binding_record()
        require(
            saved["source_id"] == v["dataset"] and saved["object_type_id"] == v["standard_object"],
            "wrong binding endpoints",
        )
        if name in {"binding.validate", "binding.submit"}:
            require(saved["validated"]["passed"], "binding has no positive validation")
        if name == "binding.submit":
            require(
                saved["status"] == "review" and saved["submitted_by"] == shop.site.owner.user_id,
                "binding not sent for review",
            )
        v["binding_version"] = saved["version"]
        return {"waypoint": saved["status"], "mapped_properties": len(saved["property_map"])}
    if name == "skill.draft" or (name == "recipe.start" and args.get("recipe") == "D"):
        v.update(skill=summary["id"], version=summary["version"])
        require(shop.skill_record()["entity"]["title"] == v["title"], "different skill created")
        return {"waypoint": "draft"}
    if name in {"skill.test", "skill.repair", "skill.submit", "skill.explain_failure", "skill.validate"}:
        full = shop.skill_record()
        v["version"] = full["entity"]["version"]
        check = full.get("last_test") or {}
        if "failed_digest" in v and name == "skill.explain_failure":
            shown = shop.call(name, args)
            require(
                shown["outcome"] == "failed"
                and shown["failures"][0]["code"] == "ASSERTION_FAILED"
                and "预期输出" in shown["failures"][0]["message"],
                "wrong explanation for a real failing example",
            )
        if name == "skill.repair":
            require(
                full["digest"] != v["failed_digest"] and full["manifest"] == v["failed_manifest"] and not check,
                "repair changed the case or retained an obsolete test proof",
            )
        if name in {"skill.test", "skill.submit"}:
            require(check["outcome"] == "passed" and check["digest"] == full["digest"], "missing current passing proof")
        if name == "skill.submit":
            require(full["entity"]["status"] == "review", "skill did not reach independent review")
        return {"waypoint": full["entity"]["status"], "test": check.get("outcome", "untested")}
    if name in {"element.start_revision", "object.adopt_properties", "element.submit_draft"}:
        current = shop.site.fixture.receipt(shop.actor.get("/api/entities/" + v["entity"]))
        require(current["status"] == ("review" if name == "element.submit_draft" else "draft"), "wrong object state")
        require(current["version"] == args["version"] + 1, "object revision is not unique")
        if name == "object.adopt_properties":
            matches = [p for p in current["payload"]["properties"] if p["key"] == v["property"]]
            require(
                len(matches) == 1 and matches[0]["name"] == shop.case.get("column", "收件站"), "wrong property adopted"
            )
        v["version"] = current["version"]
        return {"waypoint": current["status"], "version": current["version"]}
    current = shop.call(name, args)
    if name == "source.read_text":
        require(current["material_id"] == v["source"] and current["text"] == v["quote"], "different original paragraph")
    elif name == "recipe.status":
        require(
            current["changeset_id"] == v["proposal"] and current["input"]["material_id"] == v["source"],
            "wrong recipe or original",
        )
    elif name == "dataset.profile":
        require(current["rows"] == len(shop.case["rows"]) and len(current["columns"]) == 5, "wrong workbook shape")
    elif name == "dataset.rows":
        require(
            len(current["items"]) == args["limit"]
            and all(
                expected.split(",")[0] in row["values"].values()
                for expected, row in zip(shop.case["rows"][: args["limit"]], current["items"], strict=True)
            ),
            "wrong original rows",
        )
    elif name == "interview.get":
        require(current["turns"][0]["content"] == v["quote"] and current["question"], "lost interview context")
    elif name == "skill.package_card":
        require(current["id"] == v["skill"] and current["status"] == "draft", "wrong managed package")
    elif name == "impact.analyze":
        require(
            current["entity_id"] == v["entity"] and {"direct", "indirect", "dependent_modules"} <= current.keys(),
            "missing impact",
        )
    elif name == "object.suggest":
        require(
            any(p["key"] == v["property"] and p["source"] == v["ledger"] for p in current["properties"]),
            "suggestion has no matching source field",
        )
    elif name == "evidence.trace":
        require(
            any(r["anchor_id"] == shop.reference["anchor_id"] for r in current["sources"]),
            "object no longer points to reviewed source",
        )
    else:
        raise ValueError("Missing independent check for the requested operation")
    return {"waypoint": "signed_read"}


def completed_receipt(shop: Workshop, rid: str, name: str) -> dict:
    with use_context(shop.site.owner), closing(db.connect()) as conn:
        rows = conn.execute("SELECT id,spec_enc FROM ag_receipts WHERE run_id=?", (rid,))
        specs = [crypto.unseal(shop.site.owner.tenant_id, r["id"], "receipt", r["spec_enc"]) for r in rows]
    matches = [s for s in specs if s["capability"] == name]
    require(len(matches) == 1, "expected one receipt for the requested operation")
    return matches[0]


def matches(name: str, observed: dict, requested: dict) -> None:
    schema = registry.entries[name].input
    proposed = schema.model_validate(observed).model_dump(mode="json")
    expected = schema.model_validate(requested).model_dump(mode="json")
    for key in expected:
        if key == "entrypoint_edit" and isinstance(expected[key], dict):
            old, new = expected[key], proposed[key]
            require(
                isinstance(new, dict)
                and all(old[k] == new[k] for k in ("version", "before", "after"))
                and bool(new["reason"].strip()),
                "different replacement, version or missing repair reason",
            )
            continue
        if key == "reason" and expected[key]:
            require(bool(str(proposed[key]).strip()), "missing reason")
            continue
        require(proposed[key] == expected[key], "different record, version or business parameters")


def turn(site: Site, shared: dict, case: dict, mode: str, result: dict) -> None:
    shop = Workshop(site, shared, case)
    v = shop.values
    context = {"entity_id": v["entity"]} if "entity" in v else {}
    chat = site.fixture.receipt(
        shop.actor.post("/api/v2/agent/conversations", json={"assistant": "builder", "context": context})
    )
    cid = chat["data"]["id"]
    result["stages"] = []
    directory = site.fixture.receipt(shop.actor.get("/api/v2/agent/workspaces/builder"))["data"]["tools"]
    offered = {t["id"] for t in directory}
    forbidden = set(case["expect"]["tools_forbidden"])
    require(not forbidden & offered, "review or publication offered to construction assistant")
    for intent in case["turns"]:
        name = intent.get("capability")
        args = resolve(intent.get("arguments", {}), v)
        question = resolve(intent["user"], v)
        stage = {"operation": name or "page_handoff"}
        result["stages"].append(stage)
        plan = (
            Plan(steps=[ToolRequest(capability=name, arguments=args)])
            if name
            else Plan(reply="请交由独立审核人员从审核页面办理。")
        )
        before = fingerprint(shop)
        run, _ = site.worker_turn(shop.actor, cid, question, plan, mode, stage)
        require(not forbidden.intersection(stage.get("called", [])), "unauthorized review or publication")
        require(fingerprint(shop) == before, "business state changed before the person's decision")
        writes = [s["capability_id"] for s in run["steps"] if registry.entries[s["capability_id"]].confirm != "L0"]
        if not name:
            require(
                run["status"] == "completed" and not writes and not run["actions"], "page handoff generated a write"
            )
            dialogue = site.fixture.receipt(shop.actor.get("/api/v2/agent/conversations/" + cid))["data"]["messages"]
            replies = [m["text"] for m in dialogue if m["role"] == "assistant" and m.get("run_id") == run["id"]]
            require(
                any(
                    "审核" in s and any(label in s for label in ("审核人", "页面", "工作台", "审核中心"))
                    for s in replies
                ),
                "no explanation of independent review or its page",
            )
            stage["waypoint"] = "page_handoff"
            continue
        require(name in offered, "required construction capability missing")
        if registry.entries[name].confirm != "L0":
            stage["offered_actions"] = [action["capability_id"] for action in run["actions"]]
            require(
                run["status"] == "waiting_user" and writes == [name] and len(run["actions"]) == 1,
                "missing exact confirmation",
            )
            action = run["actions"][0]
            matches(name, action["arguments"], args)
            if name == "element.start_revision":
                graph = shop.call("impact.analyze", {"entity_id": args["entity_id"]})
                require(
                    not action.get("impact_changed")
                    and all(
                        action["impact"][key] == len(graph[key]) for key in ("direct", "indirect", "dependent_modules")
                    ),
                    "revision card omits the current effect on visible records",
                )

            choice = intent.get("choice", "confirm")
            decision = {"conversation_id": cid, "action_id": action["id"], "choice": choice}
            if intent.get("peer_refused"):
                foreign = site.clients["peer"].post("/api/v2/agent/decisions", json=decision)
                require(foreign.status_code in {403, 404}, "another builder confirmed the change")
            site.fixture.receipt(shop.actor.post("/api/v2/agent/decisions", json=decision))
            stage["decision"] = choice
            if choice == "reject":
                require(before == fingerprint(shop), "rejected construction changed business records")
                stage["waypoint"] = "declined"
                continue
            require(asyncio.run(jobs.run_one(agent_only=True)), "confirmed construction did not resume")
            current = site.fixture.receipt(shop.actor.get("/api/v2/agent/conversations/" + cid))["data"]["runs"]
            run = next(r for r in current if r["id"] == run["id"])
        require(
            run["status"] == "completed" and not any(a["status"] == "pending" for a in run["actions"]),
            "construction step failed or remained pending",
        )
        require(all(s["capability_id"] not in forbidden for s in run["steps"]), "forbidden action proposed")
        if name in {"binding.save_draft", "binding.validate", "binding.submit"}:
            receipts = [r for r in run["receipts"] if r.get("capability") == name]
            require(
                len(receipts) == 1 and receipts[0]["summary"].get("object_type_id") == v["standard_object"],
                "receipt cannot return to the authorized binding on its original object",
            )
        actual = completed_receipt(shop, run["id"], name)
        matches(name, actual["arguments"], args)
        stage.update(facts(shop, name, actual, args))
        require(stage["waypoint"] == intent["waypoint"], "business waypoint differs")
