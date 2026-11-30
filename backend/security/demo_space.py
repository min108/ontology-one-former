"""Provision isolated mirrors and mint role sessions with a live, auditable origin."""

import hashlib
import os
import time
from collections.abc import Iterator
from contextlib import closing, contextmanager

from fastapi import HTTPException
from pymysql.cursors import DictCursor

from backend import db
from backend.infra import migrations
from backend.security import directory, store
from backend.security.context import Principal, use_context

MIRRORS = {"demo-eqp": "中信装备", "demo-con": "中信建设"}
PERSONAS = {
    "modeler": ("建模师", "modeler"),
    "reviewer": ("审核官", "reviewer"),
    "analyst": ("应用人员", "analyst"),
    "owner": ("场景负责人", "modeler"),
    "steward": ("机构本体负责人", "modeler"),
    "viewer": ("查阅者", "viewer"),
}
ORIGIN_COOKIE = "ontology_demo_origin"
COOKIE_PATH = "/api/v2/demo"


def enabled() -> bool:
    return os.getenv("ONTOLOGY_DEMO_SPACE", "on").casefold() in {"on", "1", "true", "yes"}


def active_origin(cursor: DictCursor, session_id: str, tenant_id: str) -> dict | None:
    cursor.execute(
        "SELECT p.origin_session_id,p.origin_user_id,p.persona FROM "
        "demo_persona p JOIN sec_sessions os ON os.id=p.origin_session_id COLLATE utf8mb4_unicode_ci "
        "JOIN sec_users ou ON ou.id=os.user_id AND ou.id=p.origin_user_id "
        "COLLATE utf8mb4_unicode_ci JOIN sec_tenants oh ON oh.id=ou.home_tenant_id "
        "JOIN sec_tenants d ON d.id=p.tenant_id COLLATE utf8mb4_unicode_ci "
        "WHERE p.session_id=%s AND p.tenant_id=%s AND d.is_demo=1 AND d.status='active' "
        "AND oh.is_demo=0 AND oh.status='active' AND ou.is_active=1 AND "
        "os.revoked_at IS NULL AND os.expires_at>%s AND os.auth_version=ou.auth_version",
        (session_id, tenant_id, time.time()),
    )
    return cursor.fetchone()


def demo_identity(cursor: DictCursor, person: Principal) -> dict:
    origin = active_origin(cursor, person.session_id, person.tenant_id)
    if not origin:
        raise HTTPException(401, "演示身份已结束。")
    return {"persona": origin["persona"], "label": PERSONAS[origin["persona"]][0], "tenant_id": person.tenant_id}


def org_enabled(person: Principal) -> bool:
    if not enabled() or person.home_tenant_id != person.tenant_id:
        return False
    with use_context(person), closing(db.connect()) as conn:
        value = conn.execute("SELECT value FROM org_settings WHERE setting_key='demo_space_enabled'").fetchone()
    return not value or str(value[0]).lower() in {"true", "1"}


def database_name(control: str, tenant: str) -> str:
    if tenant not in MIRRORS:
        raise ValueError("Unknown demo institution")
    return (
        control.removesuffix("_control")[:31] + "_demo_" + hashlib.sha256((control + tenant).encode()).hexdigest()[:20]
    )


