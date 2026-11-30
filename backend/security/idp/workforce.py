"""Workforce-backed accounts. The HR roster owns home institution and employment status."""

import hashlib
import os
import time
import uuid

from fastapi import HTTPException
from pymysql.cursors import DictCursor

from backend import db
from backend.security import directory, store
from backend.security.context import Principal


def formal_tenant(cur: DictCursor, value: str) -> dict:
    cur.execute(
        "SELECT id,name,db_name FROM sec_tenants WHERE status='active' AND is_demo=0 "
        "AND (id=%s OR name=%s OR short_name=%s) ORDER BY id FOR UPDATE",
        (value, value, value),
    )
    rows = cur.fetchall()
    if len(rows) != 1:
        raise HTTPException(422, "人员所属机构与启用的正式机构目录无法唯一匹配。")
    return rows[0]


def employee(cur: DictCursor, number: str) -> dict | None:
    cur.execute(
        "SELECT i.*,u.username,u.display_name,u.home_tenant_id,u.role,u.auth_version,u.is_active,"
        "u.is_superadmin FROM sec_user_identities i JOIN sec_users u ON u.id=i.user_id COLLATE utf8mb4_unicode_ci "
        "WHERE i.employee_no=%s FOR UPDATE",
        (number,),
    )
    return cur.fetchone()


def create(cur: DictCursor, number: str, name: str, tenant: str, department: str, position: str, actor: str) -> str:
    uid = uuid.uuid4().hex
    username = "staff." + hashlib.sha256(number.encode()).hexdigest()[:20]
    stamp = time.time()
    cur.execute(
        "INSERT INTO sec_users(id,username,display_name,home_tenant_id,role,password_hash,is_active,is_superadmin,"
        "must_change_password,auth_version,created_at,updated_at) VALUES(%s,%s,%s,%s,'analyst',%s,1,0,0,1,%s,%s)",
        (uid, username, name, tenant, "workforce:password-unassigned", stamp, stamp),
    )
    cur.execute(
        "INSERT INTO sec_user_identities(user_id,employee_no,dept_snapshot,position_snapshot,employment,updated_at) "
        "VALUES(%s,%s,%s,%s,'active',%s)",
        (uid, number, department, position, db.now()),
    )
    store._default_grants(cur, uid, tenant, actor)
    return uid


def issue_session(issuer: str, claims: dict, user_agent: str, ip: str, request_id: str) -> str:
    issuer_hash = hashlib.sha256(issuer.encode()).hexdigest()
    sub = claims["sub"]

    def claim(env: str, default: str, limit: int) -> str:
        value = claims.get(os.getenv(env, default))
        return value.strip() if isinstance(value, str) and 0 < len(value.strip()) <= limit else ""

    number = claim("ONTOLOGY_OIDC_EMPLOYEE_CLAIM", "employee_number", 64)
    organization = claim("ONTOLOGY_OIDC_TENANT_CLAIM", "tenant_id", 100)
    with directory.directory_lock(), store.control_connection() as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT user_id,employee_no FROM sec_user_identities WHERE issuer_hash=%s AND idp_subject=%s FOR UPDATE",
            (issuer_hash, sub),
        )
        bound = cur.fetchone()
        if bound and number and number != bound["employee_no"]:
            raise HTTPException(403, "统一身份与现有工号映射不一致。")
        number = bound["employee_no"] if bound else number
        if not number:
            raise HTTPException(403, "本企业身份尚未与在职人员记录关联。")
        row = employee(cur, number)
        if row:
            if row["employment"] != "active" or not row["is_active"] or row["is_superadmin"]:
                raise HTTPException(403, "账户当前不能通过企业身份登录。")
            if row["idp_subject"] is not None and (row["issuer_hash"] != issuer_hash or row["idp_subject"] != sub):
                raise HTTPException(403, "工号已经关联到其他企业身份。")
            uid = row["user_id"]
            tenant = formal_tenant(cur, row["home_tenant_id"])
            if organization and formal_tenant(cur, organization)["id"] != tenant["id"]:
                raise HTTPException(403, "企业身份中的机构与人员记录不一致。")
        else:
            tenant = formal_tenant(cur, organization)
            uid = create(
                cur, number, claim("ONTOLOGY_OIDC_NAME_CLAIM", "name", 120) or number, tenant["id"], "", "", "oidc"
            )
        cur.execute(
            "UPDATE sec_user_identities SET issuer_hash=%s,idp_subject=%s,updated_at=%s WHERE user_id=%s",
            (issuer_hash, sub, db.now(), uid),
        )
        cur.execute("SELECT * FROM sec_users WHERE id=%s FOR UPDATE", (uid,))
        user = cur.fetchone()
        raw = store._new_session(cur, user, user_agent, ip)
        store._audit(cur, None, "oidc_login", uid, "success", {"institution": tenant["id"]}, request_id=request_id)
        return raw


def invalidate(cur: DictCursor, uid: str) -> None:
    cur.execute("UPDATE sec_sessions SET revoked_at=UNIX_TIMESTAMP() WHERE user_id=%s AND revoked_at IS NULL", (uid,))


def authorize(actor: Principal, tenant_id: str) -> None:
    if (
        actor.home_tenant_id != actor.tenant_id
        or actor.session_id.startswith("DMS-")
        or (not actor.is_superadmin and actor.home_tenant_id != tenant_id)
    ):
        raise HTTPException(403, "人员清单仅限有管理权限的正式机构。")
