"""Find actual missing evidence and attach the scenario's acceptance to an independently reviewed release."""

from contextlib import closing
from typing import get_args

from backend import db
from backend.capabilities.context import CapabilityContext, TenantTarget
from backend.capabilities.scenario_models import (
    DraftKind,
    Requirement,
    ScenarioDraftTarget,
    ScenarioId,
    ScenarioVersion,
)
from backend.core.errors import ApiError
from backend.domains import consultations, guide_questions
from backend.domains import scenarios as sc
from backend.kernel import elements, releases
from backend.security import visibility
from backend.security.context import Principal
from backend.security.permissions import PermissionScope, permissions_for

KINDS = {"basis": "knowledge", "check": "rule", "compute": "data", "advise": "knowledge"}
LABELS = {"basis": "原文依据", "check": "适用规则", "compute": "计算口径", "advise": "经验依据"}


def member_scene(conn: db.Connection, ctx: CapabilityContext, cid: str) -> tuple[dict, PermissionScope]:
    TenantTarget.require_local(ctx.principal, None)
    scene, scope = sc.scoped(conn, ctx.principal, cid)
    if not scope.membership:
        raise ApiError("NOT_SCENARIO_MEMBER")
    return scene, scope


def missing_requirement(usage: dict) -> dict:
    title = LABELS[usage["usage_type"]] + " · " + usage["question"]
    return {
        "id": None,
        "usage_ids": [usage["id"]],
        "kind": KINDS[usage["usage_type"]],
        "title": title if len(title) <= 100 else title[:99] + "…",
        "core": True,
        "status": "missing",
        "candidates": [],
        "entity_id": None,
        "fill_plan": None,
    }


def accepts_draft(gap: dict) -> bool:
    return (
        gap["kind"] in get_args(DraftKind)
        and gap["status"] in {"missing", "verify", "drafting"}
        and not gap["entity_id"]
        and not sc.read_json(gap["candidates"])
    )


def requirement_map(conn: db.Connection, scene: dict) -> list[dict]:
    saved = [
        dict(r) | {"usage_ids": sc.read_json(r["usage_ids"])}
        for r in conn.execute("SELECT * FROM scn_requirements WHERE scenario_id=? ORDER BY id", (scene["id"],))
    ]
    represented = {uid for row in saved for uid in row["usage_ids"]}
    for row in conn.execute(
        "SELECT id,question,usage_type FROM scn_usages WHERE scenario_id=? AND status='active' ORDER BY seq",
        (scene["id"],),
    ):
        if row["id"] not in represented:
            saved.append(missing_requirement(row))
    ids = {r["entity_id"] for r in saved if r["entity_id"]}
    for r in saved:
        r["candidates"] = sc.read_json(r.get("candidates")) or []
        ids.update(v["id"] for v in r["candidates"] if v.get("id"))
    exposed = visibility.scenario_references(conn, scene["id"], ids)
    for r in saved:
        pinned = r["candidates"]
        r["can_create_draft"] = accepts_draft(r) and scene["lifecycle"] in {"drafting", "building"}
        item = exposed.get(r["entity_id"])
        r["entity_title"] = item["title"] if item else None
        r["candidates"] = [v for v in pinned if v.get("id") in exposed]
        if r["entity_id"] and not item:
            r.update(entity_id=None, status="verify")
        elif (
            item
            and r["status"] == "reuse"
            and (
                item["status"] != "published"
                or any(v.get("id") == item["id"] and v.get("version") != item["version"] for v in pinned)
            )
        ):
            r["status"] = "verify"
    return saved


def gaps(ctx: CapabilityContext, body: ScenarioId) -> dict:
    with closing(ctx.connection_factory()) as conn:
        scene, scope = member_scene(conn, ctx, body.scenario_id)
        items = requirement_map(conn, scene)
        if "scenario.build" not in permissions_for(ctx.principal, scope):
            for item in items:
                item["can_create_draft"] = False
        return {
            "scenario_id": scene["id"],
            "version": scene["state_version"],
            "items": items,
            "total": len(items),
            "missing": sum(x["status"] in {"missing", "verify"} and bool(x["core"]) for x in items),
        }


def save_requirement(ctx: CapabilityContext, body: Requirement) -> dict:
    conn, scene = sc.write(ctx, body)
    return store_requirement(conn, ctx.principal, scene, body)


