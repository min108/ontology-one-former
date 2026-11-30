"""Page, assistant and MCP bindings for live object data."""

from collections.abc import Callable
from contextlib import closing
from typing import Literal

from pydantic import Field

from backend import db
from backend.capabilities.context import CapabilityContext, TenantTarget
from backend.capabilities.object_models import (
    BindingAction,
    BindingSave,
    BindingSpec,
    InstanceResult,
    ObjectAggregate,
    ObjectQuery,
    ObjectType,
    RunEvaluation,
    Traverse,
)
from backend.capabilities.read import read_capability
from backend.capabilities.registry import capability
from backend.core.errors import ApiError, StrictModel
from backend.domains import reviews
from backend.kernel import bindings, instance_evaluation, objects
from backend.security import visibility


def mutation(
    ident: str,
    title: str,
    model: type[StrictModel],
    permission: str = "build.edit",
    *,
    confirm: str = "L1",
    assistants: list[str] | None = None,
) -> Callable:
    return capability(
        id=ident,
        version="1.0",
        title=title,
        summary=title + "，记录办理人和版本。",
        domain=ident.split(".")[0],
        intent="govern" if confirm in {"L2", "L3"} else "build",
        effect="state_change" if confirm in {"L2", "L3"} else "write_draft",
        confirm=confirm,
        permissions=[permission],
        assistants=assistants if assistants is not None else ([] if confirm == "L3" else ["builder"]),
        mcp=False,
        input=model,
        output=InstanceResult,
        preconditions=[],
        idempotent=False,
        audit="metadata",
        limits={"timeout_s": 60, "max_result_bytes": 262144},
        transactional=True,
    )


@read_capability(
    "semantic.schema", "查看对象属性和数据来源", ObjectType, InstanceResult, assistants=["builder", "analyst"], mcp=True
)
def schema(ctx: CapabilityContext, body: ObjectType) -> InstanceResult:
    return InstanceResult(data=objects.schema(ctx, body.object_type))


@read_capability(
    "object.query", "查询业务对象", ObjectQuery, InstanceResult, assistants=["builder", "analyst"], mcp=True
)
def query(ctx: CapabilityContext, body: ObjectQuery) -> InstanceResult:
    from backend.assistant.analysis import capture_result

    return InstanceResult(data=capture_result(objects.query(ctx, body)))


@read_capability(
    "object.aggregate", "按业务属性汇总", ObjectAggregate, InstanceResult, assistants=["builder", "analyst"], mcp=True
)
def aggregate(ctx: CapabilityContext, body: ObjectAggregate) -> InstanceResult:
    from backend.assistant.analysis import capture_result

    return InstanceResult(data=capture_result(objects.aggregate(ctx, body)))


@read_capability(
    "object.traverse", "沿对象关系查询实例", Traverse, InstanceResult, assistants=["builder", "analyst"], mcp=True
)
def traverse(ctx: CapabilityContext, body: Traverse) -> InstanceResult:
    return InstanceResult(data=objects.traverse(ctx, body))


@read_capability(
    "rule.evaluate", "核对台账中的业务规则", RunEvaluation, InstanceResult, assistants=["builder", "analyst"], mcp=True
)
def evaluate_rule(ctx: CapabilityContext, body: RunEvaluation) -> InstanceResult:
    from backend.assistant.analysis import capture_result

    return InstanceResult(data=capture_result(instance_evaluation.evaluate(ctx, body, "rule")))


@read_capability(
    "metric.evaluate", "试算台账指标", RunEvaluation, InstanceResult, assistants=["builder", "analyst"], mcp=True
)
def evaluate_metric(ctx: CapabilityContext, body: RunEvaluation) -> InstanceResult:
    from backend.assistant.analysis import capture_result

    return InstanceResult(data=capture_result(instance_evaluation.evaluate(ctx, body, "metric")))


@read_capability("binding.derive", "从已确认字段推导绑定", BindingSpec, InstanceResult, permissions=["draft.read"])
def derive(ctx: CapabilityContext, body: BindingSpec) -> InstanceResult:
    TenantTarget.require_local(ctx.principal, None)
    with closing(ctx.connection_factory()) as conn:
        return InstanceResult(data=bindings.derive(conn, visibility.scope_for(conn), body))


def public_binding(record: dict) -> dict:
    return {
        k: v
        for k, v in record.items()
        if k not in {"editors", "created_by", "updated_by", "submitted_by", "reviewed_by"}
    }


@mutation("binding.save_draft", "保存数据绑定", BindingSave, "build.edit")
def save(ctx: CapabilityContext, body: BindingSave) -> InstanceResult:
    TenantTarget.require_local(ctx.principal, None)
    conn = ctx.require_transaction()
    return InstanceResult(data=public_binding(bindings.save(conn, visibility.scope_for(conn), body)))


