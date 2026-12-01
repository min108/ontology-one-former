"""Actions for the manual scenario workspace. All writes join its dossier transaction."""

import uuid
from collections.abc import Callable
from contextlib import closing

from pydantic import Field

from backend import db
from backend.capabilities import scenario_models as m
from backend.capabilities.context import CapabilityContext, TenantTarget
from backend.capabilities.object_models import InstanceResult
from backend.capabilities.objects import mutation
from backend.capabilities.read import EmptyInput, read_capability
from backend.capabilities.registry import capability
from backend.core.errors import ApiError, StrictModel
from backend.domains import scenarios as service
from backend.kernel import elements
from backend.security import visibility


def action(
    ident: str,
    title: str,
    model: type[StrictModel],
    permission: str,
    level: str = "L1",
    *,
    output: type[StrictModel] = InstanceResult,
) -> Callable:
    scoped = permission in {"scenario.build", "scenario.manage", "scenario.contribute"}
    return capability(
        id="scenario." + ident,
        version="1.0",
        title=title,
        summary=title,
        domain="scenario",
        intent="govern" if level == "L2" else "build",
        effect="state_change" if level == "L2" else "write_draft",
        confirm=level,
        permissions=[permission],
        assistants=["builder"]
        if level != "L2" or ident in {"ask_send", "advance", "merge_submit", "acceptance"}
        else [],
        mcp=False,
        input=model,
        output=output,
        preconditions=[],
        idempotent=False,
        audit="metadata",
        limits={"timeout_s": 30, "max_result_bytes": 262144},
        transactional=True,
        owner_scope=(lambda ctx, body: service.permission_scope(ctx, body)) if scoped else None,
    )


class DirectoryFilter(StrictModel):
    search: str = Field(default="", max_length=100)
    offset: int = Field(default=0, ge=0, le=50000)


@read_capability("scenario.list", "查看场景目录", DirectoryFilter, InstanceResult, assistants=["builder"])
def listing(ctx: CapabilityContext, body: DirectoryFilter) -> InstanceResult:
    TenantTarget.require_local(ctx.principal, None)
    with closing(ctx.connection_factory()) as conn:
        base = (
            " FROM scn_scenarios s LEFT JOIN scn_members m ON m.scenario_id=s.id AND m.user_id=? "
            "AND m.status='active' WHERE (m.user_id IS NOT NULL OR "
            "s.lifecycle='online' OR (s.origin='demo_seed' AND s.lifecycle='drafting')) AND LOCATE(?,s.title)>0"
        )
        args = [ctx.principal.user_id, body.search]
        total = conn.execute("SELECT COUNT(*)" + base, args).fetchone()[0]
        rows = [
            dict(r)
            for r in conn.execute(
                "SELECT s.id,s.title,s.proposition,s.lifecycle,s.current_step,"
                "s.state_version,s.updated_at,m.role AS membership"
                + base
                + " ORDER BY s.updated_at DESC,s.id LIMIT 40 OFFSET ?",
                [*args, body.offset],
            )
        ]
        return InstanceResult(data={"items": rows, "total": total})


@read_capability("scenario.get", "打开场景工作室", m.ScenarioId, InstanceResult, assistants=["builder"])
def get(ctx: CapabilityContext, body: m.ScenarioId) -> InstanceResult:
    return InstanceResult(data=service.dossier(ctx, body.scenario_id))


@action("propose", "发起业务场景", m.ScenarioStart, "scenario.propose")
def propose(ctx: CapabilityContext, body: m.ScenarioStart) -> InstanceResult:
    TenantTarget.require_local_write(ctx.principal)
    return InstanceResult(data=service.create(ctx, body.title, body.proposition, body.domain, source_id=body.source_id))


@action("save", "保存场景说明", m.ScenarioDefinition, "scenario.build")
def save(ctx: CapabilityContext, body: m.ScenarioDefinition) -> InstanceResult:
    conn, record = service.write(ctx, body)
    maintainer = record["maintainer_user_id"]
    if body.maintainer_user_id and body.maintainer_user_id != maintainer:
        service.write(ctx, body, "scenario.manage")
        if not conn.execute(
            "SELECT user_id FROM scn_members WHERE scenario_id=? AND user_id=? AND status='active'",
            (body.scenario_id, body.maintainer_user_id),
        ).fetchone():
            raise ApiError("VALIDATION_FAILED", "维护人需先加入场景。")
        service.active_user(conn, ctx.principal, body.maintainer_user_id)
        maintainer = body.maintainer_user_id
    conn.execute(
        "UPDATE scn_scenarios SET proposition=?,goal=?,scope_in=?,scope_out=?,"
        "start_event=?,end_result=?,maintainer_user_id=?,checkup=JSON_REMOVE(checkup,'$.guide_answers') WHERE id=?",
        (
            body.proposition,
            body.goal,
            body.scope_in,
            body.scope_out,
            body.start_event,
            body.end_result,
            maintainer,
            body.scenario_id,
        ),
    )
    return InstanceResult(data=service.touch(conn, record))


