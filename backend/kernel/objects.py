"""Bounded reads over existing ledgers and published external semantic mappings."""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Sequence
from contextlib import closing
from dataclasses import dataclass
from time import monotonic
from uuid import uuid4

from fastapi import HTTPException
from pymysql.err import OperationalError

from backend import db, sources
from backend.capabilities.context import CapabilityContext, TenantTarget
from backend.capabilities.object_models import LedgerPosition, ObjectAggregate, ObjectQuery, ObjectScope, Traverse
from backend.core.errors import ApiError
from backend.kernel import bindings
from backend.kernel import object_values as values
from backend.security import store, visibility

MAX_LEDGER = 50000
MAX_MYSQL = 20000
MAX_MCP = 2000


@dataclass
class Scan:
    rows: list
    count: int
    truncated: bool
    bindings: list
    properties: dict


def _source_pages(
    binding: dict, conn: db.Connection, limit: int, deadline: float, *, execute: Callable | None = None
) -> tuple[list, bool]:
    execute = execute or sources.execute_mapping_query
    cols = [p["column"] for p in binding["property_map"]]
    source, mapping, resource = bindings.external_mapping(conn, binding["source_id"])
    naming = {f["column"]: f["field"] for f in mapping["fields"]}
    native = sources._resource(resource).get("primary_key", [])
    keys = [naming[key] for key in native] if native and all(key in naming for key in native) else []
    selected = list(dict.fromkeys(cols + keys))
    budget = min(limit, MAX_MYSQL if source["kind"] == "mysql" else MAX_MCP)
    collected = []
    continuation = []
    ordered = [{"field": k, "direction": "asc"} for k in keys]
    # The v1 adapter supports conjunctive filters. For compound keys visit the
    # lexicographic suffix (k1=a AND k2>b), then its next prefix (k1>a).
    pending = [[]]
    while pending and len(collected) < budget:
        if monotonic() >= deadline:
            return collected, True
        filters = pending.pop(0)
        size = min(200, budget - len(collected))
        result = execute(
            binding["source_id"], {"fields": selected, "filters": filters, "order_by": ordered, "limit": size}
        )
        if result["mapping_version"] != binding["source_version"]:
            raise ApiError("VERSION_CONFLICT", "来源映射在查询期间已更新。")
        page = result["rows"]
        collected.extend((row, {"mapping_id": mapping["id"], "source_id": source["id"]}) for row in page)
        if monotonic() > deadline:
            return collected, True
        if result.get("truncated"):
            if not keys or not page:
                return collected, True
            last = [page[-1].get(key) for key in keys]
            if any(x is None for x in last) or last == continuation:
                raise ApiError("PRECONDITION_FAILED", "数据来源没有返回可继续翻页的主键。")
            continuation = last
            # Replace outstanding filters, since this end key is strictly after the entire processed prefix.
            pending = [
                [{"field": k, "op": "eq", "value": v} for k, v in zip(keys[:i], last[:i], strict=True)]
                + [{"field": keys[i], "op": "gt", "value": last[i]}]
                for i in reversed(range(len(keys)))
            ]
    return collected, bool(pending)


def read_rows(
    conn: db.Connection, binding: dict, limit: int, deadline: float, *, row_no: int | None = None
) -> tuple[list, bool]:
    if binding["source_kind"] != "dataset":
        return _source_pages(binding, conn, limit, deadline)
    rows = []
    last = None
    while True:
        remaining_ms = int((deadline - monotonic()) * 1000)
        if remaining_ms <= 0:
            return rows, True
        size = min(1000, limit - len(rows))
        args = [binding["source_id"], binding["sheet_name"]]
        if row_no is not None:
            args.append(row_no)
        if last is not None:
            args.append(last)
        try:
            page = conn.execute(
                f"SELECT /*+ MAX_EXECUTION_TIME({remaining_ms}) */ r.row_no,r.values_json,s.source_row "
                "FROM dataset_rows r JOIN dataset_row_sources s ON s.dataset_id=r.dataset_id AND s.row_no=r.row_no "
                "JOIN entities d ON d.id=r.dataset_id AND r.org_id <=> d.org_id "
                "WHERE r.dataset_id=? AND s.sheet_name=? "
                + ("AND r.row_no=? " if row_no is not None else "")
                + ("AND r.row_no>? " if last is not None else "")
                + "ORDER BY r.row_no LIMIT ?",
                (*args, size + 1),
            ).fetchall()
        except OperationalError as exc:
            if exc.args and exc.args[0] == 3024:  # MySQL's per-statement execution deadline
                return rows, True
            raise
        rows.extend(
            (
                bindings.decode(r["values_json"]),
                {
                    "dataset_id": binding["source_id"],
                    "sheet": binding["sheet_name"],
                    "row_no": r["row_no"],
                    "source_row": r["source_row"],
                },
            )
            for r in page[:size]
        )
        if len(page) <= size:
            return rows, False
        if len(rows) >= limit:
            return rows, True
        last = page[size - 1]["row_no"]


