"""Material and ledger desks reuse the original files, immutable readings and existing row/mapping stores."""

import hashlib
import uuid
from contextlib import closing
from contextvars import ContextVar
from typing import Literal

from fastapi import UploadFile
from pydantic import Field

from backend import datasets, db, field_matching
from backend.capabilities.context import CapabilityContext, TenantTarget
from backend.capabilities.object_models import InstanceResult
from backend.capabilities.objects import mutation
from backend.capabilities.read import EmptyInput, read_capability
from backend.capabilities.registry import capability
from backend.core.errors import ApiError, StrictModel
from backend.domains import material_submissions
from backend.kernel import bindings, material_source
from backend.security import visibility


class SourceList(StrictModel):
    kind: Literal["material", "dataset"] = "material"
    q: str = Field(default="", max_length=150)
    status: str = Field(default="", max_length=32)
    offset: int = Field(default=0, ge=0, le=100000)


class SourceId(StrictModel):
    entity_id: str = Field(min_length=1, max_length=191)


class Reading(SourceId):
    offset: int = Field(default=0, ge=0, le=10000000)
    version: str | None = Field(default=None, max_length=191)


class Sheet(SourceId):
    sheet: str = Field(default="", max_length=255)


class Rows(Sheet):
    offset: int = Field(default=0, ge=0, le=1000000)
    limit: int = Field(default=25, ge=1, le=100)


class LedgerAction(Sheet):
    version: int = Field(ge=1)


class Grain(LedgerAction):
    grain: str = Field(min_length=1, max_length=250)


class Match(LedgerAction):
    columns: list[str] = Field(default_factory=list, max_length=30)


class Column(Sheet):
    column: str = Field(min_length=1, max_length=255)
    q: str = Field(default="", max_length=120)


class ColumnSave(LedgerAction):
    column: str = Field(min_length=1, max_length=255)
    standard_id: str | None = Field(default=None, max_length=191)
    state: Literal["confirmed", "pending", "excluded"]
    transform: Literal["identity", "trim", "scale10000", "scale0.0001"] = "identity"
    reason: str = Field(min_length=1, max_length=500)


class BookPublish(LedgerAction):
    acknowledge_unconfirmed: bool = False


def lookup(conn: db.Connection, ident: str, kind: str) -> dict:
    entity = visibility.visible_entity(conn, ident, scope=visibility.scope_for(conn))
    if entity["kind"] != kind:
        raise ApiError("NOT_FOUND")
    return entity


@read_capability("source.list", "查看素材与台账", SourceList, InstanceResult, assistants=["builder"])
def sources(ctx: CapabilityContext, body: SourceList) -> InstanceResult:
    TenantTarget.require_local(ctx.principal, None)
    with closing(ctx.connection_factory()) as conn:
        where, params = visibility.scope_for(conn).predicate("e")
        test = " FROM entities e WHERE " + where + " AND e.kind=? AND (LOCATE(?,e.title)>0 OR LOCATE(?,e.summary)>0)"
        args = [*params, body.kind, body.q, body.q]
        if body.status:
            test += " AND e.status=?"
            args.append(body.status)
        count = conn.execute("SELECT COUNT(*)" + test, args).fetchone()[0]
        rows = [
            dict(r)
            for r in conn.execute(
                "SELECT e.id,e.kind,e.title,e.summary,e.status,e.version,e.updated_at"
                + test
                + " ORDER BY e.updated_at DESC,e.id LIMIT 40 OFFSET ?",
                [*args, body.offset],
            )
        ]
        return InstanceResult(data={"items": rows, "total": count})


@read_capability("source.get", "查看素材的处理记录", SourceId, InstanceResult, assistants=["builder"])
def source(ctx: CapabilityContext, body: SourceId) -> InstanceResult:
    TenantTarget.require_local(ctx.principal, None)
    with closing(ctx.connection_factory()) as conn:
        e = lookup(conn, body.entity_id, "material")
        runs = [
            dict(r)
            for r in conn.execute(
                "SELECT id,status,stage_message,changeset_id,created_at FROM recipe_runs "
                "WHERE JSON_UNQUOTE(JSON_EXTRACT(input,'$.material_id'))=? AND "
                "(created_by=? OR (input->>'$.provider_submission'='true' AND ?=1)) ORDER BY created_at DESC LIMIT 20",
                (e["id"], ctx.principal.user_id, int("build.edit" in ctx.permissions)),
            )
        ]
        return InstanceResult(data={**{k: e[k] for k in ("id", "title", "summary", "status", "version")}, "runs": runs})


