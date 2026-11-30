"""Preserve one governed candidate and its history across the project's two entry points."""

from fastapi import HTTPException

from backend import db
from backend.db import entity_json, now
from backend.domains.reviews import candidate_authors
from backend.domains.work import proposals
from backend.domains.work.special_delivery import STANCES
from backend.projects import _get, _save
from backend.security.context import require_context
from backend.security.visibility import require_local_element
from backend.special_projects import _evidence, candidate, edge, insert, project, scoped
from backend.work_context import attach_context, attach_matter_context


def create(c: db.Connection, pid: str, b: dict) -> dict:
    p = project(c, pid, True)
    x = candidate(c, pid, {k: v for k, v in b.items() if k != "id"})
    x["content_author_ids"] = [require_context().user_id]
    p["payload"].setdefault("asset_candidates", []).append(x)
    _save(c, p, "人工整理资产候选", detail=x["title"])
    return x


def edit(c: db.Connection, pid: str, cid: str, b: dict) -> dict:
    p = project(c, pid, True)
    items = p["payload"].get("asset_candidates", [])
    old = next((x for x in items if x["id"] == cid), None)
    if not old:
        raise HTTPException(404, "候选不存在。")
    if old.get("status") == "adopted":
        raise HTTPException(409, "已采纳候选请进入对应资产修订，保持稳定资产编号。")
    x = candidate(c, pid, {**old, **b}, old.get("mode", "manual"))
    x["id"] = old["id"]
    if old.get("changeset_id"):
        x["changeset_id"] = old["changeset_id"]
    x["content_author_ids"] = candidate_authors(old, actor=require_context().user_id)
    x["review_history"] = [
        *old.get("review_history", []),
        {"at": now(), "action": "人工编辑", "previous_title": old["title"]},
    ]
    proposals.writable(c, old)
    old.clear()
    old.update(x)
    proposals.synchronize(c, x)
    _save(c, p, "编辑专项资产候选", detail=x["title"])
    return x


