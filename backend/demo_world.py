"""Build the synthetic world through the same signed scenario, publication and federation services as the UI."""

import asyncio
import hashlib
import json
from contextlib import closing

from fastapi import HTTPException

from backend import db, demo_blueprints, demo_catalog, provenance
from backend import demo_pack as pack
from backend.assistant import models, orchestrator
from backend.assistant import store as conversations
from backend.domains import reviews
from backend.domains.federation import governance
from backend.domains.federation.common import control, unpack
from backend.security import demo_space, store
from backend.security.context import Principal, use_context


def inventory(person: Principal) -> dict[str, dict]:
    """Stable business versions. Running a question or opening a report is not an edit."""
    statements = (
        (
            "entity",
            "SELECT e.id,e.title,e.version,em.element_key,em.subtype,em.sensitivity,e.status "
            "FROM entities e LEFT JOIN entity_meta em ON e.id=em.entity_id",
        ),
        ("scenario", "SELECT id,title,state_version,lifecycle FROM scn_scenarios"),
        (
            "report",
            "SELECT id,CASE WHEN visibility='private' THEN '私有成果' ELSE title END AS title,"
            "current_version,visibility,status FROM artifacts",
        ),
        ("binding", "SELECT id,object_type_id AS title,version,status FROM ont_bindings"),
        ("question", "SELECT id,question AS title,updated_at,status FROM competency_questions"),
    )
    with use_context(person), closing(db.connect()) as conn:
        return {
            group + "/" + row["id"]: {
                "title": row["title"],
                "version": hashlib.sha256(json.dumps(dict(row), sort_keys=True, default=str).encode()).hexdigest(),
            }
            for group, sql in statements
            for row in conn.execute(sql)
        }


def changes(original: dict, current: dict) -> list[dict]:
    return [
        {"item": key, "title": val["title"], "change": "modified" if key in original else "added"}
        for key, val in current.items()
        if original.get(key) != val
    ]


def files() -> dict:
    manifest = json.loads((pack.PACK / "manifest.json").read_text(encoding="utf-8"))
    for rel, info in manifest["files"].items():
        if hashlib.sha256((pack.PACK / rel).read_bytes()).hexdigest() != info["sha256"]:
            raise HTTPException(409, "演示数据包有文件与清单不符。")
    return manifest


def setting(person: Principal, key: str, value: dict | None = None) -> dict:
    with use_context(person), closing(db.connect()) as conn, conn:
        if value is not None:
            conn.execute(
                "INSERT INTO org_settings VALUES(?,?,?,?) ON DUPLICATE KEY UPDATE value=VALUES(value),"
                "updated_by=VALUES(updated_by),updated_at=VALUES(updated_at)",
                (key, json.dumps(value, ensure_ascii=False), person.user_id, db.now()),
            )
        row = conn.execute("SELECT value FROM org_settings WHERE setting_key=?", (key,)).fetchone()
        return json.loads(row[0]) if row else {}


