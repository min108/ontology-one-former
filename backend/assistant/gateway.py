"""Server-selected assistant tools, published-only analyst projection and bounded receipts."""

from contextlib import closing, nullcontext

from pydantic import ValidationError

from backend import db
from backend.capabilities.context import CapabilityContext
from backend.capabilities.registry import Capability, registry
from backend.core.errors import ApiError
from backend.infra.runtime_services import analysis_enabled
from backend.security import visibility
from backend.security.context import Principal
from backend.security.permissions import permissions_for

READS = {
    "skill.get",
    "skill.list",
    "skill.execute",
    "federation.search",
    "federation.query",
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
    "interview.list",
    "interview.get",
    "skill.workbench",
    "skill.package_card",
    "skill.validate",
    "skill.explain_failure",
    "skill.export",
    "object.suggest",
    "impact.analyze",
    "authority.suggest",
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
    "interview.record",
    "interview.finish",
    "skill.draft",
    "skill.test",
    "skill.submit",
    "skill.repair",
    "object.adopt_properties",
    "authority.draft",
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
    "element.start_revision",
    "scenario.propose",
    "scenario.save",
    "scenario.problem_save",
    "scenario.usage_save",
    "scenario.ref_add",
}


SCENE_TOOLS = {
    "scenario." + name
    for name in (
        "get",
        "guide",
        "gap_analyze",
        "fill",
        "merge_check",
        "guide_record",
        "ask_draft",
        "ask_send",
        "save",
        "problem_save",
        "usage_save",
        "panorama_update",
        "advance",
        "ref_add",
        "requirement_update",
        "create_draft",
        "merge_submit",
        "acceptance",
    )
}


def workspace_permissions(
    person: Principal, assistant: str, scenario_id: str | None = None, conn: db.Connection | None = None
) -> set[str]:
    if scenario_id:
        from backend.domains.scenarios import scoped

        with nullcontext(conn) if conn is not None else closing(db.connect()) as handle:
            _, scope = scoped(handle, person, scenario_id)
        perms = permissions_for(person, scope)
        if assistant != "builder" or not scope.membership or "agent.scenario.use" not in perms:
            raise ApiError("NOT_FOUND")
        return perms
    return permissions_for(person)


def catalog(person: Principal, assistant: str, scenario_id: str | None = None) -> list:
    perms = workspace_permissions(person, assistant, scenario_id)
    if not scenario_id and "agent." + assistant + ".use" not in perms:
        return []
    analysis_tools = {
        "analysis.open",
        "analysis.compute",
        "analysis.inspect",
        "artifact.compose",
        "artifact.confirm_large_detail",
        "artifact.add_blocks",
        "artifact.update_block",
        "artifact.remove_block",
        "artifact.finalize",
        "artifact.share",
        "artifact.archive",
        "artifact.list",
        "artifact.get",
        "feedback.report_gap",
        "feedback.list",
        "event.list",
        "cq.create_from_answer",
    }
    allowed = (
        READS | analysis_tools
        if assistant == "analyst"
        else READS | BUILD_READS | WRITES | {"feedback.convert", "feedback.close", "feedback.list", "event.list"}
    )
    if not analysis_enabled():
        allowed = allowed - {"analysis.compute"}
    if assistant == "builder":
        allowed = allowed | SCENE_TOOLS
    if scenario_id:
        allowed = SCENE_TOOLS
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


def contract(
    person: Principal, assistant: str, name: str, args: dict, scenario_id: str | None = None
) -> tuple[Capability, dict]:
    if scenario_id and args.get("scenario_id") != scenario_id:
        raise ApiError("NOT_FOUND")
    item = next((v for v in catalog(person, assistant, scenario_id) if v.id == name), None)
    if item is None:
        raise ApiError("PERMISSION_DENIED", "此助手当前没有这项操作的授权。")
    try:
        body = item.input.model_validate(args)
    except ValidationError as error:
        raise ApiError("VALIDATION_FAILED", "操作所需的信息不完整，请核对后重试。") from error
    if name == "scenario.ask_draft" and scenario_id:
        from backend.domains.scenarios import active_members

        with closing(db.connect()) as conn:
            candidates = active_members(conn, person, scenario_id)
        if body.assignee_id == person.user_id or all(m["id"] != body.assignee_id for m in candidates):
            raise ApiError("NOT_SCENARIO_MEMBER", "请选择当前场景中可请教的其他成员。")
    return item, body.model_dump(exclude_unset=True, by_alias=True, mode="json")


def execute(
    person: Principal,
    assistant: str,
    name: str,
    args: dict,
    *,
    run: str,
    scenario_id: str | None = None,
    action: str | None = None,
    digest: str | None = None,
    conn: db.Connection | None = None,
) -> dict:
    item, params = contract(person, assistant, name, args, scenario_id)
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


def public_tools(person: Principal, assistant: str, scenario_id: str | None = None) -> list[dict]:
    return [
        {"id": t.id, "title": t.title, "level": t.confirm, "effect": t.effect, "schema": t.input.model_json_schema()}
        for t in catalog(person, assistant, scenario_id)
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
            "evaluated_rows",
            "scanned_rows",
            "truncated",
            "changeset_id",
            "run_id",
            "material_id",
            "question",
            "next",
            "outcome",
            "passed",
            "next_capability",
            "topic",
            "answer_field",
            "handle",
            "row_count",
            "result_hash",
            "scenario_id",
            "version",
        )
        if k in result and isinstance(result[k], (str, int, bool))
    }
    if name == "scenario.ask_draft":
        summary["ask_id"] = result["ask_id"]
    if name in {"element.start_revision", "element.submit_draft"} and (entity := result.get("entity")):
        summary.update({k: entity[k] for k in ("id", "title", "version", "status")})
    if name == "impact.analyze":
        summary.update({k: len(result[k]) for k in ("direct", "indirect", "dependent_modules")})
    if name == "skill.explain_failure":
        summary["items"] = [{"title": f["message"]} for f in result.get("failures", [])[:8]]
    rows = result.get("items") or result.get("groups") or []
    if isinstance(rows, list) and (rows or "items" not in summary):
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
        summary["receipt"] = {
            k: receipt[k] for k in ("scanned_rows", "matched_rows", "evaluated_rows", "truncated") if k in receipt
        }
    if name == "object.query" and result.get("pair_window"):
        summary["pair_window"] = result["pair_window"]
    if name == "rule.evaluate" and isinstance(result.get("rule_scope"), dict):
        summary["rule_scope"] = result["rule_scope"]
    for k in ("totals", "counts", "metrics", "result", "value"):
        v = result.get(k)
        if isinstance(v, (int, float, bool)) or (isinstance(v, str) and len(v) <= 100):
            summary[k] = v
        elif isinstance(v, dict):
            summary[k] = {
                label: number for label, number in list(v.items())[:30] if isinstance(number, (int, float, bool))
            }
    if name in {"analysis.open", "analysis.compute", "analysis.inspect"}:
        summary["columns"] = result.get("columns", [])[:100]
    return summary
