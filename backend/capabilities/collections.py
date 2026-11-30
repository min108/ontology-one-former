"""Knowledge shelves and their pinned editions, using the existing collection membership ledger."""

from collections.abc import Callable
from contextlib import closing
from typing import Literal

from pydantic import Field

from backend import asset_catalog, db
from backend.capabilities.context import CapabilityContext, TenantTarget
from backend.capabilities.read import read_capability, search_restrictions
from backend.capabilities.registry import capability
from backend.core.errors import ApiError, StrictModel
from backend.security import visibility


class CollectionQuery(StrictModel):
    view: Literal["topic", "project", "experience", "all"] = "topic"
    status: Literal["", "draft", "review", "approved", "published", "returned", "archived"] = ""
    q: str = Field(default="", max_length=250)
    page: int = Field(default=1, ge=1)
    page_size: int = Field(default=24, ge=1, le=60)


class CollectionGet(StrictModel):
    collection_id: str = Field(min_length=1, max_length=191)
    state: Literal["published", "working", "all"] = "published"
    article_id: str = Field(default="", max_length=191)
    page: int = Field(default=1, ge=1)
    page_size: int = Field(default=24, ge=1, le=60)


class CollectionCreate(StrictModel):
    title: str = Field(min_length=1, max_length=80)
    intro: str = Field(default="", max_length=5000)
    scope: Literal["topic", "project"] = "topic"
    project_id: str = Field(default="", max_length=191)


class CollectionMember(StrictModel):
    collection_id: str = Field(min_length=1, max_length=191)
    asset_id: str = Field(min_length=1, max_length=191)
    action: Literal["add", "remove"] = "add"
    reason: str = Field(min_length=1, max_length=500)


class ShelfEntry(StrictModel):
    id: str
    title: str
    summary: str
    status: str
    version: int


class ShelfList(StrictModel):
    items: list[ShelfEntry]
    total: int
    page: int
    page_size: int


class ShelfArticle(ShelfEntry):
    current_version: int
    reason: str


class Chapter(StrictModel):
    title: str
    content: str


class ShelfReading(ShelfArticle):
    content: str
    chapters: list[Chapter]


class ShelfProject(StrictModel):
    id: str
    title: str


class ShelfDetail(StrictModel):
    sharing: Literal["institution", "headquarters"] = "institution"
    source_projects: list[ShelfProject] = Field(default_factory=list)
    collection: ShelfEntry
    intro: str
    scope: Literal["topic", "project"]
    counts: dict[str, int]
    items: list[ShelfArticle]
    reading: ShelfReading | None = None
    total: int
    page: int
    page_size: int


class ShelfChange(StrictModel):
    collection_id: str
    unchanged: bool = False


def _entry(row: dict) -> dict:
    return {key: row[key] for key in ("id", "title", "status", "version")} | {"summary": row["summary"] or ""}


@read_capability("collection.list", "查阅知识专栏", CollectionQuery, ShelfList)
def list_shelves(ctx: CapabilityContext, body: CollectionQuery) -> ShelfList:
    TenantTarget.require_local(ctx.principal, None)
    with closing(ctx.connection_factory()) as conn:
        scope = visibility.scope_for(conn, **search_restrictions(ctx))
        where, args = scope.predicate()
        terms = [where]
        bound = list(args)
        if body.status:
            terms.append("e.status=?")
            bound.append(body.status)
        if body.view == "all":
            terms.append("e.kind='knowledge'")
        elif body.view == "experience":
            terms.append("e.kind='knowledge' AND COALESCE(e.payload->>'$.knowledge_form','experience')='experience'")
        else:
            terms.append(
                "e.kind='collection' AND e.payload->>'$.collection_type'='knowledge' "
                "AND e.payload->>'$.collection_scope'=?"
            )
            bound.append(body.view)
        if body.q.strip():
            terms.append("(LOCATE(?,e.title)>0 OR LOCATE(?,e.summary)>0 OR LOCATE(?,e.id)>0)")
            bound.extend([body.q.strip()] * 3)
        condition = " FROM entities e WHERE " + " AND ".join(terms)
        total = conn.execute("SELECT COUNT(*)" + condition, bound).fetchone()[0]
        rows = conn.execute(
            "SELECT e.id,e.title,e.summary,e.status,e.version" + condition + " ORDER BY e.title,e.id LIMIT ? OFFSET ?",
            (*bound, body.page_size, (body.page - 1) * body.page_size),
        )
        return ShelfList(items=[_entry(row) for row in rows], total=total, page=body.page, page_size=body.page_size)