def complete_scene(builder: Principal, reviewer: Principal, analyst: Principal, scenario: str, material: str) -> str:
    def get() -> dict:
        return pack.invoke(builder, "scenario.get", {"scenario_id": scenario})

    def act(op: str, **values: object) -> dict:
        return pack.invoke(
            builder, "scenario." + op, {"scenario_id": scenario, "version": get()["state_version"], **values}
        )

    snap = get()
    if snap["lifecycle"] == "online":
        return snap["module_id"]
    questions = pack.invoke(analyst, "cq.list", {"module_id": snap["module_id"]})["items"]
    if len(questions) < 5:
        raise HTTPException(409, "场景资料缺少五项实测问题。")
    q = next((v for v in questions if v["kind"] == "rule"), questions[0])
    if snap["current_step"] == 1:
        title = snap["title"].removeprefix("【演示】")
        act(
            "save",
            proposition="怎样对照原始资料完成" + title + "？",
            goal="按原始条款和记录逐项复算" + title + "。",
            scope_in="观察日内本机构获准使用的制度、已发布定义与台账。",
            scope_out="其他机构未共享的明细。",
            start_event="经办人提交需要核对的业务记录。",
            end_result="独立复核人签署意见并留存可回查的出处。",
            maintainer_user_id=builder.user_id,
        )
        act(
            "panorama_update",
            steps=[
                {"key": k, "name": n, "actor": a, "confirmed": True}
                for k, n, a in (
                    ("receive", "登记业务依据", "业务经办岗"),
                    ("check", title, "核对岗"),
                    ("review", "复核并交付结论", "独立复核岗"),
                )
            ],
            source_id=material,
        )
        act("advance", next_step=2)
    if get()["current_step"] == 2:
        if not get()["problems"]:
            act(
                "problem_save",
                title=q["question"],
                step_keys=["check"],
                priority=1,
                current_practice="逐项对照已发布口径，保留无法核实的记录。",
            )
        act("advance", next_step=3)
    if get()["current_step"] == 3:
        if not get()["usages"]:
            act(
                "usage_save",
                problem_ids=[get()["problems"][0]["id"]],
                question=q["question"],
                usage_type="check",
                cq_id=q["id"],
                acceptance="按观察日重算并与标准答案比较，返回原始记录和出处。",
                human_decisions="核对岗根据原件判断是否需要补件。",
                evidence_ids=[q["entity_id"]],
            )
        act("advance", next_step=4, confirm=True)
    if get()["current_step"] == 4:
        gaps = pack.invoke(builder, "scenario.gap_analyze", {"scenario_id": scenario})
        if gaps["missing"]:
            act(
                "requirement_update",
                usage_ids=[get()["usages"][0]["id"]],
                kind=q["kind"],
                title=q["question"],
                status="reuse",
                entity_id=q["entity_id"],
            )
        act("advance", next_step=5)
    regression = pack.invoke(analyst, "cq.regress", {"module_id": snap["module_id"]})
    if regression["passed"] != regression["total"]:
        raise HTTPException(409, "场景回归出现与数据包标准答案不一致的项目。")
    if get()["lifecycle"] != "merging":
        receipt = act(
            "record_acceptance",
            trial="按观察日运行本场景全部必答问题，逐项核对标准答案与执行回执。",
            limitations="当前使用合成资料；结论限定在已提供的材料和观察日内。",
        )
        if receipt["result"] != "passed":
            raise HTTPException(409, "场景验收尚有未结事项。")
        release = act("merge_submit", summary="发布已通过实测和独立复核的演示场景。")["release_id"]
    else:
        with use_context(builder), closing(db.connect()) as conn:
            release = conn.execute(
                "SELECT id FROM ont_releases WHERE module_id=? AND status='review' ORDER BY created_at DESC LIMIT 1",
                (snap["module_id"],),
            ).fetchone()[0]
    pack.invoke(reviewer, "release.publish", {"release_id": release})
    return snap["module_id"]


def publish_comparisons(
    org: str, builder: Principal, reviewer: Principal, module: str, *, preserve: bool = True
) -> None:
    for body, document, needle in demo_catalog.comparative_assets(org):
        with use_context(builder):
            _, refs = pack._reference(org, document, preserve=preserve)
        body["payload"]["source_refs"] = [
            next((r for r in refs["all"] if needle in r.get("quote", "")), refs["all"][0])
        ]
        pack._asset(body, builder, reviewer, None if module == "MOD-DEFAULT" else module, preserve=preserve)


def group_core(owner: Principal, reviewer: Principal) -> str:
    def core(who: Principal, action: str, **values: object) -> dict:
        return pack.invoke(
            who, "groupcore.manage", {"action": action, "reason": "按演示基线独立核对集团通用定义与原件。", **values}
        )

    core(owner, "prepare")
    with use_context(owner), closing(db.connect()) as conn:
        current = conn.execute("SELECT current_release_id FROM ont_modules WHERE id='MOD-GROUP-CORE'").fetchone()
    if current and current[0]:
        return current[0]
    for key, _, _ in (*governance.STANDARDS, *governance.TERMS):
        result = core(owner, "draft", key=key)
        ident = result["entity_id"]
        with use_context(owner), closing(db.connect()) as conn:
            entity = db.entity_json(conn.execute("SELECT * FROM entities WHERE id=?", (ident,)).fetchone())
        if entity["status"] == "draft":
            entity = pack.invoke(
                owner,
                "element.submit_draft",
                {"entity_id": ident, "version": entity["version"], "reason": "核对标准依据。"},
            )["entity"]
        if entity["status"] == "review":
            with use_context(reviewer):
                reviews.decide(ident, "approve_publish", entity["version"], "独立核对集团标准术语或业务接口。")
    publish_comparisons("hq", owner, reviewer, "MOD-GROUP-CORE")
    release = core(owner, "submit_release")
    core(reviewer, "publish", release_id=release["id"])
    return release["id"]