@read_capability("source.read_text", "读取素材原文", Reading, InstanceResult, assistants=["builder"])
def read_text(ctx: CapabilityContext, body: Reading) -> InstanceResult:
    with closing(ctx.connection_factory()) as conn:
        return InstanceResult(
            data=material_source.read_page(
                conn, visibility.scope_for(conn), body.entity_id, offset=body.offset, source_version=body.version
            )
        )


def book(conn: db.Connection, body: Sheet, *, version: int | None = None) -> tuple[dict, list, dict, dict]:
    lookup(conn, body.entity_id, "dataset")
    entity = datasets.get_entity(conn, body.entity_id, lock=version is not None)
    if version is not None and version != entity["version"]:
        raise ApiError("VERSION_CONFLICT")
    sheets = datasets.sheets_for(conn, entity["id"])
    pick = next((s for s in sheets if s["name"] == body.sheet), None) if body.sheet else next(iter(sheets), None)
    if not pick:
        raise ApiError("NOT_FOUND", "未找到这张原始工作表。")
    mappings = datasets._visible_mappings(conn, datasets.mappings_for(conn, entity["id"]))
    fields = datasets.mapping_for_sheet(mappings, pick["name"])
    return entity, sheets, pick, fields


def state(column: dict) -> str:
    if column.get("mapping_restricted"):
        return "restricted"
    if column["status"] == "confirmed":
        return "confirmed"
    if column.get("payload", {}).get("r6_excluded"):
        return "excluded"
    return "pending"


@read_capability(
    "dataset.profile",
    "查看台账字段、粒度与三态网格",
    Sheet,
    InstanceResult,
    permissions=["draft.read"],
    assistants=["builder"],
)
def profile(ctx: CapabilityContext, body: Sheet) -> InstanceResult:
    TenantTarget.require_local(ctx.principal, None)
    with closing(ctx.connection_factory()) as conn:
        e, sheets, pick, fields = book(conn, body)
        live = visibility.visible_entities(
            conn,
            {c["standard_id"] for c in fields.values() if c.get("standard_id")},
            scope=visibility.scope_for(conn, published_only=True),
        )
        columns = [
            {
                "name": name,
                "column": v["column_name"],
                "state": state(v),
                "transform": v["transform"],
                "standard_id": v["standard_id"] if v.get("standard_id") in live else None,
                "standard_title": live.get(v.get("standard_id"), {}).get("title"),
                "reason": v.get("payload", {}).get("reason", ""),
            }
            for name, v in fields.items()
        ]
        count = conn.execute(
            "SELECT COUNT(*) FROM dataset_row_sources WHERE dataset_id=? AND sheet_name=?", (e["id"], pick["name"])
        ).fetchone()[0]
        latest = conn.execute(
            "SELECT id,status,stage_message,state FROM recipe_runs WHERE recipe='B' AND input->>'$.dataset_id'=? "
            "AND input->>'$.sheet'=? AND input->>'$.dataset_version'=? ORDER BY created_at DESC LIMIT 1",
            (e["id"], pick["name"], str(e["version"])),
        ).fetchone()
        proposals = bindings.decode(latest["state"]).get("columns", []) if latest else []
        restricted = {v["column_name"] for v in fields.values() if v.get("mapping_restricted")}
        proposals = [p for p in proposals if p["column"] not in restricted]
        permitted = visibility.visible_entities(
            conn,
            {s["id"] for p in proposals for s in p.get("candidates", [])},
            scope=visibility.scope_for(conn, published_only=True),
        )
        for p in proposals:
            p["candidates"] = [s for s in p["candidates"] if s["id"] in permitted]
        return InstanceResult(
            data={
                "id": e["id"],
                "title": e["title"],
                "status": e["status"],
                "version": e["version"],
                "sheet": pick["name"],
                "sheets": [s["name"] for s in sheets],
                "rows": count,
                "grain": pick.get("grain", ""),
                "grain_confirmed": bool(pick.get("grain_confirmed")),
                "columns": columns,
                "suggestions": proposals,
            }
        )


