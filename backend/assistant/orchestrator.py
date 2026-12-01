"""Checkpointed, identity-bound run segments. Waiting for a person holds no worker lease."""

import asyncio
from contextlib import closing
from time import monotonic

from fastapi import HTTPException
from pydantic import ValidationError

from backend import db
from backend.assistant import baseline, crypto, gateway, receipts, runtime, store
from backend.assistant.models import Plan
from backend.capabilities.registry import argument_digest
from backend.core.errors import ApiError
from backend.security.context import Principal, require_context


def load(person: Principal, rid: str) -> tuple[str, str, dict, dict, list[dict], bool] | None:
    with closing(db.connect()) as conn, conn:
        row = conn.execute("SELECT conversation_id FROM ag_runs WHERE id=?", (rid,)).fetchone()
        if not row:
            raise ApiError("NOT_FOUND")
        conv, run = store.run_locked(conn, person, row[0], rid)
        if run["status"] not in ("queued", "running"):
            return None
        capsule = store.unpack(conv["context"]) or {}
        store.check_capsule(conn, person, conv["assistant"], capsule)
        conn.execute(
            "UPDATE ag_runs SET status='running',stage='working',"
            "stage_message='正在处理',started_at=coalesce(started_at,?) WHERE id=?",
            (db.now(), rid),
        )
        store.event(conn, rid, "state", {"status": "running", "stage": "working"})
        current = conn.execute("SELECT * FROM ag_messages WHERE run_id=? AND role='user'", (rid,)).fetchone()
        history = []
        for m in conn.execute(
            "SELECT id,role,content_enc FROM ag_messages WHERE conversation_id=? AND seq<? ORDER BY seq DESC LIMIT 8",
            (conv["id"], current["seq"]),
        ):
            value = crypto.unseal(person.tenant_id, m["id"], "message", m["content_enc"])
            history.append({"role": m["role"], "text": value["text"][:600]})
        return (
            conv["id"],
            conv["assistant"],
            capsule,
            crypto.unseal(person.tenant_id, current["id"], "message", current["content_enc"]),
            history[::-1],
            bool(run["plan"]),
        )


def prepare(person: Principal, cid: str, rid: str, assistant: str, plan: Plan, origin: str, usage: dict | None) -> None:
    with closing(db.connect()) as conn, conn:
        conv, run = store.run_locked(conn, person, cid, rid)
        if run["status"] != "running" or run["plan"]:
            return
        safe = []
        for index, req in enumerate(plan.steps, 1):
            gateway.bind_conversation(req.arguments, cid)
            item, args = gateway.contract(person, assistant, req.capability, req.arguments, conv["scenario_id"])
            ident = store.derived(rid, index)
            digest = argument_digest(args)
            conn.execute(
                "INSERT INTO ag_steps(id,run_id,seq,type,capability_id,title,status,"
                "args_digest,result_enc,idempotency_key,started_at) "
                "VALUES(?,?,?,?,?,?,'ready',?,?,?,?)",
                (
                    ident,
                    rid,
                    index,
                    "read" if item.confirm == "L0" else "write",
                    item.id,
                    item.title,
                    digest,
                    crypto.seal(person.tenant_id, ident, "step", {"arguments": args}),
                    store.derived(rid, index, digest),
                    db.now(),
                ),
            )
            safe.append({"seq": index, "capability": item.id, "level": item.confirm})
        conn.execute(
            "UPDATE ag_runs SET plan=?,`usage`=? WHERE id=?",
            (store.dump({"origin": origin, "steps": safe}), store.dump(usage or {}), rid),
        )
        day = db.now()[:10]
        conn.execute(
            "INSERT INTO ag_usage_daily(day,user_id,assistant,model,runs,"
            "input_tokens,output_tokens) VALUES(?,?,?,?,1,?,?) "
            "ON DUPLICATE KEY UPDATE runs=runs+1,"
            "input_tokens=input_tokens+VALUES(input_tokens),output_tokens=output_tokens+VALUES(output_tokens)",
            (
                day,
                person.user_id,
                assistant,
                origin + "-" + run["model_profile"],
                (usage or {}).get("input_tokens") or 0,
                (usage or {}).get("output_tokens") or 0,
            ),
        )
        store.event(conn, rid, "plan", {"count": len(safe), "stage": "prepared"})
        calculating = (
            assistant == "analyst"
            and origin == "harness"
            and any(
                step["capability"]
                in {"object.query", "object.aggregate", "object.traverse", "rule.evaluate", "metric.evaluate"}
                for step in safe
            )
        )
        if plan.reply and not calculating:
            store.append_message(conn, person, cid, rid, "assistant", {"text": plan.reply})
        if not safe:
            store.complete(conn, person, run, "completed", "本轮答复已保存。")


