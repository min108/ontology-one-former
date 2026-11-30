"""Page-only administration of the enterprise personnel roster."""

from backend.capabilities.context import CapabilityContext
from backend.capabilities.object_models import InstanceResult
from backend.capabilities.registry import capability
from backend.security.idp import handoff, roster


@capability(
    id="user.import",
    version="1.0",
    title="导入人员清单",
    summary="预览并确认员工入职、资料变化及离职。",
    domain="user",
    intent="govern",
    effect="state_change",
    confirm="L3",
    permissions=["admin.users"],
    assistants=[],
    mcp=False,
    input=roster.RosterImport,
    output=InstanceResult,
    preconditions=[],
    idempotent=False,
    audit="metadata",
    limits={"timeout_s": 120, "max_result_bytes": 2097152},
)
def import_users(ctx: CapabilityContext, body: roster.RosterImport) -> InstanceResult:
    return InstanceResult(data=roster.process(ctx.principal, body))


@capability(
    id="user.handoff",
    version="1.0",
    title="办理责任交接",
    summary="查看在办事项并逐项指定同机构接手人。",
    domain="user",
    intent="govern",
    effect="state_change",
    confirm="L3",
    permissions=["admin.users"],
    assistants=[],
    mcp=False,
    input=handoff.WorkforceHandoff,
    output=InstanceResult,
    preconditions=[],
    idempotent=False,
    audit="metadata",
    limits={"timeout_s": 120, "max_result_bytes": 2097152},
)
def handoff_items(ctx: CapabilityContext, body: handoff.WorkforceHandoff) -> InstanceResult:
    return InstanceResult(data=handoff.process(ctx.principal, body))
