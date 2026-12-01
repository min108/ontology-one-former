"""Institution-local conversations. Queue entries and business checkpoints commit together."""

import hashlib
import json
import uuid
from contextlib import closing
from dataclasses import asdict
from datetime import UTC, datetime, timedelta

from backend import db, jobs
from backend.assistant import crypto, expiry, gateway
from backend.assistant.models import ConversationStart, Decision, Turn
from backend.capabilities.context import TenantTarget
from backend.capabilities.registry import argument_digest
from backend.core.errors import ApiError
from backend.domains.scenarios import scoped
from backend.infra.migrations import database_name
from backend.security import store as identity
from backend.security import visibility
from backend.security.context import Principal

ACTIVE = ("queued", "running", "waiting_user")
FINAL = ("completed", "partial", "failed", "cancelled", "expired")
CONVERSATION_FIELDS = (
    "id",
    "assistant",
    "title",
    "mode",
    "scenario_id",
    "status",
    "created_at",
    "updated_at",
    "last_message_at",
)
RUN_FIELDS = (
    "id",
    "status",
    "stage",
    "stage_message",
    "waiting_on",
    "model_profile",
    "segment",
    "created_at",
    "finished_at",
)


def dump(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def unpack(value: object) -> object:
    return json.loads(value) if isinstance(value, str) else value


def selected(row: dict, fields: tuple[str, ...]) -> dict:
    return {key: row[key] for key in fields}


def identifier(prefix: str) -> str:
    return prefix + "-" + uuid.uuid4().hex


def derived(*parts: object) -> str:
    return hashlib.sha256(dump(list(parts)).encode()).hexdigest()


def until(days: int) -> str:
    return (datetime.now(UTC) + timedelta(days=days)).isoformat()


def workspace(
    person: Principal, assistant: str, scenario_id: str | None = None, conn: db.Connection | None = None
) -> None:
    TenantTarget.require_local(person, None)
    perms = gateway.workspace_permissions(person, assistant, scenario_id, conn)
    if (
        person.identity_kind != "session"
        or ("agent.scenario.use" if scenario_id else "agent." + assistant + ".use") not in perms
    ):
        raise ApiError("PERMISSION_DENIED")


def check_capsule(conn: db.Connection, person: Principal, assistant: str, capsule: dict) -> None:
    if capsule.get("entity_id"):
        with visibility.assistant_publication(assistant == "analyst"):
            visibility.visible_entity(conn, capsule["entity_id"])
    if capsule.get("scenario_id"):
        _, scope = scoped(conn, person, capsule["scenario_id"])
        if not scope.membership:
            raise ApiError("NOT_FOUND")


def owned(conn: db.Connection, person: Principal, cid: str, *, lock: bool = False, erasing: bool = False) -> dict:
    TenantTarget.require_local(person, None)
    row = conn.execute(
        "SELECT * FROM ag_conversations WHERE id=? AND owner_user_id=?" + (" FOR UPDATE" if lock else ""),
        (cid, person.user_id),
    ).fetchone()
    if not row or (row["status"] == "erasing" and not erasing):
        raise ApiError("NOT_FOUND")
    workspace(person, row["assistant"], row["scenario_id"], conn)
    return row


def display_conversation(person: Principal, row: dict) -> dict:
    card = selected(row, CONVERSATION_FIELDS)
    if row["summary_enc"]:
        card["title"] = crypto.unseal(person.tenant_id, row["id"], "title", row["summary_enc"])["title"]
    return card


def create(person: Principal, body: ConversationStart) -> dict:
    cid, stamp = identifier("C"), db.now()
    with closing(db.connect()) as conn, conn:
        workspace(person, body.assistant, body.context.scenario_id, conn)
        if body.context.scenario_id and body.context.entity_id:
            raise ApiError("VALIDATION_FAILED", "请从场景资料内打开要素。")
        capsule = body.context.model_dump(exclude_none=True)
        check_capsule(conn, person, body.assistant, capsule)
        crypto.key()
        conn.execute(
            "INSERT INTO ag_conversations(id,assistant,mode,scenario_id,title,"
            "owner_user_id,context,summary_enc,created_at,updated_at) "
            "VALUES(?,?,?,?,?,?,?,?,?,?)",
            (
                cid,
                body.assistant,
                "scenario" if capsule.get("scenario_id") else "general",
                capsule.get("scenario_id"),
                "新会话",
                person.user_id,
                dump(capsule),
                crypto.seal(person.tenant_id, cid, "title", {"title": body.title.strip() or "新会话"}),
                stamp,
                stamp,
            ),
        )
        return display_conversation(person, owned(conn, person, cid))


def conversations(person: Principal, assistant: str, scenario_id: str | None = None) -> dict:
    with closing(db.connect()) as conn:
        workspace(person, assistant, scenario_id, conn)
        rows = conn.execute(
            "SELECT * FROM ag_conversations WHERE owner_user_id=? AND assistant=? AND status<>'erasing' "
            + ("AND scenario_id=? " if scenario_id else "AND scenario_id IS NULL AND mode='general' ")
            + "ORDER BY updated_at DESC,id LIMIT 100",
            (person.user_id, assistant, scenario_id) if scenario_id else (person.user_id, assistant),
        ).fetchall()
        return {"items": [display_conversation(person, row) for row in rows]}


def append_message(conn: db.Connection, person: Principal, cid: str, rid: str, role: str, body: dict) -> None:
    # Callers hold the conversation lock. Two tabs cannot allocate the same sequence.
    ident = identifier("M")
    seq = conn.execute("SELECT coalesce(MAX(seq),0)+1 FROM ag_messages WHERE conversation_id=?", (cid,)).fetchone()[0]
    stamp = db.now()
    conn.execute(
        "INSERT INTO ag_messages(id,conversation_id,seq,role,content_enc,run_id,created_at) VALUES(?,?,?,?,?,?,?)",
        (ident, cid, seq, role, crypto.seal(person.tenant_id, ident, "message", body), rid, stamp),
    )
    conn.execute("UPDATE ag_conversations SET last_message_at=?,updated_at=? WHERE id=?", (stamp, stamp, cid))


def event(conn: db.Connection, rid: str, kind: str, payload: dict) -> None:
    # Only platform-authored status metadata may enter the replay log.
    permitted = {"stage", "status", "step", "level", "action_id", "count", "code"}
    if set(payload) - permitted:
        raise ValueError("unsupported event payload")
    seq = conn.execute("SELECT coalesce(MAX(seq),0)+1 FROM ag_events WHERE run_id=?", (rid,)).fetchone()[0]
    conn.execute(
        "INSERT INTO ag_events(run_id,seq,type,payload,created_at) VALUES(?,?,?,?,?)",
        (rid, seq, kind, dump(payload), db.now()),
    )


def queue_table() -> str:
    return "`" + database_name(identity._config()["database"]) + "`.ontology_task_queue"


def enqueue(conn: db.Connection, person: Principal, cid: str, rid: str, *, resume: bool = False) -> None:
    # Control and tenant databases are on the same MySQL installation. Both writes
    # use the very same InnoDB transaction so a crash cannot orphan a pending turn.
    table = queue_table()
    slot = jobs._slot(person.tenant_id, "agent_run", rid)
    principal = dump(asdict(person))
    if resume:
        conn.execute(
            "UPDATE " + table + " SET status='queued',attempts=0,available_at=UTC_TIMESTAMP(6),"
            "lease_token=NULL,lease_until=NULL,principal_json=?,active_key=?,last_error='',updated_at=UTC_TIMESTAMP(6) "
            "WHERE job_id=? AND tenant_id=? AND kind='agent_run'",
            (principal, slot, rid, person.tenant_id),
        )
        conn.execute("UPDATE jobs SET status='queued',updated_at=? WHERE id=?", (db.now(), rid))
    else:
        conn.execute(
            "INSERT INTO " + table + "(job_id,tenant_id,kind,entity_id,principal_json,args_json,status,available_at,"
            "active_key,created_at,updated_at) "
            "VALUES(?,?,'agent_run',?,?,?,'queued',UTC_TIMESTAMP(6),?,UTC_TIMESTAMP(6),UTC_TIMESTAMP(6))",
            (rid, person.tenant_id, cid, principal, dump([rid]), slot),
        )
        conn.execute(
            "INSERT INTO jobs(id,kind,entity_id,status,progress,message,result,created_at,updated_at) "
            "VALUES(?,'agent_run',?,'queued',0,'已排队','{}',?,?)",
            (rid, cid, db.now(), db.now()),
        )


def terminal_delivery(rid: str, status: str) -> tuple[str, str] | None:
    if status not in {"queued", "running"}:
        return None
    delivery = jobs.queue_status(rid)
    if delivery and delivery["status"] in {"failed", "cancelled"}:
        return delivery["status"], delivery["last_error"] or "办理已停止，可以重新发起。"
    return None


def reconcile_owned(conn: db.Connection, person: Principal, cid: str) -> None:
    """The currently authorized owner settles a dead delivery under the conversation lock."""
    expiry.close_waiting(conn, person, cid)
    for run in conn.execute(
        "SELECT id,conversation_id,status FROM ag_runs WHERE conversation_id=? AND status IN ('queued','running')",
        (cid,),
    ).fetchall():
        if delivery := terminal_delivery(run["id"], run["status"]):
            status, message = delivery
            complete(conn, person, run, status, message)


def post(person: Principal, body: Turn) -> dict:
    if not body.text.strip():
        raise ApiError("VALIDATION_FAILED")
    jobs.ensure_queue()
    rid = derived(person.tenant_id, person.user_id, body.conversation_id, body.client_token)
    content = {
        "text": body.text,
        "request": body.request.model_dump() if body.request else None,
        "profile": body.profile,
    }
    with closing(db.connect()) as conn, conn:
        row = owned(conn, person, body.conversation_id, lock=True)
        cid = row["id"]
        reconcile_owned(conn, person, cid)
        check_capsule(conn, person, row["assistant"], unpack(row["context"]) or {})
        existing = conn.execute("SELECT * FROM ag_runs WHERE id=?", (rid,)).fetchone()
        old = conn.execute(
            "SELECT id,content_enc FROM ag_messages WHERE conversation_id=? AND run_id=? AND role='user'", (cid, rid)
        ).fetchone()
        if old and not existing:
            raise ApiError("ACTION_EXPIRED", "这次办理记录已满一年。可查阅原对话，或重新发起办理。")
        if existing:
            if not old or crypto.unseal(person.tenant_id, old["id"], "message", old["content_enc"]) != content:
                raise ApiError("IDEMPOTENCY_CONFLICT")
            return selected(existing, RUN_FIELDS)
        if row["status"] != "active":
            raise ApiError("PRECONDITION_FAILED")
        if conn.execute(
            "SELECT 1 FROM ag_runs WHERE conversation_id=? AND status IN ('running','queued','waiting_user') LIMIT 1",
            (cid,),
        ).fetchone():
            raise ApiError("RUN_BUSY")
        if body.request:
            gateway.bind_conversation(body.request.arguments, cid)
            gateway.contract(
                person, row["assistant"], body.request.capability, body.request.arguments, row["scenario_id"]
            )
        stamp = db.now()
        conn.execute(
            "INSERT INTO ag_runs(id,conversation_id,kind,status,stage,"
            "stage_message,principal,model_profile,limits,created_at) "
            "VALUES(?,?,'turn','queued','queued','正在等待后台处理',?,?,?,?)",
            (
                rid,
                cid,
                dump({"user_id": person.user_id, "tenant_id": person.tenant_id, "auth_version": person.auth_version}),
                body.profile,
                dump({"steps": 4}),
                stamp,
            ),
        )
        append_message(conn, person, cid, rid, "user", content)
        enqueue(conn, person, cid, rid)
        event(conn, rid, "state", {"status": "queued", "stage": "queued"})
        return {"id": rid, "conversation_id": cid, "status": "queued", "model_profile": body.profile}


def run_locked(conn: db.Connection, person: Principal, cid: str, rid: str) -> tuple[dict, dict]:
    conv = owned(conn, person, cid, lock=True)
    run = conn.execute("SELECT * FROM ag_runs WHERE id=? AND conversation_id=? FOR UPDATE", (rid, cid)).fetchone()
    if not run:
        raise ApiError("NOT_FOUND")
    return conv, run


def complete(
    conn: db.Connection, person: Principal, run: dict, status: str, text: str, *, code: str | None = None
) -> None:
    rid = run["id"]
    stamp = db.now()
    conn.execute(
        "UPDATE ag_runs SET status=?,waiting_on='none',stage=?,stage_message=?,finished_at=?,error=? WHERE id=?",
        (status, status, text[:250], stamp, dump({"code": code}) if code else None, rid),
    )
    # Business failure/decline is a handled terminal result, not a transport retry.
    conn.execute(
        "UPDATE jobs SET status='completed',progress=100,message=?,updated_at=? WHERE id=?", (text[:250], stamp, rid)
    )
    conn.execute(
        "UPDATE ag_pending_actions SET status='closed' WHERE run_id=? AND status IN ('pending','confirmed')", (rid,)
    )
    if status == "completed":
        from backend.assistant import answers

        answers.record(conn, person, run)
    append_message(conn, person, run["conversation_id"], rid, "assistant", {"text": text})
    event(conn, rid, "state", {"status": status, "stage": status, **({"code": code} if code else {})})


def decide(person: Principal, body: Decision) -> dict:
    with closing(db.connect()) as conn, conn:
        conv = owned(conn, person, body.conversation_id, lock=True)
        expiry.close_waiting(conn, person, conv["id"])
        action = conn.execute(
            "SELECT a.* FROM ag_pending_actions a JOIN ag_runs r ON r.id=a.run_id "
            "WHERE a.id=? AND r.conversation_id=? FOR UPDATE",
            (body.action_id, conv["id"]),
        ).fetchone()
        if not action:
            raise ApiError("NOT_FOUND")
        if action["status"] != "expired":
            result = _record_decision(conn, person, conv, action, body)
            if result is not None:
                return result
    raise ApiError("ACTION_EXPIRED")


def _record_decision(conn: db.Connection, person: Principal, conv: dict, action: dict, body: Decision) -> dict | None:
    _, run = run_locked(conn, person, conv["id"], action["run_id"])
    desired = "confirmed" if body.choice == "confirm" else "rejected"
    if action["status"] in {desired, "executed" if desired == "confirmed" else "rejected"}:
        return {"id": action["id"], "status": action["status"], "run_id": run["id"]}
    if action["status"] != "pending" or run["status"] != "waiting_user":
        raise ApiError("VERSION_CONFLICT")
    if body.choice == "confirm":
        check_capsule(conn, person, conv["assistant"], unpack(conv["context"]) or {})
        args = crypto.unseal(person.tenant_id, action["id"], "args", action["args_enc"])
        item, frozen = gateway.contract(person, conv["assistant"], action["capability_id"], args, conv["scenario_id"])
        from backend.assistant import baseline

        baseline.verify(conn, action, item, frozen)
        if argument_digest(frozen) != action["args_digest"]:
            raise ApiError("ITEM_CHANGED")
    stamp = db.now()
    if expiry.elapsed(action, stamp) and expiry.close_run(conn, person, run, stamp):
        return None
    conn.execute(
        "UPDATE ag_pending_actions SET status=?,answer_enc=?,answered_by=?,answered_at=? WHERE id=?",
        (
            desired,
            crypto.seal(person.tenant_id, action["id"], "decision", {"choice": body.choice}),
            person.user_id,
            db.now(),
            action["id"],
        ),
    )
    if body.choice == "reject":
        complete(conn, person, run, "cancelled", "已按你的选择结束，本步操作未执行。")
    else:
        conn.execute(
            "UPDATE ag_runs SET status='queued',waiting_on='none',stage='resume',segment=segment+1 WHERE id=?",
            (run["id"],),
        )
        enqueue(conn, person, conv["id"], run["id"], resume=True)
        event(conn, run["id"], "state", {"status": "queued", "stage": "resume"})
    return {"id": action["id"], "status": desired, "run_id": run["id"]}


def cancel(person: Principal, cid: str, rid: str) -> dict:
    with closing(db.connect()) as conn, conn:
        conv = owned(conn, person, cid, lock=True)
        reconcile_owned(conn, person, conv["id"])
        _, run = run_locked(conn, person, cid, rid)
        if run["status"] in ACTIVE:
            conn.execute("UPDATE ag_runs SET cancel_requested=1 WHERE id=?", (rid,))
            complete(conn, person, run, "cancelled", "已停止，已完成的步骤和回执已保留。")
        return {"id": rid, "status": "cancelled" if run["status"] in ACTIVE else run["status"]}


def archive(person: Principal, cid: str) -> dict:
    with closing(db.connect()) as conn, conn:
        owned(conn, person, cid, lock=True)
        reconcile_owned(conn, person, cid)
        if conn.execute(
            "SELECT 1 FROM ag_runs WHERE conversation_id=? AND status IN ('running','queued','waiting_user')", (cid,)
        ).fetchone():
            raise ApiError("RUN_BUSY")
        conn.execute("UPDATE ag_conversations SET status='archived',updated_at=? WHERE id=?", (db.now(), cid))
        return {"id": cid, "status": "archived"}


def replay(person: Principal, rid: str, after: int, cid: str | None = None) -> dict:
    TenantTarget.require_local(person, None)
    with closing(db.connect()) as conn:
        run = conn.execute("SELECT conversation_id,status FROM ag_runs WHERE id=?", (rid,)).fetchone()
        if not run or (cid is not None and cid != run["conversation_id"]):
            raise ApiError("NOT_FOUND")
        owned(conn, person, run["conversation_id"])
        rows = conn.execute(
            "SELECT seq,type,payload,created_at FROM ag_events WHERE run_id=? AND seq>? ORDER BY seq LIMIT 200",
            (rid, after),
        ).fetchall()
        delivery = terminal_delivery(rid, run["status"])
        return {
            "status": delivery[0] if delivery else expiry.observed_status(conn, rid, run["status"]),
            "items": [dict(r) | {"payload": unpack(r["payload"])} for r in rows],
        }


def detail(person: Principal, cid: str) -> dict:
    with closing(db.connect()) as conn:
        conv = owned(conn, person, cid)
        capsule = unpack(conv["context"]) or {}
        try:
            check_capsule(conn, person, conv["assistant"], capsule)
        except ApiError:
            capsule = {}
        messages = []
        questions = {}
        for row in conn.execute(
            "SELECT * FROM (SELECT * FROM ag_messages WHERE conversation_id=? "
            "ORDER BY seq DESC LIMIT 100) m ORDER BY seq",
            (cid,),
        ):
            body = crypto.unseal(person.tenant_id, row["id"], "message", row["content_enc"])
            messages.append(selected(row, ("id", "role", "seq", "created_at", "run_id")) | {"text": body["text"]})
            if row["role"] == "user":
                questions[row["run_id"]] = body
        runs = []
        for run in conn.execute(
            "SELECT * FROM ag_runs WHERE conversation_id=? ORDER BY created_at DESC LIMIT 25", (cid,)
        ):
            view = selected(run, RUN_FIELDS)
            if delivery := terminal_delivery(run["id"], run["status"]):
                status, message = delivery
                view.update(status=status, stage=status, stage_message=message, waiting_on="none")

            view["steps"] = [
                selected(s, ("id", "seq", "capability_id", "title", "status", "error_code"))
                for s in conn.execute("SELECT * FROM ag_steps WHERE run_id=? ORDER BY seq", (run["id"],))
            ]
            view["actions"] = []
            for a in conn.execute("SELECT * FROM ag_pending_actions WHERE run_id=? ORDER BY expires_at", (run["id"],)):
                action = selected(a, ("id", "capability_id", "level", "status", "expires_at"))
                if run["status"] == "waiting_user" and expiry.elapsed(a, db.now()):
                    action["status"] = "expired"
                    view.update(
                        status="expired",
                        stage="expired",
                        waiting_on="none",
                        stage_message=expiry.EXPLANATION,
                        finished_at=a["expires_at"],
                    )
                    for step in view["steps"]:
                        if step["id"] == a["step_id"]:
                            step.update(status="expired", error_code="ACTION_EXPIRED")
                if action["status"] == "pending":
                    args = crypto.unseal(person.tenant_id, a["id"], "args", a["args_enc"])
                    try:
                        item, _ = gateway.contract(
                            person, conv["assistant"], a["capability_id"], args, conv["scenario_id"]
                        )
                        if item.id == "element.start_revision":
                            from backend.assistant import baseline

                            frozen = unpack(a["display"]).get("baseline", {})
                            live = baseline.freeze(conn, item, args)
                            action["impact"] = live["impact"]
                            action["impact_changed"] = live != frozen
                        elif item.id == "changeset.decide_items" and args.get("decision") == "edited":
                            from backend.assistant import interview_edits

                            interview_edits.target(conn, args)
                    except ApiError:
                        continue
                    action["arguments"] = args
                if action["status"] == "expired":
                    new_id = derived(person.tenant_id, person.user_id, cid, derived("renew", a["id"]))
                    if conn.execute("SELECT 1 FROM ag_runs WHERE id=? AND conversation_id=?", (new_id, cid)).fetchone():
                        action["renewed_run_id"] = new_id
                    elif conv["status"] == "active" and capsule == (unpack(conv["context"]) or {}):
                        args = crypto.unseal(person.tenant_id, a["id"], "args", a["args_enc"])
                        try:
                            gateway.contract(person, conv["assistant"], a["capability_id"], args, conv["scenario_id"])
                        except ApiError:
                            pass
                        else:
                            action["renewable"] = True
                view["actions"].append(action)
            from backend.assistant.receipts import manifest

            view["receipts"] = manifest(conn, person, conv["assistant"], run["id"], conv["scenario_id"])
            if conv["assistant"] == "analyst" and run["status"] == "completed":
                from backend.assistant import answers

                question = questions.get(run["id"])
                if question is None and any(r.get("summary", {}).get("rule_scope") for r in view["receipts"]):
                    # The message list has its own page limit; old results still belong to their original question.
                    original = conn.execute(
                        "SELECT id,content_enc FROM ag_messages WHERE run_id=? AND role='user' ORDER BY seq LIMIT 1",
                        (run["id"],),
                    ).fetchone()
                    if original:
                        question = crypto.unseal(person.tenant_id, original["id"], "message", original["content_enc"])
                view["answer"] = answers.for_run(
                    view["receipts"],
                    include_rule_scope=answers.asks_for_scope(question or {}),
                    money_unit=answers.requested_money_unit(question or {}),
                )
            runs.append(view)
        attachments = [
            selected(r, ("id", "filename", "size_bytes", "status", "material_id"))
            for r in conn.execute("SELECT * FROM ag_attachments WHERE conversation_id=? ORDER BY created_at", (cid,))
        ]
        return display_conversation(person, conv) | {
            "context": capsule,
            "attachments": attachments,
            "messages": messages,
            "runs": runs,
        }


def rename(person: Principal, cid: str, title: str) -> dict:
    with closing(db.connect()) as conn, conn:
        owned(conn, person, cid, lock=True)
        name = title.strip()
        if not name:
            raise ApiError("VALIDATION_FAILED")
        packet = crypto.seal(person.tenant_id, cid, "title", {"title": name})
        conn.execute("UPDATE ag_conversations SET summary_enc=?,updated_at=? WHERE id=?", (packet, db.now(), cid))
        return {"id": cid, "title": name}


def erase(person: Principal, cid: str) -> dict:
    from backend.assistant import retention

    with closing(db.connect()) as conn, conn:
        row = owned(conn, person, cid, lock=True, erasing=True)
        if row["status"] == "archived":
            retention.redact(conn, cid)
        elif row["status"] != "erasing":
            raise ApiError("PRECONDITION_FAILED", "请先归档会话，再确认删除。")
    retention.finish(cid)
    return {"id": cid, "erased": True}
