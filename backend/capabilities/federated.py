"""Registered group governance. High-impact decisions are page-only, including the bounded sharing policy."""

from collections.abc import Callable

from backend.capabilities.context import CapabilityContext
from backend.capabilities.object_models import InstanceResult
from backend.capabilities.read import EmptyInput
from backend.capabilities.registry import capability
from backend.core.errors import ApiError, StrictModel
from backend.domains.federation import catalog, governance, model, onboarding
from backend.domains.federation.common import control


def declare(
    ident: str,
    title: str,
    contract: type[StrictModel],
    permission: str = "",
    level: str = "L0",
    *,
    external: bool = False,
) -> Callable:
    return capability(
        id=ident,
        version="1.0",
        title=title,
        summary=title + "，复核机构授权、共享级别与集团治理职责。",
        domain=ident.split(".")[0],
        intent="analyze" if external else "read" if level == "L0" else "govern",
        effect="external_read" if external else "read" if level == "L0" else "state_change",
        confirm=level,
        permissions=[permission] if permission else [],
        assistants=["analyst"] if external else [],
        mcp=False,
        input=contract,
        output=InstanceResult,
        preconditions=[],
        idempotent=level == "L0",
        audit="metadata",
        limits={"timeout_s": 90, "max_result_bytes": 2097152},
    )


@declare("fedmodule.workspace", "查看机构接入工作台", EmptyInput)
def work(ctx: CapabilityContext, body: EmptyInput) -> InstanceResult:
    return InstanceResult(data=onboarding.work(ctx))


@declare("fedmodule.register", "登记机构发布版本", model.Register, "build.edit", "L2")
@declare("fedmodule.update", "同步新的机构发布版本", model.Register, "build.edit", "L2")
def register(ctx: CapabilityContext, body: model.Register) -> InstanceResult:
    return InstanceResult(data=onboarding.register(ctx, body))


@declare("alignment.suggest", "查看对齐候选与接入详情", model.Batch)
def suggestions(ctx: CapabilityContext, body: model.Batch) -> InstanceResult:
    with control(ctx.principal) as conn:
        return InstanceResult(data=onboarding.display_batch(conn, ctx.principal, body.batch_id))


@declare("alignment.accept", "确认本机构对齐关系", model.Align, "build.edit", "L2")
def accept(ctx: CapabilityContext, body: model.Align) -> InstanceResult:
    return InstanceResult(data=onboarding.accept(ctx, body))


@declare("conflict.propose", "提出冲突处置", model.Resolution, "build.edit", "L2")
def propose(ctx: CapabilityContext, body: model.Resolution) -> InstanceResult:
    return InstanceResult(data=onboarding.resolve(ctx, body))


@declare("alignment.ratify", "审定集团对齐", model.Ratify, "federation.steward", "L3")
def ratify(ctx: CapabilityContext, body: model.Ratify) -> InstanceResult:
    return InstanceResult(data=onboarding.ratify(ctx, body, conflict=False))


@declare("conflict.resolve", "裁决集团冲突", model.Ratify, "federation.steward", "L3")
def resolve(ctx: CapabilityContext, body: model.Ratify) -> InstanceResult:
    return InstanceResult(data=onboarding.ratify(ctx, body, conflict=True))


@declare("fedmodule.submit", "提交集团审核", model.Action, "build.edit", "L2")
def submit(ctx: CapabilityContext, body: model.Action) -> InstanceResult:
    return InstanceResult(data=onboarding.submit(ctx, body))


@declare("onboarding.review", "审核接入与拼入集团", model.Decide, "federation.steward", "L3")
def review(ctx: CapabilityContext, body: model.Decide) -> InstanceResult:
    return InstanceResult(data=onboarding.decide(ctx, body))


@declare("fedmodule.request_withdraw", "撤回已接入的组成部分", model.Withdraw, "build.edit", "L2")
def withdraw(ctx: CapabilityContext, body: model.Withdraw) -> InstanceResult:
    return InstanceResult(data=onboarding.withdraw(ctx, body.module_id, body.reason))


@declare("sharing.set_level", "变更组成部分共享级别", model.Share, "build.edit", "L3")
def share(ctx: CapabilityContext, body: model.Share) -> InstanceResult:
    return InstanceResult(data=governance.sharing(ctx, body))


@declare("sharing.register_purpose", "登记明细查询用途", model.Purpose, "federation.steward", "L3")
def purpose(ctx: CapabilityContext, body: model.Purpose) -> InstanceResult:
    return InstanceResult(data=governance.purpose(ctx, body))


@declare("barrier.manage", "设置信息隔离墙", model.Barrier, "federation.steward", "L3")
def wall(ctx: CapabilityContext, body: model.Barrier) -> InstanceResult:
    return InstanceResult(data=governance.barrier(ctx, body))


@declare("domainmap.manage", "维护集团领域地图", model.Domain, "federation.steward", "L3")
def domain(ctx: CapabilityContext, body: model.Domain) -> InstanceResult:
    return InstanceResult(data=governance.domain(ctx, body))


@declare("groupcore.manage", "建设集团核心标准", model.Core, "federation.steward", "L3")
def core(ctx: CapabilityContext, body: model.Core) -> InstanceResult:
    if body.action == "draft" and body.key and not body.release_id:
        return InstanceResult(data=governance.core_draft(ctx, body.key, body.reason))
    if body.action == "submit_release" and not body.key and not body.release_id:
        return InstanceResult(data=governance.core_candidate(ctx, body.reason))
    if body.action == "publish" and body.release_id and not body.key:
        return InstanceResult(
            data=governance.core_publish(ctx, model.CorePublish(release_id=body.release_id, reason=body.reason))
        )
    if body.action == "prepare" and not body.release_id and not body.key:
        return InstanceResult(data=governance.core_seed(ctx, model.CoreSeed(reason=body.reason)))
    raise ApiError("VALIDATION_FAILED")


@declare("user.group_duty", "办理集团治理职责", model.Duty, "admin.org", "L3")
def duty(ctx: CapabilityContext, body: model.Duty) -> InstanceResult:
    return InstanceResult(data=governance.duties(ctx, body))


@declare("federation.graph", "查看集团大本体图与目录", model.GroupCatalog)
def graph(ctx: CapabilityContext, body: model.GroupCatalog) -> InstanceResult:
    return InstanceResult(data=catalog.catalog(ctx, body))


@declare("federation.query", "按集团接口查询授权机构", model.Query, "federation.read", external=True)
def query(ctx: CapabilityContext, body: model.Query) -> InstanceResult:
    return InstanceResult(data=catalog.query(ctx, body))
