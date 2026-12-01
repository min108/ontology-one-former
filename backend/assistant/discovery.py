"""Choose a bounded shortlist of currently published records for a question from the workspace."""

import re
from contextlib import closing
from difflib import SequenceMatcher

from backend import db
from backend.assistant.models import Plan, ToolRequest
from backend.capabilities.registry import Capability
from backend.core.errors import ApiError
from backend.kernel import bindings
from backend.security import visibility


def record_fields(conn: db.Connection, scope: visibility.Scope, ident: str) -> dict:
    entity = visibility.visible_entity(conn, ident, scope=scope)
    record = {key: entity[key] for key in ("id", "kind", "title", "version")}
    if entity["kind"] == "knowledge":
        record["summary"] = (entity.get("summary") or "")[:480]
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
                "version": obj["version"],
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
    """Match published names and authorized knowledge summaries, without indexing adjacent source text."""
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
        # Only the published card's own visible summary participates in clause discovery. The mixed full-text
        # body also includes quotations whose original may have narrower access than the published card.
        # A fixed query budget bounds parameter count even for a pasted paragraph.
        terms = sorted(tokens)[:48]
        relevance = " + ".join("IF(LOCATE(?, LEFT(e.summary, 480)) > 0, 1, 0)" for _ in terms)
        summaries = conn.execute(
            f"SELECT e.id,({relevance}) AS hits FROM entities e WHERE e.kind='knowledge' AND {where} "
            "AND e.status='published' HAVING hits>=3 ORDER BY hits DESC,e.id LIMIT 4",
            (*terms, *params),
        ).fetchall()
        ranked.sort(key=lambda entry: (-entry[0], -entry[1], entry[2]))
        # Give an applicable calculation and an applicable source a place even in a crowded name search.
        heads = [
            next((r for r in ranked if r[3] == kind), None) for kind in ("object_type", "metric", "rule", "knowledge")
        ]
        ordered = [r[2] for r in [*ranked[:4], *heads] if r]
        ordered.extend(row["id"] for row in summaries[:2])
        ordered.extend(r[2] for r in ranked)
        ids = list(dict.fromkeys(ordered))[:10]
        records = [record_fields(conn, scope, ident) for ident in ids]
        # A metric can name a payment ledger even when the ledger uses another local term for payment.
        for record in records.copy():
            obj = record.get("object")
            if obj and obj["id"] not in ids:
                records.append(
                    {**{key: obj[key] for key in ("id", "title", "version")}, "kind": "object_type", "object": obj}
                )
                ids.append(obj["id"])
        return records


def reference_plan(question: str, plan: Plan, records: list[dict], directory: list[Capability]) -> Plan:
    """For an explicit document question, read its signed source even if the model guessed a lookup ID."""
    reference = {"semantic.search", "semantic.describe", "evidence.trace"}
    canonical = {t.id.replace(".", "_", 1): t.id for t in directory}
    if (
        "evidence.trace" not in canonical.values()
        or not plan.steps
        or any(canonical.get(s.capability, s.capability) not in reference for s in plan.steps)
        or any(
            set(s.arguments)
            & {
                "as_of",
                "tenant_id",
                "receipt_id",
                "relation_id",
                "source_page",
                "source_version",
                "anchor_id",
                "chunk_id",
            }
            for s in plan.steps
        )
        or re.search(
            r"回看|旧版|历史版本|当时有效|截至|生效时|[年月日].{0,3}(?:生效|有效|适用)|只[要需看]|检索|搜索|请列出.{0,6}(?:资料|文件)",
            question,
        )
        or not re.search(r"如何|怎样|怎么|什么|哪些|哪种|能否|谁|是否|哪[个位项]|[?？]", question)
    ):
        return plan
    matched = []
    for row in records:
        if row["kind"] != "knowledge":
            continue
        name = re.sub(r"^【[^】]{1,16}】", "", row["title"]).casefold()
        if not name:
            continue
        exact = name in question.casefold()
        common = SequenceMatcher(None, name, question.casefold(), autojunk=False).find_longest_match().size
        if exact or (common >= 5 and common / len(name) >= 0.5):
            matched.append((exact, common, row["id"]))
    if not matched:
        return plan
    # Abbreviated references must identify a single document. Preserve every explicitly named document.
    exact_ids = [v[2] for v in matched if v[0]]
    ids = exact_ids or ([matched[0][2]] if len(matched) == 1 else [])
    if not 1 <= len(ids) <= 4:
        return plan
    steps = [ToolRequest(capability="evidence.trace", arguments={"entity_id": ident}) for ident in ids]
    other = {r["id"] for r in records} - set(ids)
    # A second real target can contribute its own approved definition to a multi-part question.
    steps.extend(
        s for s in plan.steps if isinstance(s.arguments.get("entity_id"), str) and s.arguments["entity_id"] in other
    )
    return plan.model_copy(update={"steps": steps[:4]})


def scoped_reference(args: dict, record: dict, question: str, tenant: str) -> dict:
    """Bind a local published record to its actual institution and distinguish a dossier from a file page."""
    args = dict(args)
    target = args.get("tenant_id")
    if isinstance(target, str) and target != tenant:
        from backend.assistant.planning import WorkspaceScopeMismatch

        raise WorkspaceScopeMismatch()
    if (
        record["kind"] == "knowledge"
        and args.get("source_page") in ({}, {"offset": 0})
        and not re.search(r"第.{0,5}页|首页|页码|偏移|从第.{0,6}字", question)
    ):
        # A dossier's trace returns its authorized original and anchor. A material ID is required for a raw page.
        args.pop("source_page")
    return args


def bind_reads(plan: Plan, candidates: list[dict], directory: list[Capability], question: str = "") -> Plan:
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
                if (
                    question
                    and name in {"evidence.trace", "semantic.describe"}
                    and any(r["id"] == ident for r in candidates)
                ):
                    args = scoped_reference(args, record, question, scope.tenant_id)
                if expected and record["kind"] != expected:
                    raise planning.UnknownWorkspaceRecord()
                if expected and (props := (record.get("object") or {}).get("properties")):
                    args = planning.resolve_properties(args, props)
            steps.append(step.model_copy(update={"arguments": args}))
    return plan.model_copy(update={"steps": steps})
