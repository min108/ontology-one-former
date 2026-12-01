"""Home receipts and the institution's construction inbox share the uploaded original and recipe."""

from backend import db, jobs
from backend.capabilities.context import CapabilityContext
from backend.security import visibility

SOURCE = (
    " FROM recipe_runs r JOIN entities e ON e.id=r.input->>'$.material_id' AND e.kind='material' "
    "LEFT JOIN changesets c ON c.id=r.changeset_id AND c.origin_ref=r.id "
)
PROVIDER = "r.recipe='A' AND r.input->>'$.provider_submission'='true'"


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
        "ORDER BY r.created_at DESC,r.id LIMIT 20",
        args,
    )
    return [
        {
            "title": r["title"],
            "status": r["status"],
            "href": "/build/changesets/" + r["changeset_id"] if r["changeset_id"] else "/build/intake?run=" + r["id"],
        }
        for r in rows
    ]