def record_guide_entry(
    ctx: CapabilityContext, conn: db.Connection, record: dict, body: m.GuidedEntry, step: int, text: str, subject: dict
) -> None:
    if not body.from_guide:
        return
    from backend.domains import consultations

    TenantTarget.require_local_write(ctx.principal)
    if ctx.binding != "rest" or not text.strip():
        raise ApiError("VALIDATION_FAILED")
    if record["current_step"] != step or record["lifecycle"] not in {"drafting", "building"}:
        raise ApiError("VERSION_CONFLICT")
    if body.source_id:
        source = service.attach(conn, ctx.principal, record, body.source_id)
        if source["kind"] not in {"material", "knowledge", "data", "dataset", "rule"}:
            raise ApiError("VALIDATION_FAILED")
        subject.update(entity_id=source["id"], version=source["version"])
    consultations.statement(conn, ctx, record, text, service.STEPS[step - 1], subject, "guide")


@action("panorama_update", "保存业务全景", m.Panorama, "scenario.build")
def panorama(ctx: CapabilityContext, body: m.Panorama) -> InstanceResult:
    conn, record = service.write(ctx, body)
    old = None
    if record["process_id"]:
        old = db.entity_json(
            conn.execute("SELECT * FROM entities WHERE id=? FOR UPDATE", (record["process_id"],)).fetchone()
        )
        if old["status"] not in {"draft", "returned"}:
            raise ApiError("PRECONDITION_FAILED", "请在业务流程页发起修订，再编辑全景。")
    previous = old["payload"] if old else {}
    refs = []
    if body.source_id:
        entity = service.attach(conn, ctx.principal, record, body.source_id)
        refs = [{"entity_id": entity["id"], "version": entity["version"]}]
    steps = [
        {
            "key": s.key,
            "name": s.name,
            "actors": [{"note": s.actor}] if s.actor else [],
            "confirmed": s.confirmed,
            "source_refs": refs,
            "next": [body.steps[i + 1].key] if i + 1 < len(body.steps) else [],
        }
        for i, s in enumerate(body.steps)
    ]
    if body.mode != "replace":
        part = body.steps[0]
        change = steps[0]
        steps = list(previous.get("steps", []))
        existing = next((s for s in steps if s["key"] == part.key), None)
        if body.mode == "append":
            if existing or len(steps) >= 60:
                raise ApiError("PRECONDITION_FAILED")
            if steps:
                last = steps[-1]
                last["next"] = [*(last.get("next") or []), part.key]
            steps.append(change)
        else:
            if not existing or existing["name"] != part.name or existing.get("actors"):
                raise ApiError("VERSION_CONFLICT")
            existing["actors"] = change["actors"]
            original_refs = existing.get("source_refs") or []
            existing["source_refs"] = [*original_refs, *(r for r in refs if r not in original_refs)]
        original_refs = previous.get("source_refs") or []
        refs = [*original_refs, *(r for r in refs if r not in original_refs)]
        record_guide_entry(
            ctx, conn, record, body, 1, part.actor if body.mode == "fill_actor" else part.name, {"step_key": part.key}
        )
    payload = {
        "schema": "process/1",
        "definition": record["proposition"],
        "trigger": record["start_event"] or "",
        "end_result": record["end_result"] or "",
        "scope": {"include": record["scope_in"] or "", "exclude": record["scope_out"] or ""},
        "steps": steps,
        "source_refs": refs,
    }
    if old:
        if body.mode != "replace":
            payload = {"steps": steps, "source_refs": refs}
        elements.update_draft(conn, old, {"version": old["version"], "payload": {**previous, **payload}})
    else:
        flow = elements.create_draft(
            conn,
            {
                "kind": "process",
                "title": record["title"] + "业务全景",
                "summary": record["proposition"],
                "domain": record["domain_code"],
                "payload": payload,
            },
        )
        elements.sync_after_write(conn, flow, {"module_id": record["module_id"]})
        conn.execute("UPDATE scn_scenarios SET process_id=? WHERE id=?", (flow["id"], record["id"]))
    return InstanceResult(data=service.touch(conn, record))


