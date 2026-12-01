"""Run published OXL rules and metrics on the same authorized objects as the instance table."""

from collections import Counter, defaultdict
from contextlib import closing
from decimal import Decimal
from time import monotonic

from backend.capabilities.context import CapabilityContext
from backend.capabilities.object_models import Measure, ObjectScope, RunEvaluation
from backend.core.errors import ApiError
from backend.kernel import bindings, editions, objects, oxl, rule_evidence, rules
from backend.kernel import object_values as values
from backend.kernel.metadata import get_meta
from backend.security import visibility


def _input_values(record: dict) -> dict:
    # The v1 OXL runtime accepts JSON numbers. Object aggregation keeps Decimal precision.
    return {
        key: (int(v) if v == v.to_integral_value() else float(v)) if isinstance(v, Decimal) else v
        for key, v in record.items()
    }


def _relations(ctx: CapabilityContext, ident: str) -> tuple[dict, dict]:
    links, declarations = {}, {}
    with closing(ctx.connection_factory()) as conn:
        scope = visibility.scope_for(conn, published_only=True, metadata_only=ctx.binding == "mcp")
        where, args = scope.predicate("e")
        candidates = conn.execute(
            "SELECT e.id,e.version,e.payload,m.element_key FROM entities e JOIN entity_meta m ON m.entity_id=e.id "
            "WHERE e.kind='link_type' AND m.element_key IS NOT NULL AND "
            + where
            + " AND (e.payload->>'$.source_type'=? OR e.payload->>'$.target_type'=?) ORDER BY e.id",
            (*args, ident, ident),
        )
        for row in candidates:
            key = row["element_key"]
            body = bindings.decode(row["payload"])
            origin, target = ("source", "target") if body.get("source_type") == ident else ("target", "source")
            other = body.get(target + "_type")
            join = body.get("join") or {}
            if not key or not other or not join.get(origin + "_property") or not join.get(target + "_property"):
                continue
            if not visibility.visible_entities(conn, [other], scope=scope):
                continue
            _, props = bindings.object_schema(conn, scope, other)
            if key in links:
                raise ApiError("PRECONDITION_FAILED", "对象关系使用了重复的表达式标识，请核对关系定义。")
            links[key] = (other, join[origin + "_property"], join[target + "_property"], row["id"], row["version"])
            declarations[key] = props
    return links, declarations


def _attach_related(
    ctx: CapabilityContext, result: objects.Scan, ident: str, formulas: list[dict], deadline: float, *, keep_rows: bool
) -> tuple[dict, dict, list[oxl.Expression], dict]:
    links, declared = _relations(ctx, ident)
    parsed = [oxl.parse(f.get("oxl", ""), properties=result.properties, relations=declared) for f in formulas]
    references = {key for expression in parsed for key, _ in expression.relation_references}
    observed = {}
    scans = {}
    indexed_records = {}
    pair_count = 0
    for name in sorted(references):
        target, origin_key, target_key, link_id, version = links[name]
        observed[link_id] = version
        if origin_key not in result.properties:
            raise ApiError("PRECONDITION_FAILED", "对象关系的来源属性尚未绑定。")
        if target not in scans:
            scans[target] = objects.scan(
                ctx,
                ObjectScope(object_type=target),
                deadline=deadline,
                maximum=max(0, objects.MAX_LEDGER - result.count),
            )
            result.count += scans[target].count
            result.truncated |= scans[target].truncated
            existing = {b["id"] for b in result.bindings}
            result.bindings.extend(b for b in scans[target].bindings if b["id"] not in existing)
        target_scan = scans[target]
        if target_key not in target_scan.properties:
            raise ApiError("PRECONDITION_FAILED", "对象关系的对端属性尚未绑定。")
        # Missing join keys and incompletely scanned collections yield unknown in OXL.
        # Index once per declaration. Distinct source rows may share a collection.
        by_key = defaultdict(list)
        source_rows = defaultdict(list)
        if not target_scan.truncated:
            for row in target_scan.rows:
                join_value = row["input"].get(target_key)
                if join_value is not None:
                    by_key[join_value].append(_input_values(row["input"]))
                    if keep_rows:
                        source_rows[join_value].append(row)
        if keep_rows and not target_scan.truncated:
            indexed_records[name] = (origin_key, source_rows)
        for row in result.rows:
            join_value = row["input"].get(origin_key)
            group = None if target_scan.truncated or join_value is None else by_key.get(join_value, [])
            pair_count += len(group or ())
            if pair_count > objects.MAX_LEDGER or monotonic() >= deadline:
                raise ApiError("QUERY_TIMEOUT", "关联记录超过核对上限，请按对象属性缩小范围。")
            row.setdefault("related", {})[name] = group
    return declared, observed, parsed, indexed_records


