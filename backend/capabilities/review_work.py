"""Other subjects in the review inbox use the same scoped decisions as their detail pages."""

from contextlib import closing
from typing import Literal

from fastapi import HTTPException
from pydantic import Field

from backend import sources
from backend.capabilities.context import CapabilityContext, TenantTarget
from backend.capabilities.object_models import InstanceResult
from backend.capabilities.read import EmptyInput, read_capability
from backend.capabilities.registry import capability
from backend.core.errors import StrictModel
from backend.security import visibility


class MappingDecision(StrictModel):
    source_id: str = Field(min_length=1, max_length=64)
    mapping_id: str = Field(min_length=1, max_length=64)
    version: int = Field(ge=1)
    decision: Literal["publish", "reject"]
    reason: str = Field(min_length=1, max_length=500)


@read_capability("review.work", "审核中的建设方案与来源", EmptyInput, InstanceResult, permissions=["draft.read"])
def work(ctx: CapabilityContext, _body: EmptyInput) -> InstanceResult:
    TenantTarget.require_local(ctx.principal, None)
    with closing(ctx.connection_factory()) as conn:
        scope = visibility.scope_for(conn)
        pred, bindings = scope.predicate("e")
        proposals = {}
        for row in conn.execute(
            "SELECT e.id,e.title,cs.id AS proposal_id,cs.title AS proposal_title FROM changesets cs "
            "JOIN changeset_items i ON i.changeset_id=cs.id JOIN entities e ON e.id=i.applied_entity_id "
            "WHERE e.status IN ('review','approved') AND " + pred + " ORDER BY cs.updated_at DESC,e.title LIMIT 150",
            bindings,
        ):
            key = row["proposal_id"]
            group = proposals.setdefault(key, {"id": key, "title": row["proposal_title"], "items": []})
            group["items"].append({"id": row["id"], "title": row["title"]})
        mappings = []
        for r in conn.execute(
            "SELECT id,source_id,title,version,submitted_by FROM source_mappings "
            "WHERE status='in_review' ORDER BY updated_at DESC LIMIT 100"
        ):
            try:
                source = sources._authorize(conn, r["source_id"], "discover")
            except HTTPException as error:
                if error.status_code not in {403, 404}:
                    raise
                continue
            mappings.append(
                {
                    "id": r["id"],
                    "source_id": r["source_id"],
                    "source": source["title"],
                    "title": r["title"],
                    "version": r["version"],
                    "can_review": "review.decide" in ctx.permissions and r["submitted_by"] != ctx.principal.user_id,
                }
            )
        pending = [
            dict(r)
            for r in conn.execute(
                "SELECT b.id,e.id AS object_type,e.title FROM ont_bindings b "
                "JOIN entities e ON e.id=b.object_type_id WHERE b.status='review' AND "
                + pred
                + " ORDER BY b.updated_at DESC LIMIT 100",
                bindings,
            )
        ]
        tasks = (
            [
                dict(r)
                for r in conn.execute(
                    "SELECT e.id,e.title,s.id AS scenario_id FROM scn_scenarios s JOIN relations r "
                    "ON r.source=s.project_id AND r.type='contains' JOIN entities e ON e.id=r.target "
                    "WHERE e.kind='task' AND e.status='review' AND " + pred + " ORDER BY e.updated_at DESC LIMIT 100",
                    bindings,
                )
            ]
            if "review.decide" in ctx.permissions
            else []
        )
        return InstanceResult(
            data={"proposals": list(proposals.values()), "mappings": mappings, "bindings": pending, "tasks": tasks}
        )


@capability(
    id="review.mapping_decide",
    version="1.0",
    title="审核外部源字段映射",
    summary="核对提交版本、原字段与当前结构，保留独立审核意见。",
    domain="review",
    intent="govern",
    effect="state_change",
    confirm="L3",
    permissions=["review.decide"],
    assistants=[],
    mcp=False,
    input=MappingDecision,
    output=InstanceResult,
    preconditions=[],
    idempotent=False,
    audit="metadata",
    limits={"timeout_s": 60, "max_result_bytes": 262144},
)
def decide(ctx: CapabilityContext, body: MappingDecision) -> InstanceResult:
    TenantTarget.require_local(ctx.principal, None)
    result = sources.mapping_action(
        body.source_id,
        body.mapping_id,
        sources.MappingAction(action=body.decision, expected_version=body.version, reason=body.reason),
    )
    return InstanceResult(data={"id": body.mapping_id, "status": result.get("status", body.decision)})