def typed_row(binding: dict, raw: dict, ref: dict) -> dict:
    data = {
        m["property"]: values.property_value(
            raw.get(m["column"]), m["datatype"], m["transform"], m.get("unit_factor", 1)
        )
        for m in binding["property_map"]
    }
    key = {k: values.json_scalar(data.get(k)) for k in binding["key_columns"]}
    return {
        "input": data,
        "object_ref": {
            "object_type": binding["object_type_id"],
            "binding_id": binding["id"],
            "key": key,
            "row_ref": ref,
        },
    }


def inspect(conn: db.Connection, scope: visibility.Scope, binding: dict) -> dict:
    bindings.verify(conn, scope, binding, published=False)
    raw, truncated = read_rows(conn, binding, MAX_LEDGER, monotonic() + 20)
    keys = set()
    missing_keys = duplicates = 0
    converted = Counter()
    empty = Counter()
    for record, ref in raw:
        item = typed_row(binding, record, ref)
        key = tuple(item["object_ref"]["key"].values())
        if None in key:
            missing_keys += 1
        elif key in keys:
            duplicates += 1
        keys.add(key)
        for prop in binding["property_map"]:
            k = prop["property"]
            if record.get(prop["column"]) is None or record.get(prop["column"]) == "":
                empty[k] += 1
            elif item["input"][k] is not None:
                converted[k] += 1
    count = len(raw)
    return {
        "scanned_rows": count,
        "truncated": truncated,
        "duplicates": duplicates,
        "missing_keys": missing_keys,
        "properties": {
            p["property"]: {
                "nulls": empty[p["property"]],
                "converted": converted[p["property"]],
                "nonempty": count - empty[p["property"]],
            }
            for p in binding["property_map"]
        },
        "passed": bool(
            count
            and not truncated
            and not duplicates
            and not missing_keys
            and all(converted[p["property"]] + empty[p["property"]] == count for p in binding["property_map"])
        ),
    }


def scan(
    ctx: CapabilityContext,
    body: ObjectScope,
    *,
    deadline: float | None = None,
    maximum: int = MAX_LEDGER,
    position: LedgerPosition | None = None,
) -> Scan:
    TenantTarget.require_local(ctx.principal, None)
    with closing(ctx.connection_factory()) as conn:
        scope = visibility.scope_for(conn, published_only=True, metadata_only=ctx.binding == "mcp")
        _, props = bindings.object_schema(conn, scope, body.object_type)
        selected = conn.execute(
            "SELECT id FROM ont_bindings WHERE object_type_id=? AND status='published' "
            + ("AND id=? " if body.binding_id else "")
            + "ORDER BY id",
            (body.object_type, body.binding_id) if body.binding_id else (body.object_type,),
        ).fetchall()
        if not selected:
            raise ApiError("NOT_FOUND", "此业务对象没有可供查询的已发布绑定。")
        collected = []
        used = []
        row_count = 0
        truncated = False
        deadline = deadline if deadline is not None else monotonic() + 20
        readable = {}
        allowed_mappings = None
        if ctx.principal.identity_kind == "application":
            from backend.security.applications import application_permissions

            allowed_mappings = set(application_permissions(ctx.principal)["mapping_ids"])
        for row in selected:
            binding = bindings.binding_row(conn, row["id"])
            if allowed_mappings is not None and (
                binding["source_kind"] != "source_mapping" or binding["source_id"] not in allowed_mappings
            ):
                if body.binding_id:
                    raise ApiError("PERMISSION_DENIED")
                continue
            bindings.verify(conn, scope, binding)
            allowed = {p["property"]: props[p["property"]] for p in binding["property_map"]}
            readable.update(allowed)
            used.append(binding)
            remaining = maximum - row_count
            if remaining <= 0 or monotonic() >= deadline:
                truncated = True
                break
            if position:
                if binding["source_kind"] != "dataset":
                    raise ApiError("NOT_FOUND")
                if (
                    binding["version"] != position.binding_version
                    or binding["source_version"] != position.source_version
                ):
                    raise ApiError("VERSION_CONFLICT", "原绑定或台账版本已更新，请从当前查询回执重新定位。")
                raw, partial = read_rows(conn, binding, 1, deadline, row_no=position.row_no)
            else:
                raw, partial = read_rows(conn, binding, remaining, deadline)
            row_count += len(raw)
            truncated |= partial
            collected.extend(typed_row(binding, record, ref) for record, ref in raw)
        if not used:
            raise ApiError("NOT_FOUND")
        conditions = values.compile_conditions(body.where, readable)
        filtered = [r for r in collected if values.matches(r["input"], conditions)]
    result = Scan(filtered, row_count, truncated, used, readable)
    recheck(ctx, result)
    return result


