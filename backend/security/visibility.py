"""Authorization and projections shared by tenant-local semantic reads (R4 D20)."""

from __future__ import annotations

import re
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from itertools import batched

from backend import db
from backend.core.errors import ApiError
from backend.jobs import assert_execution_principal_current
from backend.security import store
from backend.security.context import Principal, get_context, require_context
from backend.security.permissions import can_read_drafts as can_read_drafts
from backend.security.reference_fields import PRIVATE_ID, PRIVATE_KEYS, reference_keys

_METADATA = "e.id,e.kind,e.title,e.summary,e.status,e.domain,e.org_id,e.version,e.source_kind,e.created_at,e.updated_at"


_V2_APPLICATION = ContextVar("ontology_v2_application_projection", default=False)


@contextmanager
def application_v2_projection() -> Iterator[None]:
    token = _V2_APPLICATION.set(True)
    try:
        yield
    finally:
        _V2_APPLICATION.reset(token)


def _checked_alias(alias: str) -> str:
    if not re.fullmatch(r"[a-z][a-z0-9_]*", alias):
        raise ValueError("Invalid SQL entity alias")
    return alias


def sensitivity_predicate(
    alias: str, person: Principal | None = None, *, external: bool = False, frozen_restricted: bool = False
) -> tuple[str, tuple]:
    e = _checked_alias(alias)
    if external or person is None or person.identity_kind != "session":
        if frozen_restricted:
            return "0=1", ()
        return (
            f"NOT EXISTS (SELECT 1 FROM entity_meta sm WHERE sm.entity_id={e}.id "
            "AND sm.sensitivity IN ('sensitive','restricted'))",
            (),
        )
    if person.role == "admin" and not person.readonly:
        return "1=1", ()
    # A working revision retains the protection of its last published version until
    # an independent reviewer accepts a lower level. Historical snapshots stay immutable.
    restricted = (
        "(sm.sensitivity='restricted' OR (secured.status IN ('draft','review','returned','approved') AND "
        "(SELECT h.snapshot->>'$._meta.sensitivity' FROM versions h WHERE h.entity_id=sm.entity_id AND "
        "JSON_VALID(h.snapshot) AND h.snapshot->>'$.status' IN ('published','archived','withdrawn','discarded') "
        "ORDER BY h.version DESC,h.id DESC LIMIT 1)='restricted'))"
    )
    if frozen_restricted:
        restricted = "1=1"
    # MySQL can materialize the denied IDs once per catalog query. A historical
    # relation can have a missing endpoint after a LEFT JOIN. It had no matching
    # metadata in the original predicate and must keep that behavior.
    sql = (
        f"({e}.id IN (SELECT sm.entity_id FROM entity_meta sm JOIN entities secured ON secured.id=sm.entity_id "
        "LEFT JOIN ont_modules part ON part.id=COALESCE(sm.module_id,'MOD-DEFAULT') "
        "WHERE COALESCE(sm.owner_user_id,'')<>? AND COALESCE(part.owner_user_id,'')<>? "
        f"AND NOT (?=1 AND secured.status='review') AND {restricted})) IS NOT TRUE"
    )
    return sql, (person.user_id, person.user_id, int(person.role == "reviewer" and not person.readonly))


def mcp_published_predicate(alias: str = "e", *, semantic: bool = False) -> str:
    """The fixed metadata projection used by the longstanding external tools."""
    e = _checked_alias(alias)
    kinds = "'data','rule','skill','knowledge','organization'"
    if semantic:
        kinds += ",'object_type','link_type','metric','term','process','position','party'"
    return (
        f"{e}.status='published' AND {e}.kind IN ({kinds}) "
        f"AND COALESCE(json_extract({e}.payload,'$.active_asset'),1)!=0 "
        f"AND COALESCE(CAST(json_extract({e}.payload,'$.hide_in_graph') AS CHAR),'false') NOT IN ('1','true') "
        f"AND {sensitivity_predicate(e, external=True)[0]}"
    )


def local_sensitivity(alias: str = "e") -> tuple[str, tuple]:
    person = get_context()
    external = person is None or person.tenant_id != person.home_tenant_id
    return sensitivity_predicate(alias, person, external=external)


def require_local_element(conn: db.Connection, ident: str, *, lock: bool = False) -> None:
    predicate, bound = local_sensitivity()
    query = f"SELECT 1 FROM entities e WHERE e.id=? AND {predicate}" + (" FOR UPDATE OF e" if lock else "")
    if not conn.execute(query, (ident, *bound)).fetchone():
        raise ApiError("NOT_FOUND")