class BindingVersion(StrictModel):
    binding_id: str = Field(min_length=1, max_length=64)
    version: int = Field(ge=1)


def for_update(ctx: CapabilityContext, body: BindingVersion | BindingAction) -> tuple:
    TenantTarget.require_local(ctx.principal, None)
    conn = ctx.require_transaction()
    scope = visibility.scope_for(conn)
    record = bindings.binding_row(conn, body.binding_id, lock=True)
    bindings.verify(conn, scope, record, published=False)
    if record["version"] != body.version:
        raise ApiError("VERSION_CONFLICT")
    return conn, scope, record


@mutation("binding.validate", "校验数据绑定", BindingVersion, "build.edit")
def validate(ctx: CapabilityContext, body: BindingVersion) -> InstanceResult:
    conn, scope, record = for_update(ctx, body)
    if record["status"] not in {"draft", "returned", "invalid"}:
        raise ApiError("PRECONDITION_FAILED")
    report = objects.inspect(conn, scope, record)
    conn.execute(
        "UPDATE ont_bindings SET validated=?,version=version+1,updated_at=? WHERE id=?",
        (bindings.encode(report), db.now(), record["id"]),
    )
    return InstanceResult(data=public_binding(bindings.binding_row(conn, record["id"])))


@mutation("binding.submit", "提交绑定审核", BindingAction, "build.edit", confirm="L2")
def submit(ctx: CapabilityContext, body: BindingAction) -> InstanceResult:
    conn, _, record = for_update(ctx, body)
    if record["status"] not in {"draft", "returned"} or not (record["validated"] or {}).get("passed"):
        raise ApiError("PRECONDITION_FAILED", "请先通过绑定校验。")
    conn.execute(
        "UPDATE ont_bindings SET status='review',version=version+1,submitted_by=?,updated_at=? WHERE id=?",
        (ctx.principal.user_id, db.now(), record["id"]),
    )
    db.log(conn, record["id"], "提交绑定审核", body.reason)
    return InstanceResult(data=public_binding(bindings.binding_row(conn, record["id"])))


class DecideBinding(BindingAction):
    decision: Literal["publish", "return"]


@mutation("binding.decide", "审核数据绑定", DecideBinding, "review.decide", confirm="L3")
def decide(ctx: CapabilityContext, body: DecideBinding) -> InstanceResult:
    conn, scope, record = for_update(ctx, body)
    if record["status"] != "review":
        raise ApiError("PRECONDITION_FAILED")
    reviews.require_independent_reviewer(ctx.principal.user_id in {*record["editors"], record["submitted_by"]})
    status = "returned"
    if body.decision == "publish":
        if not objects.inspect(conn, scope, record)["passed"]:
            raise ApiError("PRECONDITION_FAILED", "校验已失效，请退回修订。")
        status = "published"
    conn.execute(
        "UPDATE ont_bindings SET status=?,reviewed_by=?,version=version+1,updated_at=? WHERE id=?",
        (status, ctx.principal.user_id, db.now(), record["id"]),
    )
    db.log(conn, record["id"], "审核数据绑定", body.reason)
    return InstanceResult(data=public_binding(bindings.binding_row(conn, record["id"])))


@read_capability("binding.sources", "查看可绑定的数据来源", ObjectType, InstanceResult, permissions=["draft.read"])
def binding_sources(ctx: CapabilityContext, body: ObjectType) -> InstanceResult:
    from fastapi import HTTPException

    from backend import data_instances

    TenantTarget.require_local(ctx.principal, None)
    with closing(ctx.connection_factory()) as conn:
        scope = visibility.scope_for(conn)
        _, properties = bindings.object_schema(conn, scope, body.object_type)
        data_ids = {p["data_id"] for p in properties.values() if p.get("data_id")}
        fields = data_instances._bindings(conn, sorted(data_ids))
        available = visibility.visible_entities(conn, {r["dataset_id"] for r in fields}, scope=scope)
        found = {}
        for field in fields:
            if not field["published_for_analysis"] or field["dataset_id"] not in available:
                continue
            key = (field["dataset_id"], field["sheet"])
            found[key] = {
                "source_id": key[0],
                "source_kind": "dataset",
                "sheet_name": key[1],
                "title": field["dataset_title"],
            }
        for row in conn.execute("SELECT id FROM source_mappings WHERE status='published' ORDER BY title,id"):
            try:
                _, mapping, _ = bindings.external_mapping(conn, row["id"])
            except HTTPException as err:
                if err.status_code in {403, 404, 409}:
                    continue
                raise
            if any(f["asset_id"] in data_ids for f in mapping["fields"]):
                found[(row["id"], "")] = {
                    "source_id": row["id"],
                    "source_kind": "source_mapping",
                    "sheet_name": "",
                    "title": mapping["title"],
                }
        return InstanceResult(data={"items": list(found.values())})