def advance(person: Principal, cid: str, rid: str) -> bool:
    with closing(db.connect()) as conn, conn:
        conv, run = store.run_locked(conn, person, cid, rid)
        if run["status"] != "running":
            return False
        store.check_capsule(conn, person, conv["assistant"], store.unpack(conv["context"]) or {})
        step = conn.execute(
            "SELECT * FROM ag_steps WHERE run_id=? AND status<>'completed' ORDER BY seq LIMIT 1 FOR UPDATE", (rid,)
        ).fetchone()
        if not step:
            store.complete(conn, person, run, "completed", "已完成本轮操作，可以查看各步结果和依据。")
            return False
        sid = step["id"]
        args = crypto.unseal(person.tenant_id, sid, "step", step["result_enc"])["arguments"]
        item, params = gateway.contract(person, conv["assistant"], step["capability_id"], args, conv["scenario_id"])
        frozen = argument_digest(params)
        if frozen != step["args_digest"]:
            raise ApiError("ITEM_CHANGED")
        action = None
        if item.confirm != "L0":
            action = conn.execute("SELECT * FROM ag_pending_actions WHERE step_id=? FOR UPDATE", (sid,)).fetchone()
            if not action:
                aid = store.identifier("A")
                conn.execute(
                    "INSERT INTO ag_pending_actions(id,run_id,step_id,type,capability_id,"
                    "level,args_enc,args_digest,display,expires_at) "
                    "VALUES(?,?,?,'confirm',?,?,?,?,?,?)",
                    (
                        aid,
                        rid,
                        sid,
                        item.id,
                        item.confirm,
                        crypto.seal(person.tenant_id, aid, "args", params),
                        frozen,
                        store.dump({"title": item.title, "baseline": baseline.freeze(conn, item, params)}),
                        store.until(7),
                    ),
                )
                conn.execute("UPDATE ag_steps SET status='waiting_user' WHERE id=?", (sid,))
                conn.execute(
                    "UPDATE ag_runs SET status='waiting_user',stage='confirm',"
                    "waiting_on='user',stage_message='等待你核对并确认操作' WHERE id=?",
                    (rid,),
                )
                conn.execute(
                    "UPDATE jobs SET status='completed',message='等待本人确认',updated_at=? WHERE id=?", (db.now(), rid)
                )
                store.event(
                    conn,
                    rid,
                    "confirmation",
                    {"status": "waiting_user", "step": step["seq"], "level": item.confirm, "action_id": aid},
                )
                return False
            if action["status"] != "confirmed" or action["answered_by"] != person.user_id:
                raise ApiError("CONFIRMATION_REQUIRED")
            if action["expires_at"] <= db.now():
                raise ApiError("ACTION_EXPIRED")
            args = crypto.unseal(person.tenant_id, action["id"], "args", action["args_enc"])
            if frozen != action["args_digest"] or frozen != argument_digest(args):
                raise ApiError("ITEM_CHANGED")
            baseline.verify(conn, action, item, args)
        started = monotonic()
        result = gateway.execute(
            person,
            conv["assistant"],
            item.id,
            args,
            run=rid,
            scenario_id=conv["scenario_id"],
            action=step["idempotency_key"] if action else None,
            digest=frozen if action else None,
            conn=conn,
        )
        receipt = receipts.save(conn, person, conv["assistant"], rid, step, args, result)
        conn.execute(
            "UPDATE ag_steps SET status='completed',result_enc=?,result_digest=?,"
            "duration_ms=?,finished_at=? WHERE id=?",
            (
                crypto.seal(person.tenant_id, sid, "step", {"receipt": receipt}),
                store.derived(result),
                round((monotonic() - started) * 1000),
                db.now(),
                sid,
            ),
        )
        if action:
            conn.execute("UPDATE ag_pending_actions SET status='executed' WHERE id=?", (action["id"],))
        store.event(conn, rid, "step", {"status": "completed", "step": step["seq"]})
        return True


async def run(rid: str) -> None:
    # Registration is deterministic and shared with REST, including in a separate worker process.
    from backend.api.v2 import routes  # noqa: F401

    person = require_context()
    try:
        from backend.assistant import inline

        inline_cid = await asyncio.to_thread(inline.find, person, rid)
        if inline_cid:
            await inline.process(person, inline_cid, rid)
            return
        data = await asyncio.to_thread(load, person, rid)
        if not data:
            return
        cid, assistant, capsule, content, history, prepared = data
        if not prepared:
            plan, origin, usage = await runtime.plan(
                person,
                assistant,
                content,
                {**capsule, "conversation_id": cid},
                history,
                gateway.catalog(person, assistant, capsule.get("scenario_id")),
                content["profile"],
            )
            await asyncio.to_thread(prepare, person, cid, rid, assistant, plan, origin, usage)
        while await asyncio.to_thread(advance, person, cid, rid):
            pass
    except (ApiError, HTTPException, ValidationError, ValueError) as error:
        if isinstance(error, HTTPException) and error.status_code in (401, 403):
            raise
        code = (
            error.code
            if isinstance(error, ApiError)
            else "MODEL_UNAVAILABLE"
            if isinstance(error, HTTPException)
            else "VALIDATION_FAILED"
        )
        with closing(db.connect()) as conn, conn:
            row = conn.execute("SELECT conversation_id FROM ag_runs WHERE id=?", (rid,)).fetchone()
            if not row:
                raise
            _, record = store.run_locked(conn, person, row[0], rid)
            if record["status"] in store.ACTIVE:
                from backend.assistant.expiry import close_run

                if code == "ACTION_EXPIRED" and close_run(conn, person, record, db.now()):
                    return
                completed = conn.execute(
                    "SELECT 1 FROM ag_steps WHERE run_id=? AND status='completed' LIMIT 1", (rid,)
                ).fetchone()
                conn.execute(
                    "UPDATE ag_steps SET status='failed',error_code=? WHERE run_id=? AND "
                    "status IN ('ready','waiting_user') ORDER BY seq LIMIT 1",
                    (code, rid),
                )
                store.complete(
                    conn, person, record, "partial" if completed else "failed", ApiError(code).message, code=code
                )