def prep_report(analyst: Principal) -> dict:
    from backend.domains.artifacts import service

    key = "demo_refund_report"
    memo = setting(analyst, key)
    reason = "依据观察日的履约保证金台账，分别列出逾期未退与待核实记录。"
    with use_context(analyst):
        if memo.get("id"):
            with closing(db.connect()) as conn:
                exists = conn.execute("SELECT id FROM artifacts WHERE id=?", (memo["id"],)).fetchone()
            if exists:
                current = service.get(memo["id"])
                return {"id": current["id"], "version": current["current_version"]}
        if not memo:
            cid = conversations.create(
                analyst, models.ConversationStart(assistant="analyst", title="履约保证金核查底稿")
            )["id"]
            memo = setting(analyst, key, {"conversation": cid})
        cid = memo["conversation"]
        run = conversations.post(
            analyst,
            models.Turn(
                conversation_id=cid,
                text=reason,
                client_token="world-refund-v2",
                request=models.ToolRequest(
                    capability="rule.evaluate", arguments={"entity_id": "DEMO14-CON-rule-refund", "as_of": "2026-11-01"}
                ),
            ),
        )
        asyncio.run(orchestrator.run(run["id"]))
        with closing(db.connect()) as conn:
            row = conn.execute("SELECT id FROM ag_receipts WHERE run_id=? ORDER BY id LIMIT 1", (run["id"],)).fetchone()
        if not row:
            raise HTTPException(409, "保证金实测尚未生成回执。")
        handle = pack.invoke(analyst, "analysis.open", {"conversation_id": cid, "receipt_id": row[0]})
        artifact = pack.invoke(
            analyst,
            "artifact.compose",
            {
                "conversation_id": cid,
                "handle": handle["handle"],
                "title": "【演示】保证金核查报告",
                "template": "check_report",
            },
        )
        target = {"artifact_id": artifact["id"], "expected_version": artifact["version"]}
        pack.invoke(analyst, "artifact.finalize", target)
        pack.invoke(analyst, "artifact.share", target)
        for fmt in ("html", "docx", "xlsx", "md"):
            if not service.download(artifact["id"], artifact["version"], fmt):
                raise HTTPException(409, "预置成果缺少已渲染的文件。")
        return setting(analyst, key, {**memo, "id": artifact["id"], "version": artifact["version"]})


