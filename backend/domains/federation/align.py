"""Reproducible alignment suggestions and the differences requiring an explicit decision."""

from difflib import SequenceMatcher

from backend import db
from backend.domains.federation.common import encode, token


def similar(a: str, b: str) -> float:
    return SequenceMatcher(None, a.casefold(), b.casefold(), autojunk=False).ratio() if a and b else 0.0


def compare(local: dict, standard: dict) -> tuple[float, list[str]]:
    name = similar(local["title"], standard["title"])
    same_name = name == 1
    same_key = local["element_key"] == standard["element_key"]
    meaning = similar(local["one_liner"], standard["one_liner"])
    a, b = local.get("properties", {}).keys(), standard.get("properties", {}).keys()
    structure = len(a & b) / len(a | b) if a or b else meaning
    score = 0.95 if same_name or same_key else 0.5 * name + 0.3 * meaning + 0.2 * structure
    if score < 0.7 and meaning >= 0.95 and local["kind"] == standard["kind"]:
        score = 0.75
    conflicts = []
    if not (same_name or same_key or score >= 0.7):
        return score, conflicts
    if same_name and (meaning < 0.55 or local["kind"] != standard["kind"]):
        conflicts.append("HOMONYM")
    if not same_name and meaning >= 0.95 and local["kind"] == standard["kind"]:
        conflicts.append("SYNONYM")
    if same_key and (meaning < 0.55 or local["kind"] != standard["kind"]):
        conflicts.append("KEY_CLASH")
    for field, issue in (("unit", "UNIT_DIFF"), ("grain", "GRAIN_DIFF")):
        if local.get(field) and standard.get(field) and local[field] != standard[field]:
            conflicts.append(issue)
    if "UNIT_DIFF" not in conflicts and any(
        p.get("unit") and standard["properties"][k].get("unit") and p["unit"] != standard["properties"][k]["unit"]
        for k, p in local.get("properties", {}).items()
        if k in standard.get("properties", {})
    ):
        conflicts.append("UNIT_DIFF")
    if local.get("meaning_hash") != standard.get("meaning_hash"):
        if local["kind"] in {"data", "metric"}:
            conflicts.append("DEFINITION_DIFF")
        if local["kind"] == standard["kind"] == "rule":
            conflicts.append("RULE_CONFLICT")
    return score, conflicts


REASONS = {
    "HOMONYM": "名称相同，定义或种类不同。",
    "SYNONYM": "名称不同，定义接近。",
    "KEY_CLASH": "相同业务标识指向不同含义。",
    "DEFINITION_DIFF": "计算或定义口径不同。",
    "UNIT_DIFF": "计量单位不同，请说明换算。",
    "GRAIN_DIFF": "每条记录代表的业务范围不同。",
    "RULE_CONFLICT": "同类规则的判断条件或要求不同。",
}


def generate(
    conn: db.Connection, batch: str, mid: str, elements: list[dict], standards: list[dict], actor: str
) -> None:
    now = db.now()
    for element in elements:
        choices = [
            (score, item, issues)
            for item in standards
            if item["kind"] == element["kind"] or item["element_key"] == element["element_key"]
            for score, issues in [compare(element, item)]
            if score >= 0.7 or issues
        ]
        if not choices:
            continue
        score, target, conflicts = max(choices, key=lambda c: (c[0], c[1]["element_key"]))
        aid = token("ALN")
        conn.execute(
            "INSERT INTO fed_alignments(id,batch_id,fed_module_id,entity_id,entity_version,group_element_key,"
            "group_release_version,target_module,relation,score,status,proposed_by,created_at) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,'candidate',?,?)",
            (
                aid,
                batch,
                mid,
                element["entity_id"],
                element["version"],
                target["element_key"],
                target["release_version"],
                target.get("fed_module_id"),
                "exact" if score >= 0.9 else "close",
                round(score, 3),
                actor,
                now,
            ),
        )
        for issue in conflicts:
            refs = {
                "alignment_id": aid,
                "source": element["entity_id"],
                "target": target["element_key"],
                "local": element["title"],
                "local_definition": element["one_liner"],
                "target_title": target["title"],
                "target_definition": target["one_liner"],
                "local_unit": element.get("unit"),
                "target_unit": target.get("unit"),
            }
            conn.execute(
                "INSERT INTO fed_conflicts(id,batch_id,fed_module_id,type,refs,description,suggestion,created_at) "
                "VALUES(?,?,?,?,?,?,?,?)",
                (
                    token("CF"),
                    batch,
                    mid,
                    issue,
                    encode(refs),
                    REASONS[issue],
                    "map_local" if issue == "UNIT_DIFF" else "exception",
                    now,
                ),
            )