@read_capability(
    "dataset.rows", "读取台账原行", Rows, InstanceResult, permissions=["draft.read"], assistants=["builder"]
)
def raw_rows(ctx: CapabilityContext, body: Rows) -> InstanceResult:
    with closing(ctx.connection_factory()) as conn:
        e, _, sheet, _ = book(conn, body)
        items = [
            {"row": r["source_row"], "values": bindings.decode(r["values_json"])}
            for r in conn.execute(
                "SELECT s.source_row,r.values_json FROM dataset_row_sources s JOIN "
                "dataset_rows r ON r.dataset_id=s.dataset_id AND r.row_no=s.row_no "
                "WHERE s.dataset_id=? AND s.sheet_name=? ORDER BY r.row_no LIMIT ? OFFSET ?",
                (e["id"], sheet["name"], body.limit, body.offset),
            )
        ]
        return InstanceResult(data={"items": items, "sheet": sheet["name"]})


def standards(conn: db.Connection) -> list[dict]:
    scope = visibility.scope_for(conn, published_only=True)
    pred, params = scope.predicate("e")
    return [
        db.entity_json(r)
        for r in conn.execute("SELECT e.* FROM entities e WHERE e.kind='data' AND " + pred + " ORDER BY e.id", params)
    ]


def rank(options: list[dict], mapping: dict, sheet: dict, entity: dict, query: str = "") -> list[dict]:
    ranked = field_matching.rank_candidates(options, mapping, sheet, entity, query=query, limit=12)
    return [
        {
            "id": s["id"],
            "title": s["title"],
            "version": s["version"],
            "reasons": s["retrieval"]["reasons"],
            "warnings": s["retrieval"]["warnings"],
        }
        for s in ranked["items"]
        if not s["retrieval"]["conflicts"]
    ]


@read_capability(
    "dataset.field_candidates", "查找可采用的标准数据项", Column, InstanceResult, permissions=["draft.read"]
)
def candidates(ctx: CapabilityContext, body: Column) -> InstanceResult:
    with closing(ctx.connection_factory()) as conn:
        e, _, s, fields = book(conn, body)
        mapped = fields.get(body.column) or next((v for v in fields.values() if v["column_name"] == body.column), None)
        if not mapped:
            raise ApiError("NOT_FOUND")
        return InstanceResult(
            data={"items": rank(standards(conn), mapped, datasets._sheet_context(conn, e["id"], s), e, body.q)}
        )


@mutation("dataset.match_columns", "用配方 B 整理待确认字段", Match)
def match(ctx: CapabilityContext, body: Match) -> InstanceResult:
    conn = ctx.require_transaction()
    e, _, s, fields = book(conn, body, version=body.version)
    names = body.columns or [v["column_name"] for v in fields.values() if state(v) == "pending"][:30]
    if len(set(names)) != len(names) or set(names) - {v["column_name"] for v in fields.values()}:
        raise ApiError("VALIDATION_FAILED", "请从本工作表选择未重复的字段。")
    opts = standards(conn)
    sheet = datasets._sheet_context(conn, e["id"], s)
    proposals = [
        {"column": v["column_name"], "candidates": rank(opts, v, sheet, e)}
        for v in fields.values()
        if (v["column_name"] in names or datasets.mapping_source(v) in names) and state(v) == "pending"
    ]
    ident = "RCP-" + uuid.uuid4().hex[:24]
    stamp = db.now()
    conn.execute(
        "INSERT INTO recipe_runs(id,recipe,title,status,stage,stage_message,"
        "input,state,used_model,created_by,created_at,finished_at) "
        "VALUES(?,'B',?,'completed','complete',?,?,?,0,?,?,?)",
        (
            ident,
            e["title"] + "字段对应",
            "已按字段含义、单位与粒度整理建议，等待经办人确认。",
            bindings.encode({"dataset_id": e["id"], "sheet": s["name"], "dataset_version": body.version}),
            bindings.encode({"columns": proposals, "method": "local_semantic_matching"}),
            ctx.principal.user_id,
            stamp,
            stamp,
        ),
    )
    return InstanceResult(data={"id": ident, "columns": proposals, "used_model": False})