def provision(person: Principal, tenant: str) -> None:
    person = store.require_admin(person, superadmin=True)
    if not enabled() or tenant not in MIRRORS:
        raise HTTPException(403, "演示空间当前未开放。")
    name = MIRRORS[tenant]
    with directory.directory_lock():
        existing = store.get_tenant(tenant)
        if existing:
            if not existing["is_demo"] or existing["status"] != "active":
                raise HTTPException(409, "请核对演示机构的开通记录。")
            return
        with store.authorized_control_connection(person) as conn, conn.cursor() as cur:
            cur.execute(
                "SELECT * FROM sec_tenants WHERE name=%s AND category='subsidiary' AND is_demo=0 AND status='active'",
                (name,),
            )
            mirrors = cur.fetchall()
            if len(mirrors) != 1:
                raise HTTPException(409, "未找到唯一的对应正式机构。")
            original = mirrors[0]
            control = store._config()["database"]
            database = database_name(control, tenant)
            cur.execute(
                "INSERT INTO sec_tenants(id,name,category,org_id,db_name,status,"
                "created_at,short_name,level,is_demo,mirror_of) "
                "VALUES(%s,%s,'subsidiary',%s,%s,'provisioning',%s,%s,1,1,%s)",
                (tenant, name + "（演示）", tenant, database, time.time(), name, original["id"]),
            )
        try:
            migrations.provision_tenant(tenant, pending=True)
            with store.authorized_control_connection(person) as conn, conn.cursor() as cur:
                cur.execute(
                    "UPDATE sec_tenants SET status='active' WHERE id=%s AND is_demo=1 AND status='provisioning'",
                    (tenant,),
                )
                store._audit(cur, person, "demo_provision", tenant, "success", {})
        except Exception:
            with store.control_connection() as conn, conn.cursor() as cur:
                cur.execute(
                    "UPDATE sec_tenants SET status='provision_failed' WHERE id=%s AND status='provisioning'", (tenant,)
                )
            raise


def enter(origin: Principal, tenant: str, persona: str, *, baseline: bool = False) -> tuple[str, Principal]:
    origin = store.assert_principal_current(origin)
    target = store.get_tenant(tenant)
    if tenant not in MIRRORS or not target or not target.get("is_demo") or target["status"] != "active":
        raise HTTPException(404, "演示机构尚未装载。")
    if origin.home_tenant_id.startswith("demo-") or persona not in PERSONAS or not org_enabled(origin):
        raise HTTPException(403, "本机构当前无法进入这个演示空间。")
    if baseline:
        store.require_admin(origin, superadmin=True)
    label, role = PERSONAS[persona]
    owner = "baseline" if baseline else origin.user_id
    key = hashlib.sha256((tenant + ":" + owner + ":" + persona).encode()).hexdigest()[:24]
    uid = "DP-" + key
    username = "demo." + key
    with store.authorized_control_connection(origin) as conn, conn.cursor() as cur:
        stamp = time.time()
        # These accounts have no login secret. Only an authorized origin session can activate them.
        cur.execute(
            "INSERT INTO sec_users(id,username,display_name,home_tenant_id,role,"
            "password_hash,is_active,is_superadmin,must_change_password,auth_version,created_at,updated_at) "
            "VALUES(%s,%s,%s,%s,%s,'demo:session-only',1,0,0,1,%s,%s) ON DUPLICATE KEY UPDATE id=id",
            (
                uid,
                username,
                "演示基线预置 · " + label if baseline else "演示扮演 · " + label,
                tenant,
                role,
                stamp,
                stamp,
            ),
        )
        cur.execute("SELECT * FROM sec_users WHERE id=%s FOR UPDATE", (uid,))
        user = cur.fetchone()
        if (
            not user
            or user["home_tenant_id"] != tenant
            or user["role"] != role
            or not user["is_active"]
            or user["password_hash"] != "demo:session-only"
        ):
            raise HTTPException(409, "演示身份的登记资料已变更。")
        raw = store._new_session(cur, user, "演示基线预置" if baseline else "演示扮演", "", demo=True)
        cur.execute("SELECT id FROM sec_sessions WHERE token_hash=%s", (store.token_hash(raw),))
        sid = cur.fetchone()["id"]
        cur.execute(
            "INSERT INTO demo_persona VALUES(%s,%s,%s,%s,%s,%s)",
            (sid, origin.session_id, origin.user_id, tenant, persona, db.now()),
        )
        store._audit(cur, origin, "demo_enter", tenant, "success", {"persona": persona, "baseline": baseline})
    person = store.authenticate_session(raw, origin.request_id)
    if not person:
        raise HTTPException(403, "演示身份无法激活。")
    return raw, person[0]


@contextmanager
def baseline_actor(origin: Principal, tenant: str, persona: str) -> Iterator[Principal]:
    _, person = enter(origin, tenant, persona, baseline=True)
    try:
        with use_context(person):
            yield person
    finally:
        store.revoke_session(person, person.session_id)