def decide(c: db.Connection, pid: str, cid: str, b: dict) -> dict:
    act = b.get("action")
    note = str(b.get("reason", "")).strip()
    if act not in ("adopt", "reject", "restore", "defer", "merge") or not note:
        raise HTTPException(422, "请选择处理方式并填写核对意见。")
    p = project(c, pid, True)
    items = p["payload"].get("asset_candidates", [])
    x = next((x for x in items if x["id"] == cid), None)
    if not x:
        raise HTTPException(404, "候选不存在。")
    proposals.writable(c, x)
    if x.get("status") == "adopted":
        return {"candidate": x, "entity": _get(c, x["entity_id"]), "already_adopted": True}
    if act == "adopt":
        validated = candidate(c, pid, x, x.get("mode", "manual"))
        refs = validated["source_refs"]
        existing = str(b.get("existing_asset_id") or x.get("existing_asset_id") or "")
        if existing:
            require_local_element(c, existing)
            asset = _get(c, existing)
            if asset["kind"] != x["kind"]:
                raise HTTPException(422, "已有资产类型与候选类型不一致。")
            if asset["payload"].get("active_asset") is False:
                raise HTTPException(422, "请选择当前有效资产，历史别名仅用于追溯。")
            x["adoption_mode"] = "reuse"
            x["reuse_reason"] = note
        else:
            payload = {
                "content": x["content"],
                "boundary": x.get("boundary", ""),
                "questions": x.get("questions", ""),
                "source_refs": refs,
                "project_id": pid,
                "matter_ids": x["matter_ids"],
                "candidate_id": cid,
                "active_asset": True,
                "origin_type": "special_review",
                "topic_label": p["title"],
                "evidence_status": "基于专项材料整理，已人工核对候选，资产仍待审核发布",
            }
            if x["kind"] == "knowledge":
                payload.update(
                    knowledge_form="case_review",
                    article_sections=[
                        {
                            "id": "understanding",
                            "title": "业务认识与核对方法",
                            "content": x["content"],
                            "source_refs": refs,
                        }
                    ]
                    + (
                        [
                            {
                                "id": "boundary",
                                "title": "适用范围与尚待核实事项",
                                "content": x.get("boundary", "") + "\n" + x.get("questions", ""),
                                "source_refs": refs,
                            }
                        ]
                        if x.get("boundary") or x.get("questions")
                        else []
                    ),
                )
            if x["kind"] == "rule":
                payload.update(
                    rule_text=x["content"],
                    standard_basis="专项材料归纳草稿，规范依据与适用条件须另行审核，不新增法律义务",
                    applicability=x.get("boundary", ""),
                )
            if x["kind"] == "data":
                payload.update(
                    definition=x["content"],
                    standard_basis="专项资料反映的字段需求，待业务审核",
                    maturity="字典增补草稿",
                )
            if x["kind"] == "skill":
                payload.update(logic=x["content"], maturity="业务核对逻辑设计草稿，尚未工程实现", executable=False)
            from backend.domains.reviews import record_editor

            record_editor({"payload": payload}, require_context().user_id, contributors=candidate_authors(x))
            asset = insert(
                c, x["kind"], x["title"], x["summary"], payload, org_id=p["org_id"], source_kind=p["source_kind"]
            )
            x["adoption_mode"] = "new"
        if existing:
            # Reusing an established asset does not rewrite its provenance or claim it was created here.
            edge(c, pid, asset["id"], "uses_asset", "引用已有资产", {"candidate_id": cid, "adoption_mode": "reuse"})
            for mid in x["matter_ids"]:
                edge(
                    c,
                    mid,
                    asset["id"],
                    "uses_asset",
                    "引用已有资产",
                    {"candidate_id": cid, "adoption_mode": "reuse"},
                )
        else:
            attach_context(c, asset["id"], pid, role="produced_asset")
            for mid in x["matter_ids"]:
                attach_matter_context(c, asset["id"], pid, matter_id=mid, role="produced_asset")
            known = scoped(c, pid, "evidence")
            for ref in refs:
                matching = [
                    e
                    for e in known
                    if e["payload"]["source_ref"]["anchor_id"] == ref["anchor_id"]
                    and e["payload"]["matter_id"] in x["matter_ids"]
                    and e["payload"].get("review_state") != "excluded"
                ]
                if ref.get("evidence_id"):
                    matching = [e for e in matching if e["id"] == ref["evidence_id"]]
                    if not matching:
                        raise HTTPException(422, "候选引用的事项依据已失效，请重新核对。")
                if ref.get("matter_id"):
                    matching = [e for e in matching if e["payload"]["matter_id"] == ref["matter_id"]]
                if not matching:
                    mid = ref.get("matter_id") or (x["matter_ids"][0] if len(x["matter_ids"]) == 1 else "")
                    if mid:
                        if mid not in x["matter_ids"]:
                            raise HTTPException(422, "引文关联事项超出候选范围。")
                        matching = [
                            _evidence(
                                c,
                                pid,
                                mid,
                                ref,
                                ref.get("stance") if ref.get("stance") in STANCES else "supports",
                                "候选引文已定位；须另行核对该引文在具体事项中的作用。",
                                "pending",
                            )
                        ]
                for e in matching:
                    edge(
                        c,
                        asset["id"],
                        e["id"],
                        "derived_from_evidence",
                        "提炼依据",
                        {"candidate_id": cid, "adoption_mode": "new"},
                    )
                edge(
                    c,
                    asset["id"],
                    ref["source_id"],
                    "derived_from",
                    "来源引用",
                    {"candidate_id": cid, "source_ref": ref},
                )
        if asset["kind"] == "knowledge":
            col = c.execute(
                "SELECT * FROM entities WHERE kind='collection' AND json_extract(payload,'$.project_id')=? "
                "AND json_extract(payload,'$.collection_type')='knowledge'",
                (pid,),
            ).fetchone()
            collection = (
                entity_json(col)
                if col
                else insert(
                    c,
                    "collection",
                    p["title"] + " · 知识专栏",
                    "组织本专项形成的知识资产，草稿与已发布成果分别展示。",
                    {
                        "collection_type": "knowledge",
                        "collection_scope": "project",
                        "scope": "project",
                        "project_id": pid,
                        "active_asset": True,
                    },
                    source_kind=p["source_kind"],
                )
            )
            if not c.execute(
                "SELECT 1 FROM relations WHERE source=? AND target=? AND type='includes_knowledge' "
                "AND status!='rejected'",
                (collection["id"], asset["id"]),
            ).fetchone():
                edge(
                    c,
                    collection["id"],
                    asset["id"],
                    "includes_knowledge",
                    "收录知识成果",
                    {"project_id": pid, "adopted_version": asset["version"], "reason": note, "at": now()},
                )
                _save(c, collection, "收录专项知识", detail=asset["title"])
        x.update(status="adopted", entity_id=asset["id"], adopted_at=now())
    elif act == "merge":
        target = next((y for y in items if y["id"] == b.get("target_id")), None)
        if (
            not target
            or target["id"] == cid
            or target.get("status") in ("adopted", "merged")
            or target["kind"] != x["kind"]
        ):
            raise HTTPException(422, "请选择同类、尚未采纳的另一项候选作为合并目标。")
        merged_content = str(b.get("merged_content", "")).strip()
        if len(merged_content) < 10:
            raise HTTPException(422, "请人工确认合并后的完整内容。")
        proposals.writable(c, target)
        target["content_author_ids"] = candidate_authors(target, x, actor=require_context().user_id)
        target["content"] = merged_content
        target["source_refs"] = list(
            {
                (r["anchor_id"], r.get("matter_id"), r.get("evidence_id")): r
                for r in target["source_refs"] + x["source_refs"]
            }.values()
        )
        target["matter_ids"] = list(dict.fromkeys(target["matter_ids"] + x["matter_ids"]))
        target.setdefault("merged_from", []).append(cid)
        proposals.synchronize(c, target)
        x.update(status="merged", merged_into=target["id"])
    elif act == "defer":
        owner = str(b.get("followup_owner", "")).strip()
        if not owner:
            raise HTTPException(422, "暂缓候选须明确后续跟进责任人。")
        x.update(status="deferred", followup_owner=owner)
    else:
        x["status"] = "rejected" if act == "reject" else "pending"
    x["review_note"] = note
    x.setdefault("review_history", []).append({"action": act, "reason": note, "at": now()})
    latest = project(c, pid)
    latest["payload"]["asset_candidates"] = items
    _save(
        c,
        latest,
        {
            "adopt": "采纳专项资产草稿",
            "reject": "不采纳专项候选",
            "restore": "恢复专项候选核对",
            "defer": "暂缓并明确跟进",
            "merge": "合并专项资产候选",
        }[act],
        detail=x["title"] + "；" + note,
    )
    proposals.synchronize(c, x)
    return {"candidate": x, "entity": asset if act == "adopt" else None}