def restricted_ids(conn: db.Connection, ids: Iterable[str], *, frozen: Iterable[str] = ()) -> set[str]:
    """Check live grants for a set of references, including the protection of a frozen edition."""
    person = require_context()
    external = person.tenant_id != person.home_tenant_id
    hidden = set()
    for group, frozen_restricted in ((set(ids), False), (set(frozen), True)):
        condition, params = sensitivity_predicate("e", person, external=external, frozen_restricted=frozen_restricted)
        for batch in batched(sorted(group), 400):
            marks = ",".join("?" for _ in batch)
            rows = conn.execute(
                f"SELECT e.id FROM entities e WHERE e.id IN ({marks}) AND {condition}", (*batch, *params)
            )
            hidden.update(set(batch) - {row["id"] for row in rows})
    return hidden


@dataclass(frozen=True, slots=True)
class Scope:
    tenant_id: str
    drafts: bool
    metadata_only: bool
    external_tool: bool
    shared_only: bool
    principal: Principal
    connection: db.Connection

    def sensitivity(self, alias: str = "e") -> tuple[str, tuple]:
        return sensitivity_predicate(
            alias,
            self.principal,
            external=self.metadata_only or self.external_tool or self.tenant_id != self.principal.home_tenant_id,
        )

    def predicate(self, alias: str = "e", *, history: str = "current", sensitivity: bool = True) -> tuple[str, tuple]:
        e = _checked_alias(alias)
        terms = [f"{e}.kind NOT IN ('artifact','report')"]
        if self.external_tool:
            terms.append(
                mcp_published_predicate(
                    e, semantic=_V2_APPLICATION.get() and self.principal.identity_kind == "application"
                )
            )
        elif history != "all" or not self.drafts:
            terms.extend(
                (
                    f"COALESCE(json_extract({e}.payload,'$.active_asset'),1)!=0",
                    f"COALESCE({e}.status,'') NOT IN ('archived','discarded','withdrawn')",
                )
            )
        if not self.drafts and not self.external_tool:
            terms.append(f"{e}.status='published'")
        if self.shared_only:
            terms.extend(
                (
                    f"{e}.kind IN ('data','rule','skill','knowledge')",
                    f"EXISTS (SELECT 1 FROM entity_access va WHERE va.entity_id={e}.id "
                    "AND va.visibility='headquarters')",
                )
            )
        params = ()
        if sensitivity and not self.external_tool:
            permitted, params = self.sensitivity(e)
            terms.append(permitted)
        return " AND ".join(terms), params


def _bound(conn: db.Connection) -> tuple[Principal, str]:
    person = require_context()
    if person.identity_kind not in {"session", "application"} or conn.principal != person:
        raise ApiError("PERMISSION_DENIED")
    assert_execution_principal_current(person)
    # Both db.connect and tenant_connection authenticate before acquiring a
    # connection. A federation connection can name a different actual database.
    return person, conn.execute("SELECT DATABASE()").fetchone()[0]


def _granted_scope(
    conn: db.Connection, person: Principal, database: str, tenant_id: str, *, published_only: bool, external: bool
) -> Scope:
    if not conn.readonly or person.identity_kind != "session":
        raise ApiError("PERMISSION_DENIED")
    grant = store.can_read_tenant(person, tenant_id)
    if not grant or grant["db_name"] != database:
        raise ApiError("NOT_FOUND")
    shared = grant["visibility"] != "private"
    drafts = not (shared or published_only or external) and can_read_drafts(person)
    return Scope(tenant_id, drafts, True, external, shared, person, conn)


def federation_scope(conn: db.Connection, tenant_id: str, *, published_only: bool = False) -> Scope:
    person, database = _bound(conn)
    return _granted_scope(conn, person, database, tenant_id, published_only=published_only, external=False)


_PUBLISHED_ASSISTANT = ContextVar("published_assistant_only", default=False)


@contextmanager
def assistant_publication(published: bool) -> Iterator[None]:
    token = _PUBLISHED_ASSISTANT.set(published or _PUBLISHED_ASSISTANT.get())
    try:
        yield
    finally:
        _PUBLISHED_ASSISTANT.reset(token)


