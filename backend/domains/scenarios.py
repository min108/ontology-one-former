"""Institution-local scenario dossiers, with live membership and one optimistic state version."""

import hashlib
import json
import uuid
from collections import Counter
from contextlib import closing

from backend import db
from backend.capabilities.context import CapabilityContext, TenantTarget
from backend.capabilities.scenario_models import ScenarioId, ScenarioVersion
from backend.core.errors import ApiError
from backend.kernel import bindings, elements, metadata, modules
from backend.security import store, visibility
from backend.security.context import Principal
from backend.security.permissions import PermissionScope, permissions_for

STEPS = ("说清业务", "找准问题", "明确用法", "补齐要素", "落地并入")


def dump(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def read_json(value: object) -> object:
    return json.loads(value) if isinstance(value, str) else value


def scoped(
    conn: db.Connection, principal: Principal, ident: str, *, lock: bool = False
) -> tuple[dict, PermissionScope]:
    row = conn.execute("SELECT * FROM scn_scenarios WHERE id=?" + (" FOR UPDATE" if lock else ""), (ident,)).fetchone()
    if not row:
        raise ApiError("NOT_FOUND")
    member = conn.execute(
        "SELECT role,status FROM scn_members WHERE scenario_id=? AND user_id=?" + (" FOR UPDATE" if lock else ""),
        (ident, principal.user_id),
    ).fetchone()
    role = member["role"] if member and member["status"] == "active" else ""
    return dict(row), PermissionScope(tenant_id=principal.tenant_id, scenario_id=ident, membership=role)


def permission_scope(ctx: CapabilityContext, body: ScenarioId) -> PermissionScope:
    TenantTarget.require_local(ctx.principal, None)
    with closing(ctx.connection_factory()) as conn:
        return scoped(conn, ctx.principal, body.scenario_id)[1]


def write(
    ctx: CapabilityContext, body: ScenarioVersion, permission: str = "scenario.build"
) -> tuple[db.Connection, dict]:
    TenantTarget.require_local(ctx.principal, None)
    conn = ctx.require_transaction()
    return conn, writable_record(conn, ctx.principal, body, permission)


def writable_record(conn: db.Connection, principal: Principal, body: ScenarioVersion, permission: str) -> dict:
    record, scope = scoped(conn, principal, body.scenario_id, lock=True)
    if permission and (
        not scope.membership
        or permission not in permissions_for(principal, scope)
        or (permission == "scenario.manage" and scope.membership != "owner")
    ):
        raise ApiError("PERMISSION_DENIED")
    if record["state_version"] != body.version:
        raise ApiError("VERSION_CONFLICT", "场景档案已更新，请重新打开这一步。")
    return record


def touch(conn: db.Connection, record: dict) -> dict:
    conn.execute(
        "UPDATE scn_scenarios SET state_version=state_version+1,updated_at=? WHERE id=?", (db.now(), record["id"])
    )
    return {"scenario_id": record["id"], "version": record["state_version"] + 1}


def active_user(conn: db.Connection, person: Principal, ident: str) -> dict:
    from backend.infra.migrations import database_name

    control = database_name(store._config()["database"])
    user = conn.execute(
        f"SELECT id,display_name,role FROM `{control}`.sec_users "
        "WHERE id=? AND home_tenant_id=? AND is_active=1 FOR SHARE",
        (ident, person.tenant_id),
    ).fetchone()
    if not user:
        raise ApiError("NOT_FOUND", "未找到本机构的有效人员。")
    return dict(user)


def active_members(conn: db.Connection, person: Principal, scenario_id: str) -> list[dict]:
    """Members selectable for work in this specific dossier, with active local accounts only."""
    from backend.infra.migrations import database_name

    control = database_name(store._config()["database"])
    people = [
        dict(row)
        for row in conn.execute(
            f"SELECT u.id,u.display_name,u.username,m.role FROM `{control}`.sec_users u "
            "JOIN scn_members m ON m.user_id=u.id COLLATE utf8mb4_unicode_ci "
            "WHERE m.scenario_id=? AND m.status='active' AND u.home_tenant_id=? AND u.is_active=1 "
            "ORDER BY u.display_name,u.username",
            (scenario_id, person.tenant_id),
        )
    ]
    return label_members(people)


def label_members(people: list[dict]) -> list[dict]:
    for row in people:
        row["display_name"] = (row["display_name"] or "").strip() or row["username"]
    counts = Counter(row["display_name"] for row in people)
    for row in people:
        name = row["display_name"]
        row["label"] = name if counts[name] == 1 else f"{name}（{row['username']}）"
    return people


def can_edit_tasks(principal: Principal, scope: PermissionScope) -> bool:
    return scope.membership in {"owner", "builder"} and "scenario.build" in permissions_for(principal, scope)


def task_assignees(conn: db.Connection, person: Principal, scenario_id: str) -> list[dict]:
    return [
        {"id": m["id"], "label": m["label"]}
        for m in active_members(conn, person, scenario_id)
        if m["role"] in {"owner", "builder"}
    ]


def task_recipient(
    conn: db.Connection, person: Principal, scenario_id: str, legacy_owner: str = "", *, account_id: str | None = None
) -> dict:
    _, scope = scoped(conn, person, scenario_id, lock=True)
    if not can_edit_tasks(person, scope):
        raise ApiError("PERMISSION_DENIED")
    # A canonical account id is authoritative. A legacy name may identify exactly one active member.
    people = active_members(conn, person, scenario_id)
    reference = legacy_owner if account_id is None else account_id
    matches = [m for m in people if m["id"] == reference]
    if account_id is None and not matches:
        matches = [m for m in people if legacy_owner in {m["display_name"], m["username"], m["label"]}]
    if not matches:
        raise ApiError("NOT_SCENARIO_MEMBER", "请选择本场景的负责人或共建人。")
    if len(matches) != 1:
        raise ApiError("VALIDATION_FAILED", "有同名成员，请从本场景的办理人名单中选择。")
    selected = matches[0]
    if (
        account_id is not None
        and legacy_owner
        and legacy_owner not in (selected["id"], selected["username"], selected["display_name"], selected["label"])
    ):
        raise ApiError("VALIDATION_FAILED", "办理人姓名和选定的成员不一致，请重新选择。")
    # The legacy task editor may already hold a read snapshot. Lock the *current*
    # membership before persisting the assignment, just as the consultation sender does.
    role = conn.execute(
        "SELECT role FROM scn_members WHERE scenario_id=? AND user_id=? AND status='active' FOR UPDATE",
        (scenario_id, selected["id"]),
    ).fetchone()
    if not role:
        raise ApiError("NOT_SCENARIO_MEMBER", "该成员已离开本场景。请重新选择办理人。")
    if role["role"] not in {"owner", "builder"}:
        raise ApiError(
            "VALIDATION_FAILED", "请从本场景的负责人或共建人中选择办理人。向业务贡献者核对规定请使用成员请教。"
        )
    return active_user(conn, person, selected["id"])


def membership(conn: db.Connection, scenario: str, actor: str, role: str, invited_by: str) -> None:
    conn.execute(
        "INSERT INTO scn_members(scenario_id,user_id,role,status,invited_by,joined_at) VALUES(?,?,?,'active',?,?) "
        "ON DUPLICATE KEY UPDATE role=VALUES(role),status='active',invited_by=VALUES(invited_by),ended_at=NULL",
        (scenario, actor, role, invited_by, db.now()),
    )


def attach(conn: db.Connection, actor: Principal, record: dict, ident: str) -> dict:
    entity = visibility.scenario_references(conn, record["id"], [ident]).get(ident)
    if not entity:
        raise ApiError("NOT_FOUND")
    conn.execute(
        "INSERT INTO scn_refs(scenario_id,entity_id,source,created_by,created_at) VALUES(?,?,'manual',?,?) "
        "ON DUPLICATE KEY UPDATE entity_id=VALUES(entity_id)",
        (record["id"], ident, actor.user_id, db.now()),
    )
    return entity


def create(
    ctx: CapabilityContext,
    title: str,
    proposition: str,
    domain: str,
    *,
    source_id: str | None = None,
    project: dict | None = None,
    module: dict | None = None,
) -> dict:
    TenantTarget.require_local(ctx.principal, None)
    conn = ctx.require_transaction()
    p = ctx.principal
    if project:
        existing = conn.execute(
            "SELECT id,state_version FROM scn_scenarios WHERE project_id=?", (project["id"],)
        ).fetchone()
        if existing:
            return {"scenario_id": existing["id"], "version": existing["state_version"]}
    seed = (project or {}).get("id") or (module or {}).get("id") or ctx.idempotency_key or uuid.uuid4().hex
    token = hashlib.sha256((p.tenant_id + ":" + p.user_id + ":" + seed).encode()).hexdigest()[:20]
    ident = "SCN-" + token
    previous = conn.execute("SELECT * FROM scn_scenarios WHERE id=? FOR UPDATE", (ident,)).fetchone()
    if previous:
        if previous["title"] != title or previous["proposition"] != proposition:
            raise ApiError("VERSION_CONFLICT")
        return {"scenario_id": ident, "version": previous["state_version"]}
    if not module:
        module = modules.create_scenario(conn, p, "MOD-SCN-" + token, "scn_" + token, title, domain)
    if not project:
        project = elements.create_draft(
            conn,
            {
                "kind": "project",
                "title": title,
                "summary": proposition,
                "domain": domain,
                "payload": {"project_mode": "asset_build", "scenario_id": ident, "goal": proposition},
            },
        )
    metadata.sync_meta(conn, project, {"subtype": "scenario"})
    stamp = db.now()
    states = {str(i): "doing" if i == 1 else "todo" for i in range(1, 6)}
    conn.execute(
        "INSERT INTO scn_scenarios(id,module_id,project_id,title,proposition,proposition_raw,domain_code,"
        "step_states,origin,created_by,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            ident,
            module["id"],
            project["id"],
            title,
            proposition,
            proposition,
            domain,
            dump(states),
            "migrated" if seed == project["id"] else "material" if source_id else "sentence",
            p.user_id,
            stamp,
            stamp,
        ),
    )
    membership(conn, ident, p.user_id, "owner", p.user_id)
    if seed == project["id"]:
        for task in conn.execute(
            "SELECT id FROM entities WHERE kind='task' AND JSON_UNQUOTE(JSON_EXTRACT(payload,'$.project_id'))=?",
            (project["id"],),
        ):
            if not conn.execute(
                "SELECT id FROM relations WHERE source=? AND target=? AND type='contains'", (project["id"], task["id"])
            ).fetchone():
                edge = "rel-" + hashlib.sha256((ident + ":" + task["id"]).encode()).hexdigest()[:30]
                conn.execute(
                    "INSERT INTO relations(id,source,target,type,label,status,payload) "
                    "VALUES(?,?,?,'contains','分解任务','confirmed','{}')",
                    (edge, project["id"], task["id"]),
                )

    if source_id:
        attach(conn, p, {"id": ident}, source_id)
    return {"scenario_id": ident, "project_id": project["id"], "module_id": module["id"], "version": 1}