@action("problem_save", "保存业务问题", m.Problem, "scenario.build")
def problem(ctx: CapabilityContext, body: m.Problem) -> InstanceResult:
    conn, record = service.write(ctx, body)
    flow = conn.execute("SELECT payload FROM entities WHERE id=?", (record["process_id"],)).fetchone()
    if not flow or set(body.step_keys) - {s["key"] for s in service.read_json(flow[0]).get("steps", [])}:
        raise ApiError("VALIDATION_FAILED", "每个业务问题需要挂到当前的办理步骤。")
    stamp = db.now()
    values = (body.title, service.dump(body.step_keys), body.current_practice, body.priority)
    if body.problem_id:
        if not conn.execute(
            "SELECT id FROM scn_problems WHERE id=? AND scenario_id=?", (body.problem_id, record["id"])
        ).fetchone():
            raise ApiError("NOT_FOUND")
        conn.execute(
            "UPDATE scn_problems SET title=?,step_keys=?,current_practice=?,"
            "priority=?,updated_at=? WHERE id=? AND scenario_id=?",
            (*values, stamp, body.problem_id, record["id"]),
        )
    else:
        seq = conn.execute(
            "SELECT COALESCE(MAX(seq),0)+1 FROM scn_problems WHERE scenario_id=?", (record["id"],)
        ).fetchone()[0]
        if seq > 10:
            raise ApiError("PRECONDITION_FAILED", "每个场景最多登记十个业务问题。")
        conn.execute(
            "INSERT INTO scn_problems(scenario_id,seq,title,step_keys,"
            "current_practice,priority,created_by,created_at,updated_at) "
            "VALUES(?,?,?,?,?,?,?,?,?)",
            (record["id"], seq, *values, ctx.principal.user_id, stamp, stamp),
        )
    record_guide_entry(ctx, conn, record, body, 2, body.title, {"step_keys": body.step_keys})
    return InstanceResult(data=service.touch(conn, record))


@action("usage_save", "保存用法与答对标准", m.Usage, "scenario.build")
def usage(ctx: CapabilityContext, body: m.Usage) -> InstanceResult:
    conn, record = service.write(ctx, body)
    problems = {
        r[0]
        for r in conn.execute("SELECT id FROM scn_problems WHERE scenario_id=? AND status='active'", (record["id"],))
    }
    if set(body.problem_ids) - problems:
        raise ApiError("VALIDATION_FAILED", "请选择本场景的问题。")
    for ident in body.evidence_ids:
        service.attach(conn, ctx.principal, record, ident)
    stamp = db.now()
    values = (
        service.dump(body.problem_ids),
        body.question,
        body.usage_type,
        service.dump({"text": body.acceptance, "evidence_ids": body.evidence_ids}),
        service.dump([body.human_decisions]),
    )
    if body.usage_id:
        if not conn.execute(
            "SELECT id FROM scn_usages WHERE id=? AND scenario_id=?", (body.usage_id, record["id"])
        ).fetchone():
            raise ApiError("NOT_FOUND")
        conn.execute(
            "UPDATE scn_usages SET problem_ids=?,question=?,usage_type=?,"
            "acceptance=?,human_decisions=?,updated_at=? WHERE id=? AND scenario_id=?",
            (*values, stamp, body.usage_id, record["id"]),
        )
    else:
        seq = conn.execute(
            "SELECT COALESCE(MAX(seq),0)+1 FROM scn_usages WHERE scenario_id=?", (record["id"],)
        ).fetchone()[0]
        conn.execute(
            "INSERT INTO scn_usages(scenario_id,seq,problem_ids,question,"
            "usage_type,acceptance,human_decisions,created_by,created_at,updated_at) "
            "VALUES(?,?,?,?,?,?,?,?,?,?)",
            (record["id"], seq, *values, ctx.principal.user_id, stamp, stamp),
        )
    usage_id = (
        body.usage_id
        or conn.execute("SELECT id FROM scn_usages WHERE scenario_id=? AND seq=?", (record["id"], seq)).fetchone()[0]
    )
    existing = conn.execute("SELECT cq_id FROM scn_usages WHERE id=?", (usage_id,)).fetchone()[0]
    cq_id = body.cq_id or existing or ("CQ-USAGE-" + str(usage_id))
    if body.cq_id or not cq_id.startswith("CQ-USAGE-"):
        target = conn.execute(
            "SELECT check_spec,usage_id FROM competency_questions WHERE id=? AND module_id=? "
            "AND status='active' FOR UPDATE",
            (cq_id, record["module_id"]),
        ).fetchone()
        if not target or target["usage_id"] not in (None, usage_id):
            raise ApiError("VALIDATION_FAILED", "请选择本场景内尚未关联其他用法的必答问题。")
        visibility.visible_entity(
            conn,
            service.read_json(target["check_spec"])["entity_id"],
            scope=visibility.scope_for(conn, published_only=True),
        )
        if existing and existing != cq_id:
            conn.execute(
                "UPDATE competency_questions SET usage_id=NULL WHERE id=? AND usage_id=?", (existing, usage_id)
            )
        conn.execute("UPDATE competency_questions SET usage_id=? WHERE id=?", (usage_id, cq_id))
    else:
        conn.execute(
            "INSERT INTO competency_questions(id,module_id,question,usage_id,"
            "origin,kind,check_spec,expected,status,created_by,created_at,updated_at) "
            "VALUES(?,?,?,?,'usage','manual',?,?,'draft',?,?,?) ON DUPLICATE KEY UPDATE "
            "question=IF(status='draft',VALUES(question),question),expected=IF(status='draft',VALUES(expected),expected),updated_at=VALUES(updated_at)",
            (
                cq_id,
                record["module_id"],
                body.question,
                usage_id,
                service.dump({"evidence_ids": body.evidence_ids}),
                service.dump({"text": body.acceptance}),
                ctx.principal.user_id,
                stamp,
                stamp,
            ),
        )
    conn.execute("UPDATE scn_usages SET cq_id=? WHERE id=? AND scenario_id=?", (cq_id, usage_id, record["id"]))
    record_guide_entry(ctx, conn, record, body, 3, body.question, {"usage_id": usage_id})
    return InstanceResult(data=service.touch(conn, record))


