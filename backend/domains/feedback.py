"""Institution-local feedback with explicit handoff and a permission-filtered business timeline."""

from __future__ import annotations

from contextlib import closing
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING
from uuid import uuid4

from fastapi import HTTPException

from backend import db
from backend.assistant import analysis, store
from backend.capabilities.context import CapabilityContext, TenantTarget
from backend.core.errors import ApiError
from backend.security import visibility
from backend.security.context import Principal
from backend.security.permissions import permissions_for

if TYPE_CHECKING:
    from backend.capabilities.analysis import Close, Feedback, Handling, Saved, Source


def event(
    conn: db.Connection,
    person: Principal,
    kind: str,
    title: str,
    result: dict,
    *,
    public: bool = False,
    rid: str | None = None,
) -> str:
    ident = "EV-" + uuid4().hex
    conn.execute(
        "INSERT INTO work_events(id,event_type,title,occurred_at,actor_user_id,result,run_id,visibility) "
        "VALUES(?,?,?,?,?,?,?,?)",
        (ident, kind, title[:255], db.now(), person.user_id, store.dump(result), rid, "org" if public else "private"),
    )
    return ident


def source(ctx: CapabilityContext, conn: db.Connection, body: Source) -> tuple[str | None, str | None]:
    TenantTarget.require_local(ctx.principal, None)
    if body.artifact_id:
        from backend.domains.artifacts import service, workshop

        asset = service._owned(conn, body.artifact_id, shared=True)
        row = conn.execute(
            "SELECT spec FROM artifact_versions WHERE artifact_id=? AND version=?",
            (asset["id"], asset["current_version"]),
        ).fetchone()
        workshop.authorize(conn, ctx.principal, asset, store.unpack(row["spec"]))
        return None, asset["id"]
    analysis.owned(conn, ctx.principal, body.conversation_id)
    row = conn.execute(
        "SELECT id FROM ag_runs WHERE id=? AND conversation_id=? AND status='completed'",
        (body.run_id, body.conversation_id),
    ).fetchone()
    if not row:
        raise ApiError("NOT_FOUND")
    return row["id"], None


def report(ctx: CapabilityContext, body: Feedback) -> dict:
    conn = ctx.require_transaction()
    rid, aid = source(ctx, conn, body)
    person = ctx.principal
    stamp = db.now()
    # Only the explicitly submitted text enters the construction queue. Private questions and rows stay private.
    key = store.derived(body.kind, " ".join(body.title.split()).casefold(), body.element_id)
    if body.element_id:
        visibility.visible_entity(conn, body.element_id, scope=visibility.scope_for(conn, published_only=True))
    conn.execute(
        "INSERT INTO feedback_topics(digest,item_id) VALUES(?,NULL) ON DUPLICATE KEY UPDATE digest=digest", (key,)
    )
    topic = conn.execute("SELECT item_id FROM feedback_topics WHERE digest=? FOR UPDATE", (key,)).fetchone()
    old = conn.execute(
        "SELECT id,status,last_reported_at FROM feedback_items WHERE id=? FOR UPDATE", (topic["item_id"],)
    ).fetchone()
    cutoff = (datetime.now(UTC) - timedelta(days=7)).isoformat()
    if old and old["status"] == "open" and old["last_reported_at"] >= cutoff:
        ident = old["id"]
        conn.execute(
            "UPDATE feedback_items SET times_reported=times_reported+1,last_reported_at=?,version=version+1 WHERE id=?",
            (stamp, ident),
        )
    else:
        ident = "FB-" + uuid4().hex
        conn.execute(
            "INSERT INTO feedback_items(id,type,title,detail,source,element_refs,run_id,artifact_id,created_by,"
            "created_at,last_reported_at) VALUES(?,?,?,?,'user',?,?,?,?,?,?)",
            (
                ident,
                body.kind,
                body.title.strip(),
                body.detail,
                store.dump([body.element_id] if body.element_id else []),
                rid,
                aid,
                person.user_id,
                stamp,
                stamp,
            ),
        )
        conn.execute("UPDATE feedback_topics SET item_id=? WHERE digest=?", (ident, key))
    conn.execute(
        "INSERT INTO feedback_reporters(item_id,user_id,reported_at) VALUES(?,?,?) ON DUPLICATE KEY UPDATE "
        "reported_at=VALUES(reported_at)",
        (ident, person.user_id, stamp),
    )
    if body.element_id:
        for row in conn.execute(
            "SELECT DISTINCT s.id FROM scn_scenarios s JOIN scn_refs r ON r.scenario_id=s.id "
            "WHERE r.entity_id=? AND s.status='online'",
            (body.element_id,),
        ).fetchall():
            existing = conn.execute(
                "SELECT 1 FROM scn_open_items WHERE scenario_id=? AND JSON_UNQUOTE("
                "JSON_EXTRACT(subject,'$.feedback_id'))=?",
                (row["id"], ident),
            ).fetchone()
            if not existing:
                conn.execute(
                    "INSERT INTO scn_open_items(scenario_id,type,subject,description,status,created_at) "
                    "VALUES(?,'verify',?,?,'open',?)",
                    (row["id"], store.dump({"feedback_id": ident}), body.title, stamp),
                )
    event(conn, person, "feedback", "已提交：" + body.title, {"feedback_id": ident})
    return {"id": ident, "status": "open"}


