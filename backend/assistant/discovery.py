"""Choose a bounded shortlist of currently published records for a question from the workspace."""

import re
from contextlib import closing

from backend import db
from backend.assistant.models import Plan
from backend.capabilities.registry import Capability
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


def bind_reads(plan: Plan, candidates: list[dict], directory: list[Capability]) -> Plan:
    """Check IDs in a workspace read plan while the model can still repair a misspelled target."""
    from backend.assistant import planning

    tools = {t.id.replace(".", "_", 1): t.id for t in directory}
    known = {r["id"]: r for r in candidates}
    steps = []
    with closing(db.connect()) as conn, visibility.assistant_publication(True):
        scope = visibility.scope_for(conn, published_only=True)
        for step in plan.steps:
            name = tools.get(step.capability, step.capability)
            field = "object_type" if name in planning.OBJECT_READS else "entity_id"
            args = dict(step.arguments)
            ident = args.get(field)
            if name in {
                *planning.OBJECT_READS,
                *planning.DEFINITION_READS,
                "evidence.trace",
                "semantic.describe",
            } and isinstance(ident, str):
                expected = "object_type" if name in planning.OBJECT_READS else planning.DEFINITION_READS.get(name)
                if ident not in known:
                    matches = [
                        r
                        for r in candidates
                        if ident in {r["title"], re.sub(r"^【[^】]{1,16}】", "", r["title"])}
                        and (not expected or r["kind"] == expected)
                    ]
                    if len(matches) == 1:
                        ident = matches[0]["id"]
                        args[field] = ident
                    else:
                        try:
                            known[ident] = record_fields(conn, scope, ident)
                        except ApiError as error:
                            if error.code != "NOT_FOUND":
                                raise
                            raise planning.UnknownWorkspaceRecord() from error
                record = known[ident]
                if expected and record["kind"] != expected:
                    raise planning.UnknownWorkspaceRecord()
                if expected and (props := (record.get("object") or {}).get("properties")):
                    args = planning.resolve_properties(args, props)
            steps.append(step.model_copy(update={"arguments": args}))
    return plan.model_copy(update={"steps": steps})