def enroll(origin: Principal, tenant: str, admin: Principal, reviewer: Principal, officer: Principal) -> dict:
    with use_context(admin), closing(db.connect()) as conn:
        common = conn.execute("SELECT current_release_id FROM ont_modules WHERE id='MOD-DEFAULT'").fetchone()[0]
    if not common:
        draft = pack.invoke(
            admin, "release.create_draft", {"module_id": "MOD-DEFAULT", "changelog": "发布机构演示公共部分。"}
        )
        pack.invoke(admin, "release.submit", {"release_id": draft["id"]})
        pack.invoke(reviewer, "release.publish", {"release_id": draft["id"]})
    with use_context(admin), closing(db.connect()) as conn:
        parts = [
            {"module_id": r[0], "release_id": r[1]}
            for r in conn.execute(
                "SELECT id,current_release_id FROM ont_modules WHERE current_release_id IS NOT NULL "
                "AND module_type IN ('org_common','scenario') ORDER BY id"
            )
        ]
    prior = setting(admin, "demo_enrollment")
    if prior.get("status") == "published":
        return prior
    if prior.get("id"):
        batch = pack.invoke(admin, "alignment.suggest", {"batch_id": prior["id"]})
    else:
        batch = pack.invoke(
            admin, "fedmodule.register", {"parts": parts, "reason": "按已核对的本地发布版本登记演示机构各组成部分。"}
        )
        setting(admin, "demo_enrollment", {"id": batch["batch_id"]})
    bid = batch["batch_id"]

    def act(who: Principal, op: str, **detail: object) -> dict:
        live = pack.invoke(admin, "alignment.suggest", {"batch_id": bid})
        return pack.invoke(
            who,
            op,
            {"batch_id": bid, "revision": live["revision"], "reason": "对照源机构业务定义、单位和适用范围。", **detail},
        )

    if batch["stage"] != "published":
        reviewed = set()
        for c in batch["conflicts"]:
            if c["status"] == "open":
                ref = c["refs"]
                key = ref["target"]
                method, note = "exception", "已核对双方发布版本，定义或适用范围不同，保留本地口径。"
                if key == "gross_net_contract":
                    note = "本地按含税万元，集团按不含税元计量，须取得逐份合同税额才能折算。"
                elif key == "approval_threshold":
                    note = "本地十万元启动审批，集团二十万元，保留机构较严格的审批要求。"
                elif key == "payer_account":
                    note = "本地为收款方开户账户，集团为付款方账户，必须分别解释。"
                elif c["type"] == "SYNONYM" and ref["local_definition"] == ref["target_definition"]:
                    method, note = "map_local", "双方原件定义、业务对象和单位一致，保留本地名称供追溯。"
                act(admin, "conflict.propose", conflict_id=c["id"], resolution=method, reason=note)
            reviewed.add(c["refs"]["alignment_id"])
        for a in batch["alignments"]:
            if a["status"] == "candidate" and a["id"] not in reviewed:
                # Coinciding identifiers alone do not establish semantic equivalence.
                act(
                    admin,
                    "alignment.accept",
                    alignment_id=a["id"],
                    relation="close",
                    difference="保留机构发布版本的原有字段与适用范围。",
                )
        if batch["stage"] != "reviewing":
            act(admin, "fedmodule.submit")
        act(officer, "onboarding.review", decision="publish")
    with demo_space.baseline_actor(origin, tenant, "institution_reviewer") as second:
        for part in parts:
            with control(admin) as conn:
                row = conn.execute(
                    "SELECT sharing_level,policy FROM fed_modules WHERE tenant_id=? "
                    "AND module_id=? AND status='published'",
                    (tenant, part["module_id"]),
                ).fetchone()
            if row["sharing_level"] >= 2:
                continue
            pending = unpack(row["policy"], {}).get("pending", {})
            if pending and pending.get("proposed_by") != admin.user_id:
                raise HTTPException(409, "共享申请已经有人办理，保留该人的决定。")
            for actor in (second,) if pending else (admin, second):
                pack.invoke(
                    actor,
                    "sharing.set_level",
                    {"module_id": part["module_id"], "level": 2, "reason": "演示基线允许集团统计，保留机构原始明细。"},
                )
    result = setting(admin, "demo_enrollment", {"id": bid, "status": "published"})
    store.append_audit(origin, "demo_group_enroll", tenant, "success", {"batch": bid})
    return result


