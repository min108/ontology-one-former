"""Resolve an effective published edition inside the reader's current tenant and grants."""

import json
from dataclasses import dataclass
from datetime import date
from graphlib import CycleError, TopologicalSorter
from itertools import batched

from backend import db
from backend.asset_kinds import canonical_entity
from backend.core.errors import ApiError
from backend.kernel import gates, oxl
from backend.kernel.kinds import KINDS
from backend.projects import authorize_work_record, authorize_work_version
from backend.security import visibility


def business_day(value: str) -> date:
    try:
        return oxl.as_of_date(value)
    except oxl.OXLError as error:
        raise ApiError("VALIDATION_FAILED", "请填写有效的查询日期。") from error


def _directory(scope: visibility.Scope, ident: str) -> tuple[dict, dict[str, set[str]]]:
    conn = scope.connection
    normal, args = scope.predicate()
    normal = f"({normal}) AND e.status='published'"
    where = normal
    if not scope.metadata_only and scope.tenant_id == scope.principal.home_tenant_id:
        # An archived predecessor may be reached from a still-published local asset.
        # Withdrawn, discarded and working definitions do not form a public bridge.
        allowed, bound = scope.sensitivity()
        assets = ",".join("?" for item in KINDS.values() if item.pillar == "asset")
        where = f"(({normal}) OR (e.status='archived' AND e.kind IN ({assets}) AND {allowed}))"
        args = (*args, *(item.kind for item in KINDS.values() if item.pillar == "asset"), *bound)
    cols = "e.id,e.kind,e.status,e.version,m.valid_from,m.valid_to,m.sensitivity"
    join = " LEFT JOIN entity_meta m ON m.entity_id=e.id "
    root = conn.execute(f"SELECT {cols} FROM entities e {join} WHERE e.id=? AND {where}", (ident, *args)).fetchone()
    if not root or root["kind"] not in KINDS:
        raise ApiError("NOT_FOUND")
    if root["kind"] in {"task", "project"}:
        current = conn.execute("SELECT * FROM entities WHERE id=?", (ident,)).fetchone()
        authorize_work_record(conn, db.entity_json(current))
    members, previous, frontier = {ident: dict(root)}, {ident: set()}, {ident}
    confirmed = tuple(sorted(gates.CONFIRMED))
    statuses = ",".join("?" for _ in confirmed)
    while frontier:
        wave, frontier = frontier, set()
        for keys in batched(sorted(wave), 400):
            marks = ",".join("?" for _ in keys)
            for endpoint, peer in (("source", "target"), ("target", "source")):
                rows = conn.execute(
                    f"SELECT DISTINCT {cols},r.source,r.target FROM relations r "
                    f"JOIN entities e ON e.id=r.{peer} {join} "
                    f"WHERE r.{endpoint} IN ({marks}) AND r.type='supersedes' AND r.status IN ({statuses}) "
                    f"AND e.kind=? AND {where}",
                    (*keys, *confirmed, root["kind"], *args),
                )
                for row in rows:
                    key = row["id"]
                    if root["kind"] in {"task", "project"} and key not in members:
                        work = conn.execute("SELECT * FROM entities WHERE id=?", (key,)).fetchone()
                        authorize_work_record(conn, db.entity_json(work))
                    previous.setdefault(row["source"], set()).add(row["target"])
                    previous.setdefault(row["target"], set())
                    if key not in members:
                        members[key] = dict(row)
                        frontier.add(key)
    if not any(item["status"] == "published" for item in members.values()):
        raise ApiError("NOT_FOUND")
    try:
        TopologicalSorter(previous).prepare()
    except CycleError as error:
        raise ApiError("PRECONDITION_FAILED", "已确认的替代关系构成循环，请先核对替代关系。") from error
    return members, previous


@dataclass(frozen=True)
class Candidate:
    entity_id: str
    version: int
    snapshot_id: int | None
    meta: dict
    inherited_dates: bool