def evaluate(ctx: CapabilityContext, body: RunEvaluation, kind: str) -> dict:
    day = body.as_of or ("2026-11-01" if ctx.principal.session_id.startswith("DMS-") else None)
    with closing(ctx.connection_factory()) as conn:
        scope = visibility.scope_for(conn, published_only=True, metadata_only=ctx.binding == "mcp")
        basis = None
        if body.as_of is not None:
            entity, basis = editions.select(scope, body.entity_id, body.as_of, kind)
            day = basis["as_of"]
        else:
            entity = bindings.visible_record(conn, scope, body.entity_id, kind)
            entity["_meta"] = get_meta(conn, entity["id"]) or {}
        payload = entity["payload"]
        judgement = payload.get("judgement") or {}
        ident = payload.get("object_type") or (judgement.get("applies_to") or {}).get("object_type")
        if not ident:
            raise ApiError("PRECONDITION_FAILED", "请先在规则或口径中指定适用的业务对象。")
    deadline = monotonic() + 20
    result = objects.scan(
        ctx, ObjectScope(object_type=ident, binding_id=body.binding_id, where=body.where), deadline=deadline
    )
    from backend.assistant.analysis import result_limit

    limit = result_limit(body.limit, ctx.binding)
    try:
        formulas = (
            [judgement.get("condition") or {}, judgement.get("requirement") or {}, *(judgement.get("exceptions") or [])]
            if kind == "rule"
            else [payload.get("formula") or {}]
        )
        declared, observed, parsed, indexed = _attach_related(
            ctx, result, ident, formulas, deadline, keep_rows=kind == "rule"
        )
        if kind == "rule":
            findings = rules.evaluate(
                entity,
                ({**r, "input": _input_values(r["input"])} for r in result.rows),
                day,
                properties=result.properties,
                relations=declared,
                deadline=deadline,
            )
            result.truncated |= len(findings) < len(result.rows)
            count = Counter(item["outcome"] for item in findings)
            conditions = Counter(item["condition"] for item in findings)
            response = {
                "rule_scope": {
                    "title": entity["title"],
                    "condition": (judgement.get("condition") or {}).get("sentence") or "",
                    "met": conditions[True],
                    "not_met": conditions[False],
                    "unknown": conditions[None],
                },
                "evaluated_rows": len(findings),
                "counts": {k: count[k] for k in ("pass", "violate", "not_applicable", "needs_review")},
                "items": [{k: row[k] for k in ("outcome", "reason", "object_ref")} for row in findings[:limit]],
                "verification_note": "标记为不符的记录请回到原始台账核实。",
            }
            evidence = rule_evidence.for_result(
                parsed, findings[0]["as_of"] if findings else day, result.rows, findings[:limit], indexed
            )
            if evidence:
                response["rule_evidence"] = evidence
        else:
            if set(body.group_by) - result.properties.keys():
                raise ApiError("VALIDATION_FAILED", "分组属性不在已发布绑定中。")
            expr = oxl.parse(
                (payload.get("formula") or {}).get("oxl", ""), properties=result.properties, relations=declared
            )
            measure = Measure.model_validate(
                {"as": "value", "agg": payload.get("default_aggregation") or "sum", "property": "computed"}
            )
            projected = []
            for row in result.rows:
                calculated = oxl.evaluate(expr, _input_values(row["input"]), as_of=day, related=row.get("related"))
                if isinstance(calculated, float):
                    calculated = Decimal(str(calculated))
                projected.append({**{k: row["input"].get(k) for k in body.group_by}, "computed": calculated})
            totals = values.aggregate(projected, body.group_by, [measure])
            response = {
                "items": [{k: values.json_scalar(v) for k, v in row.items()} for row in totals[:limit]],
                "unit": payload.get("unit") or "",
                "groups": len(totals),
            }
    except oxl.OXLError as err:
        raise ApiError("EXPRESSION_INVALID", str(err)) from err
    with closing(ctx.connection_factory()) as conn:
        scope = visibility.scope_for(conn, published_only=True, metadata_only=ctx.binding == "mcp")
        if basis is not None:
            _, checked = editions.select(scope, body.entity_id, body.as_of, kind)
            if checked != basis:
                raise ApiError("VERSION_CONFLICT")
        elif visibility.visible_entity(conn, entity["id"], scope=scope)["version"] != entity["version"]:
            raise ApiError("VERSION_CONFLICT")
        latest = visibility.visible_entities(conn, observed, scope=scope)
        if any(latest.get(key, {}).get("version") != version for key, version in observed.items()):
            raise ApiError("VERSION_CONFLICT")
    return {
        **response,
        **({"edition": basis} if basis is not None else {}),
        "receipt": objects.receipt(ctx, result, kind + ".evaluate", evaluated_rows=response.get("evaluated_rows")),
    }
