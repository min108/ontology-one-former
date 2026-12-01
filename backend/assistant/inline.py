"""Durable page actions with private arguments, stable target checks and resumable result delivery."""

import asyncio
from contextlib import closing
from uuid import uuid4

from fastapi import HTTPException

from backend import agent_tasks, db, harness_runs, jobs, skill_harness
from backend.assistant import crypto, page_actions, store
from backend.core.errors import ApiError
from backend.security import visibility
from backend.security.context import Principal


async def action(person: Principal, name: str, ident: str, body: dict) -> dict:
    page_actions.register_operations()
    handler = harness_runs.registered_operation(name)
    if handler is None:
        raise ApiError("VALIDATION_FAILED", "请选择已登记的页面操作。")
    return await handler(person, ident, body)


def check_refs(conn: db.Connection, ids: set) -> dict:
    # Non-entity identifiers include flow nodes and table rows. Only actual entity IDs are permission-bearing.
    values = sorted(v for v in ids if isinstance(v, str) and v)
    if not values:
        return {}
    if len(values) > 250:
        raise ApiError("QUOTA_EXCEEDED")
    rows = conn.execute(
        "SELECT id,version,status,updated_at FROM entities WHERE id IN (" + ",".join("?" for _ in values) + ")", values
    ).fetchall()
    visible = visibility.visible_entities(conn, [r["id"] for r in rows])
    if len(visible) != len(rows):
        raise ApiError("NOT_FOUND")
    return {r["id"]: [r["version"], r["status"], r["updated_at"]] for r in rows}


def find(person: Principal, rid: str) -> str | None:
    with closing(db.connect()) as conn:
        row = conn.execute(
            "SELECT c.id FROM ag_runs r JOIN ag_conversations c ON "
            "c.id=r.conversation_id WHERE r.id=? AND r.kind='inline' AND c.owner_user_id=?",
            (rid, person.user_id),
        ).fetchone()
        return row["id"] if row else None


def request_data(conn: db.Connection, person: Principal, rid: str) -> dict:
    row = conn.execute("SELECT id,content_enc FROM ag_messages WHERE run_id=? AND role='user'", (rid,)).fetchone()
    if not row:
        raise ApiError("NOT_FOUND")
    return crypto.unseal(person.tenant_id, row["id"], "message", row["content_enc"])


def persist(person: Principal, body: harness_runs.TaskBody, spec: dict) -> dict:
    jobs.ensure_queue()
    rid = uuid4().hex
    cid = store.identifier("C")
    stamp = db.now()
    assistant = "analyst" if body.operation == "ai_ask" else "builder"
    with closing(db.connect()) as conn, conn:
        store.workspace(person, assistant)
        crypto.key()
        ids = page_actions._ids(body.body)
        if body.entity_id:
            ids.add(body.entity_id)
        refs = check_refs(conn, ids)
        conn.execute(
            "INSERT INTO ag_conversations(id,assistant,mode,title,owner_user_id,"
            "context,summary_enc,created_at,updated_at) VALUES(?,?,'inline','页面办理',?,'{}',?,?,?)",
            (
                cid,
                assistant,
                person.user_id,
                crypto.seal(person.tenant_id, cid, "title", {"title": spec["title"]}),
                stamp,
                stamp,
            ),
        )
        conn.execute(
            "INSERT INTO ag_runs(id,conversation_id,kind,status,stage,"
            "stage_message,principal,model_profile,limits,created_at) VALUES(?,?,"
            "'inline','queued','queued','正在等待页面操作',?,'fast',?,?)",
            (
                rid,
                cid,
                store.dump(
                    {"user_id": person.user_id, "tenant_id": person.tenant_id, "auth_version": person.auth_version}
                ),
                store.dump({"operation": body.operation}),
                stamp,
            ),
        )
        store.append_message(
            conn,
            person,
            cid,
            rid,
            "user",
            {
                "text": spec["instruction"],
                "operation": body.operation,
                "entity_id": body.entity_id,
                "body": body.body,
                "href": spec["href"],
                "title": spec["title"],
                "refs": refs,
            },
        )
        store.enqueue(conn, person, cid, rid)
        store.event(conn, rid, "state", {"status": "queued", "stage": "queued"})
    return {
        "id": rid,
        "run_id": rid,
        "kind": body.operation,
        "title": spec["title"],
        "entity_id": body.entity_id,
        "status": "queued",
        "href": spec["href"],
        "created_at": stamp,
    }


async def start(person: Principal, body: harness_runs.TaskBody) -> dict:
    spec = await action(person, body.operation, body.entity_id, body.body)
    return await asyncio.to_thread(persist, person, body, spec)


def begin(person: Principal, cid: str, rid: str) -> dict | None:
    with closing(db.connect()) as conn, conn:
        _, run = store.run_locked(conn, person, cid, rid)
        if run["status"] == "running":
            # The old worker may already have committed a business draft. Automatic replay could duplicate it.
            store.complete(conn, person, run, "failed", "上次办理中断，请先核对业务草稿。", code="ITEM_CHANGED")
            return None
        if run["status"] != "queued":
            return None
        details = request_data(conn, person, rid)
        if check_refs(conn, set(details["refs"])) != details["refs"]:
            raise ApiError("VERSION_CONFLICT")
        conn.execute(
            "UPDATE ag_runs SET status='running',stage='working',"
            "stage_message='正在处理页面操作',started_at=? WHERE id=?",
            (db.now(), rid),
        )
        store.event(conn, rid, "state", {"status": "running", "stage": "working"})
        return details


