"""Member consultation uses the same dossier lock as manual steps and records the actual speaker."""

from datetime import UTC, date, datetime, timedelta
from uuid import uuid4

from backend import db
from backend.capabilities.context import CapabilityContext
from backend.capabilities.scenario_models import ScenarioVersion
from backend.core.errors import ApiError
from backend.domains import scenarios as sc


def member(conn: db.Connection, ctx: CapabilityContext, cid: str, who: str) -> dict:
    record = conn.execute(
        "SELECT role FROM scn_members WHERE scenario_id=? AND user_id=? AND status='active' FOR UPDATE", (cid, who)
    ).fetchone()
    if not record:
        raise ApiError("NOT_SCENARIO_MEMBER")
    return sc.active_user(conn, ctx.principal, who)


def office(conn: db.Connection, key: str, default: int, minimum: int, maximum: int) -> int:
    row = conn.execute("SELECT value FROM org_settings WHERE setting_key=?", (key,)).fetchone()
    try:
        return max(minimum, min(maximum, int(sc.read_json(row[0])))) if row else default
    except (TypeError, ValueError):
        return default


def working_deadline(conn: db.Connection, days: int, start: datetime | None = None) -> str:
    row = conn.execute("SELECT value FROM org_settings WHERE setting_key='workday_calendar'").fetchone()
    calendar = sc.read_json(row[0]) if row else {}
    if not isinstance(calendar, dict):
        calendar = {}
    working = set(calendar.get("workdays", []))
    holidays = set(calendar.get("holidays", []))
    day = start or datetime.now(UTC)
    while days:
        day += timedelta(days=1)
        current = day.date().isoformat()
        if current in working or (day.weekday() < 5 and current not in holidays):
            days -= 1
    return day.isoformat()


def due_date(conn: db.Connection) -> str:
    return working_deadline(conn, office(conn, "ask_due_workdays", 3, 1, 10))


def remind(conn: db.Connection, clock: datetime | None = None) -> None:
    now = clock or datetime.now(UTC)
    stamp = now.isoformat()
    tomorrow = working_deadline(conn, 1, now)
    rows = conn.execute(
        "SELECT a.id,a.scenario_id,a.due_at,s.project_id FROM scn_asks a JOIN scn_scenarios s ON "
        "s.id=a.scenario_id WHERE a.status IN ('open','partly') AND a.due_at<=? "
        "AND (a.due_at<=? OR a.reminded_at IS NULL) ORDER BY a.scenario_id,a.id FOR UPDATE",
        (tomorrow, stamp),
    )
    for row in rows.fetchall():
        if row["due_at"] <= stamp:
            conn.execute("UPDATE scn_asks SET status='expired' WHERE id=?", (row["id"],))
            text = "场景请教已到期"
        else:
            conn.execute("UPDATE scn_asks SET reminded_at=? WHERE id=?", (stamp, row["id"]))
            text = "场景请教即将到期"
        db.log(conn, row["project_id"], text, row["id"])


def draft(ctx: CapabilityContext, body: ScenarioVersion) -> dict:
    conn, record = sc.write(ctx, body, "scenario.contribute")
    member(conn, ctx, record["id"], body.assignee_id)
    if ctx.principal.user_id == body.assignee_id:
        raise ApiError("VALIDATION_FAILED", "请选择另一位场景成员。")
    stamp = db.now()
    pending = conn.execute(
        "SELECT a.id,(SELECT count(*) FROM scn_ask_items i WHERE "
        "i.ask_id=a.id) AS n FROM scn_asks a WHERE a.scenario_id=? AND "
        "a.asker_id=? AND a.assignee_id=? AND a.status='draft' ORDER BY a.created_at DESC,a.id LIMIT 1",
        (record["id"], ctx.principal.user_id, body.assignee_id),
    ).fetchone()
    if pending and pending["n"] + len(body.items) <= 5:
        aid = pending["id"]
    else:
        aid = "ASK-" + uuid4().hex
        conn.execute(
            "INSERT INTO scn_asks(id,scenario_id,asker_id,assignee_id,status,"
            "due_at,created_at) VALUES(?,?,?,?,'draft',?,?)",
            (
                aid,
                record["id"],
                ctx.principal.user_id,
                body.assignee_id,
                due_date(conn),
                stamp,
            ),
        )
    for i in body.items:
        conn.execute(
            "INSERT INTO scn_ask_items(ask_id,kind,subject,question,why,options,answer_form) VALUES(?,?,?,?,?,?,?)",
            (
                aid,
                i.kind,
                sc.dump({"step": record["current_step"]}),
                i.question,
                i.why,
                sc.dump(i.options),
                "choice" if i.options else "text",
            ),
        )
    return sc.touch(conn, record) | {"ask_id": aid}


