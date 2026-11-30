"""Governed assistant operations on existing receipts, attachments, packages and group grants."""

from contextlib import closing

from pydantic import Field, JsonValue

from backend.assistant.models import ConversationId
from backend.capabilities.context import CapabilityContext, TenantTarget
from backend.capabilities.object_models import InstanceResult
from backend.capabilities.objects import mutation
from backend.capabilities.read import read_capability
from backend.core.errors import ApiError, StrictModel
from backend.infra.runtime_services import scripts_disabled
from backend.security import visibility


class ReceiptId(ConversationId):
    receipt_id: str = Field(min_length=1, max_length=64)


class AttachmentId(ConversationId):
    attachment_id: str = Field(min_length=1, max_length=64)


class Find(StrictModel):
    q: str = Field(default="", max_length=200)
    limit: int = Field(default=20, ge=1, le=50)


class Skill(StrictModel):
    skill_id: str = Field(min_length=1, max_length=191)


class SkillInput(Skill):
    input: JsonValue


@read_capability("object.requery", "按原回执重新查询", ReceiptId, InstanceResult, assistants=["builder", "analyst"])
def requery(ctx: CapabilityContext, body: ReceiptId) -> InstanceResult:
    from backend.assistant.receipts import requery

    return InstanceResult(data=requery(ctx.principal, body.conversation_id, body.receipt_id))


@mutation("attachment.promote", "将附件登记为业务原件", AttachmentId, "source.submit")
def promote(ctx: CapabilityContext, body: AttachmentId) -> InstanceResult:
    from backend.assistant.attachments import promote

    return InstanceResult(data=promote(ctx, body.conversation_id, body.attachment_id))


@read_capability("skill.list", "查看已发布技能", Find, InstanceResult, assistants=["builder", "analyst"])
def shelf(ctx: CapabilityContext, body: Find) -> InstanceResult:
    TenantTarget.require_local(ctx.principal, None)
    with closing(ctx.connection_factory()) as conn:
        scope = visibility.scope_for(conn, published_only=True)
        where, params = scope.predicate("e")
        rows = conn.execute(
            "SELECT e.id,e.title,e.summary,e.status,e.version FROM entities e JOIN "
            "skill_documents d ON d.entity_id=e.id "
            "WHERE " + where + " AND e.kind='skill' AND LOCATE(?,e.title)>0 ORDER BY e.title,e.id LIMIT ?",
            [*params, body.q, body.limit],
        ).fetchall()
        return InstanceResult(data={"items": [dict(r) for r in rows], "total": len(rows)})


def current_skill(ctx: CapabilityContext, ident: str) -> dict:
    from backend import skills

    TenantTarget.require_local(ctx.principal, None)
    with closing(ctx.connection_factory()) as conn:
        visibility.visible_entity(conn, ident, scope=visibility.scope_for(conn, published_only=True))
    return skills.load_skill(ident)


@read_capability("skill.get", "阅读已发布技能", Skill, InstanceResult, assistants=["builder", "analyst"])
def skill(ctx: CapabilityContext, body: Skill) -> InstanceResult:
    record = current_skill(ctx, body.skill_id)
    return InstanceResult(
        data={
            "id": record["skill_id"],
            "version": record["version"],
            "digest": record["digest"],
            "inputs": record["manifest"]["inputs"],
            "outputs": record["manifest"]["outputs"],
            "scripts_disabled": scripts_disabled(record["manifest"]),
        }
    )


@read_capability("skill.execute", "执行已发布的只读技能", SkillInput, InstanceResult, assistants=["builder", "analyst"])
def execute(ctx: CapabilityContext, body: SkillInput) -> InstanceResult:
    from backend.agent_tools import SessionToolBridge

    record = current_skill(ctx, body.skill_id)
    if scripts_disabled(record["manifest"]):
        raise ApiError("SANDBOX_UNAVAILABLE", "站点已关闭技能脚本执行。")
    bridge = SessionToolBridge(ctx.principal, skill_ids=[body.skill_id])
    result = bridge.invoke_local("skill_execute", body.model_dump())
    if result.get("status") == "error":
        raise ApiError("PRECONDITION_FAILED", "技能未完成隔离执行，请检查入口、输入和运行环境。")
    return InstanceResult(data={"id": body.skill_id, "version": result["version"], "value": result.get("output")})


@read_capability(
    "federation.search",
    "查阅已授权的集团目录",
    Find,
    InstanceResult,
    permissions=["federation.read"],
    assistants=["builder", "analyst"],
)
def group(ctx: CapabilityContext, body: Find) -> InstanceResult:
    from backend import federation

    TenantTarget.require_local(ctx.principal, None)
    result = federation.search(q=body.q, kind="", status="published", tenant_id="", page=1, page_size=body.limit)
    return InstanceResult(
        data={
            "items": [
                {k: r.get(k) for k in ("id", "tenant_id", "title", "kind", "version") if k in r}
                for r in result["items"]
            ],
            "total": result["total"],
        }
    )
