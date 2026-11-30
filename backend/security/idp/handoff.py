"""Reassign active business responsibilities in the same transaction as the directory receipt."""

import json
from typing import Literal

from fastapi import HTTPException
from pydantic import Field
from pymysql.cursors import DictCursor

from backend import db
from backend.asset_kinds import canonical_entity
from backend.core.errors import StrictModel
from backend.infra.migrations import database_name
from backend.security import directory, store
from backend.security.context import Principal
from backend.security.idp import workforce


class WorkforceHandoff(StrictModel):
    action: Literal["list", "transfer"]
    user_id: str = Field(min_length=1, max_length=64)
    kind: str = Field(default="", max_length=24)
    item_id: str = Field(default="", max_length=191)
    successor_id: str = Field(default="", max_length=64)
    confirm: bool = False


# Queries operate only on the directory-registered home database. Historical authors,
# review submitters, private conversations and personal reports are deliberately retained.
_SOURCES = {
    "module": ("SELECT id,name AS title FROM {d}.ont_modules WHERE owner_user_id=%s AND status='active'"),
    "maintainer": ("SELECT id,title FROM {d}.scn_scenarios WHERE maintainer_user_id=%s AND lifecycle<>'suspended'"),
    "element": (
        "SELECT m.entity_id AS id,e.title FROM {d}.entity_meta m JOIN {d}.entities e ON e.id=m.entity_id "
        "WHERE m.owner_user_id=%s AND e.kind<>'task' AND e.status NOT IN ('archived','discarded')"
    ),
    "task": (
        "SELECT id,title FROM {d}.entities WHERE kind='task' AND status NOT IN "
        "('completed','published','archived','discarded') AND (payload->>'$.owner_user_id'=%s "
        "OR payload->>'$.assignee_id'=%s)"
    ),
    "changeset": (
        "SELECT id,title FROM {d}.changesets WHERE assigned_to=%s AND status IN ('open','partially_applied')"
    ),
    "followup": ("SELECT id,description AS title FROM {d}.scn_followups WHERE owner_user_id=%s AND status='open'"),
    "ask_received": (
        "SELECT a.id,s.title FROM {d}.scn_asks a JOIN {d}.scn_scenarios s ON s.id=a.scenario_id "
        "WHERE a.assignee_id=%s AND a.status IN ('open','partly','expired')"
    ),
    "ask_sent": (
        "SELECT a.id,s.title FROM {d}.scn_asks a JOIN {d}.scn_scenarios s ON s.id=a.scenario_id "
        "WHERE a.asker_id=%s AND a.status IN ('open','partly','expired')"
    ),
}


def has_workspace(cur: DictCursor, database: str) -> bool:
    # A listed, never-opened tenant may legitimately have no business database.
    cur.execute("SELECT SCHEMA_NAME FROM information_schema.SCHEMATA WHERE SCHEMA_NAME=%s", (database,))
    return cur.fetchone() is not None


def responsibilities(cur: DictCursor, tenant: dict, user: str) -> list[dict]:
    database = database_name(tenant["db_name"])
    if not has_workspace(cur, database):
        return []
    items = []
    for kind, query in _SOURCES.items():
        sql = query.format(d=f"`{database}`")
        cur.execute(sql + " ORDER BY id FOR UPDATE", (user,) * sql.count("%s"))
        items.extend({"kind": kind, "id": str(row["id"]), "title": row["title"]} for row in cur.fetchall())
    return items


def retire_memberships(cur: DictCursor, tenant: dict, uid: str) -> None:
    database = database_name(tenant["db_name"])
    if not has_workspace(cur, database):
        return
    cur.execute(
        f"UPDATE `{database}`.scn_members SET status='left',ended_at=%s "
        "WHERE user_id=%s AND role<>'owner' AND status IN ('active','requested','invited')",
        (db.now(), uid),
    )


def _member(cur: DictCursor, d: str, scene: str, successor: str) -> None:
    cur.execute(
        f"SELECT role FROM {d}.scn_members WHERE scenario_id=%s AND user_id=%s AND status='active' FOR SHARE",
        (scene, successor),
    )
    if not cur.fetchone():
        raise HTTPException(422, "接手场景事项的人员须是这个场景的有效成员。")


