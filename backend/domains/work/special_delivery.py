"""Render a delivered project from its immutable archive using the official Word layout."""

from collections import defaultdict
from itertools import batched

from backend import db
from backend.core.errors import ApiError
from backend.domains.artifacts import render
from backend.security import visibility

CATEGORIES = {
    "report": "正式报告",
    "working_paper": "工作底稿",
    "inquiry": "访谈记录",
    "explanation": "单位说明",
    "policy": "制度依据",
    "ledger": "原始台账",
    "delivery": "交付反馈",
    "other": "其他资料",
}
DISPOSITIONS = {
    "pending": "待核阅",
    "usable": "纳入提炼",
    "background": "背景参考",
    "duplicate": "重复材料",
    "superseded": "已被更正",
}
STANCES = {"supports": "支持陈述", "explains": "合理解释", "contradicts": "存在矛盾", "gap": "材料缺口"}
KINDS = {"data": "数据资产", "rule": "规则资产", "skill": "技能资产", "knowledge": "知识资产"}


def authorize_snapshot(conn: db.Connection, snapshot: dict) -> None:
    """A signed edition is readable only while its recorded business sources are accessible."""
    records = [snapshot["project"]]
    for group in ("materials", "matters", "evidence", "assets"):
        records.extend(snapshot.get(group, []))
    identifiers = {record["id"] for record in records}
    scope = visibility.scope_for(conn)
    where, params = scope.predicate(history="all")
    for batch in batched(sorted(identifiers), 400):
        marks = ",".join("?" for _ in batch)
        visible = conn.execute(
            f"SELECT e.id FROM entities e WHERE e.id IN ({marks}) AND {where}", (*batch, *params)
        ).fetchall()
        if len(visible) != len(batch):
            raise ApiError("NOT_FOUND")
    if visibility.restricted_ids(
        conn, (), frozen=snapshot.get("restricted_source_ids", [])
    ) or visibility.restricted_pointers(conn, [snapshot]):
        raise ApiError("NOT_FOUND")


def authorize_project_context(conn: db.Connection, project: dict, related: dict | None = None) -> None:
    """Check the originals before exposing a special project through the general work catalog."""
    ids = set(project["payload"].get("material_register", {}))
    if related:
        for key in ("objects", "task_objects"):
            ids.update(obj["target"] for obj in related.get(key, []))
    ids.update(
        row[0]
        for row in conn.execute(
            "SELECT e.id FROM entities e JOIN relations r ON r.target=e.id "
            "WHERE r.source=? AND r.status!='rejected' AND (e.kind IN "
            "('material','dataset','matter','evidence','task','collection') OR r.type IN ('produces','uses_asset')) "
            "UNION SELECT id FROM entities WHERE kind IN ('matter','evidence','task','collection') "
            "AND payload->>'$.project_id'=?",
            (project["id"], project["id"]),
        )
    )
    authorize_snapshot(
        conn, {"project": project, "materials": [{"id": ident} for ident in ids], "related": related or {}}
    )


def record_protection(conn: db.Connection, snapshot: dict) -> None:
    identifiers = {snapshot["project"]["id"]}
    for group in ("materials", "matters", "evidence", "assets"):
        identifiers.update(row["id"] for row in snapshot[group])
    frozen = []
    for batch in batched(sorted(identifiers), 400):
        marks = ",".join("?" for _ in batch)
        frozen.extend(
            row[0]
            for row in conn.execute(
                f"SELECT entity_id FROM entity_meta WHERE entity_id IN ({marks}) AND sensitivity='restricted'", batch
            )
        )
    if frozen:
        snapshot["restricted_source_ids"] = sorted(frozen)
    authorize_snapshot(conn, snapshot)


def delivery_word(snapshot: dict, version: int) -> bytes:
    project = snapshot["project"]
    document = render.official_document()
    document.core_properties.title = render.xml_text(project["title"])[:255]
    document.core_properties.subject = f"专项成果整理交付 V{version}"
    document.core_properties.author = render.xml_text(str(snapshot["reviewer"]))[:255]
    render.word_paragraph(document, project["title"], title=True)

    def line(value: object) -> None:
        if value is not None and value != "":
            render.word_paragraph(document, str(value))

    def heading(text: str) -> None:
        document.add_heading(render.xml_text(text), level=1)

    line(f"专项成果整理交付 V{version} · {snapshot['delivery_at']} · 复核人 {snapshot['reviewer']}")
    line(snapshot["note"])
    line(snapshot["boundary"])
    heading("范围与原工作结论")
    line(project["payload"].get("scope"))
    line(project["payload"].get("original_work_conclusion"))
    heading("材料目录")
    for item in snapshot["materials"]:
        entry = item["registration"]
        label = CATEGORIES.get(entry["category"], entry["category"])
        status = DISPOSITIONS.get(entry["disposition"], entry["disposition"])
        line(f"{item['title']} · {label} · {status}")
        line(entry.get("note"))
    heading("事项与原文依据")
    evidence = defaultdict(list)
    for item in snapshot["evidence"]:
        evidence[item["payload"]["matter_id"]].append(item["payload"])
    for matter in snapshot["matters"]:
        line(matter["title"])
        line(matter["payload"].get("original_conclusion"))
        line(matter["payload"].get("review_note"))
        for proof in evidence[matter["id"]]:
            source = proof["source_ref"]
            line(source["quote"])
            line(f"{source['title']} · {source['locator']} · {STANCES.get(proof['stance'], proof['stance'])}")
            if source.get("source_version"):
                line(f"原件版本 {source['source_version']}")
    heading("资产成果与交付时状态")
    statuses = {"draft": "草稿待审", "review": "待审核", "approved": "已审核", "published": "已发布"}
    for asset in snapshot["assets"]:
        kind = KINDS.get(asset["kind"], asset["kind"])
        status = statuses.get(asset["status"], asset["status"])
        line(f"{asset['title']} · {kind} · {status} · V{asset['version']}")
        line(asset.get("summary"))
        line(asset["id"])
    heading("后续跟进事项")
    deferred = [c for c in snapshot["candidates"] if c.get("status") == "deferred"]
    for candidate in deferred:
        line(candidate["title"])
        line(candidate.get("review_note"))
        if candidate.get("followup_owner"):
            line(f"跟进人 {candidate['followup_owner']}")
    if not deferred:
        line("本交付版本未列暂缓候选。")
    return render.word_bytes(document)
