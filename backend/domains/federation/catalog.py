"""Group projections expose only definitions permitted by the source, current grant and barrier."""

from collections import defaultdict
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from time import monotonic

from fastapi import HTTPException

from backend import db
from backend.capabilities.context import CapabilityContext
from backend.core.errors import ApiError
from backend.domains.federation import model
from backend.domains.federation import scope as query_scope
from backend.domains.federation.common import audience, control, core_key, digest, module_id, unpack, wall
from backend.kernel import bindings, objects
from backend.security import visibility
from backend.security.context import Principal


def core(conn: db.Connection, person: Principal) -> list[dict]:
    return [
        {**unpack(r["snapshot"]), "release_version": r["version"], "fed_module_id": None}
        for r in conn.execute(
            "SELECT e.snapshot,r.version FROM fed_group_elements e JOIN fed_group_releases r "
            "ON r.id=e.release_id WHERE e.is_current=1 AND r.status='published' AND r.module_key=? "
            "ORDER BY e.element_key",
            (core_key(person),),
        )
    ]


def level(conn: db.Connection, p: Principal, part: dict, grant: dict) -> int:
    local = part["module_id"]
    with db.tenant_connection(part["tenant_id"]) as source:
        row = source.execute(
            "SELECT m.sharing_level,r.status FROM ont_modules m JOIN ont_releases r ON r.module_id=m.id "
            "WHERE m.id=? AND r.id=?",
            (local, part["release_id"]),
        ).fetchone()
        if not row or row["status"] != "published":
            return 0
    ceiling = 3 if grant["visibility"] == "private" else 1
    if not unpack(part["policy"], {}).get("purpose"):
        ceiling = min(ceiling, 2)
    return min(part["sharing_level"], row["sharing_level"], ceiling, wall(conn, p.home_tenant_id, part["tenant_id"]))


def permitted_ids(p: Principal, part: dict, ids: list[str]) -> set[str]:
    if not ids:
        return set()
    with db.tenant_connection(part["tenant_id"]) as conn:
        scope = visibility.federation_scope(conn, part["tenant_id"], published_only=True)
        where, args = scope.predicate(sensitivity=False)
        visible = set()
        for off in range(0, len(ids), 200):
            batch = ids[off : off + 200]
            marks = ",".join("?" for _ in batch)
            rows = conn.execute(
                "SELECT e.id FROM entities e JOIN entity_meta m ON m.entity_id=e.id WHERE "
                + where
                + " AND e.status='published' AND COALESCE(m.module_id,'MOD-DEFAULT')=? "
                "AND (m.sensitivity NOT IN ('sensitive','restricted') OR "
                "(m.sensitivity='sensitive' AND m.group_share='yes')) AND e.id IN (" + marks + ")",
                (*args, part["module_id"], *batch),
            )
            visible.update(r["id"] for r in rows)
        return visible