def open_item(conn: db.Connection, record: dict, text: str, subject: dict) -> None:
    conn.execute(
        "INSERT INTO scn_open_items(scenario_id,type,subject,description,status,created_at) "
        "VALUES(?,'confirm',?,?,'open',?)",
        (record["id"], service.dump(subject), text, db.now()),
    )


@action("open_item_save", "登记或处理待确认事项", m.OpenItem, "scenario.build")
def save_open_item(ctx: CapabilityContext, body: m.OpenItem) -> InstanceResult:
    conn, record = service.write(ctx, body)
    if body.item_id:
        if not body.resolution and body.status != "open":
            raise ApiError("VALIDATION_FAILED", "请登记处理说明。")
        if not conn.execute(
            "SELECT id FROM scn_open_items WHERE id=? AND scenario_id=?", (body.item_id, record["id"])
        ).fetchone():
            raise ApiError("NOT_FOUND")
        conn.execute(
            "UPDATE scn_open_items SET description=?,resolution=?,status=?,resolved_at=? WHERE id=? AND scenario_id=?",
            (
                body.description,
                body.resolution,
                body.status,
                None if body.status == "open" else db.now(),
                body.item_id,
                record["id"],
            ),
        )
    else:
        open_item(conn, record, body.description, {"step": record["current_step"]})
    return InstanceResult(data=service.touch(conn, record))


def missing_for_step(conn: db.Connection, r: dict, step: int) -> str:
    if step == 1:
        if not (r["scope_in"] and r["goal"] and r["process_id"]):
            return "请补充目标、范围和业务全景。"
        flow = conn.execute("SELECT payload FROM entities WHERE id=?", (r["process_id"],)).fetchone()
        steps = service.read_json(flow[0]).get("steps", []) if flow else []
        if len(steps) < 3 or any(not s.get("actors") for s in steps):
            return "请说明至少三个办理步骤的经办方，或登记为待确认。"
    elif step == 2:
        if not conn.execute(
            "SELECT id FROM scn_problems WHERE scenario_id=? AND status='active' AND priority IS NOT NULL LIMIT 1",
            (r["id"],),
        ).fetchone():
            return "请在办理步骤上登记优先解决的问题。"
    elif step == 3:
        problems = {
            x[0]
            for x in conn.execute("SELECT id FROM scn_problems WHERE scenario_id=? AND status='active'", (r["id"],))
        }
        covered = {
            int(pid)
            for u in conn.execute(
                "SELECT problem_ids FROM scn_usages WHERE scenario_id=? AND status='active'", (r["id"],)
            )
            for pid in service.read_json(u[0])
        }
        if not problems or problems - covered:
            return "每个选中问题都需要记录用法、答对标准和须人判断的结论。"
    elif step == 4:
        ids = [r[0] for r in conn.execute("SELECT entity_id FROM scn_refs WHERE scenario_id=?", (r["id"],))]
        if not visibility.visible_entities(conn, ids, scope=visibility.scope_for(conn, published_only=True)):
            return "请关联能回答用法的已发布内容或记录当前局限。"
    return ""