def collection(conn: db.Connection, table: str, scenario: str, columns: tuple[str, ...] = ()) -> list[dict]:
    rows = [dict(r) for r in conn.execute("SELECT * FROM " + table + " WHERE scenario_id=? ORDER BY id", (scenario,))]
    for row in rows:
        for col in columns:
            if row.get(col) is not None:
                row[col] = read_json(row[col])
    return rows


def dossier(ctx: CapabilityContext, ident: str) -> dict:
    TenantTarget.require_local(ctx.principal, None)
    with closing(ctx.connection_factory()) as conn:
        record, scope = scoped(conn, ctx.principal, ident)
        if (
            not scope.membership
            and record["lifecycle"] != "online"
            and not (record["origin"] == "demo_seed" and record["lifecycle"] == "drafting")
        ):
            raise ApiError("NOT_FOUND")
        public = {
            k: record[k]
            for k in (
                "id",
                "title",
                "proposition",
                "goal",
                "scope_in",
                "scope_out",
                "domain_code",
                "lifecycle",
                "current_step",
                "state_version",
                "module_id",
                "updated_at",
            )
        }
        if not scope.membership:
            return {**public, "membership": "", "permissions": []}
        refs = [
            r[0]
            for r in conn.execute("SELECT entity_id FROM scn_refs WHERE scenario_id=? ORDER BY entity_id", (ident,))
        ]
        exposed = visibility.scenario_references(conn, ident, refs)
        steps = []
        if record["process_id"]:
            flow = conn.execute(
                "SELECT payload FROM entities WHERE id=? AND kind='process'", (record["process_id"],)
            ).fetchone()
            steps = bindings.decode(flow[0]).get("steps", []) if flow else []
        members = [
            dict(r)
            for r in conn.execute(
                "SELECT user_id,role,status FROM scn_members WHERE scenario_id=? ORDER BY role,user_id", (ident,)
            )
        ]
        users = directory(conn, ctx.principal, scenario_id=None if scope.membership == "owner" else ident)
        from backend import projects

        tasks = [
            dict(r)
            for r in conn.execute(
                "SELECT e.id,e.title,e.status,e.version FROM relations r JOIN entities e ON e.id=r.target "
                "WHERE r.source=? AND r.type='contains' AND e.kind='task' ORDER BY e.title,e.id",
                (record["project_id"],),
            )
        ]
        from backend.domains import consultations

        return {
            **public,
            "asks": consultations.list_for(conn, ctx.principal.user_id, ident),
            "tasks": tasks,
            "task_types": [{"value": v["value"], "label": v["label"]} for v in projects.TASK_TYPES],
            "transfer": (read_json(record["checkup"]) if record["checkup"] else {}).get("transfer"),
            "project_id": record["project_id"],
            "process_id": record["process_id"],
            "start_event": record["start_event"],
            "end_result": record["end_result"],
            "maintainer_user_id": record["maintainer_user_id"],
            "step_states": read_json(record["step_states"]),
            "steps": steps,
            "membership": scope.membership,
            "permissions": sorted(
                k
                for k in permissions_for(ctx.principal, scope)
                if k.startswith("scenario.") or k == "agent.scenario.use"
            ),
            "members": members,
            "active_members": [
                {k: m[k] for k in ("id", "role", "label")} for m in active_members(conn, ctx.principal, ident)
            ],
            "people": users,
            "refs": [{k: r[k] for k in ("id", "kind", "title", "status", "version")} for r in exposed.values()],
            "problems": collection(conn, "scn_problems", ident, ("step_keys",)),
            "usages": collection(conn, "scn_usages", ident, ("problem_ids", "acceptance", "human_decisions")),
            "open_items": collection(conn, "scn_open_items", ident, ("subject",)),
            "followups": collection(conn, "scn_followups", ident),
            "decisions": collection(conn, "scn_statements", ident, ("evidence_ref",)),
            "acceptances": collection(
                conn,
                "scn_acceptances",
                ident,
                ("cq_results", "trials", "consistency", "limitations", "definition_snapshot"),
            ),
        }


