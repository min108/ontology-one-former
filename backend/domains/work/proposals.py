"""Bind reviewed project candidates to ordinary, durable construction proposals."""

from urllib.parse import quote
from uuid import uuid4

from backend import db
from backend.core.errors import ApiError, NextAction
from backend.domains.work.special_delivery import authorize_snapshot
from backend.security.context import require_context
from backend.special_projects import jd


def create(conn: db.Connection, project: dict, chosen: list[dict]) -> str:
    if not chosen or any(row.get("changeset_id") or row.get("status") != "pending" for row in chosen):
        raise ApiError("PRECONDITION_FAILED", "请选取尚未进入建设方案的待核对候选。")
    actor = require_context().user_id
    stamp = db.now()
    ident = "CS-" + uuid4().hex[:24]
    refs = {ref["anchor_id"]: ref for row in chosen for ref in row["source_refs"]}
    authorize_snapshot(conn, {"project": project, "candidates": chosen})
    conn.execute(
        "INSERT INTO changesets(id,title,summary,origin,origin_ref,source_refs,created_by,assigned_to,"
        "created_at,updated_at) VALUES(?,?,?,'special',?,?,?,?,?,?)",
        (
            ident,
            project["title"] + " · 专项候选",
            "逐项核对原工作结论、引文与依据立场。",
            project["id"],
            jd(list(refs.values())),
            actor,
            actor,
            stamp,
            stamp,
        ),
    )
    from backend.domains.build import confidence

    for seq, row in enumerate(chosen, 1):
        duplicate = conn.execute(
            "SELECT 1 FROM entities WHERE kind=? AND title=? AND status NOT IN "
            "('archived','discarded','withdrawn') LIMIT 1",
            (row["kind"], row["title"]),
        ).fetchone()
        score, tier = confidence(
            exact=bool(row["source_refs"]),
            complete=bool(row.get("content")) and not row.get("questions"),
            unique=not duplicate,
            local=row.get("mode") != "online",
        )
        row["changeset_id"] = ident
        conn.execute(
            "INSERT INTO changeset_items(id,changeset_id,seq,op,target_kind,target_id,after_data,one_liner,"
            "rationale,evidence,content_origin,confidence,tier,validation) "
            "VALUES(?,?,?,'special_candidate',?,?,?,?,?,?,?,?,?,?)",
            (
                "CSI-" + uuid4().hex[:24],
                ident,
                seq,
                row["kind"],
                row["id"],
                jd(row),
                row["title"],
                "逐字核对专项依据与适用边界。",
                jd(row["source_refs"]),
                "source" if row.get("mode") == "online" else "manual",
                score,
                tier,
                jd({"level": "warn", "issues": []}),
            ),
        )
    return ident


def writable(conn: db.Connection, candidate: dict) -> None:
    if not (ident := candidate.get("changeset_id")):
        return
    current = conn.execute("SELECT status FROM changesets WHERE id=? FOR UPDATE", (ident,)).fetchone()
    if not current or current["status"] == "abandoned":
        raise ApiError("PRECONDITION_FAILED", "请先恢复所在建设方案，再办理其中的候选。")


def synchronize(conn: db.Connection, row: dict) -> None:
    if not (ident := row.get("changeset_id")):
        return
    status = row.get("status", "pending")
    asset = row.get("entity_id") if status == "adopted" else None
    version = conn.execute("SELECT version FROM entities WHERE id=?", (asset,)).fetchone() if asset else None
    decision = {"adopted": "accepted", "rejected": "rejected", "merged": "merged", "deferred": "deferred"}.get(
        status, "pending"
    )
    conn.execute(
        "UPDATE changeset_items SET target_kind=?,after_data=?,one_liner=?,evidence=?,decision=?,"
        "decided_by=?,applied_entity_id=?,applied_version=? WHERE changeset_id=? AND target_id=?",
        (
            row["kind"],
            jd(row),
            row["title"],
            jd(row.get("source_refs", [])),
            decision,
            require_context().user_id,
            asset,
            version["version"] if version else None,
            ident,
            row["id"],
        ),
    )
    remaining = conn.execute(
        "SELECT COUNT(*) FROM changeset_items WHERE changeset_id=? AND decision='pending'", (ident,)
    ).fetchone()[0]
    done = conn.execute(
        "SELECT COUNT(*) FROM changeset_items WHERE changeset_id=? AND decision<>'pending'", (ident,)
    ).fetchone()[0]
    conn.execute(
        "UPDATE changesets SET status=?,updated_at=? WHERE id=?",
        ("open" if not done else "partially_applied" if remaining else "applied", db.now(), ident),
    )


def href(project_id: str, proposal_id: str) -> str:
    return "/build/specials/" + quote(project_id, safe="") + "?panel=review&proposal=" + quote(proposal_id, safe="")


def domain_action(record: dict) -> ApiError:
    return ApiError(
        "PRECONDITION_FAILED",
        "请在专项审校页核对原工作结论、处置理由和多份材料的依据。",
        next_actions=[NextAction(label="打开专项审校", href=href(record["origin_ref"], record["id"]))],
    )


def view(conn: db.Connection, record: dict) -> dict:
    from backend.domains import build
    from backend.special_projects import project

    p = project(conn, record["origin_ref"])
    items = [
        build.decode(row)
        for row in conn.execute("SELECT * FROM changeset_items WHERE changeset_id=? ORDER BY seq", (record["id"],))
    ]
    authorize_snapshot(conn, {"project": p, "candidates": [x["after_data"] for x in items]})
    for item in items:
        item["evidence"] = [
            {**r, "material_id": r.get("material_id") or r["source_id"]} for r in (item["evidence"] or [])
        ]
    return {
        **record,
        "special_project_id": p["id"],
        "items": items,
        "can_submit": False,
        "source_text": "",
        "source_material_id": "",
        "control_token": build.control_token(record, items),
    }
