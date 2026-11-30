"""Transactional special-project work shared by the original HTTP routes and capability gateway."""

from collections import Counter
from copy import deepcopy

from fastapi import HTTPException

from backend import db
from backend.db import entity_json, now
from backend.domains.work.special_delivery import CATEGORIES, DISPOSITIONS, authorize_snapshot, record_protection
from backend.jobs import enqueue
from backend.kernel.metadata import sync_meta
from backend.projects import _get, _save
from backend.security.context import require_context
from backend.security.visibility import require_local_element
from backend.special_projects import (
    _evidence,
    _refinement_busy,
    audit,
    edge,
    insert,
    jd,
    materials,
    normalize_ref,
    project,
    scoped,
    uid,
    validate_scope,
)
from backend.work_context import attach_context, attach_matter_context


def open_record(c: db.Connection, b: dict) -> str:
    title = str(b.get("title", "")).strip()
    scope = str(b.get("scope", "")).strip()
    if not title or not scope:
        raise HTTPException(422, "请填写专项名称和本次整理范围。")
    orgs = [str(x) for x in b.get("subject_org_ids", [])]
    for oid in orgs:
        _get(c, oid, "organization")
    payload = {
        "project_mode": "special_review",
        "work_type": b.get("work_type", "专项工作"),
        "owner": str(b.get("owner", "")),
        "objective": b.get("objective") or "围绕本次业务实践整理可复用业务资产。",
        "scope": scope,
        "work_period": b.get("work_period", ""),
        "original_work_status": b.get("original_work_status", "已结束"),
        "original_work_conclusion": b.get(
            "original_work_conclusion", "以正式报告和原始材料记载为准，整理工作不改变原结论。"
        ),
        "subject_org_ids": orgs,
        "role_periods": b.get("role_periods", []),
        "material_register": {},
        "asset_candidates": [],
        "progress": 0,
    }
    validate_scope(c, payload)
    p = insert(c, "project", title, payload["objective"], payload)
    sync_meta(c, p, {"owner_user_id": require_context().user_id, "subtype": "special"})
    db.log(c, p["id"], "建立专项成果整理档案", scope)
    return p["id"]


def change_scope(c: db.Connection, pid: str, b: dict) -> str:
    p = project(c, pid, True)
    if b.get("version") and b["version"] != p["version"]:
        raise HTTPException(409, "专项档案已更新，请刷新。")
    for key in (
        "scope",
        "objective",
        "owner",
        "work_period",
        "original_work_status",
        "original_work_conclusion",
        "role_periods",
        "subject_org_ids",
    ):
        if key in b:
            p["payload"][key] = b[key]
    validate_scope(c, p["payload"])
    _save(c, p, "调整专项整理范围")
    return pid


def collect(c: db.Connection, pid: str, b: dict) -> str:
    ids = list(dict.fromkeys(b.get("material_ids", [])))
    if not ids or len(ids) > 150:
        raise HTTPException(422, "每次请选择1至150份材料。")
    p = project(c, pid, True)
    meta = p["payload"].setdefault("material_register", {})
    updates = b.get("registration", {})
    if updates.get("category", "other") not in CATEGORIES or updates.get("disposition", "pending") not in DISPOSITIONS:
        raise HTTPException(422, "资料分类或处理方式无效。")
    for eid in ids:
        require_local_element(c, eid)
        e = _get(c, eid)
        if e["kind"] not in ("material", "dataset"):
            raise HTTPException(422, "请选择原始材料或数据台账。")
        attach_context(c, eid, pid, role="dataset" if e["kind"] == "dataset" else "source_material")
        old = meta.get(eid, {})
        old.update(
            {
                k: v
                for k, v in updates.items()
                if k
                in (
                    "category",
                    "disposition",
                    "reviewed",
                    "classification_confirmed",
                    "note",
                    "related_material_id",
                    "batch",
                    "document_stage",
                )
            }
        )
        meta[eid] = old
        if old.get("disposition") in ("duplicate", "superseded"):
            other = old.get("related_material_id")
            if not other or other == eid:
                raise HTTPException(422, "请指定另一份对应原件或更正版材料。")
            if _get(c, other)["kind"] not in ("material", "dataset"):
                raise HTTPException(422, "重复或更正版来源必须是原始材料或台账。")
            if not c.execute("SELECT 1 FROM relations WHERE source=? AND target=?", (pid, other)).fetchone():
                raise HTTPException(422, "对应材料必须已归集在本专项中。")
            edge(
                c,
                eid,
                other,
                "duplicate_of" if old["disposition"] == "duplicate" else "superseded_by",
                "重复来源" if old["disposition"] == "duplicate" else "被更正版替代",
            )
        for mid in b.get("matter_ids", []):
            attach_matter_context(c, eid, pid, matter_id=mid, role="source_material")
    latest = project(c, pid)
    latest["payload"]["material_register"] = meta
    _save(c, latest, "核对专项材料目录", detail=f"本次整理 {len(ids)} 份材料，分类与来源关系保留。")
    return pid


