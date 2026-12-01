"""Verifiable references. Old conversation results are projected through today's grants."""

from urllib.parse import quote, urlencode

from fastapi import HTTPException

from backend import db
from backend.assistant import crypto, figures, gateway, retrieval, store
from backend.core.errors import ApiError
from backend.kernel import bindings, editions
from backend.kernel.kinds import element_href
from backend.security import visibility
from backend.security.context import Principal


def row_locations(name: str, result: dict) -> list[dict]:
    if name not in {"object.query", "object.traverse", "rule.evaluate"}:
        return []
    inputs = {b["id"]: b for b in result.get("receipt", {}).get("bindings", [])}
    rows = result["items"]
    if name == "object.query" and result.get("pair_window"):
        rows = [{"object_ref": row[key]} for row in rows[:4] for key in ("left_ref", "right_ref")]
    if name == "rule.evaluate":
        rows = sorted(rows, key=lambda r: r.get("outcome") not in {"violate", "needs_review"})
    links = []
    for row in rows:
        obj = row.get("object_ref") or {}
        binding = inputs.get(obj.get("binding_id"))
        ref = obj.get("row_ref") or {}
        source, sheet = ref.get("dataset_id"), ref.get("sheet")
        number, original = ref.get("row_no"), ref.get("source_row")
        if (
            not source
            or not binding
            or binding["source_id"] != source
            or binding["object_type"] != obj.get("object_type")
            or not sheet
            or type(number) is not int
            or number < 1
            or type(original) is not int
            or original < 1
        ):
            continue
        links.append(
            {
                "sheet": sheet,
                "source_row": original,
                "href": "/ontology/objects/"
                + quote(binding["object_type"], safe="")
                + "?"
                + urlencode(
                    {
                        "binding": binding["id"],
                        "ledger_row": number,
                        "binding_version": binding["version"],
                        "source_version": binding["source_version"],
                    }
                ),
                **({"outcome": row["outcome"]} if name == "rule.evaluate" else {}),
            }
        )
        if len(links) == 8:
            break
    return links


def sources(conn: db.Connection, person: Principal, assistant: str, args: dict, result: dict) -> list[dict]:
    used = []
    lookup = {
        args[k]
        for k in ("entity_id", "material_id", "dataset_id", "object_type", "rule_id", "metric_id", "skill_id")
        if args.get(k)
    }
    for row in (result.get("items") or [])[:8]:
        if isinstance(row, dict) and isinstance(row.get("id"), str):
            lookup.add(row["entity_id"] if row.get("doc_type") == "chunk" and row.get("entity_id") else row["id"])
    with visibility.assistant_publication(assistant == "analyst"):
        scope = visibility.scope_for(conn)
        for ident in sorted(lookup):
            try:
                entity = visibility.visible_entity(conn, ident, scope=scope)
            except ApiError:
                continue
            used.append({"kind": "entity", "id": ident, "version": entity["version"]})
    for record in (result.get("receipt") or {}).get("bindings", []):
        used.append(
            {
                "kind": "binding",
                "id": record["id"],
                "version": record["version"],
                "source_version": record["source_version"],
            }
        )
    return used


def fingerprint(result: dict) -> str:
    # A repeated live read gets a fresh execution receipt. Its semantic content
    # and every returned value still participate in the checksum.
    stable = dict(result)
    if isinstance(stable.get("receipt"), dict):
        stable["receipt"] = {k: v for k, v in stable["receipt"].items() if k != "id"}
    return store.derived(stable)


