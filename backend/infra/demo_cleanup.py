"""Clear explicitly confirmed synthetic workspaces, retaining the originating platform audit."""

import os
import shutil
from pathlib import Path

from fastapi import HTTPException

from backend import platform_io, storage
from backend.infra import migrations
from backend.security import demo_space, directory, store
from backend.security.context import Principal


def registered_database(control: str, row: dict) -> str:
    if row["id"] not in demo_space.MIRRORS or not row["is_demo"]:
        raise HTTPException(409, "该机构不是登记过的演示镜像。")
    expected = demo_space.database_name(control, row["id"])
    if row["db_name"] != expected:
        raise HTTPException(409, "演示镜像的数据库登记不符，请先核对目录。")
    return migrations.database_name(expected)


def preview(origin: Principal) -> dict:
    store.require_admin(origin, superadmin=True)
    if origin.home_tenant_id in demo_space.MIRRORS or not demo_space.enabled():
        raise HTTPException(403, "只有正式平台管理员可核对演示空间清理范围。")
    control = store._config()["database"]
    items = []
    with store.authorized_control_connection(origin) as conn, conn.cursor() as cur:
        for row in store.list_tenants():
            tenant = row["id"]
            if tenant not in demo_space.MIRRORS or row["status"] != "active":
                continue
            database = registered_database(control, row)
            cur.execute(
                f"SELECT (SELECT COUNT(*) FROM `{database}`.entities) AS entities,"
                f"(SELECT COUNT(*) FROM `{database}`.scn_scenarios) AS scenarios,"
                f"(SELECT COUNT(*) FROM `{database}`.artifacts) AS reports"
            )
            items.append({"tenant": tenant, "name": demo_space.MIRRORS[tenant], **cur.fetchone()})
    return {"items": items}


def clear_world(origin: Principal) -> dict:
    store.require_admin(origin, superadmin=True)
    control = store._config()["database"]
    marks = ",".join("%s" for _ in demo_space.MIRRORS)
    keys = tuple(demo_space.MIRRORS)
    base = Path(os.getenv("ONTOLOGY_STORAGE_ROOT", str(storage.REPOSITORY_ROOT / "data" / "tenants"))).absolute()
    with directory.directory_lock():
        with store.authorized_control_connection(origin) as conn, conn.cursor() as cur:
            cur.execute(
                "SELECT id,db_name,is_demo,status FROM sec_tenants WHERE id IN (" + marks + ") FOR UPDATE", keys
            )
            targets = cur.fetchall()
            for row in targets:
                registered_database(control, row)
                platform_io.reject_reparse_points(base / row["id"])
            cur.execute("UPDATE sec_tenants SET status='demo_clearing' WHERE is_demo=1 AND id IN (" + marks + ")", keys)
            cur.execute(
                "UPDATE sec_sessions s JOIN sec_users u ON s.user_id=u.id SET s.revoked_at=UNIX_TIMESTAMP() "
                "WHERE u.home_tenant_id IN (" + marks + ") AND s.revoked_at IS NULL",
                keys,
            )
            for name in (
                "fed_module_elements",
                "fed_module_relations",
                "fed_onboarding",
                "fed_alignments",
                "fed_conflicts",
            ):
                cur.execute(
                    "DELETE FROM "
                    + name
                    + " WHERE fed_module_id IN (SELECT id FROM fed_modules WHERE tenant_id IN ("
                    + marks
                    + "))",
                    keys,
                )
            cur.execute("DELETE FROM fed_modules WHERE tenant_id IN (" + marks + ")", keys)
            cur.execute("DELETE FROM fed_org_ontologies WHERE tenant_id IN (" + marks + ")", keys)
            cur.execute(
                "DELETE FROM fed_barriers WHERE a_tenant IN (" + marks + ") OR b_tenant IN (" + marks + ")", keys + keys
            )
            cur.execute(
                "DELETE FROM federation_links WHERE source_tenant_id IN ("
                + marks
                + ") OR target_tenant_id IN ("
                + marks
                + ")",
                keys + keys,
            )
            cur.execute(
                "DELETE FROM fed_group_elements WHERE release_id IN (SELECT id FROM fed_group_releases "
                "WHERE module_key='demo_core')"
            )
            cur.execute("DELETE FROM fed_group_releases WHERE module_key='demo_core'")
        # Each independently validated mirror can be retried after a process restart.
        # No formal database name or storage path comes from request input.
        for row in targets:
            tenant = row["id"]
            expected = registered_database(control, row)
            with store.authorized_control_connection(origin) as conn, conn.cursor() as cur:
                cur.execute(
                    "SELECT id FROM sec_tenants WHERE id=%s AND db_name=%s AND is_demo=1 AND status='demo_clearing'",
                    (tenant, expected),
                )
                if not cur.fetchone():
                    raise HTTPException(409, "演示机构状态已改变。")
                cur.execute(f"DROP DATABASE IF EXISTS `{expected}`")
            path = base / tenant
            platform_io.reject_reparse_points(path)
            if path.exists():
                shutil.rmtree(path)
            with store.authorized_control_connection(origin) as conn, conn.cursor() as cur:
                cur.execute(
                    "UPDATE sec_tenants SET status='demo_cleared' WHERE id=%s AND is_demo=1 AND status='demo_clearing'",
                    (tenant,),
                )
                store._audit(
                    cur, origin, "demo_clear", tenant, "success", {"scope": "whole_demo", "database_removed": True}
                )
    return {"status": "cleared", "institutions": len(targets)}
