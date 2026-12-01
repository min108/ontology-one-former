"""Replay authorized sources into ephemeral tables. Only the recipe and its digest are kept."""

from contextlib import closing
from contextvars import ContextVar
from hashlib import sha256

from backend import db
from backend.assistant import attachments, crypto, gateway, receipts, store
from backend.capabilities.context import CapabilityContext
from backend.core.errors import ApiError
from backend.domains import analysis_tables as tables
from backend.infra.runtime_services import require_analysis
from backend.security import visibility
from backend.security.context import Principal

FULL_TABLE: ContextVar[list[dict] | None] = ContextVar("full_analysis_table", default=None)
TABULAR = {"object.query", "object.aggregate", "object.traverse", "rule.evaluate", "metric.evaluate", "semantic.search"}
OUTCOMES = {"pass": "符合", "violate": "不符", "needs_review": "待核实", "not_applicable": "不适用"}
MAX_DEPTH = 6


def result_limit(limit: int, binding: str) -> int:
    if FULL_TABLE.get() is not None:
        return tables.MAX_ROWS + 1
    return min(limit, 20) if binding == "tool" else limit


def capture_result(result: dict) -> dict:
    # The authenticated capability still enforces its normal response size at the gateway.
    target = FULL_TABLE.get()
    if target is None:
        return result
    target.append(result)
    return {"receipt": result["receipt"]}


def owned(conn: db.Connection, person: Principal, cid: str) -> dict:
    conversation = store.owned(conn, person, cid)
    if conversation["assistant"] != "analyst":
        raise ApiError("PERMISSION_DENIED")
    return conversation


def receipt_row(conn: db.Connection, person: Principal, cid: str, ident: str) -> dict:
    owned(conn, person, cid)
    row = conn.execute(
        "SELECT q.* FROM ag_receipts q JOIN ag_runs r ON r.id=q.run_id "
        "WHERE q.id=? AND r.conversation_id=? AND r.status='completed'",
        (ident, cid),
    ).fetchone()
    if not row:
        raise ApiError("NOT_FOUND")
    return row


def receipt_source(conn: db.Connection, person: Principal, cid: str, ident: str) -> dict:
    row = receipt_row(conn, person, cid, ident)
    checked = receipts.inspect(conn, person, "analyst", row)
    spec = crypto.unseal(person.tenant_id, ident, "receipt", row["spec_enc"])
    if spec["capability"] not in TABULAR:
        raise ApiError("VALIDATION_FAILED", "请选择含业务数据的查询或规则回执。")
    return {
        "type": "query",
        "capability": spec["capability"],
        "arguments": spec["arguments"],
        "receipt_id": ident,
        "as_of": row["as_of"],
        "result_hash": row["result_hash"],
        "sources": checked["sources"],
    }


def flatten(value: dict, name: str) -> dict:
    if "left_ref" in value and "right_ref" in value:
        result = {"相隔天数": value["days_apart"]}
        for side, label in (("left_ref", "第一条"), ("right_ref", "第二条")):
            ref = value[side]
            result.update({label + " · " + k: tables.scalar(v) for k, v in ref["key"].items()})
            if source := (ref.get("row_ref") or {}).get("source_row"):
                result[label + " · 原行"] = source
        return result
    if isinstance(value.get("values"), dict):
        return {k: tables.scalar(v) for k, v in value["values"].items() if not isinstance(v, (list, dict))}
    if name == "rule.evaluate":
        result = {"核对结论": OUTCOMES.get(value.get("outcome"), "待核实"), "核对说明": value.get("reason", "")}
        ref = value.get("object_ref") or {}
        return result | {k: tables.scalar(v) for k, v in (ref.get("key") or {}).items()}
    return {k: tables.scalar(v) for k, v in value.items() if not isinstance(v, (list, dict)) and k not in {"tenant_id"}}


def query_table(person: Principal, recipe: dict) -> dict:
    name = recipe["capability"]
    if name not in TABULAR:
        raise ApiError("PERMISSION_DENIED")

    def run() -> dict:
        return gateway.execute(person, "analyst", name, recipe["arguments"], run=recipe["receipt_id"])

    with visibility.assistant_publication(True):
        page = run()
        if not receipts.matches_fingerprint(name, page, recipe["result_hash"], recipe.get("sources")):
            raise ApiError("DATA_CHANGED")
        if name in {"object.query", "object.aggregate", "rule.evaluate", "metric.evaluate"}:
            captured = []
            token = FULL_TABLE.set(captured)
            try:
                run()
                values = captured[0]
                if values.get("edition") != page.get("edition"):
                    raise ApiError("DATA_CHANGED")
            finally:
                FULL_TABLE.reset(token)
        else:
            values = page
    rows = [flatten(r, name) for r in values.get("items", []) if isinstance(r, dict)]
    columns = list(dict.fromkeys(k for row in rows for k in row))
    return tables.grid(
        columns,
        [{k: r.get(k) for k in columns} for r in rows],
        bool(values.get("truncated") or values.get("receipt", {}).get("truncated")),
    )