@read_capability("collection.get", "阅读专栏收录版本", CollectionGet, ShelfDetail)
def get_shelf(ctx: CapabilityContext, body: CollectionGet) -> ShelfDetail:
    TenantTarget.require_local(ctx.principal, None)
    with closing(ctx.connection_factory()) as conn:
        scope = visibility.scope_for(conn, **search_restrictions(ctx))
        where, args = scope.predicate()
        row = conn.execute(
            f"SELECT e.* FROM entities e WHERE {where} AND e.id=? AND e.kind='collection' "
            "AND e.payload->>'$.collection_type'='knowledge'",
            (*args, body.collection_id),
        ).fetchone()
        if not row:
            raise ApiError("NOT_FOUND")
        collection = db.entity_json(row)
        # Filter pinned statuses before counting or paging. A working edition once included
        # by a builder never becomes readable simply because its current successor is published.
        rows = conn.execute(
            "SELECT e.*,r.payload membership_payload FROM relations r JOIN entities e ON e.id=r.target "
            "WHERE r.source=? AND r.type='includes_knowledge' AND r.status='confirmed' "
            f"AND e.kind='knowledge' AND {where} "
            "ORDER BY e.title,e.id",
            (body.collection_id, *args),
        ).fetchall()
        items = []
        reading = None
        counts = {"published": 0, "working": 0, "all": 0}
        for row in rows:
            article = asset_catalog.collected_article(conn, row)
            membership = article["membership"]
            if membership.get("snapshot_missing") or (not scope.drafts and article["status"] != "published"):
                continue
            state = "published" if article["status"] == "published" else "working"
            counts[state] += 1
            counts["all"] += 1
            entry = {
                **_entry(article),
                "current_version": membership["current_version"],
                "reason": membership.get("reason", ""),
            }
            if body.article_id == article["id"]:
                (payload,) = visibility.project_payloads(scope, [article["payload"]])
                reading = {
                    **entry,
                    "content": payload.get("content", "") if isinstance(payload.get("content"), str) else "",
                    "chapters": [
                        {"title": c["title"], "content": c["content"]}
                        for c in payload.get("article_sections", []) or []
                        if isinstance(c, dict) and isinstance(c.get("title"), str) and isinstance(c.get("content"), str)
                    ],
                }
            if body.state in ("all", state):
                items.append(entry)
        if body.article_id and not reading:
            raise ApiError("NOT_FOUND")
        offset = (body.page - 1) * body.page_size
        projects = conn.execute(
            f"SELECT e.id,e.title FROM entities e WHERE {where} AND e.kind='project' AND "
            "(e.id=? OR EXISTS (SELECT 1 FROM relations r WHERE r.status NOT IN ('rejected','excluded') AND "
            "((r.source=? AND r.target=e.id) OR (r.target=? AND r.source=e.id)))) ORDER BY e.title,e.id",
            (*args, collection["payload"].get("project_id") or "", body.collection_id, body.collection_id),
        ).fetchall()
        access = conn.execute(
            "SELECT visibility FROM entity_access WHERE entity_id=?", (body.collection_id,)
        ).fetchone()
        return ShelfDetail(
            sharing=access["visibility"] if access else "institution",
            source_projects=[ShelfProject(id=p["id"], title=p["title"]) for p in projects],
            collection=_entry(collection),
            intro=collection["payload"].get("intro") or collection["summary"] or "",
            scope=collection["payload"].get("collection_scope", "topic"),
            counts=counts,
            items=items[offset : offset + body.page_size],
            reading=reading,
            total=len(items),
            page=body.page,
            page_size=body.page_size,
        )


def _write(name: str, title: str, model: type[StrictModel]) -> Callable:
    return capability(
        id=name,
        version="1.0",
        title=title,
        summary=title + "，保存办理理由与收录版本。",
        domain="collection",
        intent="build",
        effect="state_change",
        confirm="L2",
        permissions=["build.edit"],
        assistants=[],
        mcp=False,
        input=model,
        output=ShelfChange,
        preconditions=[],
        idempotent=False,
        transactional=True,
        audit="metadata",
        limits={"timeout_s": 60, "max_result_bytes": 4096},
    )


@_write("collection.create", "创建知识专栏", CollectionCreate)
def create_shelf(ctx: CapabilityContext, body: CollectionCreate) -> ShelfChange:
    conn = ctx.require_transaction()
    if body.scope == "project" and body.project_id:
        visibility.require_local_element(conn, body.project_id)
    return ShelfChange(collection_id=asset_catalog.create_knowledge_collection(conn, body.model_dump()))


@_write("collection.manage_member", "办理专栏收录", CollectionMember)
def change_member(ctx: CapabilityContext, body: CollectionMember) -> ShelfChange:
    result = asset_catalog.change_knowledge_member(ctx.require_transaction(), body.collection_id, body.model_dump())
    return ShelfChange(collection_id=body.collection_id, unchanged=result.get("unchanged", False))