@action("advance", "推进场景步骤", m.Advance, "scenario.build", "L2")
def advance(ctx: CapabilityContext, body: m.Advance) -> InstanceResult:
    conn, record = service.write(ctx, body)
    current = record["current_step"]
    if body.next_step > current + 1:
        raise ApiError("PRECONDITION_FAILED", "请依次核对途经的步骤，可将未决事项留待确认。")
    states = service.read_json(record["step_states"])
    lifecycle = record["lifecycle"]
    if body.next_step == current + 1:
        if current == 3:
            service.write(ctx, body, "scenario.manage")
            if not body.confirm:
                raise ApiError("PRECONDITION_FAILED", "开始补齐要素需要场景负责人确认。")
            lifecycle = "building"
        missing = missing_for_step(conn, record, current)
        if missing and not body.pending_reason:
            raise ApiError("PRECONDITION_FAILED", missing)
        if missing:
            open_item(conn, record, body.pending_reason, {"step": current, "missing": missing})
        states[str(current)] = "revisit" if missing else "done"
    states[str(body.next_step)] = "doing"
    conn.execute(
        "UPDATE scn_scenarios SET current_step=?,step_states=?,lifecycle=? WHERE id=?",
        (body.next_step, service.dump(states), lifecycle, record["id"]),
    )
    return InstanceResult(data=service.touch(conn, record))


@action("decide", "登记负责人的口径决定", m.Decision, "scenario.manage", "L2")
def decide(ctx: CapabilityContext, body: m.Decision) -> InstanceResult:
    conn, record = service.write(ctx, body, "scenario.manage")
    person = service.active_user(conn, ctx.principal, ctx.principal.user_id)
    conn.execute(
        "INSERT INTO scn_statements(id,module_id,scenario_id,speaker_id,"
        "speaker_label,context,text,origin,is_decision,created_at) "
        "VALUES(?,?,?,?,?,?,?,'decision',1,?)",
        (
            "STM-" + uuid.uuid4().hex[:20],
            record["module_id"],
            record["id"],
            person["id"],
            person["display_name"],
            body.context,
            body.text,
            db.now(),
        ),
    )
    return InstanceResult(data=service.touch(conn, record))


@action("member_invite", "邀请场景成员", m.Member, "scenario.manage", "L2")
def invite(ctx: CapabilityContext, body: m.Member) -> InstanceResult:
    conn, record = service.write(ctx, body, "scenario.manage")
    target = service.active_user(conn, ctx.principal, body.user_id)
    if target["role"] == "viewer" and body.role == "builder":
        raise ApiError("VALIDATION_FAILED", "查阅人员可作为业务贡献者加入。")
    prior = conn.execute(
        "SELECT role FROM scn_members WHERE user_id=? AND scenario_id=?", (body.user_id, record["id"])
    ).fetchone()
    if prior and prior[0] == "owner":
        raise ApiError("PRECONDITION_FAILED", "负责人需先完成交接。")
    service.membership(conn, record["id"], body.user_id, body.role, ctx.principal.user_id)
    return InstanceResult(data=service.touch(conn, record))


@action("member_remove", "移出场景成员", m.Transfer, "scenario.manage", "L2")
def remove(ctx: CapabilityContext, body: m.Transfer) -> InstanceResult:
    conn, record = service.write(ctx, body, "scenario.manage")
    row = conn.execute(
        "SELECT role,status FROM scn_members WHERE user_id=? AND scenario_id=?", (body.user_id, record["id"])
    ).fetchone()
    if not row or row["status"] != "active":
        raise ApiError("NOT_FOUND")
    if row["role"] == "owner" or body.user_id == record["maintainer_user_id"]:
        raise ApiError("PRECONDITION_FAILED", "请先完成负责人或维护人交接。")
    conn.execute(
        "UPDATE scn_members SET status='removed',ended_at=? WHERE user_id=? AND scenario_id=?",
        (db.now(), body.user_id, record["id"]),
    )
    return InstanceResult(data=service.touch(conn, record))