def matches_fingerprint(capability: str, result: dict, saved: str, sources: list[dict] | None = None) -> bool:
    if fingerprint(result) == saved:
        return True
    if capability == "rule.evaluate" and "rule_evidence" in result:
        # Historical receipts signed the rule result before bounded source evidence existed.
        previous = {key: value for key, value in result.items() if key != "rule_evidence"}
        return matches_fingerprint(capability, previous, saved, sources)
    if capability == "rule.evaluate" and "rule_scope" in result:
        # Verify older results by the complete historical format, including its period selection.
        older = {k: v for k, v in result.items() if k != "rule_scope"}
        if matches_fingerprint(capability, older, saved, sources):
            return True
    basis = result.get("edition")
    if basis is not None:
        # Old dated runs used the then-current definition. Only that identical
        # requested, signed release can reproduce a checksum without edition metadata.
        if (
            capability not in {"metric.evaluate", "rule.evaluate"}
            or basis["entity_id"] != basis["requested_id"]
            or not any(
                ref.get("kind") == "entity" and ref["id"] == basis["entity_id"] and ref["version"] == basis["version"]
                for ref in sources or []
            )
        ):
            return False
        result = {key: value for key, value in result.items() if key != "edition"}
        if fingerprint(result) == saved:
            return True
    if capability != "rule.evaluate":
        return False
    # Earlier rule receipts evaluated every matched row, including when the
    # input scan was capped. They recorded all four outcome counts but lacked
    # the two explicit copies of evaluated_rows introduced for partial work.
    receipt = result.get("receipt") or {}
    evaluated = result.get("evaluated_rows")
    counts = result.get("counts") or {}
    if (
        receipt.get("operation") != capability
        or type(evaluated) is not int
        or evaluated != receipt.get("evaluated_rows")
        or evaluated != receipt.get("matched_rows")
        or set(counts) != {"pass", "violate", "not_applicable", "needs_review"}
        or any(type(count) is not int or count < 0 for count in counts.values())
        or evaluated != sum(counts.values())
    ):
        return False
    old = {key: value for key, value in result.items() if key != "evaluated_rows"}
    old["receipt"] = {key: value for key, value in receipt.items() if key != "evaluated_rows"}
    return fingerprint(old) == saved


def save(conn: db.Connection, person: Principal, assistant: str, rid: str, step: dict, args: dict, result: dict) -> str:
    name = step["capability_id"]
    ident = store.identifier("Q")
    stamp = db.now()
    facts = gateway.describe_result(name, result)
    refs = sources(conn, person, assistant, args, result)
    if basis := result.get("edition"):
        refs = [ref for ref in refs if ref["kind"] != "entity" or ref["id"] != basis["requested_id"]]
        refs.append({"kind": "edition", "id": basis["entity_id"], "version": basis["version"], "basis": basis})
    if name == "semantic.search":
        refs.extend(retrieval.anchors(conn, result, refs))
    if (
        assistant == "analyst"
        and name in {"semantic.search", "semantic.describe", "evidence.trace"}
        and not (args.get("as_of") or args.get("anchor_id") or args.get("chunk_id") or args.get("receipt_id"))
    ):
        subjects = (
            [h["id"] for h in result.get("items", []) if h.get("doc_type") == "element"][:3]
            if name == "semantic.search"
            else [args.get("entity_id")]
        )
        with visibility.assistant_publication(True):
            refs.extend(retrieval.cited_passages(conn, visibility.scope_for(conn, published_only=True), subjects, refs))
    if name == "rule.evaluate" and result.get("rule_evidence"):
        facts["rule_evidence"] = result["rule_evidence"]
    locations = row_locations(name, result)
    if locations:
        facts["row_locations"] = locations
    if name == "object.query":
        with visibility.assistant_publication(assistant == "analyst"):
            scope = visibility.scope_for(conn)
            facts["subject"] = visibility.visible_entity(conn, args["object_type"], scope=scope)["title"]
    if name in figures.CAPABILITIES:
        inputs = [bindings.binding_row(conn, ref["id"]) for ref in refs if ref["kind"] == "binding"]
        if inputs and all(binding["source_kind"] == "dataset" for binding in inputs):
            facts["aggregation"] = figures.for_result(conn, name, args, result, inputs)
        else:
            facts.pop("items", None)
    if name == "federation.search":
        refs.extend(
            {"kind": "group", "tenant": r["tenant_id"], "id": r["id"], "version": r["version"]}
            for r in result.get("items", [])
            if all(r.get(k) for k in ("tenant_id", "id", "version"))
        )
    receipt = result.get("receipt") or {}
    spec = {"capability": name, "arguments": args, "summary": facts, "effect": step["type"]}
    if name == "semantic.search":
        spec["search_sources_recorded"] = True
    conn.execute(
        "INSERT INTO ag_receipts(id,run_id,kind,spec_enc,sources,row_count,"
        "scanned_rows,truncated,result_hash,as_of,created_at) "
        "VALUES(?,?,?,?,?,?,?,?,?,?,?)",
        (
            ident,
            rid,
            "tool",
            crypto.seal(person.tenant_id, ident, "receipt", spec),
            store.dump(refs),
            receipt.get("matched_rows", result.get("total")),
            receipt.get("scanned_rows"),
            bool(receipt.get("truncated")),
            fingerprint(result),
            stamp,
            stamp,
        ),
    )
    return ident