def build_institution(
    origin: Principal, tenant: str, officer: Principal, *, enroll_now: bool, retained: set[str] | None = None
) -> None:
    org = tenant.removeprefix("demo-")
    with (
        demo_space.baseline_actor(origin, tenant, "modeler") as builder,
        demo_space.baseline_actor(origin, tenant, "reviewer") as reviewer,
        demo_space.baseline_actor(origin, tenant, "baseline_admin") as admin,
        demo_space.baseline_actor(origin, tenant, "analyst") as analyst,
    ):
        docs = {}
        for path in sorted((pack.PACK / "materials" / tenant).glob("*.md")):
            with use_context(builder), closing(db.connect()) as conn, conn:
                material, _ = pack._reference(org, path.stem, preserve=True)
                docs[path.stem] = material
                source = provenance.get_source_version(conn, material)
                original = path.read_text(encoding="utf-8")
                if source["text"] != original:
                    # A locally edited intake file is never submitted under the packaged review.
                    continue
                clauses = [line for line in original.splitlines() if "　办理口径。" in line or "　原始依据。" in line]
                if not clauses:
                    continue
                references = []
                for clause in clauses:
                    start = original.index(clause)
                    references.append(
                        provenance.normalize_source_ref(
                            conn,
                            material,
                            {
                                "source_version": source["id"],
                                "start": start,
                                "end": start + len(clause),
                                "quote": clause,
                                "locator": clause.split("　")[0],
                            },
                        )
                    )
            title = original.splitlines()[0].removeprefix("【演示】")
            definition = clauses[0].split("　办理口径。", 1)[-1].split(" 经办记录", 1)[0]
            body = demo_blueprints.asset(
                org,
                "knowledge",
                "reading_" + path.stem.replace("-", "_"),
                title,
                {
                    "definition": definition,
                    "content": definition,
                    "source_refs": references,
                    "usage_conditions": "限本机构该版本所载事项，须核对适用时间和具体条件。",
                    "boundary": "本机构演示原件的办理摘录。其他机构另查其正式版本。",
                },
            )
            pack._asset(body, builder, reviewer, preserve=True)
        if not demo_catalog.SCENES[org]:
            return
        with use_context(builder), closing(db.connect()) as conn:
            scenes = list(conn.execute("SELECT id FROM scn_scenarios WHERE origin='demo_seed' ORDER BY module_id"))
        publish_comparisons(org, builder, reviewer, "MOD-DEFAULT")
        for scene in scenes:
            if not retained or "scenario/" + scene[0] not in retained:
                complete_scene(builder, reviewer, analyst, scene[0], docs[demo_catalog.PRIMARY[org]])
        if org == "con":
            prep_report(analyst)
        if enroll_now:
            enroll(origin, tenant, admin, reviewer, officer)


def manage_world(origin: Principal, action: str) -> dict:
    store.require_admin(origin, superadmin=True)
    manifest = files()
    tenants = manifest["tenants"]
    if action not in {"load", "restore", "clear", "connect_construction"}:
        raise HTTPException(422, "未知演示空间操作。")
    if action == "clear":
        from backend.infra.demo_cleanup import clear_world

        return clear_world(origin)
    if action == "connect_construction":
        with demo_space.baseline_actor(origin, "demo-hq", "group_officer") as officer:
            build_institution(origin, "demo-con", officer, enroll_now=True)
        return {"tenant": "demo-con", "status": "published"}
    originals = {}
    retained = {}
    for tenant in tenants:
        row = store.get_tenant(tenant)
        if row and row["status"] == "active":
            with demo_space.baseline_actor(origin, tenant, "modeler") as actor:
                original = setting(actor, "demo_world_inventory")
                if original:
                    originals[tenant] = original
                    retained[tenant] = changes(original, inventory(actor))
    results = {k: pack.run(origin, k, action) for k in tenants}
    with (
        demo_space.baseline_actor(origin, "demo-hq", "group_officer") as officer,
        demo_space.baseline_actor(origin, "demo-hq", "core_reviewer") as independent,
    ):
        group_core(officer, independent)
        for tenant in tenants:
            items = retained.get(tenant, [])
            build_institution(
                origin, tenant, officer, enroll_now=tenant != "demo-con", retained={r["item"] for r in items}
            )
            with demo_space.baseline_actor(origin, tenant, "modeler") as actor:
                if tenant not in originals:
                    setting(actor, "demo_world_inventory", inventory(actor))
                if action == "restore":
                    setting(actor, "demo_restore_report", {"retained": items, "checked_at": db.now()})
                    results[tenant].update(retained=items[:20], retained_total=len(items))
        if not setting(officer, "demo_barriers_installed"):
            for tenant in ("demo-eqp", "demo-con"):
                pack.invoke(
                    officer,
                    "barrier.manage",
                    {
                        "a_tenant": tenant,
                        "b_tenant": "demo-fns",
                        "max_level": 1,
                        "reason": "实业子公司与融资机构仅见已发布定义。",
                    },
                )
            setting(officer, "demo_barriers_installed", {"installed": True})
    return {"status": "ready", "version": manifest["version"], "items": results}
