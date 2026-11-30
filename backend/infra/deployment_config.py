"""Migrate non-secret site configuration using an authenticated, stopped deployment."""

import hashlib
import json
import os
import re
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path

from fastapi import HTTPException

from backend import db, platform_io, skill_harness
from backend.api.v2.orgs import OrgManageInput
from backend.capabilities.context import CapabilityContext
from backend.domains.federation import governance, model
from backend.domains.federation.common import steward
from backend.infra import migrations
from backend.infra.portable_settings import Domain, Institution, ModelTiers, Role, Settings, SiteConfig
from backend.maintenance import runtime_guard
from backend.security import directory, store
from backend.security.context import Principal, use_context

SECTIONS = ("organizations", "domains", "settings", "models", "roles")
REASON = "经总部管理员预览确认的部署配置迁移"


def authorized(raw: str) -> Principal:
    session = store.authenticate_session(raw, "deployment-config")
    if not session:
        raise HTTPException(401, "部署管理会话已失效。")
    person = store.require_admin(session[0], superadmin=True)
    if person.tenant_id != "hq" or person.home_tenant_id != "hq" or person.session_id.startswith("DMS-"):
        raise HTTPException(403, "请使用正式总部的专用管理员会话。")
    return person


def model_names(tenant: str) -> ModelTiers:
    env = skill_harness._environment_configuration()
    if env is not None:
        return ModelTiers(model=env["model"], deep_model=env.get("deep_model"))
    root = Path(os.environ.get("ONTOLOGY_STORAGE_ROOT", str(Path(__file__).resolve().parents[2] / "data/tenants")))
    path = root / tenant / "data/runtime/harness.json"
    platform_io.reject_reparse_points(path)
    if not path.exists():
        return ModelTiers(model=skill_harness.DEFAULT_MODEL)
    with platform_io.secure_open(path, "rb", require_private=True) as stream:
        raw = stream.read(16385)
    if len(raw) > 16384:
        raise ValueError("本机构已存模型配置超过上限。")
    value = json.loads(raw)
    return ModelTiers(model=value["model"], deep_model=value.get("deep_model"))


def snapshot(person: Principal) -> SiteConfig:
    # Only use directory-owned database IDs. Never serialize complete setting, identity or provider rows.
    store.require_admin(person, superadmin=True)
    if person.tenant_id != "hq" or person.home_tenant_id != "hq":
        raise HTTPException(403, "需要正式总部管理会话。")
    rows = {
        row["id"]: row for row in store.list_tenants() if not row["is_demo"] and row["status"] in ("active", "disabled")
    }
    orgs = {
        k: Institution.model_validate({field: r[field] for field in Institution.model_fields}) for k, r in rows.items()
    }
    settings, models = {}, {}
    with store.control_connection() as conn, conn.cursor() as cur:
        cur.execute("SELECT table_schema AS name FROM information_schema.tables WHERE table_name='org_settings'")
        present = {r["name"] for r in cur.fetchall()}
        for tid, row in sorted(rows.items()):
            if not re.fullmatch(r"[a-z][a-z0-9_-]{0,63}", tid):
                raise ValueError("机构编号无法迁移。")
            if row["status"] != "active":
                continue
            models[tid] = model_names(tid)
            database = migrations.database_name(row["db_name"])
            allowed = Settings.model_fields
            pairs = {}
            if database in present:
                marks = ",".join(["%s"] * len(allowed))
                cur.execute(
                    f"SELECT setting_key,value FROM `{database}`.org_settings WHERE setting_key IN ({marks})",
                    tuple(allowed),
                )
                pairs = {s["setting_key"]: json.loads(s["value"]) for s in cur.fetchall()}
            settings[tid] = Settings.model_validate(pairs)
        cur.execute("SELECT code,name,status FROM fed_domains ORDER BY code")
        domains = {r["code"]: Domain(name=r["name"], status=r["status"]) for r in cur.fetchall()}
        cur.execute(
            "SELECT id,username,home_tenant_id,role,duties FROM sec_users "
            "WHERE is_active=1 AND is_superadmin=0 ORDER BY username"
        )
        users = {r["id"]: r for r in cur.fetchall() if r["home_tenant_id"] in orgs}
        cur.execute("SELECT user_id,tenant_id,access FROM sec_grants ORDER BY user_id,tenant_id")
        grants: dict[str, dict] = {}
        for rec in cur.fetchall():
            if rec["user_id"] in users and rec["tenant_id"] in orgs:
                grants.setdefault(rec["user_id"], {})[rec["tenant_id"]] = rec["access"]
    roles = {
        u["username"]: Role(
            institution=u["home_tenant_id"],
            role=u["role"],
            group_steward="group_steward" in json.loads(u["duties"]),
            grants=grants.get(uid, {}),
        )
        for uid, u in users.items()
    }
    return SiteConfig(organizations=orgs, domains=domains, settings=settings, models=models, roles=roles)


