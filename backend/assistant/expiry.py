"""Expire a frozen confirmation under its conversation lock and renew just that step."""

from contextlib import closing

from backend import db
from backend.assistant import crypto, gateway, store
from backend.assistant.models import RenewAction, ToolRequest, Turn
from backend.core.errors import ApiError
from backend.security.context import Principal

EXPLANATION = "确认期限已过。可以重新发起这一步，核对当前内容后再决定。"


def elapsed(action: dict, stamp: str) -> bool:
    return action["status"] in {"pending", "confirmed"} and action["expires_at"] <= stamp


def close_run(conn: db.Connection, person: Principal, run: dict, stamp: str) -> bool:
    action = conn.execute(
        "SELECT id,step_id FROM ag_pending_actions WHERE run_id=? AND status IN ('pending','confirmed') "
        "AND expires_at<=? ORDER BY expires_at,id LIMIT 1 FOR UPDATE",
        (run["id"], stamp),
    ).fetchone()
    if not action:
        return False
    conn.execute("UPDATE ag_pending_actions SET status='expired' WHERE id=?", (action["id"],))
    conn.execute(
        "UPDATE ag_steps SET status='expired',error_code='ACTION_EXPIRED' WHERE id=? AND status<>'completed'",
        (action["step_id"],),
    )
    store.complete(conn, person, run, "expired", EXPLANATION, code="ACTION_EXPIRED")
    return True


def close_waiting(conn: db.Connection, person: Principal, cid: str) -> int:
    """Caller owns the conversation lock, as do decisions, sends and the scheduled worker."""
    stamp = db.now()
    runs = conn.execute(
        "SELECT r.* FROM ag_runs r WHERE r.conversation_id=? AND r.status='waiting_user' AND EXISTS ("
        "SELECT 1 FROM ag_pending_actions a WHERE a.run_id=r.id AND a.status='pending' AND a.expires_at<=?) "
        "ORDER BY r.id",
        (cid, stamp),
    ).fetchall()
    return sum(close_run(conn, person, run, stamp) for run in runs)


def observed_status(conn: db.Connection, rid: str, status: str) -> str:
    if status != "waiting_user":
        return status
    due = conn.execute(
        "SELECT 1 FROM ag_pending_actions WHERE run_id=? AND status='pending' AND expires_at<=? LIMIT 1",
        (rid, db.now()),
    ).fetchone()
    return "expired" if due else status


def sweep() -> None:
    from backend.security.context import require_context

    person = require_context()
    with closing(db.connect()) as conn:
        # End discovery's snapshot before locking. A user may already have confirmed,
        # cancelled or renewed by the time the worker acquires their conversation.
        with conn:
            ids = [
                r[0]
                for r in conn.execute(
                    "SELECT DISTINCT r.conversation_id FROM ag_runs r JOIN ag_pending_actions a ON a.run_id=r.id "
                    "WHERE r.status='waiting_user' AND a.status='pending' AND a.expires_at<=? "
                    "ORDER BY r.conversation_id",
                    (db.now(),),
                )
            ]
        for cid in ids:
            with conn:
                if conn.execute("SELECT id FROM ag_conversations WHERE id=? FOR UPDATE", (cid,)).fetchone():
                    close_waiting(conn, person, cid)


def renew(person: Principal, body: RenewAction) -> dict:
    with closing(db.connect()) as conn, conn:
        conv = store.owned(conn, person, body.conversation_id, lock=True)
        close_waiting(conn, person, conv["id"])
        action = conn.execute(
            "SELECT a.* FROM ag_pending_actions a JOIN ag_runs r ON r.id=a.run_id "
            "WHERE a.id=? AND r.conversation_id=? AND r.status='expired' AND a.status='expired' FOR UPDATE",
            (body.action_id, conv["id"]),
        ).fetchone()
        if not action:
            raise ApiError("NOT_FOUND")
        args = crypto.unseal(person.tenant_id, action["id"], "args", action["args_enc"])
        store.check_capsule(conn, person, conv["assistant"], store.unpack(conv["context"]) or {})
        item, _ = gateway.contract(person, conv["assistant"], action["capability_id"], args, conv["scenario_id"])
        request = Turn(
            conversation_id=conv["id"],
            text="重新发起" + item.title,
            request=ToolRequest(capability=item.id, arguments=args),
            client_token=store.derived("renew", action["id"]),
        )
    # Parallel retries share the new turn key. Previous completed writes and the old
    # approval are never replayed. The normal worker freezes a new confirmation.
    return store.post(person, request)