@mutation("dataset.confirm_grain", "核对工作表的一行含义", Grain)
def grain(ctx: CapabilityContext, body: Grain) -> InstanceResult:
    conn = ctx.require_transaction()
    e, _, s, _ = book(conn, body, version=body.version)
    return InstanceResult(
        data=datasets.set_grain_in(conn, e["id"], s["name"], datasets.GrainBody(grain=body.grain, confirmed=True))
    )


@mutation("dataset.confirm_column", "保存字段对应与核对说明", ColumnSave)
def save_column(ctx: CapabilityContext, body: ColumnSave) -> InstanceResult:
    conn = ctx.require_transaction()
    e, _, _sheet, fields = book(conn, body, version=body.version)
    col = fields.get(body.column) or next((v for v in fields.values() if v["column_name"] == body.column), None)
    if not col:
        raise ApiError("NOT_FOUND")
    if body.state == "confirmed":
        if not body.standard_id:
            raise ApiError("VALIDATION_FAILED", "请先选择对应的标准数据项。")
        lookup(conn, body.standard_id, "data")
    mapping = datasets.MappingItem(
        column_name=col["column_name"],
        standard_id=body.standard_id if body.state == "confirmed" else None,
        transform=body.transform,
        status="confirmed" if body.state == "confirmed" else "unmapped",
        payload={"reason": body.reason, "r6_excluded": body.state == "excluded"},
    )
    return InstanceResult(
        data=datasets.save_mappings_in(
            conn, e["id"], datasets.MappingsBody(mappings=[mapping], expected_version=body.version, reason=body.reason)
        )
    )


@mutation("dataset.publish", "发布已核对的台账", BookPublish, "build.submit", confirm="L2")
def publish(ctx: CapabilityContext, body: BookPublish) -> InstanceResult:
    conn = ctx.require_transaction()
    e, _, _, _ = book(conn, body, version=body.version)
    return InstanceResult(
        data=datasets.publish_dataset_in(
            conn, e["id"], datasets.PublishBody(acknowledge_unconfirmed=body.acknowledge_unconfirmed)
        )
    )


@read_capability("workflow.next_actions", "查看本人的下一步办理事项", EmptyInput, InstanceResult)
def next_actions(ctx: CapabilityContext, _body: EmptyInput) -> InstanceResult:
    TenantTarget.require_local(ctx.principal, None)
    if ctx.principal.readonly or not TenantTarget.is_local_view(ctx.principal):
        return InstanceResult(data={"items": [], "submissions": []})
    with closing(ctx.connection_factory()) as conn:
        runs = conn.execute(
            "SELECT id,recipe,title,status,changeset_id,input FROM recipe_runs "
            "WHERE created_by=? ORDER BY created_at DESC LIMIT 12",
            (ctx.principal.user_id,),
        )
        scope = visibility.scope_for(conn)
        result = material_submissions.inbox(conn, ctx, scope)
        for r in runs:
            source = bindings.decode(r["input"])
            if source.get("provider_submission") or "draft.read" not in ctx.permissions:
                continue
            origin = source.get("material_id") or source.get("dataset_id")
            if not origin or origin not in visibility.visible_entities(conn, [origin], scope=scope):
                continue
            path = (
                "/build/ledgers/" + origin
                if r["recipe"] == "B"
                else "/build/changesets/" + r["changeset_id"]
                if r["changeset_id"]
                else "/build/intake?run=" + r["id"]
            )
            result.append({"title": r["title"], "status": r["status"], "href": path})
        for r in conn.execute(
            "SELECT s.id,s.title,s.lifecycle,m.role FROM scn_scenarios s JOIN scn_members "
            "m ON m.scenario_id=s.id AND m.status='active' "
            "WHERE m.user_id=? ORDER BY s.updated_at DESC LIMIT 5",
            (ctx.principal.user_id,),
        ):
            guided = ctx.principal.role == "analyst" and r["role"] in {"owner", "builder"}
            path = "/build/scenarios/" + r["id"] + ("/guide" if guided else "")
            result.append({"title": r["title"], "status": r["lifecycle"], "href": path})
        return InstanceResult(data={"items": result, "submissions": material_submissions.receipts(conn, ctx, scope)})


