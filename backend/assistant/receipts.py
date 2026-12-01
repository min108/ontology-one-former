"""Verifiable references. Old conversation results are projected through today's grants."""

from fastapi import HTTPException

from backend import db
from backend.assistant import crypto, gateway, store
from backend.core.errors import ApiError
from backend.kernel import bindings
from backend.security import visibility
from backend.security.context import Principal


def sources(conn: db.Connection, person: Principal, assistant: str, args: dict, result: dict) -> list[dict]:
    used = []
    lookup = {
        args[k]
        for k in ("entity_id", "material_id", "dataset_id", "object_type", "rule_id", "metric_id", "skill_id")
        if args.get(k)
    }
    for row in (result.get("items") or [])[:8]:
        if isinstance(row, dict) and isinstance(row.get("id"), str):
            lookup.add(row["id"])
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


def matches_fingerprint(capability: str, result: dict, saved: str) -> bool:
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
    if name == "federation.search":
        refs.extend(
            {"kind": "group", "tenant": r["tenant_id"], "id": r["id"], "version": r["version"]}
            for r in result.get("items", [])
            if all(r.get(k) for k in ("tenant_id", "id", "version"))
        )
    receipt = result.get("receipt") or {}
    spec = {"capability": name, "arguments": args, "summary": facts, "effect": step["type"]}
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
    if spec["capability"] == "federation.query":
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
    with visibility.assistant_publication(assistant == "analyst"):
        scope = visibility.scope_for(conn)
        for ref in refs:
            if ref["kind"] == "group":
                from backend import federation

                live = federation.entity_detail(ref["tenant"], ref["id"])["entity"]
                if live["version"] != ref["version"] or live["status"] != "published":
                    raise ApiError("DATA_CHANGED")
            elif ref["kind"] == "binding":
                current = bindings.binding_row(conn, ref["id"])
                bindings.verify(conn, scope, current)
                if current["version"] != ref["version"] or current["source_version"] != ref["source_version"]:
                    raise ApiError("DATA_CHANGED")
            else:
                item = visibility.visible_entity(conn, ref["id"], scope=scope)
                if item["version"] != ref["version"]:
                    raise ApiError("DATA_CHANGED")
                ref["title"] = item["title"]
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
        return {
            "receipt_id": ident,
            "as_of": db.now(),
            "summary": gateway.describe_result(item.id, result),
            "changed": not matches_fingerprint(item.id, result, row["result_hash"]),
        }