def publications(
    conn: db.Connection, person: Principal, scope: str, *, requested: bool = True
) -> tuple[list[dict], int]:
    grants = audience(person)
    selected = query_scope.effective(person, grants) if requested else grants
    demo = person.home_tenant_id.startswith("demo-")
    parts = conn.execute(
        "SELECT m.*,o.checks FROM fed_modules m JOIN fed_org_ontologies org ON org.tenant_id=m.tenant_id "
        "JOIN fed_onboarding o ON o.batch_id=m.active_batch AND o.fed_module_id=m.id "
        "WHERE m.status='published' AND org.status='published' ORDER BY m.tenant_id,m.module_id"
    ).fetchall()
    found = []
    withheld = set()
    for part in parts:
        tid = part["tenant_id"]
        if tid.startswith("demo-") != demo or (scope == "institution" and tid != person.tenant_id):
            continue
        if tid not in grants:
            withheld.add(tid)
            continue
        if tid not in selected:
            continue
        effective = level(conn, person, part, grants[tid])
        if effective == 0:
            withheld.add(tid)
            continue
        facts = unpack(part["checks"])
        visible = permitted_ids(person, part, [v["entity_id"] for v in facts["elements"]])
        elements = [v for v in facts["elements"] if v["entity_id"] in visible]
        edges = [v for v in facts["edges"] if v["source"] in visible and v["target"] in visible]
        found.append(
            {
                "id": part["id"],
                "tenant_id": tid,
                "institution": grants[tid]["name"],
                "module_id": part["module_id"],
                "name": part["name"],
                "part_type": part["part_type"],
                "domain": part["domain_code"],
                "level": effective,
                "release_id": part["release_id"],
                "release_version": part["release_version"],
                "active_batch": part["active_batch"],
                "elements": elements,
                "edges": edges,
                "dependencies": facts["dependencies"],
                "hidden_refs": facts["hidden_refs"],
                "withheld_elements": len(facts["elements"]) - len(visible),
            }
        )
    levels = {m["id"]: m["level"] for m in found}
    # A dependency cycle can only lower levels, so its minimum is reached in at most len(found) passes.
    for _ in range(len(found)):
        before = levels.copy()
        for part in found:
            deps = [levels.get(module_id(part["tenant_id"], m), 0) for m in part["dependencies"]]
            levels[part["id"]] = min([levels[part["id"]], *deps, 1 if part["hidden_refs"] else 3])
        if levels == before:
            break
    for part in found:
        part["data_level"] = levels[part["id"]]
    live = audience(person)
    if any(
        m["tenant_id"] not in live or live[m["tenant_id"]]["visibility"] != grants[m["tenant_id"]]["visibility"]
        for m in found
    ):
        raise ApiError("PERMISSION_DENIED")
    return found, len(withheld)


def standards(conn: db.Connection, person: Principal) -> list[dict]:
    result = core(conn, person)
    parts, _ = publications(conn, person, "authorized", requested=False)
    for part in parts:
        if part["tenant_id"] != person.tenant_id:
            result.extend(
                {**e, "fed_module_id": part["id"], "release_version": part["release_version"]} for e in part["elements"]
            )
    return result