def directory(conn: db.Connection, principal: Principal, *, scenario_id: str | None = None) -> list[dict]:
    from backend.infra.migrations import database_name

    control = database_name(store._config()["database"])
    match = ""
    params = [principal.tenant_id]
    if scenario_id:
        match = (
            " AND EXISTS (SELECT 1 FROM scn_members m WHERE m.user_id=u.id COLLATE utf8mb4_unicode_ci"
            " AND m.scenario_id=?)"
        )
        params.append(scenario_id)
    people = [
        dict(r)
        for r in conn.execute(
            f"SELECT id,display_name,role,username FROM `{control}`.sec_users u WHERE home_tenant_id=? AND is_active=1"
            + match
            + " ORDER BY display_name,id LIMIT 500",
            params,
        )
    ]
    return [{k: row[k] for k in ("id", "display_name", "role", "label")} for row in label_members(people)]


def link_task(conn: db.Connection, record: dict, task_id: str) -> None:
    from backend import projects

    conn.execute(
        "INSERT INTO relations(id,source,target,type,label,status,payload) "
        "VALUES(?,?,?,'contains','分解任务','confirmed','{}')",
        ("rel-" + uuid.uuid4().hex, record["project_id"], task_id),
    )
    projects._sync(conn, record["project_id"])
    db.log(conn, record["project_id"], "分解任务", task_id)


