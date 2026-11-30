"""Derive instance bindings from existing, visible, confirmed field mappings."""

from __future__ import annotations

import json
import uuid
from collections import defaultdict
from contextlib import nullcontext

from pydantic import JsonValue

from backend import data_instances, db, sources
from backend.capabilities.object_models import BindingSave, BindingSpec
from backend.core.errors import ApiError
from backend.security import applications, visibility
from backend.security.context import require_context


def decode(value: JsonValue | bytes) -> JsonValue:
    return json.loads(value) if isinstance(value, (bytes, str)) else value


def encode(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def visible_record(conn: db.Connection, scope: visibility.Scope, ident: str, kind: str) -> dict:
    """Read the authorized business fields only after the entity passed the live visibility predicate."""
    entity = visibility.visible_entity(conn, ident, scope=scope)
    if entity["kind"] != kind:
        raise ApiError("NOT_FOUND")
    row = conn.execute("SELECT payload FROM entities WHERE id=?", (ident,)).fetchone()
    entity["payload"] = decode(row["payload"])
    return entity


def object_schema(conn: db.Connection, scope: visibility.Scope, ident: str) -> tuple[dict, dict]:
    obj = visible_record(conn, scope, ident, "object_type")
    props = obj["payload"].get("properties", [])
    targets = {p["data_id"] for p in props if p.get("data_id")}
    allowed = visibility.visible_entities(conn, targets, scope=scope)
    return obj, {p["key"]: p for p in props if not p.get("data_id") or p["data_id"] in allowed}


def external_mapping(conn: db.Connection, ident: str) -> tuple[dict, dict, dict]:
    person = require_context()
    granted = (
        applications.application_source_metadata(person, ident)
        if person.identity_kind == "application"
        else nullcontext()
    )
    with granted:
        row = conn.execute("SELECT * FROM source_mappings WHERE id=?", (ident,)).fetchone()
        if not row:
            raise ApiError("NOT_FOUND")
        mapping = sources._mapping(row)
        source = sources._authorize(conn, mapping["source_id"], "query")
        if mapping["status"] != "published":
            raise ApiError("PRECONDITION_FAILED", "来源映射已变更，请重新核对并发布。")
        resource = sources._validate_mapping_current(conn, source, mapping)
    return source, mapping, resource


def derive(
    conn: db.Connection,
    scope: visibility.Scope,
    spec: BindingSpec,
    *,
    overrides: dict | None = None,
    keys: list[str] | None = None,
) -> dict:
    obj, props = object_schema(conn, scope, spec.object_type)
    targets = {p["data_id"] for p in props.values() if p.get("data_id")}
    candidates = defaultdict(list)
    if spec.source_kind == "dataset":
        # v1 app grants name external mappings only. A tenant session is required for uploaded ledgers.
        if scope.external_tool or (scope.principal.readonly and scope.principal.home_tenant_id != scope.tenant_id):
            raise ApiError("PERMISSION_DENIED")
        dataset = visible_record(conn, scope, spec.source_id, "dataset")
        if dataset["status"] != "published" or not dataset["payload"].get("published_for_analysis"):
            raise ApiError("PRECONDITION_FAILED", "请先发布台账及已确认的字段对应。")
        if not spec.sheet_name:
            raise ApiError("VALIDATION_FAILED", "请选择台账的工作表。")
        source_version = dataset["version"]
        for entry in data_instances._bindings(conn, sorted(targets)):
            if entry["dataset_id"] == spec.source_id and entry["sheet"] == spec.sheet_name:
                candidates[entry["standard_id"]].append(
                    {
                        "column": entry["source_column"],
                        "transform": entry["transform"] or "identity",
                        "data_version": entry["confirmed_standard_version"],
                    }
                )
    else:
        if spec.sheet_name:
            raise ApiError("VALIDATION_FAILED", "外部来源按已发布映射选择资源。")
        _, mapping, _ = external_mapping(conn, spec.source_id)
        source_version = mapping["version"]
        for field in mapping["fields"]:
            candidates[field["asset_id"]].append(
                {"column": field["field"], "transform": "identity", "data_version": field["asset_version"]}
            )
    overrides = overrides or {}
    if set(overrides) - props.keys():
        raise ApiError("VALIDATION_FAILED", "指定的属性不存在或不可见。")
    columns = []
    ambiguous = {}
    for key, prop in props.items():
        options = candidates[prop.get("data_id")]
        names = [row["column"] for row in options]
        choice = overrides.get(key)
        if choice is not None and choice not in names:
            raise ApiError("VALIDATION_FAILED", "所选列没有确认对应到该属性的数据项。")
        if len(options) > 1 and choice is None:
            ambiguous[key] = sorted(names)
            continue
        match = next((row for row in options if choice is None or row["column"] == choice), None)
        if match:
            columns.append(
                {"property": key, "data_id": prop["data_id"], "datatype": prop.get("datatype", "string"), **match}
            )
    primary = list(keys if keys is not None else (obj["payload"].get("identity") or {}).get("properties", []))
    if len(set(primary)) != len(primary) or set(primary) - props.keys():
        raise ApiError("VALIDATION_FAILED", "对象标识必须由可见且不重复的业务属性组成。")
    return {
        "source_version": source_version,
        "object_version": obj["version"],
        "key_columns": primary,
        "property_map": columns,
        "ambiguous": ambiguous,
    }


def binding_row(conn: db.Connection, ident: str, *, lock: bool = False) -> dict:
    row = conn.execute("SELECT * FROM ont_bindings WHERE id=?" + (" FOR UPDATE" if lock else ""), (ident,)).fetchone()
    if not row:
        raise ApiError("NOT_FOUND")
    return {
        k: decode(v) if k in {"key_columns", "property_map", "validated", "editors", "filters"} else v
        for k, v in dict(row).items()
    }


def save(conn: db.Connection, scope: visibility.Scope, spec: BindingSave) -> dict:
    value = derive(conn, scope, spec, overrides=spec.columns, keys=spec.key_properties)
    mapped = {item["property"] for item in value["property_map"]}
    if value["ambiguous"] or not value["key_columns"] or set(value["key_columns"]) - mapped:
        raise ApiError("VALIDATION_FAILED", "请补齐主键映射，并在重复候选中选定一列。")
    arguments = (spec.object_type, spec.source_kind, spec.source_id, spec.sheet_name)
    row = conn.execute(
        "SELECT * FROM ont_bindings WHERE object_type_id=? AND source_kind=? AND source_id=? "
        "AND sheet_name=? FOR UPDATE",
        arguments,
    ).fetchone()
    who = scope.principal.user_id
    stamp = db.now()
    fields = (
        encode(value["key_columns"]),
        encode(value["property_map"]),
        value["source_version"],
        value["object_version"],
    )
    if row:
        if row["version"] != spec.version:
            raise ApiError("VERSION_CONFLICT")
        if row["status"] == "review":
            raise ApiError("PRECONDITION_FAILED", "审核中的绑定须先退回。")
        ident = row["id"]
        editors = set(decode(row["editors"])) if row["status"] in {"draft", "returned"} else set()
        conn.execute(
            "UPDATE ont_bindings SET key_columns=?,property_map=?,source_version=?,object_version=?,"
            "status='draft',version=version+1,validated=NULL,editors=?,updated_by=?,submitted_by=NULL,"
            "reviewed_by=NULL,updated_at=? WHERE id=?",
            (*fields, encode(sorted(editors | {who})), who, stamp, ident),
        )
    else:
        if spec.version is not None:
            raise ApiError("VERSION_CONFLICT")
        ident = "BND-" + uuid.uuid4().hex
        conn.execute(
            "INSERT INTO ont_bindings(id,object_type_id,source_kind,source_id,sheet_name,key_columns,"
            "property_map,source_version,object_version,editors,created_by,updated_by,created_at,updated_at) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (ident, *arguments, *fields, encode([who]), who, who, stamp, stamp),
        )
    return binding_row(conn, ident)


def verify(conn: db.Connection, scope: visibility.Scope, binding: dict, *, published: bool = True) -> dict:

    if published and binding["status"] != "published":
        raise ApiError("PRECONDITION_FAILED", "此绑定尚未发布或已失效。")
    spec = BindingSpec(
        object_type=binding["object_type_id"],
        source_kind=binding["source_kind"],
        source_id=binding["source_id"],
        sheet_name=binding["sheet_name"],
    )
    current = derive(
        conn,
        scope,
        spec,
        overrides={row["property"]: row["column"] for row in binding["property_map"]},
        keys=binding["key_columns"],
    )
    if any(current[key] != binding[key] for key in ("property_map", "source_version", "object_version", "key_columns")):
        raise ApiError("PRECONDITION_FAILED", "来源或业务对象已修订，须重新校验绑定。")
    return current