def create_draft(conn: db.Connection, actor: Principal, target: ScenarioDraftTarget, values: dict) -> tuple[dict, dict]:
    scene, asset = elements.create_for_scenario(conn, values, target)
    if target.requirement_id is None and target.usage_id is None:
        sc.attach(conn, actor, scene, asset["id"])
        return asset, sc.touch(conn, scene)
    if target.requirement_id is not None:
        row = conn.execute(
            "SELECT * FROM scn_requirements WHERE id=? AND scenario_id=? FOR UPDATE",
            (target.requirement_id, scene["id"]),
        ).fetchone()
        if not row:
            raise ApiError("NOT_FOUND")
        gap = dict(row) | {"usage_ids": sc.read_json(row["usage_ids"])}
    else:
        usage = conn.execute(
            "SELECT id,question,usage_type FROM scn_usages WHERE id=? AND scenario_id=? AND status='active' FOR UPDATE",
            (target.usage_id, scene["id"]),
        ).fetchone()
        if not usage:
            raise ApiError("NOT_FOUND")
        if conn.execute(
            "SELECT id FROM scn_requirements WHERE scenario_id=? AND JSON_CONTAINS(usage_ids,?) LIMIT 1 FOR UPDATE",
            (scene["id"], sc.dump(target.usage_id)),
        ).fetchone():
            raise ApiError("VERSION_CONFLICT")
        gap = missing_requirement(usage)
    if not accepts_draft(gap) or gap["kind"] != asset["kind"]:
        raise ApiError("VERSION_CONFLICT", "该缺口已变更，请重新核对。")
    body = Requirement(
        scenario_id=scene["id"],
        version=scene["state_version"],
        requirement_id=gap["id"],
        usage_ids=gap["usage_ids"],
        kind=gap["kind"],
        title=gap["title"],
        core=bool(gap["core"]),
        status="drafting",
        entity_id=asset["id"],
        plan=gap.get("fill_plan"),
        reason=gap.get("exclude_reason") or "",
    )
    return asset, store_requirement(conn, actor, scene, body)


def store_requirement(conn: db.Connection, actor: Principal, scene: dict, body: Requirement) -> dict:
    for ident in body.usage_ids:
        if not conn.execute(
            "SELECT id FROM scn_usages WHERE id=? AND scenario_id=? AND status='active'", (ident, scene["id"])
        ).fetchone():
            raise ApiError("NOT_FOUND")
    if body.status in {"reuse", "drafting"}:
        if not body.entity_id:
            raise ApiError("VALIDATION_FAILED")
        element = sc.attach(conn, actor, scene, body.entity_id)
        if element["kind"] != body.kind or (body.status == "reuse" and element["status"] != "published"):
            raise ApiError("PRECONDITION_FAILED", "复用项须指向匹配类型的已发布要素。")
    elif body.entity_id:
        raise ApiError("VALIDATION_FAILED")
    if body.status == "excluded" and not body.reason:
        raise ApiError("VALIDATION_FAILED", "排除需求需要说明原因。")
    fields = (
        sc.dump(list(dict.fromkeys(body.usage_ids))),
        body.kind,
        body.title,
        body.core,
        body.status,
        body.entity_id,
        body.plan,
        body.reason,
        db.now(),
    )
    if body.requirement_id:
        row = conn.execute(
            "SELECT id FROM scn_requirements WHERE id=? AND scenario_id=? FOR UPDATE",
            (body.requirement_id, scene["id"]),
        ).fetchone()
        if not row:
            raise ApiError("NOT_FOUND")
        conn.execute(
            "UPDATE scn_requirements SET usage_ids=?,kind=?,title=?,core=?,"
            "status=?,entity_id=?,fill_plan=?,exclude_reason=?,updated_at=? WHERE id=?",
            (*fields, row["id"]),
        )
        ident = row["id"]
    else:
        ident = conn.execute(
            "INSERT INTO scn_requirements(usage_ids,kind,title,core,status,"
            "entity_id,fill_plan,exclude_reason,updated_at,scenario_id,origin) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,'user')",
            (*fields, scene["id"]),
        ).lastrowid
    conn.execute(
        "UPDATE scn_requirements SET candidates=? WHERE id=?",
        (sc.dump([{"id": element["id"], "version": element["version"]}] if body.entity_id else []), ident),
    )
    return sc.touch(conn, scene) | {"requirement_id": ident}