def recheck(ctx: CapabilityContext, result: Scan) -> None:
    # A new transaction sees a revoked grant or a changed source even on MySQL REPEATABLE READ.
    with closing(ctx.connection_factory()) as conn:
        scope = visibility.scope_for(conn, published_only=True, metadata_only=ctx.binding == "mcp")
        for before in result.bindings:
            now = bindings.binding_row(conn, before["id"])
            if now["version"] != before["version"]:
                raise ApiError("VERSION_CONFLICT", "绑定在查询期间已修订。")
            bindings.verify(conn, scope, now)


def receipt(ctx: CapabilityContext, result: Scan, kind: str, *, evaluated_rows: int | None = None) -> dict:
    recheck(ctx, result)
    ident = "QRY-" + uuid4().hex
    summary = {
        "operation": kind,
        "scanned_rows": result.count,
        "matched_rows": len(result.rows),
        "truncated": result.truncated,
        "bindings": [
            {
                "id": b["id"],
                "version": b["version"],
                "source_id": b["source_id"],
                "source_version": b["source_version"],
                "object_type": b["object_type_id"],
            }
            for b in result.bindings
        ],
    }
    if evaluated_rows is not None:
        summary["evaluated_rows"] = evaluated_rows
    store.append_audit(ctx.principal, "object_query", ident, "success", summary)
    return {"id": ident, **summary}


def sort_rows(rows: list[dict], order: Sequence, field: Callable) -> None:
    for item in reversed(order):
        key = field(item)
        # Always place absent values last, independent of order direction.
        present = [r for r in rows if r.get(key) is not None]
        missing = [r for r in rows if r.get(key) is None]
        rows[:] = sorted(present, key=lambda r: r[key], reverse=item.dir == "desc") + missing


def query(ctx: CapabilityContext, body: ObjectQuery) -> dict:
    result = scan(ctx, body, position=body.position)
    if pair := body.pair_window:
        if (
            set(pair.same_properties) - result.properties.keys()
            or result.properties.get(pair.date_property, {}).get("datatype") != "date"
        ):
            raise ApiError("VALIDATION_FAILED", "请从已绑定的对象属性中选择同值字段和日期类型的字段。")
        from backend.assistant.analysis import result_limit

        total, unknown, samples = values.nearby_pairs(result.rows, pair, result_limit(body.limit, ctx.binding))
        return {
            "items": samples,
            "total": total,
            "pair_window": {
                "pairs": total,
                "missing_rows": unknown,
                "within_days": pair.within_days,
                "same_fields": [result.properties[k].get("name") or k for k in pair.same_properties],
                "date_field": result.properties[pair.date_property].get("name") or pair.date_property,
            },
            "receipt": receipt(ctx, result, "pair_window"),
        }
    select = body.select or list(result.properties)
    if set(select + [v.property for v in body.order_by]) - result.properties.keys():
        raise ApiError("VALIDATION_FAILED", "查询字段须为已绑定的对象属性。")
    entries = [{**row["input"], "_ref": row["object_ref"]} for row in result.rows]
    sort_rows(entries, body.order_by, lambda item: item.property)
    from backend.assistant.analysis import result_limit

    limit = result_limit(body.limit, ctx.binding)
    return {
        "items": [
            {"values": {k: values.json_scalar(row.get(k)) for k in select}, "object_ref": row["_ref"]}
            for row in entries[body.offset : body.offset + limit]
        ],
        "total": len(entries),
        "offset": body.offset,
        "returned_limit": limit,
        "receipt": receipt(ctx, result, "query"),
    }


def aggregate(ctx: CapabilityContext, body: ObjectAggregate) -> dict:
    result = scan(ctx, body)
    fields = set(body.group_by) | {m.property for m in body.measures if m.property}
    names = body.group_by + [m.alias for m in body.measures]
    if (
        fields - result.properties.keys()
        or len(names) != len(set(names))
        or {s.field for s in body.order_by} - set(names)
    ):
        raise ApiError("VALIDATION_FAILED", "请核对分组、汇总属性及其名称。")
    rows = values.aggregate((r["input"] for r in result.rows), body.group_by, body.measures)
    sort_rows(rows, body.order_by, lambda item: item.field)
    from backend.assistant.analysis import FULL_TABLE
    from backend.domains.analysis_tables import MAX_ROWS

    limit = MAX_ROWS + 1 if FULL_TABLE.get() is not None else body.limit
    return {
        "items": [{k: values.json_scalar(v) for k, v in row.items()} for row in rows[:limit]],
        "total": len(rows),
        "receipt": receipt(ctx, result, "aggregate"),
    }