def inspect(conn: db.Connection, person: Principal, assistant: str, row: dict, scenario_id: str | None = None) -> dict:
    spec = crypto.unseal(person.tenant_id, row["id"], "receipt", row["spec_enc"])
    gateway.contract(person, assistant, spec["capability"], spec["arguments"], scenario_id)
    if spec["capability"] in {"federation.query", "object.traverse"}:
        live = gateway.execute(
            person, assistant, spec["capability"], spec["arguments"], run=row["run_id"], scenario_id=scenario_id
        )
        if fingerprint(live) != row["result_hash"]:
            raise ApiError("DATA_CHANGED")
    scene_id = spec["arguments"].get("scenario_id")
    if scene_id and spec["capability"].startswith("scenario."):
        from backend.domains.scenarios import scoped

        _, membership = scoped(conn, person, scene_id)
        if not membership.membership:
            raise ApiError("NOT_FOUND")
    if spec["capability"].startswith("analysis.") and spec["summary"].get("handle"):
        from backend.assistant import analysis

        analysis.read_handle(conn, person, spec["arguments"]["conversation_id"], spec["summary"]["handle"])
    refs = store.unpack(row["sources"])
    checked_bindings = []
    summary = spec["summary"]
    if spec["capability"] == "semantic.search" and not spec.get("search_sources_recorded"):
        # Older receipts used the chunk identifier as though it were an entity. Reconstruct
        # their missing parent and anchor only from a currently authorized identical result.
        known = {ref["id"] for ref in refs if ref["kind"] == "entity"}
        if any(item.get("id") not in known for item in summary.get("items", [])):
            live = gateway.execute(
                person, assistant, spec["capability"], spec["arguments"], run=row["run_id"], scenario_id=scenario_id
            )
            if fingerprint(live) != row["result_hash"]:
                raise ApiError("DATA_CHANGED")
            refs = sources(conn, person, assistant, spec["arguments"], live)
            refs.extend(retrieval.anchors(conn, live, refs))
    excerpts = []
    with visibility.assistant_publication(assistant == "analyst"):
        scope = visibility.scope_for(conn)
        if spec["capability"] in {"binding.save_draft", "binding.validate", "binding.submit"}:
            ident = spec["arguments"].get("binding_id") or spec["summary"].get("id")
            current = bindings.binding_row(conn, ident)
            bindings.verify(conn, scope, current, published=False)
            summary["object_type_id"] = current["object_type_id"]
        for ref in refs:
            if ref["kind"] == "group":
                from backend import federation

                live = federation.entity_detail(ref["tenant"], ref["id"])["entity"]
                if live["version"] != ref["version"] or live["status"] != "published":
                    raise ApiError("DATA_CHANGED")
            elif ref["kind"] == "edition":
                basis = ref["basis"]
                entity, current_basis = editions.select(scope, basis["requested_id"], basis["as_of"])
                if current_basis != basis:
                    raise ApiError("DATA_CHANGED")
                ref.update(
                    title=entity["title"],
                    href="/ontology/elements/"
                    + quote(basis["requested_id"], safe="")
                    + "?"
                    + urlencode({"as_of": basis["as_of"]}),
                )
                summary["edition"] = basis
            elif ref["kind"] == "binding":
                current = bindings.binding_row(conn, ref["id"])
                bindings.verify(conn, scope, current)
                if current["version"] != ref["version"] or current["source_version"] != ref["source_version"]:
                    raise ApiError("DATA_CHANGED")
                checked_bindings.append(current)
            else:
                item = visibility.visible_entity(conn, ref["id"], scope=scope)
                if item["version"] != ref["version"]:
                    raise ApiError("DATA_CHANGED")
                ref["title"] = item["title"]
                if ref["kind"] in {"passage", "citation"}:
                    passage = retrieval.excerpt(conn, scope, ref)
                    excerpts.append(passage)
                    ref["href"] = passage["href"]
                elif spec["capability"] == "semantic.search":
                    ref["href"] = element_href(ref["id"], item["kind"])
    if spec["capability"] == "semantic.search":
        by_source = {ref["id"]: ref["href"] for ref in refs if ref["kind"] == "entity"}
        by_chunk = {ref["chunk_id"]: ref["href"] for ref in refs if ref["kind"] == "passage"}
        for hit in summary.get("items", []):
            hit["href"] = by_chunk.get(hit.get("id")) or by_source.get(hit.get("id"))
    if excerpts or spec["capability"] == "semantic.search":
        summary["excerpts"] = excerpts
    if spec["capability"] == "semantic.describe" and summary.get("edition"):
        live = gateway.execute(
            person, assistant, spec["capability"], spec["arguments"], run=row["run_id"], scenario_id=scenario_id
        )
        if fingerprint(live) != row["result_hash"]:
            raise ApiError("DATA_CHANGED")
        summary["definition"] = live["card"]["one_liner"]
    if spec["capability"] in figures.CAPABILITIES and "aggregation" not in spec["summary"]:
        # Existing receipts and external sources resolve their measures only in memory
        # after current grants and the original result checksum have both been verified.
        live = gateway.execute(
            person, assistant, spec["capability"], spec["arguments"], run=row["run_id"], scenario_id=scenario_id
        )
        if not matches_fingerprint(spec["capability"], live, row["result_hash"], refs):
            raise ApiError("DATA_CHANGED")
        spec["summary"]["aggregation"] = figures.for_result(
            conn, spec["capability"], spec["arguments"], live, checked_bindings
        )
    return store.selected(row, ("id", "row_count", "scanned_rows", "as_of", "result_hash")) | {
        "capability": spec["capability"],
        "summary": spec["summary"],
        "sources": refs,
        "truncated": bool(row["truncated"]),
    }