def gate(conn: db.Connection, scene: dict) -> dict:
    sid = scene["id"]
    items = requirement_map(conn, scene)
    acceptance = conn.execute(
        "SELECT * FROM scn_acceptances WHERE scenario_id=? ORDER BY id DESC LIMIT 1", (sid,)
    ).fetchone()
    questions = conn.execute(
        "SELECT last_result,last_run_at FROM competency_questions WHERE module_id=? AND status='active' AND blocking=1",
        (scene["module_id"],),
    ).fetchall()
    current = conn.execute(
        "SELECT count(*) FROM scn_open_items WHERE scenario_id=? AND status='open'", (sid,)
    ).fetchone()[0]
    actions = conn.execute(
        "SELECT count(*) FROM scn_followups WHERE scenario_id=? AND status='open' AND blocking=1", (sid,)
    ).fetchone()[0]
    checks = [
        ("step", "已经进入第五步", scene["current_step"] == 5),
        (
            "questions",
            "有实测通过的必答问题",
            bool(questions) and all(x["last_result"] == "pass" and x["last_run_at"] for x in questions),
        ),
        ("trial", "已留存试跑与一致性验收", bool(acceptance and acceptance["status"] == "passed")),
        (
            "requirements",
            "核心要素已有依据",
            bool(items) and all(not i["core"] or i["status"] in {"reuse", "excluded"} for i in items),
        ),
        ("open", "待确认与阻断事项已处理", not current and not actions),
    ]
    return {
        "passed": all(v for _, _, v in checks),
        "checks": [{"key": k, "label": t, "passed": bool(v)} for k, t, v in checks],
        "acceptance_id": acceptance["id"] if acceptance else None,
    }


def merge_check(ctx: CapabilityContext, body: ScenarioId) -> dict:
    with closing(ctx.connection_factory()) as conn:
        scene, _ = member_scene(conn, ctx, body.scenario_id)
        return gate(conn, scene) | {"scenario_id": scene["id"], "version": scene["state_version"]}


def submit(ctx: CapabilityContext, body: ScenarioVersion) -> dict:
    conn, scene = sc.write(ctx, body, "scenario.manage")
    result = gate(conn, scene)
    if not result["passed"]:
        raise ApiError("GATE_NOT_PASSED", details={"checks": result["checks"]})
    if scene["lifecycle"] != "building":
        raise ApiError("PRECONDITION_FAILED")
    release = releases.create_draft(conn, ctx.principal, scene["module_id"], changelog=body.summary)
    if release.get("no_changes"):
        raise ApiError("PRECONDITION_FAILED", "当前版本与已发布内容一致。")
    conn.execute("UPDATE scn_scenarios SET lifecycle='merging' WHERE id=?", (scene["id"],))
    conn.execute(
        "UPDATE scn_acceptances SET "
        "definition_snapshot=JSON_SET(definition_snapshot,'$.merge_release_id',?,'$.merge_scene_version',?) WHERE id=?",
        (release["id"], scene["state_version"] + 1, result["acceptance_id"]),
    )
    changes = sc.touch(conn, scene)
    candidate = releases.submit(conn, ctx.principal, release["id"])
    db.log(conn, scene["project_id"], "提交场景并入审核", release["id"])
    return changes | {"release_id": candidate["id"], "status": candidate["status"]}


