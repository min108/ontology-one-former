"""Authorship of a work task, including pre-upgrade edits recorded by username."""

from backend import db
from backend.domains import reviews
from backend.security.context import Principal, require_context


def record_work_editor(task: dict) -> None:
    if task["kind"] == "task":
        reviews.record_editor(task, require_context().user_id)


def participated(conn: db.Connection, task: dict, person: Principal) -> bool:
    payload = task["payload"]
    current = {
        payload.get("submitted_by"),
        payload.get("owner_user_id"),
        payload.get("owner"),
        *reviews.editor_ids(task),
    }
    if any(reviews.is_same_person(person, ident) for ident in current):
        return True
    # Older task writes also journaled their actual signed-in actor. Ingress
    # labels can be supplied by the business workflow, so keep their authors.
    for row in conn.execute("SELECT action,actor FROM activities WHERE entity_id=? ORDER BY id DESC", (task["id"],)):
        if row["action"] == "办结任务":
            return False
        if row["action"] not in {"成果审核通过", "退回补充"} and reviews.is_same_person(person, row["actor"]):
            return True
    return reviews.is_same_person(person, payload.get("created_by"))
