"""Tenant-scoped graph projections shared by the canvas, inspector and path tool."""

from contextlib import closing
from typing import Literal

from pydantic import Field

from backend import db
from backend.capabilities.context import CapabilityContext
from backend.capabilities.object_models import InstanceResult
from backend.capabilities.read import read_capability, search_restrictions
from backend.core.errors import ApiError, StrictModel
from backend.kernel import semantic_graph
from backend.kernel.kinds import KINDS
from backend.security import visibility


class GraphView(StrictModel):
    mode: Literal["business", "element"] = "business"
    kind: str = Field(default="", max_length=64)
    status: str = Field(default="", max_length=64)
    focus: str = Field(default="", max_length=191)
    search: str = Field(default="", max_length=200)
    limit: int = Field(default=36, ge=1, le=80)


def _business_edges(conn: db.Connection, scope: visibility.Scope, ids: list[str]) -> list[dict]:
    clause, values = scope.predicate("e")
    source, args = semantic_graph._in("e.payload->>'$.source_type'", ids)
    target, targets = semantic_graph._in("e.payload->>'$.target_type'", ids)
    rows = conn.execute(
        "SELECT e.id,e.title,e.payload->>'$.source_type' AS src,e.payload->>'$.target_type' AS dst,"
        "e.payload->>'$.verb' AS verb FROM entities e WHERE e.kind='link_type' AND "
        + clause
        + " AND "
        + source
        + " AND "
        + target
        + " ORDER BY e.id LIMIT 201",
        (*values, *args, *targets),
    )
    return [{"id": r["id"], "source": r["src"], "target": r["dst"], "label": r["verb"] or r["title"]} for r in rows]


@read_capability("graph.view", "查看本机构图谱", GraphView, InstanceResult)
def graph_view(ctx: CapabilityContext, body: GraphView) -> InstanceResult:
    with closing(ctx.connection_factory()) as conn:
        scope = visibility.scope_for(conn, **search_restrictions(ctx))
        predicate, args = scope.predicate("e")
        clauses, params = [predicate], list(args)
        if body.mode == "business":
            clauses.append("e.kind='object_type'")
        if body.kind:
            if body.kind not in KINDS:
                raise ApiError("VALIDATION_FAILED")
            clauses.append("e.kind=?")
            params.append(body.kind)
        if body.status:
            clauses.append("e.status=?")
            params.append(body.status)
        source = " FROM entities e WHERE " + " AND ".join(clauses)
        groups = {
            r["kind"]: int(r["n"])
            for r in conn.execute("SELECT e.kind,COUNT(*) AS n" + source + " GROUP BY e.kind ORDER BY e.kind", params)
        }
        requested = body.focus
        if body.search.strip():
            term = body.search.strip()
            matches = conn.execute(
                "SELECT e.id" + source + " AND (e.id=? OR LOCATE(?,e.title)>0) "
                "ORDER BY (e.id=?) DESC,(e.title=?) DESC,e.title,e.id LIMIT 1",
                (*params, term, term, term, term),
            ).fetchone()
            requested = matches["id"] if matches else ""
            if not requested:
                return InstanceResult(
                    data={
                        "nodes": [],
                        "edges": [],
                        "groups": groups,
                        "total": sum(groups.values()),
                        "focused": "",
                        "edge_limit": False,
                    }
                )
        favored = []
        if requested:
            if not conn.execute("SELECT e.id" + source + " AND e.id=?", (*params, requested)).fetchone():
                raise ApiError("NOT_FOUND")
            if body.mode == "element":
                neighborhood = semantic_graph.neighbors(conn, scope, requested, 1, "")
                favored = [row["id"] for row in neighborhood["nodes"]]
            else:
                entity_clause, entity_args = scope.predicate("e")
                adjacent = conn.execute(
                    "SELECT e.payload->>'$.source_type' AS src,e.payload->>'$.target_type' AS dst FROM entities e "
                    "WHERE e.kind='link_type' AND "
                    + entity_clause
                    + " AND (e.payload->>'$.source_type'=? OR e.payload->>'$.target_type'=?) ORDER BY e.id LIMIT 160",
                    (*entity_args, requested, requested),
                )
                favored = [row["dst"] if row["src"] == requested else row["src"] for row in adjacent]
        ordering = "e.title,e.id"
        if requested:
            nearby, near_args = semantic_graph._in("e.id", favored or [requested])
            ordering = "(e.id=?) DESC,(" + nearby + ") DESC," + ordering
            params.extend([requested, *near_args])
        nodes = [
            dict(row)
            for row in conn.execute(
                "SELECT e.id,e.title,e.kind,e.status,e.version" + source + " ORDER BY " + ordering + " LIMIT ?",
                (*params, body.limit),
            )
        ]
        ids = [r["id"] for r in nodes]
        edges = []
        if ids and body.mode == "business":
            edges = _business_edges(conn, scope, ids)
        elif ids:
            start, sources = semantic_graph._in("r.source", ids)
            end, targets = semantic_graph._in("r.target", ids)
            edges = [
                semantic_graph._edge(row)
                for row in semantic_graph._visible_edges(
                    conn, scope, start + " AND " + end, [*sources, *targets], limit=201
                )
            ]
        return InstanceResult(
            data={
                "nodes": nodes,
                "edges": edges[:200],
                "groups": groups,
                "total": sum(groups.values()),
                "focused": requested,
                "edge_limit": len(edges) > 200,
            }
        )


class PathRequest(StrictModel):
    source: str = Field(min_length=1, max_length=191)
    target: str = Field(min_length=1, max_length=191)
    depth: int = Field(default=3, ge=1, le=3)


@read_capability(
    "semantic.paths", "查找要素之间的关系路径", PathRequest, InstanceResult, assistants=["analyst", "builder"], mcp=True
)
def path(ctx: CapabilityContext, body: PathRequest) -> InstanceResult:
    with closing(ctx.connection_factory()) as conn:
        scope = visibility.scope_for(conn, **search_restrictions(ctx))
        source = visibility.visible_entity(conn, body.source, scope=scope)
        visibility.visible_entity(conn, body.target, scope=scope)
        nodes, _, paths, truncated = semantic_graph._walk(conn, scope, source, body.depth)
        edges = paths.get(body.target)
        ids = {body.source, body.target} if edges is not None else set()
        for edge in edges or []:
            ids.update((edge["source"], edge["target"]))
        return InstanceResult(
            data={
                "found": edges is not None,
                "nodes": [n for i, n in nodes.items() if i in ids],
                "relations": edges or [],
                "truncated": truncated,
            }
        )