class Upload(StrictModel):
    kind: Literal["material", "dataset"]
    token: str = Field(min_length=1, max_length=80)
    header_start: int | None = Field(default=None, ge=1, le=100)
    header_rows: int | None = Field(default=None, ge=1, le=10)
    domain: str = Field(default="综合管理", max_length=100)


incoming_upload: ContextVar[UploadFile | None] = ContextVar("construction_multipart_upload", default=None)


@capability(
    id="source.upload",
    version="1.0",
    title="接入业务原件",
    summary="保留原件并登记本机构的材料或台账。",
    domain="source",
    intent="build",
    effect="write_draft",
    confirm="L1",
    permissions=["source.submit"],
    assistants=[],
    mcp=False,
    input=Upload,
    output=InstanceResult,
    preconditions=[],
    idempotent=False,
    audit="metadata",
    limits={"timeout_s": 120, "max_result_bytes": 65536},
)
def upload(ctx: CapabilityContext, body: Upload) -> InstanceResult:
    import asyncio

    from backend import materials
    from backend.domains import build

    TenantTarget.require_local_write(ctx.principal)
    file = incoming_upload.get()
    if file is None:
        raise ApiError("VALIDATION_FAILED", "请从素材接入页选择原始文件。")
    org = ctx.principal.tenant_id
    if body.kind == "dataset":
        result = datasets.upload_dataset(
            file, org, "", "", body.header_start, body.header_rows, body.token, "original", "", "", ""
        )
        e = result["entity"]
    else:
        # The provider confirms a file, never an existing draft id. A retry shares
        # the uploader's original and queue transaction, including after reconnect.
        provider = "build.edit" not in ctx.permissions
        token = (
            hashlib.sha256((ctx.principal.user_id + ":" + body.token).encode()).hexdigest() if provider else body.token
        )
        with closing(ctx.connection_factory()) as conn, conn:
            build.ensure_org_root(conn)

        def handoff(conn: db.Connection, material_id: str) -> None:
            if not conn.execute(
                "SELECT 1 FROM activities WHERE entity_id=? AND action='上传材料' AND actor=? LIMIT 1",
                (material_id, ctx.principal.user_id),
            ).fetchone():
                raise ApiError("NOT_FOUND")
            build.queue_material(conn, material_id, idempotency_key=token, provider_submission=True)

        saved = asyncio.run(
            materials.receive_material(
                file, org, body.domain, "", "", "", token, on_received=handoff if provider else None
            )
        )
        e = saved["entity"]
    return InstanceResult(data={"id": e["id"], "title": e.get("title", file.filename or ""), "kind": body.kind})


class RunId(StrictModel):
    run_id: str = Field(min_length=1, max_length=64)


@mutation("recipe.cancel", "取消未完成的整理", RunId, confirm="L2")
def cancel_recipe(ctx: CapabilityContext, body: RunId) -> InstanceResult:
    from backend.domains import recipe_control

    return InstanceResult(data=recipe_control.change(ctx, body.run_id, resume=False))


@mutation("recipe.resume", "从已保存的进度继续整理", RunId)
def resume_recipe(ctx: CapabilityContext, body: RunId) -> InstanceResult:
    from backend.domains import recipe_control

    return InstanceResult(data=recipe_control.change(ctx, body.run_id, resume=True))


class ProposalState(StrictModel):
    changeset_id: str = Field(min_length=1, max_length=64)
    token: str = Field(pattern=r"^[a-f0-9]{64}$")
    action: Literal["abandon", "reopen"]


@mutation("changeset.set_state", "放弃或恢复建设方案", ProposalState, confirm="L2")
def changeset_state(ctx: CapabilityContext, body: ProposalState) -> InstanceResult:
    from backend.domains import build

    TenantTarget.require_local(ctx.principal, None)
    return InstanceResult(
        data=build.set_abandoned(ctx.require_transaction(), body.changeset_id, body.token, body.action == "abandon")
    )
