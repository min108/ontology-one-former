"""Server-selected assistant tools, published-only analyst projection and bounded receipts."""

from pydantic import ValidationError

from backend import db
from backend.capabilities.context import CapabilityContext
from backend.capabilities.registry import Capability, registry
from backend.core.errors import ApiError
from backend.security import visibility
from backend.security.context import Principal
from backend.security.permissions import permissions_for

READS = {
    "skill.get",
    "skill.list",
    "skill.execute",
    "federation.search",
    "object.requery",
    "semantic.search",
    "semantic.resolve",
    "semantic.describe",
    "semantic.neighbors",
    "semantic.schema",
    "semantic.paths",
    "object.query",
    "object.aggregate",
    "object.traverse",
    "rule.evaluate",
    "metric.evaluate",
    "evidence.trace",
    "quality.check_gates",
    "rule.test_cases",
}
BUILD_READS = {
    "recipe.status",
    "changeset.get",
    "source.list",
    "source.get",
    "source.read_text",
    "dataset.profile",
    "dataset.rows",
    "dataset.field_candidates",
    "binding.sources",
    "binding.derive",
    "scenario.list",
    "scenario.get",
}
WRITES = {
    "attachment.promote",
    "recipe.start",
    "dataset.match_columns",
    "dataset.confirm_grain",
    "dataset.confirm_column",
    "binding.save_draft",
    "binding.validate",
    "binding.submit",
    "changeset.decide_items",
    "changeset.apply",
    "changeset.apply_and_submit",
    "element.create_draft",
    "element.update_draft",
    "element.submit_draft",
    "scenario.propose",
    "scenario.save",
    "scenario.problem_save",
    "scenario.usage_save",
    "scenario.ref_add",
}


def catalog(person: Principal, assistant: str) -> list:
    perms = permissions_for(person)
    if "agent." + assistant + ".use" not in perms:
        return []
    allowed = READS if assistant == "analyst" else READS | BUILD_READS | WRITES
    return [
        c
        for c in sorted(registry.entries.values(), key=lambda i: i.id)
        if c.id in allowed
        and (c.confirm == "L0" or c.transactional or c.id == "recipe.start")
        and assistant in c.assistants
        and c.confirm != "L3"
        and set(c.permissions) <= perms
    ]


def bind_conversation(args: dict, cid: str) -> None:
    if args.get("conversation_id", cid) != cid:
        raise ApiError("NOT_FOUND")


def contract(person: Principal, assistant: str, name: str, args: dict) -> tuple[Capability, dict]:
    item = next((v for v in catalog(person, assistant) if v.id == name), None)
    if item is None:
        raise ApiError("PERMISSION_DENIED", "此助手当前没有这项操作的授权。")
    try:
        body = item.input.model_validate(args)
    except ValidationError as error:
        raise ApiError("VALIDATION_FAILED", "操作所需的信息不完整，请核对后重试。") from error
    return item, body.model_dump(exclude_unset=True, by_alias=True, mode="json")


def execute(
    person: Principal,
    assistant: str,
    name: str,
    args: dict,
    *,
    run: str,
    action: str | None = None,
    digest: str | None = None,
    conn: db.Connection | None = None,
) -> dict:
    item, params = contract(person, assistant, name, args)
    ctx = CapabilityContext(
        person,
        binding="tool",
        assistant=assistant,
        run_id=run,
        idempotency_key=action,
        confirmed_capability=name if action else None,
        confirmed_digest=digest,
        permissions=frozenset(permissions_for(person)),
        transaction=conn,
    )
    with visibility.assistant_publication(assistant == "analyst"):
        value = registry.invoke(item.id, ctx, params).model_dump(mode="json")
    return value.get("data", value)


def public_tools(person: Principal, assistant: str) -> list[dict]:
    return [
        {"id": t.id, "title": t.title, "level": t.confirm, "effect": t.effect, "schema": t.input.model_json_schema()}
        for t in catalog(person, assistant)
    ]


def describe_result(name: str, result: dict) -> dict:
    # Only user-facing, bounded business facts are retained in conversation. Original rows stay at their source.
    summary = {
        k: result[k]
        for k in (
            "id",
            "title",
            "status",
            "total",
            "matched_rows",
            "scanned_rows",
            "truncated",
            "changeset_id",
            "scenario_id",
            "version",
        )
        if k in result and isinstance(result[k], (str, int, bool))
    }
    rows = result.get("items") or result.get("groups") or []
    if isinstance(rows, list):
        summary["returned"] = len(rows)
        summary["items"] = [
            {
                k: value
                for k, value in row.items()
                if k in {"id", "title", "kind", "status", "count", "one_liner", "value"}
                and isinstance(value, (str, int, float, bool))
            }
            for row in rows[:8]
            if isinstance(row, dict)
        ]
    receipt = result.get("receipt")
    if isinstance(receipt, dict):
        summary["receipt"] = {k: receipt[k] for k in ("scanned_rows", "matched_rows", "truncated") if k in receipt}
    for k in ("totals", "counts", "metrics", "result", "value"):
        v = result.get(k)
        if isinstance(v, (int, float, bool)) or (isinstance(v, str) and len(v) <= 100):
            summary[k] = v
        elif isinstance(v, dict):
            summary[k] = {
                label: number for label, number in list(v.items())[:30] if isinstance(number, (int, float, bool))
            }
    return summary