def readable_work(member: bool, lifecycle: str, status: str, can_review: bool) -> bool:
    return member or lifecycle == "online" or (can_review and status in {"review", "approved"})


def hidden_catalog_work(conn: db.Connection, person: Principal, rows: list[dict]) -> set[str]:
    """Apply workspace membership to the same project and task identifiers used by the original directory."""
    by_project = {}
    by_task = {}
    for scope in conn.execute(
        "SELECT s.project_id,s.lifecycle,m.user_id,child.id AS task_id FROM scn_scenarios s "
        "LEFT JOIN scn_members m ON m.scenario_id=s.id AND m.user_id=? AND m.status='active' "
        "LEFT JOIN relations r ON r.source=s.project_id AND r.type='contains' "
        "LEFT JOIN entities child ON child.id=r.target AND child.kind='task'",
        (person.user_id,),
    ):
        state = (bool(scope["user_id"]), scope["lifecycle"])
        by_project[scope["project_id"]] = state
        if scope["task_id"]:
            by_task[scope["task_id"]] = state
    if not by_project:
        return set()
    can_review = "review.decide" in permissions_for(person)
    hidden = set()
    for row in rows:
        state = by_project.get(row["id"]) or by_task.get(row["id"]) or by_project.get(row["payload"].get("project_id"))
        if state and not readable_work(*state, row["status"], can_review):
            hidden.add(row["id"])
    return hidden