def catalog(ctx: CapabilityContext, body: model.GroupCatalog) -> dict:
    p = ctx.principal
    with control(p) as conn:
        parts, omitted = publications(conn, p, body.scope)
        standards = core(conn, p)
        nodes, edges, items = {}, [], []
        endpoints = {}

        def node(key: str, **value: object) -> None:
            nodes.setdefault(key, {"id": key, **value})

        if standards:
            node("core", title="集团核心", kind="core")
        for std in standards:
            key = "core:" + std["element_key"]
            node(key, title=std["title"], kind=std["kind"])
            edges.append({"source": "core", "target": key, "type": "contains"})
            if (not body.domain or body.domain == "general") and body.q in (std["title"] + " " + std["one_liner"]):
                items.append(
                    {
                        "id": key,
                        "institution": "集团核心",
                        "module": "集团核心",
                        "group_key": std["element_key"],
                        "kind": std["kind"],
                        "title": std["title"],
                        "definition": std["one_liner"],
                        "level": 1,
                    }
                )
        for part in parts:
            if body.domain and part["domain"] != body.domain:
                continue
            tid = "tenant:" + part["tenant_id"]
            mid = part["id"]
            node(tid, title=part["institution"], kind="institution")
            node(mid, title=part["name"], kind=part["part_type"])
            edges.append({"source": tid, "target": mid, "type": "contains"})
            identity = {
                e["entity_id"]: ("identity:" + e["identity_key"] if e["identity_key"] else mid + ":" + e["entity_id"])
                for e in part["elements"]
            }
            endpoints.update({(part["tenant_id"], eid): nid for eid, nid in identity.items()})
            for element in part["elements"]:
                key = identity[element["entity_id"]]
                node(key, title=element["title"], kind=element["kind"])
                edges.append({"source": mid, "target": key, "type": "contains"})
                if body.q in (element["title"] + " " + element["one_liner"]):
                    items.append(
                        {
                            "id": key,
                            "tenant_id": part["tenant_id"],
                            "entity_id": element["entity_id"],
                            "institution": part["institution"],
                            "module": part["name"],
                            "group_key": element["element_key"],
                            "kind": element["kind"],
                            "title": element["title"],
                            "definition": element["one_liner"],
                            "version": element["version"],
                            "release": part["release_version"],
                            "level": part["data_level"],
                        }
                    )
            edges.extend(
                {"source": identity[e["source"]], "target": identity[e["target"]], "type": e["type"]}
                for e in part["edges"]
            )
            for match in conn.execute(
                "SELECT entity_id,group_element_key,relation,target_module FROM fed_alignments "
                "WHERE fed_module_id=? AND batch_id=? AND status IN ('confirmed','reconfirm') AND relation<>'none'",
                (mid, part["active_batch"]),
            ):
                if match["entity_id"] in identity:
                    target = "core:" + match["group_element_key"]
                    if match["target_module"]:
                        target = next(
                            (
                                m["id"] + ":" + e["entity_id"]
                                for m in parts
                                if m["id"] == match["target_module"]
                                for e in m["elements"]
                                if e["element_key"] == match["group_element_key"]
                            ),
                            "",
                        )
                    edges.append({"source": identity[match["entity_id"]], "target": target, "type": "alignment"})
        if endpoints:
            for link in conn.execute(
                "SELECT source_tenant_id,source_entity_id,target_tenant_id,target_entity_id,label "
                "FROM federation_links WHERE status='confirmed' ORDER BY id"
            ):
                start = endpoints.get((link["source_tenant_id"], link["source_entity_id"]))
                end = endpoints.get((link["target_tenant_id"], link["target_entity_id"]))
                if start and end:
                    edges.append({"source": start, "target": end, "type": "cross_institution"})
        allowed = {n["id"] for n in list(nodes.values())[:1000]}
        available = query_scope.effective(p, audience(p))
        graves = [
            dict(v)
            for v in conn.execute(
                "SELECT tenant_id,name,updated_at,policy FROM fed_modules "
                "WHERE status='withdrawn' AND updated_at>=? ORDER BY updated_at DESC",
                ((datetime.now(UTC) - timedelta(days=90)).isoformat(),),
            )
            if v["tenant_id"] in available
            and wall(conn, p.home_tenant_id, v["tenant_id"]) >= 1
            and (body.scope != "institution" or v["tenant_id"] == p.tenant_id)
        ]
        return {
            "items": items[: body.limit],
            "total": len(items),
            "nodes": [n for k, n in nodes.items() if k in allowed],
            "edges": [e for e in edges if e["source"] in allowed and e["target"] in allowed][:2500],
            "omitted": omitted,
            "scope": body.scope,
            "effective_scope": sorted(available if body.scope == "authorized" else {p.tenant_id} & available.keys()),
            "modules": [
                {k: v for k, v in part.items() if k not in {"elements", "edges", "dependencies", "active_batch"}}
                for part in parts
            ],
            "tombstones": [
                {
                    "name": v["name"],
                    "withdrawn_at": v["updated_at"],
                    "reason": unpack(v["policy"], {}).get("withdrawal", ""),
                }
                for v in graves
            ],
        }