def locked(ctx: CapabilityContext, body: ScenarioVersion) -> tuple:
    conn, scene = sc.write(ctx, body, "scenario.contribute")
    ask = conn.execute(
        "SELECT * FROM scn_asks WHERE id=? AND scenario_id=? FOR UPDATE", (body.ask_id, scene["id"])
    ).fetchone()
    if not ask:
        raise ApiError("NOT_FOUND")
    if ctx.principal.user_id not in (ask["asker_id"], ask["assignee_id"]):
        raise ApiError("PERMISSION_DENIED")
    return conn, scene, ask


def check_limit(conn: db.Connection, scene: str, who: str) -> None:
    limit = office(conn, "ask_open_limit", 5, 3, 10)
    count = conn.execute(
        "SELECT count(*) FROM scn_asks WHERE scenario_id=? AND assignee_id=? AND status IN ('open','partly')",
        (scene, who),
    ).fetchone()[0]
    if count >= limit:
        raise ApiError("ASK_LIMIT_REACHED")


def send(ctx: CapabilityContext, body: ScenarioVersion) -> dict:
    conn, scene, ask = locked(ctx, body)
    if ask["asker_id"] != ctx.principal.user_id or ask["status"] != "draft":
        raise ApiError("PRECONDITION_FAILED")
    member(conn, ctx, scene["id"], ask["assignee_id"])
    check_limit(conn, scene["id"], ask["assignee_id"])
    conn.execute(
        "UPDATE scn_asks SET status='open',sent_at=?,due_at=? WHERE id=?", (db.now(), due_date(conn), ask["id"])
    )
    db.log(conn, scene["project_id"], "发送场景请教", ask["id"])
    return sc.touch(conn, scene) | {"ask_id": ask["id"], "status": "open"}


def statement(
    conn: db.Connection, ctx: CapabilityContext, scene: dict, text: str, context: str, ref: dict, origin: str
) -> str:
    p = member(conn, ctx, scene["id"], ctx.principal.user_id)
    sid = "STM-" + uuid4().hex
    conn.execute(
        "INSERT INTO scn_statements(id,module_id,scenario_id,speaker_id,"
        "speaker_label,context,text,origin,evidence_ref,is_decision,created_at) "
        "VALUES(?,?,?,?,?,?,?,?,?,0,?)",
        (
            sid,
            scene["module_id"],
            scene["id"],
            p["id"],
            p["display_name"],
            context[:500],
            text,
            origin,
            sc.dump(ref),
            db.now(),
        ),
    )
    return sid


def answer(ctx: CapabilityContext, body: ScenarioVersion) -> dict:
    conn, scene, ask = locked(ctx, body)
    if ask["assignee_id"] != ctx.principal.user_id or ask["status"] not in {"open", "partly", "expired"}:
        raise ApiError("PERMISSION_DENIED")
    item = conn.execute(
        "SELECT * FROM scn_ask_items WHERE id=? AND ask_id=? FOR UPDATE", (body.item_id, ask["id"])
    ).fetchone()
    if not item or item["status"] != "open":
        raise ApiError("VERSION_CONFLICT")
    sid = statement(
        conn, ctx, scene, body.text, item["question"], {"ask_id": ask["id"], "item_id": item["id"]}, "ask_answer"
    )
    stamp = db.now()
    conn.execute(
        "UPDATE scn_ask_items SET status=?,statement_id=?,answered_at=? WHERE id=?",
        ("unclear" if body.unclear else "answered", sid, stamp, item["id"]),
    )
    left = conn.execute("SELECT 1 FROM scn_ask_items WHERE ask_id=? AND status='open' LIMIT 1", (ask["id"],)).fetchone()
    status = "partly" if left else "answered"
    conn.execute("UPDATE scn_asks SET status=?,closed_at=? WHERE id=?", (status, None if left else stamp, ask["id"]))
    db.log(conn, scene["project_id"], "答复场景请教", sid)
    return sc.touch(conn, scene) | {"ask_id": ask["id"], "statement_id": sid, "status": status}


