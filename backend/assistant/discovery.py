"""Choose a bounded shortlist of currently published records for a question from the workspace."""

import re
from contextlib import closing

from backend import db
from backend.core.errors import ApiError
from backend.kernel import bindings
from backend.security import visibility


def record_fields(conn: db.Connection, scope: visibility.Scope, ident: str) -> dict:
    entity = visibility.visible_entity(conn, ident, scope=scope)
    record = {key: entity[key] for key in ("id", "kind", "title", "version")}
    if entity["kind"] not in {"object_type", "rule", "metric"}:
        return record
    target = ident
    if entity["kind"] != "object_type":
        payload = bindings.visible_record(conn, scope, ident, entity["kind"])["payload"]
        target = payload.get("object_type") or (payload.get("judgement") or {}).get("applies_to", {}).get("object_type")
    if target:
        try:
            obj, fields = bindings.object_schema(conn, scope, target)
        except ApiError as error:
            if error.code != "NOT_FOUND":
                raise
        else:
            record["object"] = {
                "id": obj["id"],
                "title": obj["title"],
                "properties": [
                    {key: item[key] for key in ("key", "name", "datatype", "unit") if key in item}
                    for item in list(fields.values())[:100]
                ],
            }
    return record


def words(text: str) -> set[str]:
    result = set()
    for token in re.findall(r"[\u3400-\u9fff]+|[a-zA-Z0-9_]+", text.casefold()):
        if token.isascii():
            result.add(token)
        else:
            result.update(token[i : i + 2] for i in range(len(token) - 1))
    return result


def shortlist(question: str) -> list[dict]:
    """Match published names in the local name index. Hidden citation text never enters this lookup."""
    query = question.strip()[:500]
    tokens = words(query)
    if not tokens:
        return []
    with closing(db.connect()) as conn, visibility.assistant_publication(True):
        scope = visibility.scope_for(conn, published_only=True)
        where, params = scope.predicate()
        match = "MATCH(i.title,i.aliases) AGAINST (? IN NATURAL LANGUAGE MODE)"
        rows = conn.execute(
            f"SELECT e.id,e.kind,e.title,{match} AS relevance FROM search_index i JOIN entities e ON e.id=i.entity_id "
            f"WHERE {where} AND e.status='published' AND i.doc_type='element' "
            "AND e.kind IN ('knowledge','rule','metric','term','data','object_type') "
            f"AND {match}>0 ORDER BY relevance DESC,e.id LIMIT 60",
            (query, *params, query),
        ).fetchall()
        ranked = []
        for row in rows:
            name = re.sub(r"^【[^】]{1,16}】", "", row["title"]).casefold()
            parts = words(name)
            overlap = len(tokens & parts)
            if not overlap and name not in query.casefold():
                continue
            score = (3 if name in query.casefold() else 0) + overlap / max(len(parts), 1) + min(overlap, 8) / 4
            ranked.append((score, row["relevance"], row["id"], row["kind"]))
        ranked.sort(key=lambda entry: (-entry[0], -entry[1], entry[2]))
        # Give an applicable calculation and an applicable source a place even in a crowded name search.
        heads = [
            next((r for r in ranked if r[3] == kind), None) for kind in ("object_type", "metric", "rule", "knowledge")
        ]
        ids = list(dict.fromkeys(r[2] for r in [*ranked[:4], *heads, *ranked] if r))[:8]
        return [record_fields(conn, scope, ident) for ident in ids]