@action("ref_add", "关联本场景的内容", m.Adoption, "scenario.build")
def ref_add(ctx: CapabilityContext, body: m.Adoption) -> InstanceResult:
    conn, record = service.write(ctx, body)
    service.attach(conn, ctx.principal, record, body.entity_id)
    return InstanceResult(data=service.touch(conn, record))


@action("followup_save", "登记配套事项", m.Followup, "scenario.build")
def followup(ctx: CapabilityContext, body: m.Followup) -> InstanceResult:
    from datetime import date

    conn, record = service.write(ctx, body)
    service.active_user(conn, ctx.principal, body.owner_user_id)
    if body.due_date:
        try:
            date.fromisoformat(body.due_date)
        except ValueError as error:
            raise ApiError("VALIDATION_FAILED", "请填写完整的办理期限。") from error
    stamp = db.now()
    conn.execute(
        "INSERT INTO scn_followups(scenario_id,type,description,owner_user_id,due_date,created_at,updated_at) "
        "VALUES(?,'task',?,?,?,?,?)",
        (record["id"], body.title, body.owner_user_id, body.due_date or None, stamp, stamp),
    )
    return InstanceResult(data=service.touch(conn, record))


@action("migrate_project", "承接历史共建专题", m.MigrateProject, "build.edit", "L2")
def migrate_project(ctx: CapabilityContext, body: m.MigrateProject) -> InstanceResult:
    TenantTarget.require_local(ctx.principal, None)
    conn = ctx.require_transaction()
    project = visibility.visible_entity(conn, body.project_id, scope=visibility.scope_for(conn))
    if project["kind"] != "project" or project.get("payload", {}).get("project_mode") == "special_review":
        raise ApiError("NOT_FOUND")
    row = conn.execute("SELECT * FROM entities WHERE id=? FOR UPDATE", (body.project_id,)).fetchone()
    if row["version"] != body.version:
        raise ApiError("VERSION_CONFLICT")
    original = db.entity_json(row)
    return InstanceResult(
        data=service.create(
            ctx,
            original["title"],
            original["summary"] or original["title"],
            original["domain"] or "general",
            project=original,
        )
    )


@action("record_acceptance", "记录人工试跑与验收情况", m.Acceptance, "scenario.manage", "L2")
def acceptance(ctx: CapabilityContext, body: m.Acceptance) -> InstanceResult:
    conn, record = service.write(ctx, body, "scenario.manage")
    if record["current_step"] != 5:
        raise ApiError("PRECONDITION_FAILED", "请先完成前四步或登记未决事项后进入落地并入。")
    checks = [
        dict(r)
        for r in conn.execute(
            "SELECT id,last_result,blocking,last_run_at FROM competency_questions "
            "WHERE module_id=? AND status='active' ORDER BY id",
            (record["module_id"],),
        )
    ]
    missing = [missing_for_step(conn, record, i) for i in range(1, 5)]
    pending = [
        r[0]
        for r in conn.execute(
            "SELECT description FROM scn_open_items WHERE scenario_id=? AND status='open' ORDER BY id", (record["id"],)
        )
    ]
    consistent = not any(missing) and bool(record["maintainer_user_id"])
    status = (
        "passed"
        if checks and all(r["last_result"] == "pass" for r in checks) and consistent and not pending
        else "partial"
    )
    stamp = db.now()
    conn.execute(
        "INSERT INTO scn_acceptances(scenario_id,cq_results,trials,consistency,"
        "limitations,summary,definition_snapshot,status,created_by,created_at) "
        "VALUES(?,?,?,?,?,?,?,?,?,?)",
        (
            record["id"],
            service.dump(checks),
            service.dump({"manual": body.trial}),
            service.dump({"passed": consistent, "missing": [m for m in missing if m]}),
            service.dump(pending + ([body.limitations] if body.limitations else [])),
            body.trial,
            service.dump(
                {k: record[k] for k in ("title", "proposition", "goal", "scope_in", "scope_out", "state_version")}
            ),
            status,
            ctx.principal.user_id,
            stamp,
        ),
    )
    return InstanceResult(data={**service.touch(conn, record), "result": status})