def schema(ctx: CapabilityContext, ident: str) -> dict:
    TenantTarget.require_local(ctx.principal, None)
    with closing(ctx.connection_factory()) as conn:
        scope = visibility.scope_for(conn, metadata_only=ctx.binding == "mcp")
        obj, props = bindings.object_schema(conn, scope, ident)
        where, args = scope.predicate()
        links = []
        declarations = []
        rows = conn.execute(
            "SELECT e.id,e.title,e.kind,e.payload FROM entities e WHERE "
            + where
            + " AND ((e.kind='link_type' AND (e.payload->>'$.source_type'=? OR e.payload->>'$.target_type'=?)) "
            "OR (e.kind='metric' AND e.payload->>'$.object_type'=?) "
            "OR (e.kind='rule' AND e.payload->>'$.judgement.applies_to.object_type'=?)) ORDER BY e.title,e.id",
            (*args, ident, ident, ident, ident),
        ).fetchall()
        for row in rows:
            item = {k: row[k] for k in ("id", "kind", "title")}
            if row["kind"] == "link_type":
                payload = bindings.decode(row["payload"])
                other = (
                    payload.get("target_type") if payload.get("source_type") == ident else payload.get("source_type")
                )
                if other and visibility.visible_entities(conn, [other], scope=scope):
                    links.append(
                        {
                            **item,
                            "other": other,
                            "direction": "forward" if payload.get("source_type") == ident else "reverse",
                        }
                    )
            else:
                declarations.append(item)
        summaries = []
        for row in conn.execute("SELECT id FROM ont_bindings WHERE object_type_id=? ORDER BY id", (ident,)):
            value = bindings.binding_row(conn, row["id"])
            if value["status"] != "published" and not scope.drafts:
                continue
            try:
                bindings.verify(conn, scope, value, published=False)
                status = value["status"]
            except ApiError as error:
                if error.code not in {"PRECONDITION_FAILED", "VALIDATION_FAILED"} or not scope.drafts:
                    continue
                # Even the name of an inaccessible source is never included in a stale binding card.
                if value["source_kind"] == "dataset" and not visibility.visible_entities(
                    conn, [value["source_id"]], scope=scope
                ):
                    continue
                if value["source_kind"] == "source_mapping":
                    continue
                status = "invalid"
            except HTTPException as err:
                if err.status_code in {403, 404, 409}:
                    continue
                raise
            summaries.append(
                {
                    k: value[k]
                    for k in ("id", "source_kind", "source_id", "sheet_name", "version", "key_columns", "validated")
                }
                | {"status": status}
            )
        return {
            "id": ident,
            "kind": obj["kind"],
            "title": obj["title"],
            "summary": obj["summary"],
            "status": obj["status"],
            "identity": [k for k in (obj["payload"].get("identity") or {}).get("properties", []) if k in props],
            "properties": [
                {k: p[k] for k in ("key", "name", "data_id", "datatype", "required", "unit") if k in p}
                for p in props.values()
            ],
            "relations": links,
            "declarations": declarations,
            "bindings": summaries,
        }


def traverse(ctx: CapabilityContext, body: Traverse) -> dict:
    from backend.capabilities.object_models import Condition

    with closing(ctx.connection_factory()) as conn:
        scope = visibility.scope_for(conn, published_only=True, metadata_only=ctx.binding == "mcp")
        link = bindings.visible_record(conn, scope, body.link, "link_type")["payload"]
    start, end = ("source", "target") if body.direction == "forward" else ("target", "source")
    join = link.get("join") or {}
    if (
        link.get(start + "_type") != body.origin.object_type
        or not join.get(start + "_property")
        or not join.get(end + "_property")
    ):
        raise ApiError("PRECONDITION_FAILED", "此对象关系还未配置可用的连接属性。")
    conditions = [Condition(property=k, op="eq", value=v) for k, v in body.origin.key.items()]
    origin = scan(
        ctx, ObjectScope(object_type=body.origin.object_type, binding_id=body.origin.binding_id, where=conditions)
    )
    if len(origin.rows) != 1 or set(origin.rows[0]["object_ref"]["key"]) != body.origin.key.keys():
        raise ApiError("NOT_FOUND", "来源对象不能由这个主键唯一确定。")
    key = origin.rows[0]["input"].get(join[start + "_property"])
    if key is None:
        raise ApiError("PRECONDITION_FAILED", "来源记录缺少连接值。")
    target = query(
        ctx,
        ObjectQuery(
            object_type=link[end + "_type"],
            where=[Condition(property=join[end + "_property"], op="eq", value=values.json_scalar(key))],
            select=body.select,
            limit=body.limit,
        ),
    )
    recheck(ctx, origin)
    return target
