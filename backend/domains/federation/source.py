"""Extract a reviewed, allowlisted metadata projection from a tenant's immutable published release."""

import re

from backend import db
from backend.core.errors import ApiError
from backend.domains.federation.common import digest, unpack
from backend.kernel import release_snapshots

KINDS = {
    "data",
    "rule",
    "term",
    "metric",
    "object_type",
    "link_type",
    "process",
    "knowledge",
    "skill",
    "position",
    "party",
    "organization",
}
SECRET = re.compile(
    r"(?i)(?:password|access[_-]?token|api[_-]?key|令牌|密码)\s*[:=：]\s*\S{5,}|-----BEGIN .*PRIVATE KEY"
)


def clean(value: object, limit: int) -> str:
    if not isinstance(value, str):
        return ""
    if SECRET.search(value):
        raise ApiError("PRECONDITION_FAILED", "共享定义中含有凭据内容，请在来源机构修订并重新发布。")
    return value.strip()[:limit]


def definition(item: dict) -> dict:
    data = item["snapshot"]
    payload = data.get("payload") or {}
    meta = data.get("meta") or {}
    props = {
        p["key"]: {
            "title": clean(p.get("title") or p.get("name") or p["key"], 100),
            "unit": clean(p.get("unit"), 32),
            "type": clean(p.get("datatype"), 32),
            "required": bool(p.get("required")),
        }
        for p in payload.get("properties", [])
        if isinstance(p, dict)
        and isinstance(p.get("key"), str)
        and p.get("sensitivity") not in {"sensitive", "restricted"}
    }
    key = meta.get("element_key") or ""
    if not key or not re.fullmatch(r"[a-z][a-z0-9_]{0,99}", key):
        raise ApiError(
            "PRECONDITION_FAILED",
            "发布版本中有要素缺少业务标识，请在机构要素页补齐后重新发布。",
            details={"entity_id": item["entity_id"]},
        )
    identity = None
    if item["kind"] == "organization" and data.get("org_id") == data.get("id"):
        identity = "org:" + data["id"]
    if item["kind"] == "party" and re.fullmatch(r"[A-Z0-9]{18}", str(payload.get("uscc") or "")):
        identity = "uscc:" + payload["uscc"]
    if item["kind"] == "position" and re.fullmatch(r"[a-z0-9_]{1,64}", str(payload.get("group_position_key") or "")):
        identity = "pos:" + payload["group_position_key"]
    semantic = payload.get("definition") or data.get("summary") or ""
    return {
        "entity_id": item["entity_id"],
        "element_key": key,
        "kind": item["kind"],
        "title": clean(data["title"], 500),
        "one_liner": clean(semantic, 1000),
        "version": item["entity_version"],
        "identity_key": identity,
        "properties": props,
        "unit": clean(payload.get("unit"), 48),
        "grain": clean(payload.get("grain"), 160),
        "meaning_hash": digest(payload.get("formula") or payload.get("judgement") or semantic),
    }