@action("task_create", "创建场景任务", m.TaskStart, "scenario.build")
def new_task(ctx: CapabilityContext, body: m.TaskStart) -> InstanceResult:
    from backend import projects

    conn, record = service.write(ctx, body)
    user = service.task_recipient(conn, ctx.principal, record["id"], account_id=body.owner_user_id)
    template = projects.TYPE_MAP.get(body.task_type)
    if not template:
        raise ApiError("VALIDATION_FAILED", "请选择明确的任务类型。")
    task = elements.create_draft(
        conn,
        {
            "kind": "task",
            "title": body.title,
            "summary": body.instruction,
            "domain": record["domain_code"],
            "payload": {
                "task_type": body.task_type,
                "project_id": record["project_id"],
                "scenario_id": record["id"],
                "owner": user["display_name"],
                "owner_user_id": user["id"],
                "instruction": body.instruction,
                "priority": "normal",
                "delivery_note": "",
                "checklist": [{"item": t, "done": False, "required": True} for t in template["checks"]],
                "created_by": ctx.principal.user_id,
                "created_by_name": ctx.principal.username,
            },
        },
    )
    service.link_task(conn, record, task["id"])
    return InstanceResult(data={**service.touch(conn, record), "task_id": task["id"]})


@action("owner_transfer", "发起或接受负责人交接", m.Transfer, "scenario.contribute", "L2")
def transfer(ctx: CapabilityContext, body: m.Transfer) -> InstanceResult:
    conn, record = service.write(ctx, body, "scenario.contribute")
    target = service.active_user(conn, ctx.principal, body.user_id)
    if target["role"] == "viewer":
        raise ApiError("VALIDATION_FAILED", "该身份无法担任场景负责人。")
    membership = conn.execute(
        "SELECT role,status FROM scn_members WHERE scenario_id=? AND user_id=? FOR UPDATE", (record["id"], body.user_id)
    ).fetchone()
    if not membership or membership["status"] != "active" or membership["role"] == "owner":
        raise ApiError("VALIDATION_FAILED", "请选择另一位现有成员。")
    pending = service.read_json(record["checkup"]) if record["checkup"] else {}
    if body.user_id == ctx.principal.user_id and pending.get("transfer") == body.user_id:
        conn.execute("UPDATE scn_members SET role='builder' WHERE scenario_id=? AND role='owner'", (record["id"],))
        conn.execute(
            "UPDATE scn_members SET role='owner' WHERE scenario_id=? AND user_id=?", (record["id"], body.user_id)
        )
        conn.execute(
            "UPDATE ont_modules SET owner_user_id=?,updated_at=? WHERE id=?",
            (body.user_id, db.now(), record["module_id"]),
        )
        pending.pop("transfer")
    else:
        service.write(ctx, body, "scenario.manage")
        pending["transfer"] = body.user_id
    conn.execute("UPDATE scn_scenarios SET checkup=? WHERE id=?", (service.dump(pending), record["id"]))
    return InstanceResult(data=service.touch(conn, record))


@action("leave", "退出场景", m.ScenarioVersion, "scenario.contribute")
def leave(ctx: CapabilityContext, body: m.ScenarioVersion) -> InstanceResult:
    conn, record = service.write(ctx, body, "scenario.contribute")
    _, scope = service.scoped(conn, ctx.principal, record["id"])
    if scope.membership == "owner" or record["maintainer_user_id"] == ctx.principal.user_id:
        raise ApiError("PRECONDITION_FAILED", "请先转交负责人或维护人。")
    conn.execute(
        "UPDATE scn_members SET status='left',ended_at=? WHERE scenario_id=? AND user_id=?",
        (db.now(), record["id"], ctx.principal.user_id),
    )
    return InstanceResult(data=service.touch(conn, record))


def require_task(conn: db.Connection, ctx: CapabilityContext, body: m.TaskRef, mode: str) -> dict:
    from backend import projects

    TenantTarget.require_local(ctx.principal, None)
    task = projects._get(conn, body.task_id, "task", lock=mode != "read")
    if service.guard_asset(conn, task, mode) != body.scenario_id:
        raise ApiError("NOT_FOUND")
    return task