def change(ctx: CapabilityContext, body: ScenarioVersion, operation: str) -> dict:
    conn, scene, ask = locked(ctx, body)
    if ask["status"] not in {"open", "partly", "draft", "expired"}:
        raise ApiError("PRECONDITION_FAILED")
    if operation == "withdraw":
        if ask["asker_id"] != ctx.principal.user_id:
            raise ApiError("PERMISSION_DENIED")
        conn.execute("UPDATE scn_asks SET status='withdrawn',closed_at=? WHERE id=?", (db.now(), ask["id"]))
    elif operation == "forward":
        if ask["assignee_id"] != ctx.principal.user_id or ask["status"] == "draft":
            raise ApiError("PERMISSION_DENIED")
        member(conn, ctx, scene["id"], body.target)
        if body.target in {ask["asker_id"], ask["assignee_id"]}:
            raise ApiError("VALIDATION_FAILED")
        check_limit(conn, scene["id"], body.target)
        conn.execute(
            "UPDATE scn_asks SET forwarded_from=assignee_id,assignee_id=?,status='open',due_at=? WHERE id=?",
            (body.target, due_date(conn), ask["id"]),
        )
        conn.execute(
            "UPDATE scn_ask_items SET forwarded_to=? WHERE ask_id=? AND status='open'", (body.target, ask["id"])
        )
    else:
        if ask["asker_id"] != ctx.principal.user_id:
            raise ApiError("PERMISSION_DENIED")
        if date.fromisoformat(body.date) <= datetime.now(UTC).date() or body.date <= ask["due_at"][:10]:
            raise ApiError("VALIDATION_FAILED")
        conn.execute(
            "UPDATE scn_asks SET due_at=?,reminded_at=NULL,"
            "status=CASE WHEN status='expired' THEN 'open' ELSE status END WHERE id=?",
            (body.date + "T23:59:59+00:00", ask["id"]),
        )
    db.log(
        conn,
        scene["project_id"],
        {"withdraw": "撤回场景请教", "forward": "转交场景请教", "extend": "延长请教期限"}[operation],
        ask["id"],
    )
    return sc.touch(conn, scene) | {"ask_id": ask["id"]}


def withdraw_statement(ctx: CapabilityContext, body: ScenarioVersion) -> dict:
    conn, scene = sc.write(ctx, body, "scenario.contribute")
    item = conn.execute(
        "SELECT * FROM scn_statements WHERE scenario_id=? AND id=? FOR UPDATE", (scene["id"], body.statement_id)
    ).fetchone()
    if not item:
        raise ApiError("NOT_FOUND")
    if item["speaker_id"] != ctx.principal.user_id:
        raise ApiError("PERMISSION_DENIED")
    if item["withdrawn_at"]:
        raise ApiError("STATEMENT_WITHDRAWN")
    conn.execute(
        "UPDATE scn_statements SET withdrawn_at=?,withdrawn_reason=? WHERE id=?", (db.now(), body.reason, item["id"])
    )
    from backend.domains.guide_questions import BOUNDARIES

    state = sc.read_json(scene["checkup"]) if scene["checkup"] else {}
    origins = state.get("guide_answers", {})
    if scene["lifecycle"] in {"drafting", "building"}:
        for field, _ in BOUNDARIES:
            if origins.get(field) == item["id"]:
                del origins[field]
                conn.execute(
                    f"UPDATE scn_scenarios SET {field}='',checkup=? WHERE id=?",
                    (sc.dump(state), scene["id"]),
                )
                break
    # Open a recheck item for every explicit dependency before the next acceptance.
    conn.execute(
        "INSERT INTO scn_open_items(scenario_id,type,subject,description,"
        "status,created_at) VALUES(?,'verify',?,?,'open',?)",
        (scene["id"], sc.dump({"statement_id": item["id"]}), "依据陈述已撤回，请重新核对原话及关联结论。", db.now()),
    )
    return sc.touch(conn, scene) | {"statement_id": item["id"]}


def list_for(conn: db.Connection, person: str, cid: str | None = None) -> list[dict]:
    query = (
        "SELECT a.*,s.title AS scenario_title,s.state_version FROM scn_asks a "
        "JOIN scn_scenarios s ON s.id=a.scenario_id "
        "JOIN scn_members m ON m.scenario_id=s.id AND m.user_id=? AND m.status='active' WHERE "
    )
    params = [person]
    if cid:
        query += (
            "a.scenario_id=? AND (a.asker_id=? OR (a.assignee_id=? AND a.status<>'draft') "
            "OR (m.role='owner' AND a.status<>'draft')) "
        )
        params.extend([cid, person, person])
    else:
        query += "a.assignee_id=? AND a.status IN ('open','partly','expired') "
        params.append(person)
    values = []
    for row in conn.execute(query + "ORDER BY a.due_at,a.id LIMIT 100", params):
        obj = dict(row)
        obj["overdue"] = bool(row["due_at"] < db.now() and row["status"] in {"open", "partly", "expired"})
        obj["items"] = [
            dict(i) | {"options": sc.read_json(i["options"]) or []}
            for i in conn.execute(
                "SELECT id,kind,question,why,options,status,statement_id FROM scn_ask_items WHERE ask_id=? ORDER BY id",
                (row["id"],),
            )
        ]
        values.append(obj)
    return values
