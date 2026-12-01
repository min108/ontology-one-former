"""Change a recipe checkpoint and its existing worker lease in one database transaction."""

import json
from dataclasses import asdict

from backend import db, jobs, materials
from backend.capabilities.context import CapabilityContext, TenantTarget
from backend.core.errors import ApiError
from backend.infra.migrations import database_name
from backend.security import store, visibility


def change(ctx: CapabilityContext, run_id: str, *, resume: bool) -> dict:
    person = ctx.principal
    TenantTarget.require_local(person, None)
    conn = ctx.require_transaction()
    run = conn.execute(
        "SELECT id,recipe,input,status,changeset_id FROM recipe_runs WHERE id=? AND "
        "(created_by=? OR (input->>'$.provider_submission'='true' AND ?=1)) FOR UPDATE",
        (run_id, person.user_id, int(resume and "build.edit" in ctx.permissions)),
    ).fetchone()
    if not run or run["recipe"] != "A":
        raise ApiError("NOT_FOUND")
    if run["changeset_id"]:
        raise ApiError("PRECONDITION_FAILED", "这份建设方案已经形成，请前往核对。")
    material_id = json.loads(run["input"])["material_id"]
    visibility.require_local_element(conn, material_id)
    control = database_name(store._config()["database"])
    queue = f"`{control}`.ontology_task_queue"
    row = conn.execute(
        "SELECT status FROM "
        + queue
        + " WHERE job_id=? AND tenant_id=? AND kind='recipe_run' AND entity_id=? FOR UPDATE",
        (run_id, person.tenant_id, material_id),
    ).fetchone()
    if not row:
        raise ApiError("NOT_FOUND")
    if resume:
        if row["status"] not in {"cancelled", "failed"}:
            raise ApiError("PRECONDITION_FAILED", "只有已取消或中断的整理才能继续。")
        if conn.execute(
            "SELECT job_id FROM " + queue + " WHERE active_key=? FOR UPDATE",
            (jobs._slot(person.tenant_id, "recipe_run", material_id),),
        ).fetchone():
            raise ApiError("VERSION_CONFLICT", "这份素材已有其他整理任务。")
        state, message = "queued", "已恢复到上次保存的进度，正在等待处理。"
        conn.execute(
            "UPDATE "
            + queue
            + " SET status='queued',principal_json=?,attempts=0,active_key=?,lease_token=NULL,lease_until=NULL,"
            "available_at=UTC_TIMESTAMP(6),last_error='',updated_at=UTC_TIMESTAMP(6) WHERE job_id=?",
            (json.dumps(asdict(person)), jobs._slot(person.tenant_id, "recipe_run", material_id), run_id),
        )
    else:
        if row["status"] not in jobs.ACTIVE:
            raise ApiError("PRECONDITION_FAILED", "当前任务已结束。")
        state, message = "cancelled", "已取消整理，最近一次处理进度已保存。"
        conn.execute(
            "UPDATE "
            + queue
            + " SET status='cancelled',active_key=NULL,lease_token=NULL,lease_until=NULL,last_error=?,"
            "updated_at=UTC_TIMESTAMP(6) WHERE job_id=?",
            (message, run_id),
        )
    conn.execute(
        "UPDATE recipe_runs SET status=?,stage_message=?,heartbeat_at=? WHERE id=?", (state, message, db.now(), run_id)
    )
    materials.job_update(conn, run_id, state, 0, message)
    return {"id": run_id, "status": state, "stage_message": message}