def scope_for(conn: db.Connection, *, published_only: bool = False, metadata_only: bool = False) -> Scope:
    """Bindings may narrow access, but the live principal and physical DB set the upper bound."""
    published_only = published_only or _PUBLISHED_ASSISTANT.get()
    person, database = _bound(conn)
    if database != person.database_name:
        raise ApiError("NOT_FOUND")
    if person.readonly and person.tenant_id != person.home_tenant_id:
        return _granted_scope(conn, person, database, person.tenant_id, published_only=True, external=metadata_only)
    external = metadata_only or person.identity_kind == "application"
    drafts = not (published_only or external) and can_read_drafts(person)
    return Scope(person.tenant_id, drafts, external, external, False, person, conn)


_SKIP = object()


def _records(value: object, in_sources: bool = False) -> Iterator[tuple[dict, bool]]:
    if isinstance(value, dict):
        yield value, in_sources
        for key, child in value.items():
            yield from _records(child, key == "source_refs")
    elif isinstance(value, list):
        for child in value:
            yield from _records(child, in_sources)


def _pointer_groups(objects: Iterable[dict]) -> dict[str, set[str]]:
    groups = {"owner": set(), "chunk": set(), "anchor": set(), "version": set()}
    for obj in objects:
        for record, in_sources in _records(obj):
            for _, kind, ident in reference_keys(record, in_sources):
                groups[kind].add(ident)
    return groups


def evidence_pointers(objects: Iterable[dict]) -> dict[str, list[str]]:
    """Keep the identities needed to check a frozen relationship's cited originals later."""
    fields = {"owner": "entity_ids", "chunk": "chunk_ids", "anchor": "anchor_ids", "version": "revision_ids"}
    return {fields[group]: sorted(ids) for group, ids in _pointer_groups(objects).items() if ids}


_POINTER_TABLES = {
    "owner": "entities e",
    "chunk": "chunks t JOIN entities e ON e.id=t.material_id",
    "anchor": "source_anchors t JOIN entities e ON e.id=t.material_id",
    "version": "source_versions t JOIN entities e ON e.id=t.material_id",
}


def restricted_pointers(conn: db.Connection, objects: Iterable[dict]) -> set[str]:
    condition, params = local_sensitivity()
    if condition == "1=1":
        return set()
    groups = _pointer_groups(objects)
    owners = set()
    for group, source in _POINTER_TABLES.items():
        column = "e.id" if group == "owner" else "t.id"
        for ids in batched(groups[group], 400):
            marks = ",".join("?" for _ in ids)
            rows = conn.execute(
                f"SELECT DISTINCT e.id FROM {source} WHERE {column} IN ({marks}) AND NOT ({condition})", (*ids, *params)
            )
            owners.update(row["id"] for row in rows)
    return owners


def redact_local_payloads(conn: db.Connection, records: list[dict]) -> None:
    payloads = [record.get("payload") or {} for record in records]
    if restricted_pointers(conn, payloads):
        projected = project_payloads(scope_for(conn), payloads, legacy_notes=True)
        for record, safe in zip(records, projected, strict=True):
            record["payload"] = safe


def _visible_pointer_ids(scope: Scope, objects: Iterable[dict]) -> dict[str, set[str]]:
    groups = _pointer_groups(objects)
    where, params = scope.predicate()
    permitted = {}
    for group, source in _POINTER_TABLES.items():
        permitted[group] = set()
        column = "e.id" if group == "owner" else "t.id"
        for ids in batched(groups[group], 400):
            marks = ",".join("?" for _ in ids)
            sql = f"SELECT {column} FROM {source} WHERE {where} AND {column} IN ({marks})"
            permitted[group].update(row[0] for row in scope.connection.execute(sql, (*params, *ids)))
    return permitted