@read_capability("scenario.task_get", "查看任务办理清单", m.TaskRef, InstanceResult)
def get_task(ctx: CapabilityContext, body: m.TaskRef) -> InstanceResult:
    from backend import projects

    with closing(ctx.connection_factory()) as conn:
        task = require_task(conn, ctx, body, "read")
        info = projects.workspace_in(conn, task["id"], "task")
        record, scope = service.scoped(conn, ctx.principal, body.scenario_id)
        visible = visibility.visible_entities(
            conn, [o["target"] for o in info["objects"]], scope=visibility.scope_for(conn)
        )
        dossier = task["payload"]
        can_edit = service.can_edit_tasks(ctx.principal, scope)
        return InstanceResult(
            data={
                "id": task["id"],
                "title": task["title"],
                "status": task["status"],
                "version": task["version"],
                "scene_title": record["title"],
                "owner": dossier.get("owner", ""),
                "instruction": dossier.get("instruction", task["summary"]),
                "delivery_note": dossier.get("delivery_note", ""),
                "checklist": projects._checks(task),
                "objects": [
                    {k: o[k] for k in ("target", "kind", "title", "role", "done")}
                    for o in info["objects"]
                    if o["target"] in visible
                ],
                "missing": info["missing"],
                "can_edit": can_edit,
                "task_assignees": (
                    info.get("task_assignees") or service.task_assignees(conn, ctx.principal, record["id"])
                )
                if can_edit
                else [],
                **({"owner_user_id": dossier.get("owner_user_id")} if can_edit else {}),
                "can_review": "review.decide" in ctx.permissions and info["can_review"],
            }
        )


@action("task_save", "保存任务核对清单", m.TaskSave, "scenario.build")
def save_task(ctx: CapabilityContext, body: m.TaskSave) -> InstanceResult:
    from backend import projects

    conn = ctx.require_transaction()
    task = require_task(conn, ctx, body, "edit")
    projects.edit_task_in(
        conn,
        task["id"],
        {
            "version": body.version,
            "checklist": [{"done": done} for done in body.checklist],
            "delivery_note": body.delivery_note,
            **({"owner_user_id": body.owner_user_id} if body.owner_user_id else {}),
        },
    )
    return InstanceResult(data={"id": task["id"]})


@action("task_link", "关联任务办理对象", m.TaskLink, "scenario.build")
def task_link(ctx: CapabilityContext, body: m.TaskLink) -> InstanceResult:
    from backend import projects

    conn = ctx.require_transaction()
    task = require_task(conn, ctx, body, "edit")
    visibility.visible_entity(conn, body.entity_id, scope=visibility.scope_for(conn))
    projects.link_object_in(conn, task["id"], {"version": body.version, "role": body.role, "target_id": body.entity_id})
    return InstanceResult(data={"id": task["id"]})


@action("task_act", "办理场景任务", m.TaskAction, "scenario.build", "L2")
def act_task(ctx: CapabilityContext, body: m.TaskAction) -> InstanceResult:
    from backend import projects

    conn = ctx.require_transaction()
    task = require_task(conn, ctx, body, "edit")
    projects.task_action_in(conn, task["id"], body.model_dump(include={"version", "reason", "action"}))
    return InstanceResult(data={"id": task["id"]})


@mutation("scenario.task_decide", "独立复核场景任务", m.TaskReview, "review.decide", confirm="L3")
def review_task(ctx: CapabilityContext, body: m.TaskReview) -> InstanceResult:
    from backend import projects

    conn = ctx.require_transaction()
    task = require_task(conn, ctx, body, "review")
    projects.task_action_in(conn, task["id"], body.model_dump(include={"version", "reason", "action"}))
    return InstanceResult(data={"id": task["id"]})


@read_capability(
    "scenario.historical", "查看可承接的历史共建专题", EmptyInput, InstanceResult, permissions=["build.edit"]
)
def historical(ctx: CapabilityContext, _body: EmptyInput) -> InstanceResult:
    TenantTarget.require_local(ctx.principal, None)
    with closing(ctx.connection_factory()) as conn:
        where, args = visibility.scope_for(conn).predicate("e")
        rows = conn.execute(
            "SELECT e.id,e.title,e.version FROM entities e LEFT JOIN scn_scenarios s ON s.project_id=e.id "
            "WHERE s.id IS NULL AND e.kind='project' AND e.status!='archived' AND "
            "COALESCE(JSON_UNQUOTE(JSON_EXTRACT(e.payload,'$.project_mode')),'asset_build')='asset_build' AND "
            + where
            + " ORDER BY e.updated_at DESC,e.id LIMIT 100",
            args,
        )
        return InstanceResult(data={"items": [dict(r) for r in rows]})
