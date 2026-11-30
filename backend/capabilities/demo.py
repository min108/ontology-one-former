"""Synthetic world administration and discovery. Session cookies stay in the REST binding."""

from contextlib import closing
from typing import Literal

from backend import db, demo_pack
from backend.capabilities.context import CapabilityContext
from backend.capabilities.object_models import InstanceResult
from backend.capabilities.read import EmptyInput, read_capability
from backend.capabilities.registry import capability
from backend.core.errors import ApiError, StrictModel
from backend.security import demo_space, store


class ManagePack(StrictModel):
    tenant: demo_space.MirrorId | Literal["world"]
    action: Literal["load", "restore", "clear", "connect_construction"]
    confirm: Literal[True]


class DemoSettings(StrictModel):
    enabled: bool
    blocking_questions: bool = False


@read_capability("demo.spaces", "查看可进入的演示机构", EmptyInput, InstanceResult)
def list_spaces(ctx: CapabilityContext, _body: EmptyInput) -> InstanceResult:
    person = ctx.principal
    acting = person.session_id.startswith("DMS-")
    enabled = demo_space.enabled()
    permitted = enabled and (acting or demo_space.org_enabled(person))
    tenants = (
        {r["id"]: r for r in store.list_tenants() if r.get("is_demo") and r["id"] in demo_space.MIRRORS}
        if permitted or person.is_superadmin
        else {}
    )
    with closing(ctx.connection_factory()) as conn:
        val = conn.execute("SELECT value FROM org_settings WHERE setting_key='cq_blocking_default'").fetchone()
        blocking = bool(val and str(val[0]).lower() in {"true", "1"})
    items = []
    for ident, name in demo_space.MIRRORS.items():
        if not person.is_superadmin and (ident not in tenants or not permitted):
            continue
        current = tenants.get(ident, {})
        status = "empty"
        counts = {}
        if current.get("status") == "active":
            with store.control_connection() as conn, conn.cursor() as cur:
                cur.execute(
                    "SELECT action,details FROM sec_audit WHERE resource=%s AND action IN "
                    "('demo_load','demo_clear') AND outcome='success' ORDER BY id DESC LIMIT 1",
                    (ident,),
                )
                row = cur.fetchone()
            if row and row["action"] == "demo_load":
                import json

                status = "ready"
                counts = json.loads(row["details"]).get("counts", {})
            elif row:
                status = "archived"
        if not person.is_superadmin and status != "ready":
            continue
        items.append({"tenant": ident, "name": name, "status": status, "rows": counts})
    return InstanceResult(
        data={
            "enabled": enabled,
            "permitted": permitted,
            "blocking_questions": blocking,
            "items": items,
            "personas": [{"id": key, "label": label} for key, (label, _) in demo_space.PERSONAS.items()],
            "manage": person.is_superadmin and not acting,
        }
    )


@read_capability("demo.clear_preview", "核对演示空间清理范围", EmptyInput, InstanceResult, permissions=["admin.demo"])
def clear_preview(ctx: CapabilityContext, _body: EmptyInput) -> InstanceResult:
    from backend.infra.demo_cleanup import preview

    return InstanceResult(data=preview(ctx.principal))


@capability(
    id="demo.manage_pack",
    version="1.0",
    title="装载或清理演示资料",
    summary="校验随安装包提供的合成资料并登记核对结果。",
    domain="demo",
    intent="govern",
    effect="state_change",
    confirm="L2",
    permissions=["admin.demo"],
    assistants=[],
    mcp=False,
    input=ManagePack,
    output=InstanceResult,
    preconditions=[],
    idempotent=False,
    audit="metadata",
    limits={"timeout_s": 600, "max_result_bytes": 262144},
)
def manage_pack(ctx: CapabilityContext, body: ManagePack) -> InstanceResult:
    return InstanceResult(data=demo_pack.run(ctx.principal, body.tenant, body.action))


@capability(
    id="demo.settings",
    version="1.0",
    title="保存本机构演示设置",
    summary="管理演示入口及新增必答问题的阻断默认值。",
    domain="demo",
    intent="govern",
    effect="state_change",
    confirm="L2",
    permissions=["admin.demo"],
    assistants=[],
    mcp=False,
    input=DemoSettings,
    output=InstanceResult,
    preconditions=[],
    idempotent=False,
    audit="metadata",
    limits={"timeout_s": 30, "max_result_bytes": 4096},
    transactional=True,
)
def settings(ctx: CapabilityContext, body: DemoSettings) -> InstanceResult:
    if ctx.principal.home_tenant_id != ctx.principal.tenant_id or not demo_space.enabled():
        raise ApiError("PERMISSION_DENIED")
    conn = ctx.require_transaction()
    for key, val in {"demo_space_enabled": body.enabled, "cq_blocking_default": body.blocking_questions}.items():
        conn.execute(
            "INSERT INTO org_settings VALUES(?,?,?,?) ON DUPLICATE KEY UPDATE value=VALUES(value),"
            "updated_by=VALUES(updated_by),updated_at=VALUES(updated_at)",
            (key, "true" if val else "false", ctx.principal.user_id, db.now()),
        )
    return InstanceResult(data=body.model_dump())


@read_capability("showcase.read", "查看演示空间的实时导览", EmptyInput, InstanceResult)
def showcase(ctx: CapabilityContext, _body: EmptyInput) -> InstanceResult:
    from backend.domains import showcase as presentation

    return InstanceResult(data=presentation.read(ctx))