def add_matter(c: db.Connection, pid: str, b: dict) -> dict:
    title = str(b.get("title", "")).strip()
    if not title:
        raise HTTPException(422, "请填写业务事项名称。")
    p = project(c, pid, True)
    payload = {
        "project_id": pid,
        "description": str(b.get("description", "")),
        "original_finding": str(b.get("original_finding", "")),
        "original_conclusion": str(b.get("original_conclusion", "")),
        "original_source_note": str(b.get("original_source_note", "")),
        "subject_org_ids": b.get("subject_org_ids", []),
        "work_period": b.get("work_period", p["payload"].get("work_period", "")),
        "review_state": "pending",
        "review_note": "",
    }
    for oid in payload["subject_org_ids"]:
        _get(c, oid, "organization")
    m = insert(c, "matter", title, payload["description"], payload, org_id=p["org_id"])
    edge(c, pid, m["id"], "contains_matter", "纳入业务事项")
    _save(c, p, "建立专项业务事项", detail=title)
    return {"entity": m}


def change_matter(c: db.Connection, pid: str, mid: str, b: dict) -> str:
    p = project(c, pid, True)
    require_local_element(c, mid)
    m = _get(c, mid, "matter")
    if m["payload"].get("project_id") != pid:
        raise HTTPException(422, "事项归属不匹配。")
    if b.get("version") and b["version"] != m["version"]:
        raise HTTPException(409, "事项已有新版本，请刷新。")
    for key in (
        "description",
        "original_finding",
        "original_conclusion",
        "original_source_note",
        "review_note",
        "review_state",
    ):
        if key in b:
            m["payload"][key] = str(b[key]).strip()
    if require_context().role not in ("reviewer", "admin") and any(
        key in b for key in ("description", "original_finding", "original_conclusion", "original_source_note", "title")
    ):
        m["payload"].update(review_state="pending", review_note="")
    if m["payload"].get("review_state") not in ("pending", "needs_more", "checked", "excluded"):
        raise HTTPException(422, "事项整理状态无效。")
    if m["payload"].get("review_state") in ("checked", "excluded") and not m["payload"].get("review_note"):
        raise HTTPException(422, "请填写核对意见或不纳入理由。")
    if (
        m["payload"].get("review_state") == "checked"
        and not c.execute(
            "SELECT 1 FROM entities WHERE kind='evidence' AND json_extract(payload,'$.matter_id')=? "
            "AND json_extract(payload,'$.review_state')='confirmed'",
            (mid,),
        ).fetchone()
    ):
        raise HTTPException(422, "事项核对完成前至少需要一条经人工确认的依据引用。")
    if b.get("title"):
        m["title"] = str(b["title"]).strip()
    m["summary"] = m["payload"].get("description", "")
    m["status"] = "approved" if m["payload"]["review_state"] in ("checked", "excluded") else "draft"
    _save(c, m, "核对专项事项", detail=m["payload"].get("review_note", ""))
    _save(c, p, "更新事项核对情况", detail=m["title"])
    return pid


def add_evidence(c: db.Connection, pid: str, b: dict) -> dict:
    p = project(c, pid, True)
    state = b.get("review_state", "pending")
    if state not in ("pending", "confirmed"):
        raise HTTPException(422, "依据状态无效。")
    if state == "confirmed" and not str(b.get("note", "")).strip():
        raise HTTPException(422, "请说明引文在事项中的作用，再确认依据。")
    e = _evidence(
        c,
        pid,
        str(b.get("matter_id", "")),
        b.get("source_ref", {}),
        b.get("stance", "supports"),
        str(b.get("note", "")),
        state,
    )
    m = _get(c, e["payload"]["matter_id"], "matter")
    m["payload"].update(review_state="pending", review_note="新增或核对了依据引用，请结合完整依据重新核对事项。")
    m["status"] = "draft"
    _save(c, m, "依据变化后重新核对事项", detail=e["title"])
    _save(c, p, "建立原文依据引用", detail=e["title"])
    return {"entity": e}


def check_evidence(c: db.Connection, pid: str, eid: str, b: dict) -> str:
    state = b.get("review_state")
    note = str(b.get("note", "")).strip()
    if state not in ("confirmed", "excluded", "pending") or not note:
        raise HTTPException(422, "请选择核对结果并填写意见。")
    p = project(c, pid, True)
    require_local_element(c, eid)
    e = _get(c, eid, "evidence")
    if b.get("version") and e["version"] != b["version"]:
        raise HTTPException(409, "依据已经发生变化，请刷新后核对。")
    if e["payload"].get("project_id") != pid:
        raise HTTPException(422, "依据不属于本专项。")
    normalize_ref(c, pid, e["payload"]["source_ref"])
    e["payload"].update(review_state=state, note=note, reviewed_at=now())
    e["status"] = "approved" if state == "confirmed" else "archived" if state == "excluded" else "draft"
    _save(c, e, "复核依据引用", detail=note)
    c.execute(
        "UPDATE relations SET status=? WHERE source=? AND target=?",
        (
            "confirmed" if state == "confirmed" else "rejected" if state == "excluded" else "candidate",
            eid,
            e["payload"]["matter_id"],
        ),
    )
    m = _get(c, e["payload"]["matter_id"], "matter")
    m["payload"].update(review_state="pending", review_note="依据引用已重新复核，请重新确认事项核对结论。")
    m["status"] = "draft"
    _save(c, m, "依据变化后重新核对事项", detail=e["title"])
    _save(c, p, "复核事项依据", detail=e["title"])
    return pid