def materialize(conn: db.Connection, person: Principal, cid: str, recipe: dict, depth: int = 0) -> dict:
    if depth > MAX_DEPTH:
        raise ApiError("VALIDATION_FAILED", "连续计算步骤已达上限，请从来源重新开始。")
    if recipe["type"] == "query":
        return query_table(person, recipe)
    if recipe["type"] == "attachment":
        file, raw = attachments.read(conn, person, cid, recipe["id"])
        if file["sha256"] != recipe["sha256"]:
            raise ApiError("DATA_CHANGED")
        return tables.table_file(file["filename"], raw, recipe["sheet"])[0]
    inputs = [materialize(conn, person, cid, r, depth + 1) for r in recipe["inputs"]]
    return tables.compute(
        inputs[0], tables.Operation.model_validate(recipe["operation"]), inputs[1] if len(inputs) == 2 else None
    )


def leaves(recipe: dict) -> list[dict]:
    if recipe["type"] != "compute":
        return [recipe]
    values = [s for origin in recipe["inputs"] for s in leaves(origin)]
    return list({store.derived(r): r for r in values}.values())


def provenance(recipe: dict) -> list[dict]:
    return [
        {
            "kind": r["type"],
            "id": r.get("id") or r["receipt_id"],
            "label": r["filename"] + " · " + r["sheet"]
            if r["type"] == "attachment"
            else gateway.registry.entries[r["capability"]].title,
            "sources": r.get("sources", []),
            "as_of": r["as_of"],
        }
        for r in leaves(recipe)
    ]


def digest(table: dict) -> str:
    return sha256(store.dump(table).encode()).hexdigest()


def describe(ident: str, recipe: dict, table: dict) -> dict:
    from backend.domains.analysis_comparisons import formula_fields

    return {
        "formula_fields": formula_fields(table["columns"]),
        "handle": ident,
        "columns": table["columns"],
        "row_count": len(table["rows"]),
        "preview": table["rows"][:20],
        "truncated": table["truncated"],
        "sources": provenance(recipe),
        "result_hash": digest(table),
    }


def register(conn: db.Connection, person: Principal, cid: str, recipe: dict, table: dict) -> dict:
    hashed = digest(table)
    ident = "RES-" + store.derived(person.tenant_id, person.user_id, cid, recipe, hashed)[:40]
    if len(store.dump(recipe)) > 32000 or len(leaves(recipe)) > 12:
        raise ApiError("VALIDATION_FAILED", "分析所引用的来源或步骤过多。")
    # The source is read-only. As with query receipts, the private descriptor contains no row values.
    with db.business_readonly(False), closing(db.connect()) as log, log:
        owned(log, person, cid)
        log.execute(
            "INSERT INTO ag_analysis_handles(id,conversation_id,owner_user_id,recipe_enc,result_hash,created_at) "
            "VALUES(?,?,?,?,?,?) ON DUPLICATE KEY UPDATE id=id",
            (ident, cid, person.user_id, crypto.seal(person.tenant_id, ident, "analysis", recipe), hashed, db.now()),
        )
    return describe(ident, recipe, table)


def read_handle(conn: db.Connection, person: Principal, cid: str, ident: str) -> tuple[dict, dict]:
    owned(conn, person, cid)
    row = conn.execute(
        "SELECT * FROM ag_analysis_handles WHERE id=? AND conversation_id=? AND owner_user_id=?",
        (ident, cid, person.user_id),
    ).fetchone()
    if not row:
        raise ApiError("NOT_FOUND")
    recipe = crypto.unseal(person.tenant_id, ident, "analysis", row["recipe_enc"])
    from backend.domains.artifacts.workshop import references

    references(conn, person, recipe)
    table = materialize(conn, person, cid, recipe)
    if digest(table) != row["result_hash"]:
        raise ApiError("DATA_CHANGED")
    return recipe, table


def initial(ctx: CapabilityContext, cid: str, receipt: str | None, attachment: str | None, sheet: str) -> dict:
    with closing(ctx.connection_factory()) as conn:
        owned(conn, ctx.principal, cid)
        if attachment:
            record, raw = attachments.read(conn, ctx.principal, cid, attachment)
            table, chosen, sheets = tables.table_file(record["filename"], raw, sheet)
            recipe = {
                "type": "attachment",
                "id": attachment,
                "filename": record["filename"],
                "sha256": record["sha256"],
                "as_of": record["created_at"],
                "sheet": chosen,
            }
        else:
            recipe = receipt_source(conn, ctx.principal, cid, receipt)
            table = materialize(conn, ctx.principal, cid, recipe)
            sheets = []
        return register(conn, ctx.principal, cid, recipe, table) | {"sheets": sheets}


def calculate(ctx: CapabilityContext, cid: str, ident: str, operation: tables.Operation, second: str | None) -> dict:
    require_analysis()
    with closing(ctx.connection_factory()) as conn:
        first, left = read_handle(conn, ctx.principal, cid, ident)
        origins = [first]
        right = None
        if second:
            other, right = read_handle(conn, ctx.principal, cid, second)
            origins.append(other)
        if operation.op == "derive" and not operation.as_of:
            from backend.kernel.oxl import as_of_date

            operation = operation.model_copy(update={"as_of": as_of_date().isoformat()})
        value = tables.compute(left, operation, right)
        recipe = {"type": "compute", "operation": operation.model_dump(mode="json"), "inputs": origins}

        def depth(plan: dict) -> int:
            return 0 if plan["type"] != "compute" else 1 + max(depth(p) for p in plan["inputs"])

        if depth(recipe) > MAX_DEPTH:
            raise ApiError("VALIDATION_FAILED", "连续计算步骤已达上限，请从来源重新开始。")
        return register(conn, ctx.principal, cid, recipe, value)
