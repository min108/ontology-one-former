"""Interview originals, one-question-at-a-time guidance and version-bound construction proposals."""

from contextlib import closing
from uuid import uuid4

from backend import db, experience, provenance
from backend.capabilities.context import CapabilityContext, TenantTarget
from backend.core.errors import ApiError
from backend.domains import build
from backend.kernel.metadata import sync_meta
from backend.security import visibility

QUESTIONS = (
    ("context", "能讲一个最近亲历的具体例子吗？"),
    ("signal", "当时看到什么情况，让你决定进一步核对？"),
    ("action", "你当时采取的第一步是什么？"),
    ("evidence", "哪份记录能帮助别人核对你的判断？"),
    ("exception", "遇到什么情况，你会换一种处理方法？"),
    ("outcome", "最后怎样确认问题已经解决？"),
    ("transfer", "同事在什么条件下可以借用这条经验？"),
    ("boundary", "还有什么边界或例外需要特别说明？"),
)


def source(
    conn: db.Connection, ctx: CapabilityContext, ident: str, *, lock: bool = False, version: int | None = None
) -> dict:
    TenantTarget.require_local(ctx.principal, None)
    visibility.visible_entity(conn, ident)
    entity = experience.session(conn, ident, lock=lock)
    if lock and entity["status"] not in {"draft", "returned"}:
        raise ApiError("PRECONDITION_FAILED")
    if version is not None and entity["version"] != version:
        raise ApiError("VERSION_CONFLICT")
    return entity


def view(entity: dict) -> dict:
    payload = entity["payload"]
    turns = [t for t in payload.get("turns", []) if t.get("role") == "user"]
    count = len(turns)
    question = (
        QUESTIONS[count - 1][1] if 0 < count <= len(QUESTIONS) and payload.get("entry_mode") == "interview" else None
    )
    return {
        "id": entity["id"],
        "title": entity["title"],
        "version": entity["version"],
        "mode": payload.get("entry_mode"),
        "source_version": payload.get("source_version"),
        "turns": turns,
        "question": question,
        "changeset_id": (payload.get("guided_proposal") or {}).get("changeset_id"),
    }


def list_sessions(ctx: CapabilityContext) -> dict:
    TenantTarget.require_local(ctx.principal, None)
    with closing(ctx.connection_factory()) as conn:
        scope = visibility.scope_for(conn)
        rows = conn.execute(
            "SELECT id FROM entities WHERE kind='material' AND "
            "JSON_UNQUOTE(JSON_EXTRACT(payload,"
            "'$.record_type'))='experience_session' ORDER BY updated_at DESC,id LIMIT 300"
        )
        visible = visibility.visible_entities(conn, [r["id"] for r in rows], scope=scope)
        return {"items": [{k: v for k, v in view(e).items() if k != "turns"} for e in visible.values()]}


def record(ctx: CapabilityContext, *, ident: str | None, title: str, mode: str, text: str, version: int | None) -> dict:
    TenantTarget.require_local(ctx.principal, None)
    conn = ctx.require_transaction()
    narrative = text.strip()
    if not narrative:
        raise ApiError("VALIDATION_FAILED")
    if ident:
        entity = source(conn, ctx, ident, lock=True, version=version)
    else:
        if not title.strip():
            raise ApiError("VALIDATION_FAILED", "请填写访谈主题。")
        stamp = db.now()
        ident = "EXP-" + uuid4().hex[:20]
        payload = {
            "record_type": "experience_session",
            "entry_mode": mode,
            "origin_type": "personal_note",
            "material_type": "经验访谈记录",
            "format": "TXT",
            "filename": title.strip() + ".txt",
            "turns": [],
            "candidates": [],
            "knowledge_candidates": [],
            "proposals": [],
        }
        conn.execute(
            "INSERT INTO entities(id,kind,title,summary,domain,org_id,status,"
            "source_kind,payload,created_at,updated_at,version) VALUES(?,"
            "'material',?,?,'综合管理',?,'draft','user',?,?,?,1)",
            (ident, title.strip(), narrative[:300], db.current_org_id(), experience.dump(payload), stamp, stamp),
        )
        entity = experience.session(conn, ident, lock=True)
        sync_meta(conn, entity, {"owner_user_id": ctx.principal.user_id, "subtype": "interview"})
    existing = len([t for t in entity["payload"]["turns"] if t.get("role") == "user"])
    if existing >= 100:
        raise ApiError("QUOTA_EXCEEDED")
    if entity["payload"]["entry_mode"] == "record":
        prior = entity["payload"].get("original_text", "")
        entity["payload"]["original_text"] = prior + ("\n\n" if prior else "") + text
        parts = [v.strip() for v in narrative.splitlines() if v.strip()]
        if existing + len(parts) > 100:
            raise ApiError("QUOTA_EXCEEDED", "单份记录最多一百段原话。")
    else:
        parts = [narrative]
    for index, line in enumerate(parts):
        dimension = QUESTIONS[existing + index - 1][0] if 0 < existing + index <= len(QUESTIONS) else "free"
        turn = experience.append_narrative(conn, entity, dimension, line)
        turn["recorded_by"] = ctx.principal.user_id
    experience.save_session(conn, entity, "保存访谈原话")
    return view(experience.session(conn, ident))