def guide(ctx: CapabilityContext, body: ScenarioId) -> dict:
    dossier = sc.dossier(ctx, body.scenario_id)
    if not dossier.get("membership"):
        raise ApiError("NOT_SCENARIO_MEMBER")
    step = dossier["current_step"]
    requirements = gaps(ctx, body) if step == 4 else {}
    state = merge_check(ctx, body) if step == 5 else {}
    if any(
        snapshot.get("version", dossier["state_version"]) != dossier["state_version"]
        for snapshot in (requirements, state)
    ):
        raise ApiError("VERSION_CONFLICT")
    topic, question, operation = guide_questions.next_question(
        dossier, requirements.get("items", []), state.get("checks", [])
    )
    can_build = "scenario.build" in dossier["permissions"]
    can_contribute = "scenario.contribute" in dossier["permissions"]
    alternatives = [{"mode": "text", "label": "用自己的话说"}]
    if dossier["refs"]:
        alternatives.append({"mode": "material", "label": "从已关联的材料说明"})
    if can_contribute and any(
        m["status"] == "active" and m["user_id"] != ctx.principal.user_id for m in dossier["members"]
    ):
        alternatives.append({"mode": "ask", "label": "请一位成员回答"})
    if not can_build and operation not in {"scenario.get", "scenario.merge_check", "scenario.gap_analyze"}:
        operation = "scenario.guide_record" if can_contribute else "scenario.get"
    if operation == "scenario.merge_submit" and "scenario.manage" not in dossier["permissions"]:
        operation = "scenario.merge_check"
    return {
        "scenario_id": dossier["id"],
        "title": dossier["title"],
        "step": step,
        "version": dossier["state_version"],
        "topic": topic,
        "question": question,
        "next_capability": operation,
        "answer_field": topic if operation == "scenario.save" else None,
        "alternatives": alternatives,
        "known": {
            "steps": len(dossier["steps"]),
            "problems": len(dossier["problems"]),
            "usages": len(dossier["usages"]),
            "references": len(dossier["refs"]),
        },
        "permissions": dossier["permissions"],
    }


def narrative(ctx: CapabilityContext, body: ScenarioVersion) -> dict:
    conn, scene = sc.write(ctx, body, "scenario.contribute")
    if body.entity_id:
        r = visibility.visible_entity(conn, body.entity_id)
        if r["kind"] not in {"material", "knowledge", "data", "dataset", "rule"}:
            raise ApiError("VALIDATION_FAILED")
        evidence = {"entity_id": r["id"], "version": r["version"]}
    else:
        evidence = {}
    if body.answer_field:
        sc.write(ctx, body, "scenario.build")
        current = guide_questions.boundary(scene)
        if (
            scene["current_step"] != 1
            or scene["lifecycle"] not in {"drafting", "building"}
            or not current
            or current[0] != body.answer_field
        ):
            raise ApiError("VERSION_CONFLICT", "当前要核对的事项已经变化，请按最新问题办理。")
        text = body.text.strip()
        if not text or len(text) > 500:
            raise ApiError("VALIDATION_FAILED", "请用 1 至 500 字说明本项。")
        evidence["field"] = current[0]
    sid = consultations.statement(conn, ctx, scene, body.text, sc.STEPS[scene["current_step"] - 1], evidence, "guide")
    if body.answer_field:
        # The column comes exclusively from the server's fixed set of boundary questions.
        state = sc.read_json(scene["checkup"]) if scene["checkup"] else {}
        state.setdefault("guide_answers", {})[body.answer_field] = sid
        conn.execute(
            f"UPDATE scn_scenarios SET {body.answer_field}=?,checkup=? WHERE id=?",
            (body.text.strip(), sc.dump(state), scene["id"]),
        )
    return sc.touch(conn, scene) | {"statement_id": sid}


def reopen(ctx: CapabilityContext, body: ScenarioVersion) -> dict:
    conn, scene = sc.write(ctx, body, "scenario.manage")
    if scene["lifecycle"] != "merging":
        raise ApiError("PRECONDITION_FAILED")
    row = conn.execute(
        "SELECT r.id,r.status FROM scn_acceptances a JOIN ont_releases r ON "
        "r.id=JSON_UNQUOTE(JSON_EXTRACT(a.definition_snapshot,"
        "'$.merge_release_id')) WHERE a.scenario_id=? AND r.module_id=? ORDER BY a.id DESC LIMIT 1 FOR UPDATE",
        (scene["id"], scene["module_id"]),
    ).fetchone()
    if not row or row["status"] != "candidate":
        raise ApiError("VERSION_CONFLICT")
    conn.execute("UPDATE ont_releases SET status='discarded' WHERE id=?", (row["id"],))
    conn.execute("UPDATE scn_scenarios SET lifecycle='building' WHERE id=?", (scene["id"],))
    db.log(conn, scene["project_id"], "撤回场景发布候选", body.summary)
    return sc.touch(conn, scene) | {"release_id": row["id"], "status": "discarded"}