def reassign(cur: DictCursor, d: str, b: WorkforceHandoff, target: dict) -> None:
    new, old, item, stamp = target["id"], b.user_id, b.item_id, db.now()
    if target["role"] == "viewer" and b.kind != "element":
        raise HTTPException(422, "所选人员当前角色不能办理这项工作。")
    if b.kind == "module":
        cur.execute(f"SELECT module_type FROM {d}.ont_modules WHERE id=%s FOR UPDATE", (item,))
        common = cur.fetchone()["module_type"] == "org_common"
        if common and target["role"] not in {"modeler", "admin"}:
            raise HTTPException(422, "公共部分负责人须是本机构建模师或管理员。")
        cur.execute(f"SELECT id FROM {d}.scn_scenarios WHERE module_id=%s FOR UPDATE", (item,))
        scene = cur.fetchone()
        if scene:
            sid = scene["id"]
            _member(cur, d, sid, new)
            cur.execute(
                f"UPDATE {d}.scn_members SET status='left',ended_at=%s WHERE scenario_id=%s AND user_id=%s",
                (stamp, sid, old),
            )
            cur.execute(f"UPDATE {d}.scn_members SET role='owner' WHERE scenario_id=%s AND user_id=%s", (sid, new))
            cur.execute(
                f"UPDATE {d}.scn_scenarios SET state_version=state_version+1,updated_at=%s,"
                "checkup=JSON_REMOVE(checkup,'$.transfer') WHERE id=%s",
                (stamp, sid),
            )
        cur.execute(f"UPDATE {d}.ont_modules SET owner_user_id=%s,updated_at=%s WHERE id=%s", (new, stamp, item))
    elif b.kind == "task":
        # Preserve the original work record and its version before changing only its assignment.
        cur.execute(f"SELECT * FROM {d}.entities WHERE id=%s FOR UPDATE", (item,))
        entity = cur.fetchone()
        entity["payload"] = json.loads(entity["payload"])
        entity = canonical_entity(entity)
        payload = dict(entity["payload"])
        for key in ("owner_user_id", "assignee_id"):
            if payload.get(key) == old:
                payload[key] = new
        payload["owner"] = target["display_name"]
        cur.execute(
            f"INSERT INTO {d}.versions(entity_id,version,snapshot,created_at,reason) VALUES(%s,%s,%s,%s,%s)",
            (item, entity["version"], json.dumps(entity, ensure_ascii=False), stamp, "办理责任交接"),
        )
        cur.execute(
            f"UPDATE {d}.entities SET payload=%s,version=version+1,updated_at=%s WHERE id=%s",
            (json.dumps(payload, ensure_ascii=False), stamp, item),
        )
        cur.execute(
            f"UPDATE {d}.entity_meta SET owner_user_id=%s,updated_at=%s WHERE entity_id=%s AND owner_user_id=%s",
            (new, stamp, item, old),
        )
    elif b.kind in {"ask_received", "ask_sent"}:
        cur.execute(f"SELECT scenario_id FROM {d}.scn_asks WHERE id=%s FOR UPDATE", (item,))
        _member(cur, d, cur.fetchone()["scenario_id"], new)
        assignment = "forwarded_from=assignee_id,assignee_id" if b.kind == "ask_received" else "asker_id"
        cur.execute(f"UPDATE {d}.scn_asks SET {assignment}=%s WHERE id=%s", (new, item))
    elif b.kind == "maintainer":
        _member(cur, d, item, new)
        cur.execute(
            f"UPDATE {d}.scn_scenarios SET maintainer_user_id=%s,state_version=state_version+1,"
            "updated_at=%s WHERE id=%s",
            (new, stamp, item),
        )
    else:
        table, column, key = {
            "changeset": ("changesets", "assigned_to", "id"),
            "element": ("entity_meta", "owner_user_id", "entity_id"),
            "followup": ("scn_followups", "owner_user_id", "id"),
        }[b.kind]
        if b.kind == "changeset" and target["role"] not in {"modeler", "admin"}:
            raise HTTPException(422, "建设方案须交接给有建设权限的人员。")
        cur.execute(f"UPDATE {d}.{table} SET {column}=%s,updated_at=%s WHERE {key}=%s", (new, stamp, item))


def process(actor: Principal, body: WorkforceHandoff) -> dict:
    actor = store.require_admin(actor)
    workforce.authorize(actor, actor.home_tenant_id)
    with directory.directory_lock(), store.authorized_control_connection(actor) as conn, conn.cursor() as cur:
        cur.execute("SELECT id,home_tenant_id FROM sec_users WHERE id=%s FOR UPDATE", (body.user_id,))
        source = cur.fetchone()
        if not source or (not actor.is_superadmin and source["home_tenant_id"] != actor.home_tenant_id):
            raise HTTPException(404, "找不到本机构可以办理的账户。")
        tenant = workforce.formal_tenant(cur, source["home_tenant_id"])
        workforce.authorize(actor, tenant["id"])
        pending = responsibilities(cur, tenant, source["id"])
        if body.action == "list":
            return {"items": pending}
        if not body.confirm or body.successor_id == source["id"]:
            raise HTTPException(422, "请选择另一位接手人并确认交接。")
        item = next((i for i in pending if (i["kind"], i["id"]) == (body.kind, body.item_id)), None)
        if not item:
            raise HTTPException(409, "此项责任已发生变化，请重新打开交接清单。")
        cur.execute(
            "SELECT id,display_name,role FROM sec_users WHERE id=%s AND home_tenant_id=%s AND is_active=1 FOR UPDATE",
            (body.successor_id, tenant["id"]),
        )
        successor = cur.fetchone()
        if not successor:
            raise HTTPException(422, "请选择本机构在用的接手账户。")
        d = "`" + database_name(tenant["db_name"]) + "`"
        reassign(cur, d, body, successor)
        cur.execute(
            f"INSERT INTO {d}.activities(entity_id,action,detail,actor,created_at) VALUES(%s,%s,%s,%s,%s)",
            (item["id"], "办理责任交接", successor["display_name"], actor.username, db.now()),
        )
        remaining = responsibilities(cur, tenant, source["id"])
        cur.execute(
            "UPDATE sec_user_identities SET handoff_pending=(employment<>'active' AND %s),"
            "updated_at=%s WHERE user_id=%s",
            (int(bool(remaining)), db.now(), source["id"]),
        )
        store._audit(
            cur,
            actor,
            "workforce_handoff",
            item["id"],
            "success",
            {"from": source["id"], "to": successor["id"], "kind": item["kind"], "institution": tenant["id"]},
        )
        return {"items": remaining, "transferred": item}