def personal_item(conn: db.Connection, person: Principal, row: dict) -> dict:
    result = store.selected(
        row,
        (
            "id",
            "title",
            "type",
            "detail",
            "status",
            "times_reported",
            "created_at",
            "last_reported_at",
            "changeset_id",
            "dismiss_reason",
            "version",
        ),
    )
    refs = store.unpack(row["element_refs"]) or []
    result["element_refs"] = (
        list(visibility.visible_entities(conn, refs, scope=visibility.scope_for(conn, published_only=True)))
        if refs
        else []
    )
    if "build.edit" not in permissions_for(person):
        result.pop("changeset_id", None)
    return result


def listing(ctx: CapabilityContext) -> dict:
    TenantTarget.require_local(ctx.principal, None)
    with closing(ctx.connection_factory()) as conn:
        query = "SELECT f.* FROM feedback_items f "
        args = ()
        if "build.edit" not in permissions_for(ctx.principal):
            query += "JOIN feedback_reporters p ON p.item_id=f.id WHERE p.user_id=? "
            args = (ctx.principal.user_id,)
        return {
            "items": [
                personal_item(conn, ctx.principal, row)
                for row in conn.execute(query + "ORDER BY f.last_reported_at DESC LIMIT 200", args)
            ]
        }


def handle(ctx: CapabilityContext, body: Handling | Close, convert: bool) -> dict:
    from backend.domains import interviews

    TenantTarget.require_local(ctx.principal, None)
    conn = ctx.require_transaction()
    row = conn.execute("SELECT * FROM feedback_items WHERE id=? FOR UPDATE", (body.id,)).fetchone()
    if not row:
        raise ApiError("NOT_FOUND")
    if row["version"] != body.version or row["status"] != "open":
        raise ApiError("VERSION_CONFLICT")
    changeset = None
    refs = store.unpack(row["element_refs"]) or []
    if convert:
        narrative = row["title"] + "\n" + (row["detail"] or row["title"])
        doc = interviews.record(
            ctx, ident=None, version=None, mode="record", title="应用反馈 · " + row["title"][:130], text=narrative
        )
        changeset = interviews.finish(ctx, doc["id"], doc["version"])["changeset_id"]
        conn.execute("UPDATE changesets SET origin='feedback',origin_ref=? WHERE id=?", (row["id"], changeset))
        status = "converted"
    else:
        status = body.outcome
        if status == "resolved":
            if not body.element_id:
                raise ApiError("EVIDENCE_NOT_FOUND", "请关联能够回答该问题的已发布要素。")
            visibility.visible_entity(conn, body.element_id, scope=visibility.scope_for(conn, published_only=True))
            refs = list(dict.fromkeys([*refs, body.element_id]))
    conn.execute(
        "UPDATE feedback_items SET status=?,element_refs=?,changeset_id=?,dismiss_reason=?,handled_by=?,handled_at=?,"
        "version=version+1 WHERE id=?",
        (status, store.dump(refs), changeset, body.reason, ctx.principal.user_id, db.now(), body.id),
    )
    for person in conn.execute("SELECT user_id FROM feedback_reporters WHERE item_id=?", (body.id,)):
        conn.execute(
            "INSERT INTO work_events(id,event_type,title,occurred_at,actor_user_id,result,visibility) "
            "VALUES(?,'feedback',?,?,?,?,'private')",
            (
                "EV-" + uuid4().hex,
                "反馈已有处理结果：" + row["title"][:200],
                db.now(),
                person["user_id"],
                store.dump({"feedback_id": body.id, "status": status}),
            ),
        )
    return {"id": body.id, "changeset_id": changeset, "status": status, "version": body.version + 1}