def manifest(
    conn: db.Connection, person: Principal, assistant: str, rid: str, scenario_id: str | None = None
) -> list[dict]:
    values = []
    for row in conn.execute("SELECT * FROM ag_receipts WHERE run_id=? ORDER BY created_at,id", (rid,)):
        try:
            values.append(inspect(conn, person, assistant, row, scenario_id))
        except (ApiError, HTTPException):
            values.append({"id": row["id"], "status": "unavailable"})
    return values


def requery(person: Principal, cid: str, ident: str) -> dict:
    from contextlib import closing

    with closing(db.connect()) as conn:
        conv = store.owned(conn, person, cid)
        row = conn.execute(
            "SELECT q.* FROM ag_receipts q JOIN ag_runs r ON r.id=q.run_id WHERE q.id=? AND r.conversation_id=?",
            (ident, cid),
        ).fetchone()
        if not row:
            raise ApiError("NOT_FOUND")
        spec = crypto.unseal(person.tenant_id, ident, "receipt", row["spec_enc"])
        item, args = gateway.contract(
            person, conv["assistant"], spec["capability"], spec["arguments"], conv["scenario_id"]
        )
        if item.confirm != "L0" or item.id == "object.requery":
            raise ApiError("PAGE_ONLY_ACTION")
        result = gateway.execute(
            person, conv["assistant"], item.id, args, run=row["run_id"], scenario_id=conv["scenario_id"]
        )
        summary = gateway.describe_result(item.id, result)
        locations = row_locations(item.id, result)
        if locations:
            summary["row_locations"] = locations
        if item.id in figures.CAPABILITIES:
            inputs = [bindings.binding_row(conn, ref["id"]) for ref in result["receipt"]["bindings"]]
            summary["aggregation"] = figures.for_result(conn, item.id, args, result, inputs)
        return {
            "receipt_id": ident,
            "as_of": db.now(),
            "summary": summary,
            "changed": not matches_fingerprint(item.id, result, row["result_hash"], store.unpack(row["sources"])),
        }