def _candidates(conn: db.Connection, members: dict) -> list[Candidate]:
    editions = [
        Candidate(key, row["version"], None, row, False) for key, row in members.items() if row["status"] == "published"
    ]
    seen = {(item.entity_id, item.version) for item in editions}
    # Compare only intervals first. Fetch the winning payload once, including for large source archives.
    for keys in batched(members, 400):
        marks = ",".join("?" for _ in keys)
        rows = conn.execute(
            "SELECT v.id,v.entity_id,v.version,JSON_EXTRACT(v.snapshot,'$._meta') AS meta "
            f"FROM versions v WHERE v.entity_id IN ({marks}) AND JSON_VALID(v.snapshot) "
            "AND v.snapshot->>'$.status'='published' AND v.snapshot->>'$.id'=v.entity_id "
            "AND COALESCE(v.snapshot->>'$.payload.active_asset','true') NOT IN ('0','false') "
            "ORDER BY v.version DESC,v.id DESC",
            keys,
        )
        for row in rows:
            key = row["entity_id"]
            if (key, row["version"]) in seen:
                continue
            meta = json.loads(row["meta"]) if isinstance(row["meta"], str) else row["meta"]
            recorded = isinstance(meta, dict)
            editions.append(Candidate(key, row["version"], row["id"], meta if recorded else members[key], not recorded))
            seen.add((key, row["version"]))
    return editions


def _latest(choices: list[Candidate], previous: dict[str, set[str]]) -> Candidate:
    ids = {item.entity_id for item in choices}
    # Discard a competing candidate if another candidate replaces it, including through
    # intermediate releases. The walk stays linear even for long chains of revisions.
    queue = {old for key in ids for old in previous[key]}
    visited = set(queue)
    while queue:
        older = {old for key in queue for old in previous[key]} - visited
        visited.update(older)
        queue = older
    ids.difference_update(visited)
    if len(ids) != 1:
        raise ApiError("PRECONDITION_FAILED", "该日有并行生效的替代版本，请先确认适用版本。")
    return max((item for item in choices if item.entity_id in ids), key=lambda entry: entry.version)


def select(scope: visibility.Scope, ident: str, as_of: str, kind: str | None = None) -> tuple[dict, dict]:
    day = business_day(as_of)
    members, previous = _directory(scope, ident)
    if kind and members[ident]["kind"] != kind:
        raise ApiError("NOT_FOUND")
    conn = scope.connection
    editions = _candidates(conn, members)
    dated = [item for item in editions if item.meta.get("valid_from") or item.meta.get("valid_to")]
    available = []
    for item in dated:
        start, end = item.meta.get("valid_from"), item.meta.get("valid_to")
        first = business_day(start) if start else date.min
        if first <= day and (not end or day < business_day(end)):
            available.append((first, item))
    if available:
        latest = max(first for first, _ in available)
        selected = _latest([item for first, item in available if first == latest], previous)
        notice = "历史版本未登记有效期，本次采用当前登记的有效期间。" if selected.inherited_dates else ""
    elif not dated:
        selected = _latest([item for item in editions if item.snapshot_id is None], previous)
        notice = "历史版本未登记有效期，本次采用当前发布版本。"
    else:
        raise ApiError("NOT_FOUND", "当前授权范围内没有该日有效的已发布版本。")
    key = selected.entity_id
    level = selected.meta.get("sensitivity")
    if scope.metadata_only and level in {"sensitive", "restricted"}:
        raise ApiError("NOT_FOUND")
    if level == "restricted" and (
        (not members[key]["sensitivity"] and scope.principal.role != "admin")
        or visibility.restricted_ids(conn, [key], frozen=[key])
    ):
        raise ApiError("NOT_FOUND")
    if selected.snapshot_id is None:
        row = conn.execute(
            "SELECT * FROM entities WHERE id=? AND version=? AND status='published'", (key, selected.version)
        ).fetchone()
        if not row:
            raise ApiError("VERSION_CONFLICT")
        entity = db.entity_json(row)
        authorize_work_record(conn, entity)
    else:
        row = conn.execute(
            "SELECT snapshot FROM versions WHERE id=? AND entity_id=? AND version=?",
            (selected.snapshot_id, key, selected.version),
        ).fetchone()
        if not row:
            raise ApiError("VERSION_CONFLICT")
        entity = canonical_entity(json.loads(row["snapshot"]))
        if (entity.get("id"), entity.get("kind"), entity.get("status"), entity.get("version")) != (
            key,
            members[ident]["kind"],
            "published",
            selected.version,
        ):
            raise ApiError("DATA_CHANGED")
        if scope.external_tool and entity["payload"].get("hide_in_graph") in (True, 1, "1", "true"):
            raise ApiError("NOT_FOUND")
        authorize_work_version(conn, entity)
    entity["_meta"] = {field: selected.meta.get(field) for field in ("valid_from", "valid_to")}
    return entity, {
        "requested_id": ident,
        "entity_id": key,
        "version": selected.version,
        "as_of": day.isoformat(),
        **entity["_meta"],
        "notice": notice,
    }