def queue_refinement(c: db.Connection, pid: str, b: dict) -> dict:
    mids = list(dict.fromkeys(b.get("matter_ids", [])))
    sids = list(dict.fromkeys(b.get("material_ids", [])))
    if not mids or not sids or len(sids) > 40:
        raise HTTPException(422, "请选择事项和1至40份原文材料；较大专项可按事项分批提炼。")
    if _refinement_busy(pid):
        raise HTTPException(409, "本专项已有提炼任务进行中。")
    from backend.ai import config

    if not config()["api_key"]:
        raise HTTPException(422, "请先配置在线模型；也可以人工整理候选，系统不会将本地模板冒充AI结果。")
    project(c, pid, True)
    total = 0
    from backend.provenance import ensure_source_version

    for mid in mids:
        if _get(c, mid, "matter")["payload"].get("project_id") != pid:
            raise HTTPException(422, "事项不属于本专项。")
    for sid in sids:
        require_local_element(c, sid)
        _get(c, sid, "material")
        if not c.execute("SELECT 1 FROM relations WHERE source=? AND target=?", (pid, sid)).fetchone():
            raise HTTPException(422, "材料不属于本专项。")
        total += len(ensure_source_version(c, sid)["text"])
    if total > 160000:
        raise HTTPException(422, "本轮原文超过16万字，请分批整理；系统不会截断或跳过未处理部分。")
    jid = uid("SP-RUN")
    stamp = now()
    c.execute(
        "INSERT INTO jobs(id,kind,entity_id,status,progress,message,result,created_at,updated_at) "
        "VALUES(?,?,?,?,?,?,?,?,?)",
        (
            jid,
            "special_refinement",
            pid,
            "queued",
            0,
            "等待跨材料提炼",
            jd({"material_ids": sids, "matter_ids": mids, "characters": total}),
            stamp,
            stamp,
        ),
    )
    enqueue(jid, "special_refinement", pid, [pid, jid, mids, sids])
    return {"id": jid, "status": "queued"}


def deliver(c: db.Connection, pid: str, b: dict) -> dict:
    reviewer = require_context().user_id
    note = str(b.get("note", "")).strip()
    if not reviewer or len(note) < 6:
        raise HTTPException(422, "请填写交付复核人和具体交付说明。")
    p = project(c, pid, True)
    check = audit(c, p)
    if not check["ready"]:
        raise HTTPException(409, "交付前尚需完成：" + "；".join(check["missing"][:5]))
    outputs = [
        entity_json(r)
        for r in c.execute(
            "SELECT DISTINCT e.* FROM relations r JOIN entities e ON e.id=r.target WHERE r.source=? "
            "AND r.type IN ('produces','uses_asset') AND e.kind IN ('data','rule','skill','knowledge')",
            (pid,),
        )
    ]
    version = c.execute(
        "SELECT coalesce(max(version),0)+1 FROM special_deliveries WHERE project_id=?", (pid,)
    ).fetchone()[0]
    did = uid("SP-DELIVERY")
    snap = {
        "project": deepcopy(p),
        "materials": materials(c, p),
        "matters": scoped(c, pid, "matter"),
        "evidence": scoped(c, pid, "evidence"),
        "candidates": p["payload"].get("asset_candidates", []),
        "assets": outputs,
        "audit": check,
        "delivery_at": now(),
        "reviewer": reviewer,
        "note": note,
        "asset_status_counts": dict(Counter(x["status"] for x in outputs)),
        "boundary": "本报告记录资产整理工作，不改变原业务工作结论；任务完成及档案归档不等于资产发布。",
    }
    authorize_snapshot(c, snap)
    record_protection(c, snap)
    c.execute(
        "INSERT INTO special_deliveries(id,project_id,version,snapshot,created_at,reviewer,note) VALUES(?,?,?,?,?,?,?)",
        (did, pid, version, jd(snap), now(), reviewer, note),
    )
    p["payload"]["latest_delivery_id"] = did
    p["payload"]["delivery_version"] = version
    p["payload"]["progress"] = 100
    if b.get("archive", True):
        p["status"] = "archived"
        p["payload"]["archive_note"] = note
    _save(c, p, "审定专项整理交付", reviewer, detail=f"交付版本V{version}；" + note)
    return {"id": did, "version": version, "snapshot": snap}