def value_overview(ctx: CapabilityContext) -> dict:
    from datetime import UTC, datetime, timedelta

    from backend.domains import showcase_effect

    TenantTarget.require_local(ctx.principal, None)
    start = (datetime.now(UTC) - timedelta(days=30)).strftime("%Y-%m-%dT%H:%M:%S")
    with closing(ctx.connection_factory()) as conn:
        rows = conn.execute(
            "SELECT event_type,COUNT(*) AS n FROM work_events WHERE actor_user_id=? AND occurred_at>=? "
            "AND event_type IN ('qa','analysis','check_run','artifact') GROUP BY event_type",
            (ctx.principal.user_id, start),
        ).fetchall()
    return {"since": start, "counts": {row["event_type"]: row["n"] for row in rows}, "effect": showcase_effect.read()}


def events(ctx: CapabilityContext, kind: str | None) -> dict:
    TenantTarget.require_local(ctx.principal, None)
    with closing(ctx.connection_factory()) as conn:
        query = (
            "SELECT id,event_type,title,occurred_at,result,actor_user_id FROM work_events "
            "WHERE (actor_user_id=? OR visibility='org')"
        )
        args = [ctx.principal.user_id]
        if kind:
            query += " AND event_type=?"
            args.append(kind)
        result = []
        for r in conn.execute(query + " ORDER BY occurred_at DESC,id LIMIT 150", args):
            item = dict(r)
            item["result"] = store.unpack(r["result"])
            if item["actor_user_id"] != ctx.principal.user_id:
                from backend.domains.artifacts import service, workshop

                try:
                    asset = service._owned(conn, item["result"]["artifact_id"], shared=True)
                    row = conn.execute(
                        "SELECT spec FROM artifact_versions WHERE artifact_id=? AND version=?",
                        (asset["id"], asset["current_version"]),
                    ).fetchone()
                    workshop.authorize(conn, ctx.principal, asset, store.unpack(row["spec"]), recompute=False)
                except (ApiError, KeyError, HTTPException):
                    continue
            result.append(item)
        return {"items": result}


def save_question(ctx: CapabilityContext, body: Saved) -> dict:
    conn = ctx.require_transaction()
    source(ctx, conn, body)
    row = conn.execute(
        "SELECT q.id FROM ag_receipts q WHERE q.id=? AND q.run_id=?", (body.receipt_id, body.run_id)
    ).fetchone()
    if not row:
        raise ApiError("EVIDENCE_NOT_FOUND")
    ids = {"receipt_id": row["id"], "conversation_id": body.conversation_id, "run_id": body.run_id}
    return {"id": event(conn, ctx.principal, "cq_saved", body.question, ids, rid=body.run_id), "status": "saved"}
