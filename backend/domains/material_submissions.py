"""Home receipts and the institution's construction inbox share the uploaded original and recipe."""

from backend import db, jobs
from backend.capabilities.context import CapabilityContext
from backend.core.errors import ApiError
from backend.infra.migrations import database_name
from backend.security import store, visibility
from backend.security.permissions import can_edit_build

SOURCE = (
    " FROM recipe_runs r JOIN entities e ON e.id=r.input->>'$.material_id' AND e.kind='material' "
    "LEFT JOIN changesets c ON c.id=r.changeset_id AND c.origin_ref=r.id "
)
PROVIDER = "r.recipe='A' AND r.input->>'$.provider_submission'='true'"


def construction_owner(conn: db.Connection) -> str | None:
    owner = conn.execute("SELECT owner_user_id FROM ont_modules WHERE id='MOD-DEFAULT' FOR SHARE").fetchone()
    if not owner or not owner["owner_user_id"]:
        return None
    control = database_name(store._config()["database"])
    row = conn.execute(
        f"SELECT id FROM `{control}`.sec_users WHERE id=? AND home_tenant_id=? "
        "AND is_active=1 AND role IN ('admin','modeler') FOR SHARE",
        (owner["owner_user_id"], conn.principal.tenant_id),
    ).fetchone()
    return row["id"] if row else None


def handle_if_submission(conn: db.Connection, plan: dict) -> bool:
    """The assigned builder handles the plan. First handling claims an unassigned plan under its row lock."""
    if plan["origin"] != "recipe":
        return False
    run = conn.execute(
        "SELECT input->>'$.material_id' AS material_id FROM recipe_runs WHERE id=? AND changeset_id=? "
        "AND input->>'$.provider_submission'='true'",
        (plan["origin_ref"], plan["id"]),
    ).fetchone()
    if not run:
        return False
    actor = conn.principal
    if not actor or not can_edit_build(actor) or plan.get("assigned_to") not in {None, actor.user_id}:
        raise ApiError("PERMISSION_DENIED")
    visibility.require_local_element(conn, run["material_id"])
    if not plan.get("assigned_to"):
        conn.execute("UPDATE changesets SET assigned_to=? WHERE id=?", (actor.user_id, plan["id"]))
    return True


def receipts(conn: db.Connection, ctx: CapabilityContext, scope: visibility.Scope) -> list[dict]:
    if "source.submit" not in ctx.permissions:
        return []
    allowed, args = scope.sensitivity("e")
    originals = conn.execute(
        "SELECT r.id,r.status,r.changeset_id,c.status AS plan_status,e.title"
        + SOURCE
        + "WHERE "
        + PROVIDER
        + " AND r.created_by=? AND "
        + allowed
        + " ORDER BY r.created_at DESC,r.id LIMIT 20",
        (ctx.principal.user_id, *args),
    ).fetchall()
    published, bindings = visibility.scope_for(conn, published_only=True).predicate("p")
    result = []
    for row in originals:
        status = row["status"]
        total = released = 0
        if row["changeset_id"]:
            counts = conn.execute(
                "SELECT COUNT(*) AS total,COUNT(p.id) AS released FROM changeset_items i "
                "LEFT JOIN entities p ON p.id=i.applied_entity_id AND " + published + " WHERE i.changeset_id=?",
                (*bindings, row["changeset_id"]),
            ).fetchone()
            total, released = counts["total"], counts["released"]
            status = {"applied": "processed", "abandoned": "closed"}.get(row["plan_status"], "checking")
        else:
            queue = jobs.queue_status(row["id"])
            if queue and queue["status"] in {"failed", "cancelled", "retry"}:
                status = "queued" if queue["status"] == "retry" else queue["status"]
        result.append({"id": row["id"], "title": row["title"], "status": status, "items": total, "published": released})
    return result


def inbox(conn: db.Connection, ctx: CapabilityContext, scope: visibility.Scope) -> list[dict]:
    if "build.edit" not in ctx.permissions:
        return []
    allowed, args = scope.predicate("e")
    rows = conn.execute(
        "SELECT r.id,r.title,r.status,r.changeset_id"
        + SOURCE
        + "WHERE "
        + PROVIDER
        + " AND "
        + allowed
        + " AND (c.status IN ('open','partially_applied') OR r.changeset_id IS NULL) "
        "AND (c.assigned_to IS NULL OR c.assigned_to=?) ORDER BY r.created_at DESC,r.id LIMIT 20",
        (*args, ctx.principal.user_id),
    )
    return [
        {
            "title": r["title"],
            "status": r["status"],
            "href": "/build/changesets/" + r["changeset_id"] if r["changeset_id"] else "/build/intake?run=" + r["id"],
        }
        for r in rows
    ]
