"""Ground assistive edits to an experience candidate in that candidate's signed interview."""

import asyncio
import re
from contextlib import closing

from backend import db
from backend.assistant import build_summaries
from backend.assistant.models import Plan, ToolRequest
from backend.core.errors import ApiError
from backend.domains import build
from backend.domains.source_claims import unsupported_obligations
from backend.kernel.semantic_evidence import saved_anchor
from backend.security import visibility
from backend.security.context import Principal

_TEXT = ("title", "content", "definition", "scope", "conditions", "exceptions", "boundary")
_PRECONDITION = re.compile(
    r"(?:一致|无误|齐全|完好|无损|匹配|相符|完成核验|核对通过|核实通过)(?:之后|以后|后|方)(?:才|再|方可|可)?"
    r"(?:办理|交接|签收|放行|登记|移交|受理)|当面共同|双方当面"
)
_CONFIRM = re.compile(r"(?:发起|拟办|给我|提出|安排|生成|显示).{0,10}(?:编辑确认|确认卡|保存确认)|确认后(?:再)?写入")
_NO_WRITE = re.compile(
    r"(?:不要|不必|不用|不需要|暂不|先不).{0,8}(?:发起|拟办|修改|编辑|保存|确认)|只(?:看|读|查)|只(?:给|提供)(?:我)?(?:文字|正文)"
)


def target(conn: db.Connection, args: dict) -> tuple[dict, dict, dict] | None:
    ident, ids = args.get("changeset_id"), args.get("item_ids")
    if not isinstance(ident, str) or not isinstance(ids, list) or len(ids) != 1 or not isinstance(ids[0], str):
        raise ApiError("VALIDATION_FAILED")
    row = conn.execute(
        "SELECT p.origin,p.source_refs,i.evidence,i.after_data FROM changesets p "
        "JOIN changeset_items i ON i.changeset_id=p.id WHERE p.id=? AND i.id=?",
        (ident, ids[0]),
    ).fetchone()
    if not row:
        raise ApiError("NOT_FOUND")
    item = build.decode(row)
    if item.get("origin") == "special" or not item["source_refs"] or item["after_data"].get("kind") != "knowledge":
        return None
    ref = item["source_refs"][0]
    material = visibility.visible_entity(conn, ref["material_id"])
    if material.get("payload", {}).get("record_type") != "experience_session":
        return None
    return item, ref, material


def originals(person: Principal, args: dict, supplied: list[str]) -> list[str] | None:
    with closing(db.connect()) as conn:
        selected = target(conn, args)
        if selected is None:
            return None
        item, ref, material = selected
        words = []
        for evidence in item["evidence"]:
            if evidence.get("material_id") != material["id"] or evidence.get("source_version") != ref.get(
                "source_version"
            ):
                continue
            checked = saved_anchor(conn, material["id"], evidence)
            if checked and checked["quote"] == evidence.get("quote"):
                words.append(checked["quote"])
        chunks = set(item["after_data"].get("source_chunk_ids") or [])
        own_words = {
            t.get("content")
            for t in material["payload"].get("turns", [])
            if t.get("role") == "user" and t.get("recorded_by") == person.user_id and t.get("chunk_id") in chunks
        }
        if any(q not in words and q not in own_words for q in supplied):
            return []
        return list(dict.fromkeys([*words, *supplied]))


def requested(person: Principal, question: str) -> dict | None:
    if not _CONFIRM.search(question) or _NO_WRITE.search(question) or not any(w in question for w in ("经验", "访谈")):
        return None
    proposals = set(re.findall(r"(?<![A-Za-z0-9_-])CS-[A-Za-z0-9_-]+", question))
    items = set(re.findall(r"(?<![A-Za-z0-9_-])CSI-[A-Za-z0-9_-]+", question))
    if len(proposals) != 1 or len(items) != 1 or not any(w in question for w in ("编辑", "改写", "修改", "edited")):
        return None
    args = {"changeset_id": proposals.pop(), "item_ids": [items.pop()]}
    try:
        words = originals(person, args, build_summaries.original_words(question))
    except ApiError as error:
        if error.code not in {"NOT_FOUND", "VALIDATION_FAILED"}:
            raise
        words = []
    return None if words is None else {**args, "originals": words if sum(map(len, words)) <= 6000 else []}