def finish(ctx: CapabilityContext, ident: str, version: int) -> dict:
    conn = ctx.require_transaction()
    entity = source(conn, ctx, ident, lock=True)
    payload = entity["payload"]
    previous = payload.get("guided_proposal") or {}
    if previous.get("source_version") == payload.get("source_version"):
        return previous
    if entity["version"] != version:
        raise ApiError("VERSION_CONFLICT")
    original = provenance.get_source_version(conn, ident, payload.get("source_version"))
    recorded = [t for t in payload.get("turns", []) if t.get("role") == "user" and t.get("chunk_id")]
    if not recorded:
        raise ApiError("PRECONDITION_FAILED", "请先保存至少一段原话。")
    run, proposal, stamp = "RCP-" + uuid4().hex[:24], "CS-" + uuid4().hex[:24], db.now()
    title = ("《" + entity["title"] + "》经验核对")[:255]
    refs = [{"material_id": ident, "source_version": original["id"]}]
    conn.execute(
        "INSERT INTO recipe_runs(id,recipe,title,status,stage,stage_message,"
        "input,state,changeset_id,created_by,created_at,finished_at) VALUES(?,"
        "'C',?,'completed','ready','已按原话形成经验候选',?,'{}',?,?,?,?)",
        (run, title, experience.dump(refs[0]), proposal, ctx.principal.user_id, stamp, stamp),
    )
    facts = build.anchored_document_facts(conn, ident, original)
    conn.execute(
        "INSERT INTO changesets(id,title,summary,origin,origin_ref,source_refs,"
        "stats,created_by,assigned_to,created_at,updated_at) VALUES(?,?,?,'recipe',?,?,?,?,?,?,?)",
        (
            proposal,
            title,
            "逐项对照访谈原话，核对适用条件、例外和已有经验。",
            run,
            experience.dump(refs),
            experience.dump({"document_facts": facts}),
            ctx.principal.user_id,
            ctx.principal.user_id,
            stamp,
            stamp,
        ),
    )
    items = payload.setdefault("candidates", [])
    cursor = 0
    for index, turn in enumerate(recorded, 1):
        quote = turn["content"]
        offset = original["text"].find(quote, cursor)
        if offset < 0:
            raise ApiError("DATA_CHANGED")
        cursor = offset + len(quote)
        ref = provenance.normalize_source_ref(
            conn,
            ident,
            {
                "source_version": original["id"],
                "start": offset,
                "end": cursor,
                "quote": quote,
                "locator": turn["locator"],
            },
        )
        cid = "INT-" + turn["id"]
        candidate = {
            "id": cid,
            "title": quote[:60],
            "kind": "knowledge",
            "content": quote,
            "summary": quote[:300],
            "source_quotes": [ref],
            "source_chunk_ids": [turn["chunk_id"]],
            "extraction_mode": "local",
            "questions": ["请核对适用条件与例外。"],
            "status": "pending",
        }
        old = next((c for c in items if c.get("id") == cid), None)
        if old and build.processed_elsewhere(old):
            continue
        if old:
            old.update(candidate)
        else:
            items.append(candidate)
        build.insert_candidate_item(conn, proposal, index, ident, candidate, original, facts)
    result = {"run_id": run, "changeset_id": proposal, "material_id": ident, "source_version": original["id"]}
    payload["guided_proposal"] = result
    experience.save_session(conn, entity, "按不可变原话版本生成经验方案")
    return result