def finish(person: Principal, cid: str, rid: str, result: object, proof: dict) -> None:
    with closing(db.connect()) as conn, conn:
        _, run = store.run_locked(conn, person, cid, rid)
        if run["status"] != "running":
            return
        refs = check_refs(conn, set(proof["snapshot"]))
        if refs != {k: list(v) for k, v in proof["snapshot"].items()}:
            raise ApiError("DATA_CHANGED")
        if len(store.dump(result).encode()) > 2 * 1024 * 1024:
            raise ApiError("QUOTA_EXCEEDED")
        sid = store.identifier("T")
        conn.execute(
            "INSERT INTO ag_steps(id,run_id,seq,type,capability_id,title,status,"
            "result_enc,result_digest,started_at,finished_at) VALUES(?,?,1,'read',"
            "'page.result','页面办理结果','completed',?,?,?,?)",
            (
                sid,
                rid,
                crypto.seal(
                    person.tenant_id,
                    sid,
                    "inline",
                    {"result": result, "refs": refs, "config": proof.get("configuration_revision")},
                ),
                store.derived(result),
                run["started_at"],
                db.now(),
            ),
        )
        store.complete(conn, person, run, "completed", "页面结果已就绪，请回到原工作台核对。")


async def process(person: Principal, cid: str, rid: str) -> None:
    try:
        data = await asyncio.to_thread(begin, person, cid, rid)
        if not data:
            return
        spec = await action(person, data["operation"], data["entity_id"], data["body"])
        work = asyncio.create_task(spec["operation"]())
        try:
            while not work.done():
                done, _ = await asyncio.wait({work}, timeout=1)
                if done:
                    break
                await asyncio.to_thread(agent_tasks.current, person)
                if await asyncio.to_thread(stopped, person, cid, rid):
                    return
            result = await work
            await asyncio.to_thread(agent_tasks.current, person)
            await asyncio.to_thread(spec["guard"])
            await asyncio.to_thread(finish, person, cid, rid, result, spec["proof"])
        finally:
            if not work.done():
                work.cancel()
                await asyncio.gather(work, return_exceptions=True)
    except (ApiError, HTTPException, ValueError, RuntimeError) as error:

        def fail() -> None:
            with closing(db.connect()) as conn, conn:
                _, run = store.run_locked(conn, person, cid, rid)
                if run["status"] in {"queued", "running"}:
                    store.complete(
                        conn, person, run, "failed", "本次未能完成，请重新核对权限、来源版本和模型配置。", code=code
                    )

        code = error.code if isinstance(error, ApiError) else "MODEL_UNAVAILABLE"
        await asyncio.to_thread(fail)


def stopped(person: Principal, cid: str, rid: str) -> bool:
    with closing(db.connect()) as conn:
        store.owned(conn, person, cid)
        row = conn.execute("SELECT status FROM ag_runs WHERE id=? AND conversation_id=?", (rid, cid)).fetchone()
        return not row or row["status"] != "running"


def detail(person: Principal, cid: str, rid: str, *, summary: bool = False) -> dict:
    with closing(db.connect()) as conn:
        store.owned(conn, person, cid)
        run = conn.execute(
            "SELECT * FROM ag_runs WHERE id=? AND kind='inline' AND conversation_id=?", (rid, cid)
        ).fetchone()
        if not run:
            raise ApiError("NOT_FOUND")
        data = request_data(conn, person, rid)
        out = {
            "id": rid,
            "run_id": rid,
            "conversation_id": cid,
            "status": run["status"],
            "kind": data["operation"],
            "stage": run["stage"],
            "message": run["stage_message"],
            "title": data["title"],
            "href": data["href"],
            "entity_id": data["entity_id"],
            "created_at": run["created_at"],
            "updated_at": run["finished_at"] or run["started_at"] or run["created_at"],
        }
        if summary:
            return out
        out["instruction"] = data["text"]
        out["events"] = [
            {
                "seq": r["seq"],
                "type": r["type"],
                "stage": (store.unpack(r["payload"]) or {}).get("stage", ""),
                "created_at": r["created_at"],
            }
            for r in conn.execute(
                "SELECT seq,type,payload,created_at FROM ag_events WHERE run_id=? ORDER BY seq", (rid,)
            )
        ]
        if run["status"] == "completed":
            step = conn.execute("SELECT id,result_enc FROM ag_steps WHERE run_id=? AND seq=1", (rid,)).fetchone()
            record = crypto.unseal(person.tenant_id, step["id"], "inline", step["result_enc"])
            if (
                check_refs(conn, set(record["refs"])) != record["refs"]
                or record["config"] != skill_harness._configuration()["revision"]
            ):
                raise ApiError("DATA_CHANGED")
            if data["operation"] == "dataset_mapping":
                from ..datasets import readable_recognition

                if not readable_recognition(conn, data["entity_id"], record["result"]):
                    raise ApiError("NOT_FOUND")
            out["result"] = record["result"]
        else:
            check_refs(conn, set(data["refs"]))
        return out


def listing(person: Principal, limit: int = 30) -> list[dict]:
    with closing(db.connect()) as conn:
        rows = conn.execute(
            "SELECT r.id,r.conversation_id FROM ag_runs r JOIN ag_conversations c "
            "ON c.id=r.conversation_id WHERE r.kind='inline' AND c.owner_user_id=? ORDER BY r.created_at DESC LIMIT ?",
            (person.user_id, min(max(limit, 1), 50)),
        ).fetchall()
    result = []
    for row in rows:
        try:
            result.append(detail(person, row["conversation_id"], row["id"], summary=True))
        except (ApiError, HTTPException):
            continue
    return result
