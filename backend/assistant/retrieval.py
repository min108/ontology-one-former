"""Signed local retrieval and bounded quotations from the immutable source selection."""

import re
from collections import Counter
from urllib.parse import quote, urlencode

from backend import db
from backend.ai import _query_facets
from backend.assistant.models import Plan, ToolRequest
from backend.core.errors import ApiError
from backend.kernel import material_source, semantic_evidence
from backend.security.visibility import Scope


def plan(question: str, *, interrupted: bool = False) -> Plan:
    # A title or exact phrase that the reader quoted is a better lookup key than the surrounding question.
    named = re.search(r'《([^》]{2,160})》|“([^”]{2,160})”|"([^"]{2,160})"', question)
    query = question.strip()
    if named and not _query_facets(question[: named.start()] + question[named.end() :]):
        query = next(v for v in named.groups() if v)
    notice = "模型连接暂时中断，已使用本地出处检索。" if interrupted else "本次使用本地出处检索。"
    return Plan(
        reply=notice + "以下为已发布条目和原文摘录，综合分析请核对适用条件后办理。",
        steps=[ToolRequest(capability="semantic.search", arguments={"q": query[:500], "page_size": 8})],
    )


def anchors(conn: db.Connection, result: dict, refs: list[dict]) -> list[dict]:
    records = {r["id"]: r for r in refs if r["kind"] == "entity"}
    anchors = []
    per_material = Counter()
    for hit in result.get("items", [])[:8]:
        ident = hit.get("entity_id") or hit.get("id")
        if ident not in records:
            raise ApiError("DATA_CHANGED")
        if hit.get("doc_type") != "chunk" or not hit.get("chunk_id") or per_material[ident] >= 2:
            continue
        source = semantic_evidence.saved_anchor(conn, ident, {"chunk_id": hit["chunk_id"]})
        if source:
            per_material[ident] += 1
            original = source["quote"]
            matches = [
                match.start()
                for word in hit.get("match_terms", [])
                if word
                if (match := re.search(re.escape(word), original, flags=re.IGNORECASE))
            ]
            starts = [max(0, at - 40) for at in matches if at >= 0] or [0]
            start = max(starts, key=lambda left: sum(left <= at < left + 240 for at in matches))
            anchors.append(
                {
                    "kind": "passage",
                    "id": ident,
                    "version": records[ident]["version"],
                    "chunk_id": hit["chunk_id"],
                    "anchor_id": source["id"],
                    "offset": start,
                    "source_version": source["source_version"],
                }
            )
    return anchors


def excerpt(conn: db.Connection, scope: Scope, ref: dict) -> dict:
    # Use the page reader's authorization, version pin and original hash checks.
    page = material_source.read_page(
        conn,
        scope,
        ref.get("material_id", ref["id"]),
        offset=ref["offset"],
        chunk_id=ref.get("chunk_id"),
        anchor_id=ref["anchor_id"],
        source_version=ref["source_version"],
        citing_entity_id=ref["id"] if ref["kind"] == "citation" else None,
    )
    return {
        "title": page["title"],
        "text": page["text"][:240],
        "locator": page["locator"],
        "href": "/materials/"
        + quote(ref.get("material_id", ref["id"]), safe="")
        + "?"
        + urlencode(
            {
                "tab": "source",
                **({"chunk": ref["chunk_id"]} if ref.get("chunk_id") else {}),
                **({"citing_entity_id": ref["id"]} if ref["kind"] == "citation" else {}),
                "anchor": ref["anchor_id"],
                "source_version": ref["source_version"],
                "offset": ref["offset"],
            }
        ),
    }


def cited_passages(conn: db.Connection, scope: Scope, subjects: list[str], records: list[dict]) -> list[dict]:
    versions = {r["id"]: r["version"] for r in records if r["kind"] == "entity"}
    refs = []
    seen = set()
    for ident in dict.fromkeys(subjects):
        if ident not in versions:
            continue
        trace = semantic_evidence.trace(conn, scope, entity_id=ident)
        # Prefer an operative passage to a document title or a brief file notice.
        # The stable ordering within each group preserves the approved citation order.
        sources = sorted(trace["sources"], key=lambda row: len(str(row.get("quote") or "").strip()) < 18)
        for source in sources[:2]:
            key = (source["material_id"], source["source_version"], source["anchor_id"])
            if key not in seen:
                seen.add(key)
                refs.append(
                    {
                        "kind": "citation",
                        "id": ident,
                        "version": versions[ident],
                        "material_id": key[0],
                        "source_version": key[1],
                        "anchor_id": key[2],
                        "offset": 0,
                    }
                )
    return refs