def document(config: SiteConfig) -> bytes:
    return (
        json.dumps(config.model_dump(exclude_none=False), ensure_ascii=False, sort_keys=True, indent=2) + "\n"
    ).encode()


def preview(wanted: SiteConfig, now: SiteConfig, sections: Sequence[str], owner: Principal) -> dict:
    if not sections or set(sections) - set(SECTIONS):
        raise ValueError("配置类别无效。")
    changes, blocked = [], []
    for group in SECTIONS:
        if group not in sections:
            continue
        for key, new in sorted(getattr(wanted, group).items()):
            previous = getattr(now, group).get(key)
            if group == "roles" and (not previous or previous.institution != new.institution):
                blocked.append(f"{key} 须先在目标机构开通或导入相同的人员账号。")
                continue
            if group == "organizations" and not previous and not re.fullmatch(r"org-[a-f0-9]{8}", key):
                blocked.append(f"{key} 不是目标部署认得的预置机构。")
                continue
            if (
                group in ("settings", "models")
                and "organizations" not in sections
                and (key not in now.organizations or now.organizations[key].status != "active")
            ):
                blocked.append(f"{key} 须先建立并启用目标机构。")
                continue
            if (
                group == "roles"
                and "organizations" not in sections
                and any(
                    target not in now.organizations or now.organizations[target].status != "active"
                    for target in new.grants
                    if not previous or previous.grants.get(target) != new.grants[target]
                )
            ):
                blocked.append(f"{key} 的授权引用尚未开通的目标机构。")
            if previous == new:
                continue
            if group == "domains" and "group_steward" not in owner.duties:
                blocked.append("变更领域地图须由已获集团治理职责的总部管理员确认。")
            if group == "models" and skill_harness._environment_configuration() is not None:
                blocked.append(f"{key} 的模型档位由目标部署环境管理。")
            changes.append(
                {
                    "section": group,
                    "key": key,
                    "before": previous.model_dump() if previous else None,
                    "after": new.model_dump(),
                }
            )
    receipt = {
        "operator": owner.username,
        "sections": sorted(set(sections)),
        "changes": changes,
        "blocked": sorted(set(blocked)),
    }
    receipt["preview_hash"] = hashlib.sha256(
        document(wanted) + document(now) + json.dumps(receipt, sort_keys=True).encode()
    ).hexdigest()
    return receipt


@contextmanager
def workspace(raw: str, actor: Principal, tenant: str) -> Iterator[Principal]:
    if tenant != actor.tenant_id:
        store.switch_workspace(actor, tenant)
    current = store.authenticate_session(raw, "deployment-config")
    if not current:
        raise HTTPException(401, "管理会话已失效。")
    try:
        with use_context(current[0]):
            yield current[0]
    finally:
        if tenant != actor.tenant_id:
            store.switch_workspace(current[0], actor.tenant_id)


def org_depth(wanted: SiteConfig, key: str) -> int:
    level = 0
    parent = wanted.organizations[key].parent_id
    while parent:
        level += 1
        parent = wanted.organizations[parent].parent_id
    return level