def _clean_payload(
    value: object,
    scope: Scope,
    visible: dict[str, set[str]],
    *,
    in_sources: bool = False,
    root: bool = False,
    legacy_notes: bool = False,
) -> object:
    if isinstance(value, list):
        result = [_clean_payload(v, scope, visible, in_sources=in_sources, legacy_notes=legacy_notes) for v in value]
        return [v for v in result if v is not _SKIP]
    if not isinstance(value, dict):
        return _SKIP if isinstance(value, str) and PRIVATE_ID.fullmatch(value) else value
    pointers = list(reference_keys(value, in_sources))
    hidden = {key for key, group, ident in pointers if ident not in visible[group]}
    private = (
        value.get("kind") in ("artifact", "report")
        or any(key in value for key in PRIVATE_KEYS)
        or value.get("tenant_id", scope.tenant_id) != scope.tenant_id
    )
    if not root and (private or any(not isinstance(value.get(key), list) for key in hidden)):
        return _SKIP
    if in_sources and not pointers and value.get("kind") != "external" and not legacy_notes:
        return _SKIP
    clean = {}
    for key, child in value.items():
        if key in PRIVATE_KEYS:
            continue
        if key in hidden:
            if not isinstance(child, list):
                continue
            child = [
                ident
                for ident in child
                if any(k == key and ident == known and known in visible[group] for k, group, known in pointers)
            ]
        # The review cycle's revision id identifies editor history, unlike
        # a source reference's revision_id which identifies an original version.
        review_id = None
        if root and legacy_notes and key == "r2_review" and isinstance(child, dict):
            candidate = child.get("revision_id")
            if isinstance(candidate, str) and re.fullmatch(r"[0-9a-f]{32}", candidate):
                review_id = candidate
                child = {k: v for k, v in child.items() if k != "revision_id"}
        resolved = _clean_payload(child, scope, visible, in_sources=key == "source_refs", legacy_notes=legacy_notes)
        if review_id and isinstance(resolved, dict):
            resolved["revision_id"] = review_id
        if resolved is not _SKIP:
            clean[key] = resolved
    return clean


def project_payloads(
    scope: Scope, payloads: list[dict], *, records: bool = False, legacy_notes: bool = False
) -> list[dict]:
    """Remove inaccessible cross-record pointers and their cached titles and passages."""
    if scope.principal != require_context():
        raise ApiError("PERMISSION_DENIED")
    permitted = _visible_pointer_ids(scope, payloads)
    projected = [
        _clean_payload(payload, scope, permitted, root=not records, legacy_notes=legacy_notes and scope.drafts)
        for payload in payloads
    ]
    return [value if isinstance(value, dict) else {} for value in projected]


def visible_entities(
    conn: db.Connection, ids: Iterable[str], *, scope: Scope | None = None, history: str = "current"
) -> dict[str, dict]:
    current = scope or scope_for(conn)
    if current.connection is not conn or current.principal != require_context():
        raise ApiError("PERMISSION_DENIED")
    where, params = current.predicate(history=history)
    columns = "e.*" if current.drafts and not current.metadata_only else _METADATA
    result = {}
    for chunk in batched(dict.fromkeys(ids), 500):
        placeholders = ",".join("?" for _ in chunk)
        rows = conn.execute(
            f"SELECT {columns} FROM entities e WHERE {where} AND e.id IN ({placeholders})", (*params, *chunk)
        )
        for row in rows:
            entity = db.entity_json(row)
            entity.update(owner_tenant_id=current.tenant_id, owner_org_id=current.tenant_id)
            result[entity["id"]] = entity
    if current.drafts and not current.metadata_only:
        payloads = project_payloads(current, [entity["payload"] for entity in result.values()])
        for entity, payload in zip(result.values(), payloads, strict=True):
            entity["payload"] = payload
    return result


def visible_entity(conn: db.Connection, ident: str, *, scope: Scope | None = None) -> dict:
    entity = visible_entities(conn, [ident], scope=scope).get(ident)
    if entity is None:
        raise ApiError("NOT_FOUND")
    return entity


def scenario_references(conn: db.Connection, scenario_id: str, ids: Iterable[str]) -> dict[str, dict]:
    """A signed member may also see headers of working elements owned by this scenario's module."""
    scope = scope_for(conn)
    requested = set(ids)
    result = visible_entities(conn, sorted(requested), scope=scope)
    if scope.drafts or scope.metadata_only or scope.principal.readonly or _PUBLISHED_ASSISTANT.get():
        return result
    sensitivity, params = scope.sensitivity()
    for batch in batched(sorted(requested - result.keys()), 500):
        marks = ",".join("?" for _ in batch)
        rows = conn.execute(
            "SELECT e.id,e.kind,e.title,e.status,e.version FROM scn_scenarios s "
            "JOIN scn_members m ON m.scenario_id=s.id AND m.user_id=? AND m.status='active' "
            "JOIN ont_modules part ON part.id=s.module_id AND part.module_type='scenario' "
            "JOIN entity_meta em ON em.module_id=part.id JOIN entities e ON e.id=em.entity_id "
            f"WHERE s.id=? AND e.id IN ({marks}) AND e.status IN ('draft','returned','review','approved') "
            f"AND COALESCE(JSON_EXTRACT(e.payload,'$.active_asset'),1)!=0 AND {sensitivity}",
            (scope.principal.user_id, scenario_id, *batch, *params),
        )
        result.update((row["id"], dict(row)) for row in rows)
    return result