def quoted_edit(words: list[str]) -> dict:
    title = words[0].strip().rstrip("。！？").replace("\n", " ") if len(words) == 1 else ""
    return {
        "kind": "knowledge",
        "title": title if 0 < len(title) <= 90 else "访谈中的经办经验",
        "content": "\n".join(words),
    }


def explicit_plan(plan: Plan, selected: dict) -> Plan:
    if not selected["originals"]:
        return Plan(reply="请选取当前经验条目可查的访谈原句，或补录你本次核实的原话，再整理这条经验。")
    target_args = {key: selected[key] for key in ("changeset_id", "item_ids")}
    for step in plan.steps:
        if (
            step.capability == "changeset.decide_items"
            and step.arguments.get("decision") == "edited"
            and isinstance(step.arguments.get("edit"), dict)
            and all(step.arguments.get(k) == v for k, v in target_args.items())
        ):
            return Plan(steps=[step])
    return Plan(
        steps=[
            ToolRequest(
                capability="changeset.decide_items",
                arguments={**target_args, "decision": "edited", "edit": quoted_edit(selected["originals"])},
            )
        ]
    )


async def patch(person: Principal, edit: dict, words: list[str], profile: str) -> tuple[dict, dict | None]:
    original = quoted_edit(words)
    if edit == original:
        return original, None
    parts = []
    for key in _TEXT:
        values = edit.get(key, [])
        for value in values if isinstance(values, list) else [values]:
            if isinstance(value, str) and value.strip():
                parts.append(value.strip())
    text = "\n".join(parts)
    unsupported = unsupported_obligations(text, words, markers=_PRECONDITION)
    allowed = {*_TEXT, "kind", "expected_version"}
    usage = None
    if (
        text
        and not unsupported
        and edit.get("kind") == "knowledge"
        and not any(k not in allowed and v for k, v in edit.items())
    ):
        valid, usage = await build_summaries.verify(
            person, text, words, profile, subject="访谈的经验条目（标题、正文及使用条件）"
        )
        if valid:
            return {k: v for k, v in edit.items() if k in allowed}, usage
    if "expected_version" in edit:
        original["expected_version"] = edit["expected_version"]
    return original, usage


async def grounded(person: Principal, plan: Plan, question: str, profile: str) -> tuple[Plan, list[dict]]:
    steps = []
    receipts = []
    changed = False
    for step in plan.steps:
        args = step.arguments
        if (
            step.capability == "changeset.decide_items"
            and args.get("decision") == "edited"
            and isinstance(args.get("edit"), dict)
        ):
            try:
                words = await asyncio.to_thread(originals, person, args, build_summaries.original_words(question))
            except ApiError as error:
                if error.code not in {"NOT_FOUND", "VALIDATION_FAILED"}:
                    raise
                words = []
            if words is not None:
                if not words or sum(map(len, words)) > 6000:
                    return Plan(
                        reply="请选取当前经验条目可查的访谈原句，或补录你本次核实的原话，再整理这条经验。"
                    ), receipts
                edit, usage = await patch(person, args["edit"], words, profile)
                if usage is not None:
                    receipts.append(usage)
                step = step.model_copy(update={"arguments": {**args, "edit": edit}})
                changed = True
        steps.append(step)
    if changed:
        return Plan(
            reply="请核对根据本条访谈原话整理的标题和正文，确认后写入。原话未明确的条件或例外可由经办人补录。",
            steps=steps,
        ), receipts
    return plan, receipts