def change_orgs(actor: Principal, wanted: SiteConfig, keys: list[str]) -> None:
    actual = {r["id"]: r for r in store.list_tenants()}
    for key in sorted(keys, key=lambda k: org_depth(wanted, k)):
        org = wanted.organizations[key]
        fields = org.model_dump(exclude={"status"})
        old = actual.get(key)
        if old is None:
            directory.manage(actor, OrgManageInput(action="create", **fields), portable_id=key)
        else:
            if old["status"] == "disabled":
                directory.manage(actor, OrgManageInput(action="enable", org_id=key, reason=REASON))
            diff = {k: v for k, v in fields.items() if old[k] != v}
            if diff:
                directory.manage(actor, OrgManageInput(action="update", org_id=key, reason=REASON, **diff))


def change_roles(actor: Principal, wanted: SiteConfig, now: SiteConfig, keys: list[str]) -> None:
    users = {row["username"]: row for row in store.list_users(actor)}
    previous_grants = {(r["user_id"], r["tenant_id"]): r["id"] for r in store.list_grants(actor)}
    for key in keys:
        mode, old = wanted.roles[key], now.roles[key]
        uid = users[key]["id"]
        if mode.role != old.role:
            store.update_user(actor, uid, {"role": mode.role, "reason": REASON})
        if mode.group_steward != old.group_steward:
            governance.duties(
                CapabilityContext(actor), model.Duty(user_id=uid, enabled=mode.group_steward, reason=REASON)
            )
        for tid in old.grants.keys() - mode.grants.keys():
            store.revoke_grant(actor, previous_grants[uid, tid])
        for tid, access in mode.grants.items():
            if old.grants.get(tid) != access:
                store.grant_access(actor, uid, tid, access, REASON)


def synchronize(raw: str, wanted: SiteConfig, sections: Sequence[str], expected: str | None = None) -> dict:
    with runtime_guard(shared=False):
        actor = authorized(raw)
        now = snapshot(actor)
        plan = preview(wanted, now, sections, actor)
        if expected is None:
            return plan
        if plan["blocked"] or expected != plan["preview_hash"]:
            raise ValueError("预览已变化或存在待处理项，请重新核对。")
        groups = {key: [r["key"] for r in plan["changes"] if r["section"] == key] for key in SECTIONS}
        # Provisioning includes independent MySQL DDL. Each operation is durable and idempotent.
        # A retry plans just the remaining differences against the actual stopped deployment.
        with use_context(actor):
            change_orgs(actor, wanted, groups["organizations"])
            if groups["domains"]:
                steward(actor)
            for key in groups["domains"]:
                governance.domain(CapabilityContext(actor), model.Domain(code=key, **wanted.domains[key].model_dump()))
            for key in groups["settings"]:
                migrations.provision_tenant(key)
                row = store.get_tenant(key)
                database = migrations.database_name(row["db_name"])
                with store.authorized_control_connection(actor) as conn, conn.cursor() as cur:
                    for name, value in wanted.settings[key].model_dump().items():
                        if value is None:
                            cur.execute(f"DELETE FROM `{database}`.org_settings WHERE setting_key=%s", (name,))
                        else:
                            cur.execute(
                                f"INSERT INTO `{database}`.org_settings(setting_key,value,updated_by,updated_at) "
                                "VALUES(%s,%s,%s,%s) ON DUPLICATE KEY UPDATE value=VALUES(value),"
                                "updated_by=VALUES(updated_by),updated_at=VALUES(updated_at)",
                                (name, json.dumps(value), actor.user_id, db.now()),
                            )
                    store._audit(cur, actor, "config_settings", key, "success", {"fields": list(Settings.model_fields)})
            for key in groups["models"]:
                with workspace(raw, actor, key):
                    current = skill_harness._configuration()
                    names = wanted.models[key]
                    skill_harness._save_configuration(
                        skill_harness.HarnessConfiguration(
                            base_url=current["base_url"], model=names.model, deep_model=names.deep_model
                        )
                    )
            change_roles(actor, wanted, now, groups["roles"])
            for key in sorted(groups["organizations"], key=lambda k: -org_depth(wanted, k)):
                if wanted.organizations[key].status == "disabled":
                    directory.manage(actor, OrgManageInput(action="disable", org_id=key, reason=REASON))
        final = preview(wanted, snapshot(actor), sections, actor)
        if final["changes"] or final["blocked"]:
            raise ValueError("部分配置尚未一致，请重新预览剩余差异。")
        return {"applied": len(plan["changes"]), "preview_hash": expected, "remaining": 0}