def project(
    conn: db.Connection, prefix: str, module: dict, release: str, sensitive: set[str], *, confirmed: bool = False
) -> dict:
    if module["current_release_id"] != release:
        raise ApiError("VERSION_CONFLICT", "组成部分已换用其他发布版本，请重新选择。")
    row = conn.execute(
        "SELECT * FROM " + prefix + "ont_releases WHERE id=? AND module_id=? AND status='published'",
        (release, module["id"]),
    ).fetchone()
    if not row:
        raise ApiError("PRECONDITION_FAILED", "只能选择已正式发布的机构版本。")
    stats = unpack(row["stats"], {})
    if stats.get("missing_dependencies") or any(v.get("blocking") for v in stats.get("gates", [])):
        raise ApiError("GATE_NOT_PASSED", "发布清单仍有阻断项或未解析的依赖。")
    if (
        module["module_type"] == "scenario"
        and not conn.execute(
            "SELECT 1 FROM " + prefix + "scn_scenarios WHERE module_id=? AND lifecycle='online'", (module["id"],)
        ).fetchone()
    ):
        raise ApiError("PRECONDITION_FAILED", "请先完成场景并入上线。")
    items = conn.execute(
        "SELECT i.*,m.sensitivity,m.group_share,m.module_id AS owner_module,e.status AS current_status "
        "FROM " + prefix + "ont_release_items i LEFT JOIN " + prefix + "entity_meta m ON m.entity_id=i.entity_id "
        "LEFT JOIN " + prefix + "entities e ON e.id=i.entity_id WHERE i.release_id=? ORDER BY i.entity_id",
        (release,),
    ).fetchall()
    if release_snapshots.manifest_hash(items) != row["manifest_hash"]:
        raise ApiError("DATA_CHANGED", "机构版本清单校验失败。")
    selected, edges, external, keyset, offered = {}, {}, set(), set(), set()
    # A published ledger used by a released object is a local input, never a shared
    # definition. Every federated read still validates the current binding and its source.
    local_ledgers = {
        r[0]
        for r in conn.execute(
            "SELECT DISTINCT b.source_id FROM "
            + prefix
            + "ont_bindings b JOIN "
            + prefix
            + "ont_release_items i ON i.entity_id=b.object_type_id "
            "WHERE b.status='published' AND b.source_kind='dataset' AND i.release_id=? AND i.item_role='member'",
            (release,),
        )
    }
    excluded = hidden_refs = 0
    for record in items:
        data = unpack(record["snapshot"], {})
        levels = {record["sensitivity"], (data.get("meta") or {}).get("sensitivity")}
        if record["kind"] not in KINDS or record["current_status"] != "published" or "restricted" in levels:
            excluded += 1
            local_input = (
                record["kind"] == "dataset"
                and record["entity_id"] in local_ledgers
                and record["current_status"] == "published"
                and record["sensitivity"] in {"public", "internal"}
                and not (levels & {"sensitive", "restricted"})
            )
            if record["item_role"] == "ref" and record["owner_module"] != module["id"] and not local_input:
                hidden_refs += 1
            continue
        if "sensitive" in levels:
            offered.add(record["entity_id"])
            if record["entity_id"] not in sensitive or (confirmed and record["group_share"] != "yes"):
                excluded += 1
                hidden_refs += int(record["item_role"] == "ref" and record["owner_module"] != module["id"])
                continue
        if record["item_role"] == "ref":
            if record["owner_module"] and record["owner_module"] != module["id"]:
                external.add(record["owner_module"])
            else:
                hidden_refs += 1
            continue
        element = definition({**dict(record), "snapshot": data})
        if element["element_key"] in keyset:
            raise ApiError("PRECONDITION_FAILED", "组成部分中的业务标识重复。")
        keyset.add(element["element_key"])
        selected[element["entity_id"]] = element
        for edge in data.get("relations", []):
            edges[edge["id"]] = {k: edge[k] for k in ("id", "source", "target", "type")}
    if sensitive - offered:
        raise ApiError("VALIDATION_FAILED", "敏感要素确认项与所选发布版本不一致。")
    return {
        "release_id": row["id"],
        "release_version": row["version"],
        "manifest_hash": row["manifest_hash"],
        "elements": list(selected.values()),
        "edges": [e for e in edges.values() if e["source"] in selected and e["target"] in selected],
        "dependencies": sorted(external),
        "hidden_refs": hidden_refs,
        "excluded": excluded,
        "sensitive": sorted(sensitive),
        "source_checks": sum(bool(v.get("passed")) for v in stats.get("gates", [])),
    }


def options(conn: db.Connection, prefix: str) -> list[dict]:
    values = []
    for row in conn.execute(
        "SELECT m.id,m.name,m.module_type,m.domain_code,m.current_release_id,m.sharing_level,"
        "r.version FROM "
        + prefix
        + "ont_modules m LEFT JOIN "
        + prefix
        + "ont_releases r ON r.id=m.current_release_id AND r.status='published' "
        "WHERE m.status='active' AND m.module_type IN ('org_common','scenario') ORDER BY m.id"
    ):
        item = dict(row)
        item["sensitive"] = []
        if item["current_release_id"]:
            item["sensitive"] = [
                dict(v)
                for v in conn.execute(
                    "SELECT i.entity_id,e.title FROM "
                    + prefix
                    + "ont_release_items i JOIN "
                    + prefix
                    + "entity_meta m ON m.entity_id=i.entity_id JOIN "
                    + prefix
                    + "entities e ON e.id=i.entity_id "
                    "WHERE i.release_id=? AND e.status='published' AND m.sensitivity<>'restricted' "
                    "AND COALESCE(i.snapshot->>'$.meta.sensitivity','internal')<>'restricted' "
                    "AND (m.sensitivity='sensitive' OR i.snapshot->>'$.meta.sensitivity'='sensitive')",
                    (item["current_release_id"],),
                )
            ]
        values.append(item)
    return values