def guard_asset(conn: db.Connection, entity: dict, mode: str) -> str | None:
    """A scenario's dossier, legacy project and normal editor use the same membership."""
    kind = entity["kind"]
    if kind not in {"project", "process", "task"}:
        return None
    if kind == "task":
        query = (
            "SELECT s.id,s.lifecycle FROM scn_scenarios s JOIN relations r ON r.source=s.project_id "
            "WHERE r.type='contains' AND r.target=?"
        )
    else:
        column = "project_id" if kind == "project" else "process_id"
        query = f"SELECT id,lifecycle FROM scn_scenarios WHERE {column}=?"
    row = conn.execute(query, (entity["id"],)).fetchone()
    if not row and kind == "task" and (parent := entity["payload"].get("project_id")):
        # Older project tasks may have the stored parent without a contains relation.
        row = conn.execute("SELECT id,lifecycle FROM scn_scenarios WHERE project_id=?", (parent,)).fetchone()
    if not row:
        return None
    from backend.security.context import require_context

    who = require_context()
    _, scope = scoped(conn, who, row["id"], lock=mode != "read")
    perms = permissions_for(who, scope)
    reviewable = entity["status"] in {"review", "approved"} and "review.decide" in perms
    if mode == "read" and readable_work(
        bool(scope.membership), row["lifecycle"], entity["status"], "review.decide" in perms
    ):
        return row["id"]
    if mode == "review" and reviewable:
        if kind == "task" and who.user_id in {
            entity["payload"].get("owner_user_id"),
            entity["payload"].get("submitted_by"),
        }:
            raise ApiError("PERMISSION_DENIED", "请由其他审核人独立复核这项任务。")
        return row["id"]
    if mode == "edit" and scope.membership and "scenario.build" in perms:
        if kind == "task" and scope.membership not in {"owner", "builder"}:
            raise ApiError("PERMISSION_DENIED")
        return row["id"]
    raise ApiError("NOT_FOUND" if mode == "read" else "PERMISSION_DENIED")