def query(ctx: CapabilityContext, body: model.Query) -> dict:
    from backend.domains.analysis_tables import number

    p = ctx.principal
    if body.mode == "sum" and not body.property:
        raise ApiError("VALIDATION_FAILED", "请选择需要汇总的数字属性。")
    with control(p) as conn:
        parts, omitted = publications(conn, p, "authorized")
        results = []
        limits = defaultdict(int)
        if omitted:
            limits["未获授权或隔离"] = omitted
        for part in parts:
            targets = {e["entity_id"]: e for e in part["elements"] if e["kind"] == "object_type"}
            matches = conn.execute(
                "SELECT a.* FROM fed_alignments a WHERE a.batch_id=? AND a.fed_module_id=? "
                "AND a.group_element_key=? AND a.status IN ('confirmed','reconfirm') "
                "AND a.relation IN ('exact','close')",
                (part["active_batch"], part["id"], body.group_key),
            ).fetchall()
            for match in matches:
                element = targets.get(match["entity_id"])
                if not element:
                    continue
                needed = {"definition": 1, "count": 2, "sum": 2, "detail": 3}[body.mode]
                if part["data_level"] < needed:
                    limits["共享级别不足"] += 1
                    continue
                difference = unpack(match["difference"], {})
                entry = {
                    "institution": part["institution"],
                    "module": part["name"],
                    "version": part["release_version"],
                    "title": element["title"],
                    "relation": match["relation"],
                    "difference": difference.get("note", ""),
                    "reconfirm": match["status"] == "reconfirm",
                    "level": part["data_level"],
                    "grain": element.get("grain", ""),
                }
                if body.mode == "definition":
                    entry["definition"] = element["one_liner"]
                else:
                    mapping = unpack(match["property_map"], {})
                    keys = body.fields if body.mode == "detail" else [body.property] if body.mode == "sum" else []
                    selected = {key: mapping.get(key, key) for key in keys}
                    if (body.mode == "detail" and not 1 <= len(keys) <= 20) or set(selected.values()) - element[
                        "properties"
                    ].keys():
                        raise ApiError("VALIDATION_FAILED", "所选属性必须来自已对齐的对象定义。")
                    try:
                        values, clipped = read_data(part, element, selected)
                    except (ApiError, HTTPException, TimeoutError):
                        limits["来源权限或版本变化"] += 1
                        continue
                    if body.mode == "detail":
                        entry["rows"] = values[: body.limit]
                        entry["truncated"] = clipped or len(values) > body.limit
                    elif body.mode == "count":
                        entry["value"] = len(values)
                        entry["truncated"] = clipped
                    else:
                        nums = [number(v[body.property]) for v in values if v[body.property] is not None]
                        entry["value"] = float(sum(nums, Decimal(0)) * Decimal(str(difference.get("unit_factor", 1))))
                        entry["truncated"] = clipped
                entry["receipt"] = digest([part["release_id"], body.model_dump(), entry])[:24]
                results.append(entry)
        # A fresh read rechecks independent decisions about levels, barriers, source visibility and withdrawals.
    with control(p) as fresh:
        live, _ = publications(fresh, p, "authorized")

        def signature(values: list[dict]) -> str:
            return digest(
                [
                    (v["id"], v["active_batch"], v["data_level"], sorted(e["entity_id"] for e in v["elements"]))
                    for v in values
                ]
            )

        if signature(live) != signature(parts):
            raise ApiError("DATA_CHANGED")
    can_sum = (
        body.mode in {"count", "sum"}
        and results
        and all(r["grain"] for r in results)
        and len({r["grain"] for r in results}) == 1
        and all(r["relation"] == "exact" and not r.get("truncated") and not r["reconfirm"] for r in results)
    )
    return {
        "items": results,
        "scope": "authorized",
        "effective_scope": sorted(query_scope.effective(p, audience(p))),
        "limits": dict(limits),
        "combined": sum(r["value"] for r in results) if can_sum else None,
    }


def read_data(part: dict, element: dict, columns: dict) -> tuple[list, bool]:
    rows = []
    truncated = False
    deadline = monotonic() + 10
    with db.tenant_connection(part["tenant_id"]) as conn:
        scope = visibility.federation_scope(conn, part["tenant_id"], published_only=True)
        links = conn.execute(
            "SELECT id FROM ont_bindings WHERE object_type_id=? AND status='published' ORDER BY id",
            (element["entity_id"],),
        ).fetchall()
        if not links:
            raise ApiError("NOT_FOUND")
        for link in links:
            b = bindings.binding_row(conn, link["id"])
            # A cross-institution read can only use a tenant's governed data reader and its current published binding.
            bindings.verify(conn, scope, b)
            allowed = {v["property"] for v in b["property_map"]}
            if set(columns.values()) - allowed:
                raise ApiError("PERMISSION_DENIED")
            remaining = max(0, objects.MAX_LEDGER - len(rows))
            if b["source_kind"] == "dataset":
                raw, clipped = objects.read_rows(conn, b, remaining, deadline)
            else:
                from functools import partial

                from backend import sources

                reader = partial(sources.execute_federated_mapping_query, part["tenant_id"])
                raw, clipped = objects._source_pages(b, conn, remaining, deadline, execute=reader)
            truncated |= clipped
            for record, ref in raw:
                if monotonic() > deadline:
                    raise TimeoutError
                item = objects.typed_row(b, record, ref)["input"]
                rows.append({group: objects.values.json_scalar(item.get(local)) for group, local in columns.items()})
    return rows, truncated
