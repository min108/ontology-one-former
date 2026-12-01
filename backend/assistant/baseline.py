"""Freeze the business version a person is approving, including multi-item proposals."""

from backend import db
from backend.assistant import store
from backend.capabilities.registry import Capability
from backend.core.errors import ApiError
from backend.domains import build
from backend.security import visibility


def freeze(conn: db.Connection, item: Capability, args: dict) -> dict:
    if item.id == "element.start_revision":
        from backend.kernel import semantic_graph

        report = semantic_graph.analyze(conn, visibility.scope_for(conn), args["entity_id"])
        impact = {key: len(report[key]) for key in ("direct", "indirect", "dependent_modules")}
        graph = [sorted(report[key], key=lambda r: r["id"]) for key in ("direct", "indirect", "dependent_modules")]
        entity = visibility.visible_entity(conn, args["entity_id"])
        return {
            "version": entity["version"],
            "impact": {**impact, "truncated": report["truncated"]},
            "impact_digest": store.derived(graph, report["truncated"]),
        }
    if item.id.startswith("changeset.") and args.get("changeset_id"):
        return {"proposal": build.get(args["changeset_id"], conn)["control_token"]}
    if item.id == "recipe.start" and args.get("material_id"):
        e = visibility.visible_entity(conn, args["material_id"])
        return {"source_version": e["version"]}
    if item.id == "attachment.promote":
        row = conn.execute(
            "SELECT sha256 FROM ag_attachments WHERE id=? AND conversation_id=?",
            (args["attachment_id"], args["conversation_id"]),
        ).fetchone()
        if not row:
            raise ApiError("NOT_FOUND")
        return {"file_digest": row[0]}
    return {k: args[k] for k in ("version", "expected_version", "expected_versions") if k in args}


def verify(conn: db.Connection, action: dict, item: Capability, args: dict) -> None:
    if freeze(conn, item, args) != (store.unpack(action["display"]).get("baseline") or {}):
        raise ApiError("VERSION_CONFLICT")
