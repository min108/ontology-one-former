"""A batch of source releases advances together while the previous publication remains usable."""

from backend import db
from backend.capabilities.context import CapabilityContext
from backend.core.errors import ApiError
from backend.domains.federation import align, governance, model, source
from backend.domains.federation.common import (
    audience,
    audit,
    control,
    core_key,
    digest,
    encode,
    headquarters,
    home,
    local_module,
    manager,
    module_id,
    own_schema,
    steward,
    token,
    unpack,
)
from backend.infra.migrations import database_name
from backend.security import store
from backend.security.context import Principal

OPEN = ("checking", "reviewing")


def rows_for(conn: db.Connection, batch: str, *, lock: bool = False) -> list[dict]:
    result = [
        dict(v)
        for v in conn.execute(
            "SELECT o.*,m.tenant_id,m.module_id,m.name,m.status AS module_status,m.active_batch FROM fed_onboarding o "
            "JOIN fed_modules m ON m.id=o.fed_module_id WHERE o.batch_id=? ORDER BY m.module_id"
            + (" FOR UPDATE" if lock else ""),
            (batch,),
        )
    ]
    if not result:
        raise ApiError("NOT_FOUND")
    return result


def available(person: Principal, rows: list[dict]) -> None:
    tenant = rows[0]["tenant_id"]
    if tenant == person.tenant_id and person.home_tenant_id == tenant and person.role in {"admin", "modeler"}:
        return
    steward(person)
    if tenant not in audience(person):
        raise ApiError("NOT_FOUND")


def revision(rows: list[dict], number: int, stage: str) -> None:
    if any(v["revision"] != number for v in rows):
        raise ApiError("VERSION_CONFLICT")
    if any(v["stage"] != stage for v in rows):
        raise ApiError("PRECONDITION_FAILED", "该申请已进入其他阶段。")


def advance(conn: db.Connection, person: Principal, rows: list[dict], stage: str, reason: str) -> dict:
    stamp = db.now()
    for row in rows:
        history = unpack(row["timeline"], [])
        history.append({"stage": stage, "by": person.user_id, "at": stamp, "reason": reason})
        conn.execute(
            "UPDATE fed_onboarding SET revision=revision+1,stage=?,timeline=?,updated_at=? WHERE id=?",
            (stage, encode(history), stamp, row["id"]),
        )
    audit(conn, person, "group_onboarding", rows[0]["batch_id"], stage=stage, reason=reason)
    return {"batch_id": rows[0]["batch_id"], "stage": stage, "revision": rows[0]["revision"] + 1}


def display_batch(conn: db.Connection, person: Principal, batch: str) -> dict:
    rows = rows_for(conn, batch)
    available(person, rows)
    r = rows[0]
    titles = {e["entity_id"]: e["title"] for row in rows for e in unpack(row["checks"])["elements"]}
    return {
        "batch_id": batch,
        "tenant_id": r["tenant_id"],
        "stage": r["stage"],
        "revision": r["revision"],
        "timeline": unpack(r["timeline"], []),
        "submitted_by": r["submitted_by"],
        "modules": [
            {
                "id": v["fed_module_id"],
                "name": v["name"],
                "module_id": v["module_id"],
                "release_id": v["release_id"],
                "release_version": unpack(v["checks"])["release_version"],
                "elements": len(unpack(v["checks"])["elements"]),
                "excluded": unpack(v["checks"])["excluded"],
                "hidden_refs": unpack(v["checks"])["hidden_refs"],
            }
            for v in rows
        ],
        "alignments": [
            {
                **dict(v),
                "score": float(v["score"]) if v["score"] is not None else None,
                "title": titles.get(v["entity_id"], ""),
                "difference": unpack(v["difference"], {}),
            }
            for v in conn.execute(
                "SELECT a.id,a.entity_id,a.group_element_key,a.relation,a.status,a.reason,a.score,a.difference "
                "FROM fed_alignments a WHERE batch_id=? ORDER BY id",
                (batch,),
            )
        ],
        "conflicts": [
            {**dict(v), "refs": unpack(v["refs"])}
            for v in conn.execute(
                "SELECT id,type,refs,description,suggestion,status,resolution,resolution_note,result_ref "
                "FROM fed_conflicts WHERE batch_id=? ORDER BY type,id",
                (batch,),
            )
        ],
    }


def recipe_card(batch: dict) -> dict:
    stages = {
        "checking": "核对要素标识、共享范围与对齐建议",
        "reviewing": "已交由集团治理人员独立审核",
        "returned": "已退回，请按审核意见修订并重新申请",
        "published": "已列入集团本体目录",
        "withdrawn": "来源机构已撤回",
    }
    return {
        "id": batch["batch_id"],
        "title": "机构本体接入集团",
        "status": batch["stage"],
        "stage_message": stages.get(batch["stage"], batch["stage"]),
        **batch,
    }


def work(ctx: CapabilityContext) -> dict:
    p = ctx.principal
    home(p)
    if p.role not in {"admin", "modeler", "reviewer"} and "group_steward" not in p.duties:
        raise ApiError("PERMISSION_DENIED")
    grants = audience(p) if "group_steward" in p.duties and headquarters(p) else {p.tenant_id: {"name": p.tenant_id}}
    with control(p) as conn:
        ids = sorted(grants)
        marks = ",".join("?" for _ in ids)
        batches = conn.execute(
            "SELECT o.batch_id,m.tenant_id,o.stage,MAX(o.updated_at) AS updated_at "
            "FROM fed_onboarding o JOIN fed_modules m ON m.id=o.fed_module_id WHERE m.tenant_id IN ("
            + marks
            + ") GROUP BY o.batch_id,m.tenant_id,o.stage ORDER BY updated_at DESC LIMIT 100",
            ids,
        ).fetchall()
        return {
            "institutions": [{"id": k, "name": v["name"]} for k, v in grants.items()],
            "published_parts": [
                dict(v)
                for v in conn.execute(
                    "SELECT module_id AS id,name,sharing_level AS level FROM fed_modules WHERE tenant_id=? "
                    "AND status IN ('published','withdrawing') ORDER BY name",
                    (p.tenant_id,),
                )
            ],
            "core": governance.core_choices(conn, p) if headquarters(p) and "group_steward" in p.duties else [],
            "core_release": (
                dict(r)
                if (
                    r := conn.execute(
                        "SELECT id,status FROM " + own_schema(p) + "ont_releases WHERE module_id='MOD-GROUP-CORE' "
                        "AND status='candidate' ORDER BY created_at DESC LIMIT 1"
                    ).fetchone()
                )
                else None
            )
            if headquarters(p) and "group_steward" in p.duties
            else None,
            "modules": source.options(conn, own_schema(p)) if p.role in {"modeler", "admin"} else [],
            "domains": [dict(v) for v in conn.execute("SELECT * FROM fed_domains ORDER BY sort_order,code")],
            "batches": [dict(v) for v in batches],
            "steward": "group_steward" in p.duties and headquarters(p),
            "group_core": bool(
                conn.execute("SELECT 1 FROM fed_group_releases WHERE module_key=? LIMIT 1", (core_key(p),)).fetchone()
            ),
        }


def register(ctx: CapabilityContext, body: model.Register) -> dict:
    from backend.domains.federation.catalog import standards

    p = ctx.principal
    home(p)
    with control(p, write=True) as conn:
        manager(p, local_module(conn, p, "MOD-DEFAULT", lock=True))
        existing = conn.execute(
            "SELECT status FROM fed_org_ontologies WHERE tenant_id=? FOR UPDATE", (p.tenant_id,)
        ).fetchone()
        common = next((a for a in body.parts if a.module_id == "MOD-DEFAULT" and a.level >= 1), None)
        if not common and (not existing or existing["status"] != "published"):
            raise ApiError("PRECONDITION_FAILED", "首次接入须包含本机构公共部分，且至少共享定义。")
        shared_standards = standards(conn, p)
        batch = token("FED")
        stamp = db.now()
        conn.execute(
            "INSERT INTO fed_org_ontologies(tenant_id,status,registered_by,registered_at,updated_at) "
            "VALUES(?,'registered',?,?,?) ON DUPLICATE KEY UPDATE updated_at=VALUES(updated_at)",
            (p.tenant_id, p.user_id, stamp, stamp),
        )
        for pick in sorted(body.parts, key=lambda v: v.module_id):
            m = local_module(conn, p, pick.module_id, lock=True)
            if m["module_type"] not in {"org_common", "scenario"} or not pick.level:
                raise ApiError("VALIDATION_FAILED", "仅需登记拟共享的公共部分和已上线场景。")
            if pick.level > max(1, m["sharing_level"]):
                raise ApiError("PRECONDITION_FAILED", "先按定义级接入；扩大到统计或明细需要双人确认。")
            mid = module_id(p.tenant_id, m["id"])
            old = conn.execute("SELECT * FROM fed_modules WHERE id=? FOR UPDATE", (mid,)).fetchone()
            if old and old["status"] == "withdrawing":
                raise ApiError("PRECONDITION_FAILED", "请先办结该部分的撤回申请。")
            data = source.project(conn, own_schema(p), m, pick.release_id, set(pick.sensitive))
            data["level"] = pick.level
            if old and old["release_id"] == pick.release_id and old["status"] == "published" and old["active_batch"]:
                previous = conn.execute(
                    "SELECT checks FROM fed_onboarding WHERE batch_id=? AND fed_module_id=?", (old["active_batch"], mid)
                ).fetchone()
                if (
                    previous
                    and digest(data) == digest(unpack(previous["checks"]))
                    and not conn.execute(
                        "SELECT 1 FROM fed_alignments WHERE batch_id=? AND fed_module_id=? AND status='reconfirm'",
                        (old["active_batch"], mid),
                    ).fetchone()
                ):
                    continue
            if conn.execute(
                "SELECT 1 FROM fed_onboarding WHERE fed_module_id=? AND stage IN ('checking','reviewing')", (mid,)
            ).fetchone():
                raise ApiError("VERSION_CONFLICT", "该组成部分已有待办理的接入申请。")
            conn.execute(
                "INSERT INTO fed_modules(id,tenant_id,module_id,module_key,part_type,name,domain_code,"
                "sharing_level,status,registered_by,registered_at,updated_at) VALUES(?,?,?,?,?,?,?,0,'registered',"
                "?,?,?) "
                "ON DUPLICATE KEY UPDATE updated_at=VALUES(updated_at)",
                (
                    mid,
                    p.tenant_id,
                    m["id"],
                    m["module_key"],
                    m["module_type"],
                    m["name"],
                    m["domain_code"],
                    p.user_id,
                    stamp,
                    stamp,
                ),
            )
            timeline = [
                {"stage": stage, "by": p.user_id, "at": stamp, "reason": body.reason}
                for stage in ("registered", "frozen", "checked")
            ]
            conn.execute(
                "INSERT INTO fed_onboarding(id,batch_id,fed_module_id,release_id,expected_release,stage,checks,"
                "submitted_by,timeline,created_at,updated_at) VALUES(?,?,?,?,?,'checking',?,?,?,?,?)",
                (
                    token("ON"),
                    batch,
                    mid,
                    pick.release_id,
                    old["release_id"] if old else None,
                    encode(data),
                    p.user_id,
                    encode(timeline),
                    stamp,
                    stamp,
                ),
            )
            align.generate(conn, batch, mid, data["elements"], shared_standards, p.user_id)
            if pick.sensitive:
                conn.executemany(
                    "UPDATE " + own_schema(p) + "entity_meta SET group_share='yes' WHERE entity_id=?",
                    [(i,) for i in pick.sensitive],
                )
            if not old or old["status"] != "published":
                conn.execute(
                    "UPDATE " + own_schema(p) + "ont_modules SET sharing_level=? WHERE id=?", (pick.level, m["id"])
                )
        if not conn.execute("SELECT 1 FROM fed_onboarding WHERE batch_id=?", (batch,)).fetchone():
            raise ApiError("PRECONDITION_FAILED", "所选版本和共享内容均已接入。")
        audit(conn, p, "group_register", batch, reason=body.reason)
        return display_batch(conn, p, batch)


def own_action(ctx: CapabilityContext, conn: db.Connection, body: model.Action) -> list[dict]:
    rows = rows_for(conn, body.batch_id, lock=True)
    if rows[0]["tenant_id"] != ctx.principal.tenant_id:
        raise ApiError("NOT_FOUND")
    manager(ctx.principal, local_module(conn, ctx.principal, "MOD-DEFAULT"))
    revision(rows, body.revision, "checking")
    return rows


def accept(ctx: CapabilityContext, body: model.Align) -> dict:
    p = ctx.principal
    with control(p, write=True) as conn:
        rows = own_action(ctx, conn, body)
        if body.relation == "close" and not body.difference.strip():
            raise ApiError("VALIDATION_FAILED", "近似对齐需要写明差异。")
        result = conn.execute(
            "UPDATE fed_alignments SET relation=?,difference=?,property_map=?,status='accepted',"
            "reason=?,proposed_by=? WHERE id=? AND batch_id=?",
            (
                body.relation,
                encode({"note": body.difference, "unit_factor": body.unit_factor}),
                encode(body.property_map),
                body.reason,
                p.user_id,
                body.alignment_id,
                body.batch_id,
            ),
        )
        if not result.rowcount:
            raise ApiError("NOT_FOUND")
        return advance(conn, p, rows, "checking", body.reason)


def resolve(ctx: CapabilityContext, body: model.Resolution) -> dict:
    p = ctx.principal
    with control(p, write=True) as conn:
        rows = own_action(ctx, conn, body)
        c = conn.execute(
            "SELECT * FROM fed_conflicts WHERE id=? AND batch_id=? FOR UPDATE", (body.conflict_id, body.batch_id)
        ).fetchone()
        if not c:
            raise ApiError("NOT_FOUND")
        ref = unpack(c["refs"])
        if c["status"] != "open":
            raise ApiError("VERSION_CONFLICT")
        result_id = None
        if body.resolution == "adopt_group":
            result_id = governance.proposal(
                conn,
                ctx,
                "按集团标准修订" + ref["local"],
                [ref["target_title"] + "。" + ref["target_definition"], body.reason],
            )
        if body.resolution in {"map_local", "exception"}:
            conn.execute(
                "UPDATE fed_alignments SET relation=?,difference=?,status='accepted',reason=?,proposed_by=? "
                "WHERE id=? AND batch_id=?",
                (
                    "close" if body.resolution == "map_local" else "none",
                    encode({"note": body.reason, "unit_factor": body.unit_factor}),
                    body.reason,
                    p.user_id,
                    ref["alignment_id"],
                    body.batch_id,
                ),
            )
        conn.execute(
            "UPDATE fed_conflicts SET resolution=?,resolution_note=?,status='proposed',proposed_by=?,result_ref=? "
            "WHERE id=?",
            (body.resolution, body.reason, p.user_id, result_id, body.conflict_id),
        )
        return advance(conn, p, rows, "checking", body.reason)


def submit(ctx: CapabilityContext, body: model.Action) -> dict:
    p = ctx.principal
    with control(p, write=True) as conn:
        rows = own_action(ctx, conn, body)
        if (
            conn.execute(
                "SELECT 1 FROM fed_alignments WHERE batch_id=? AND status='candidate' LIMIT 1", (body.batch_id,)
            ).fetchone()
            or conn.execute(
                "SELECT 1 FROM fed_conflicts WHERE batch_id=? AND status='open' LIMIT 1", (body.batch_id,)
            ).fetchone()
        ):
            raise ApiError("PRECONDITION_FAILED", "请先逐项确认对齐并为每项冲突选择处置方式。")
        conn.execute("UPDATE fed_onboarding SET submitted_by=? WHERE batch_id=?", (p.user_id, body.batch_id))
        return advance(conn, p, rows, "reviewing", body.reason)


def decide(ctx: CapabilityContext, body: model.Decide) -> dict:
    p = ctx.principal
    steward(p)
    with control(p, write=True) as conn:
        grants = {t["id"]: t for t in store.authorized_read_tenants_in_transaction(p, conn.raw)}
        rows = rows_for(conn, body.batch_id, lock=True)
        withdrawing = rows[0]["stage"] == "withdraw_review"
        revision(rows, body.revision, "withdraw_review" if withdrawing else "reviewing")
        tenant = rows[0]["tenant_id"]
        if tenant not in grants or tenant.startswith("demo-") != p.home_tenant_id.startswith("demo-"):
            raise ApiError("NOT_FOUND")
        if rows[0]["submitted_by"] == p.user_id or any(unpack(v["timeline"])[0]["by"] == p.user_id for v in rows):
            raise ApiError("PERMISSION_DENIED", "集团审核须由另一位具有治理职责的人员办理。")
        if withdrawing:
            return decide_withdrawal(conn, p, rows, body)
        if body.decision == "return":
            conn.execute(
                "UPDATE fed_onboarding SET reviewer=?,decision_note=? WHERE batch_id=?",
                (p.user_id, body.reason, body.batch_id),
            )
            return advance(conn, p, rows, "returned", body.reason)
        prefix = "`" + database_name(grants[tenant]["db_name"]) + "`."
        for r in rows:
            src = conn.execute(
                "SELECT * FROM " + prefix + "ont_modules WHERE id=? FOR SHARE", (r["module_id"],)
            ).fetchone()
            frozen = unpack(r["checks"])
            if (
                not src
                or src["current_release_id"] != r["release_id"]
                or (r["module_status"] == "withdrawn" and r["expected_release"])
            ):
                raise ApiError("VERSION_CONFLICT")
            live = source.project(conn, prefix, src, r["release_id"], set(frozen["sensitive"]), confirmed=True)
            if digest(live) != digest({k: v for k, v in frozen.items() if k != "level"}):
                raise ApiError("DATA_CHANGED")
            mid = r["fed_module_id"]
            previous = conn.execute("SELECT release_id FROM fed_modules WHERE id=? FOR UPDATE", (mid,)).fetchone()
            if previous["release_id"] != r["expected_release"]:
                raise ApiError("VERSION_CONFLICT")
            conn.execute("DELETE FROM fed_module_relations WHERE fed_module_id=?", (mid,))
            conn.execute("DELETE FROM fed_module_elements WHERE fed_module_id=?", (mid,))
            conn.executemany(
                "INSERT INTO fed_module_elements(fed_module_id,entity_id,element_key,kind,title,one_liner,"
                "version,status,identity_key) VALUES(?,?,?,?,?,?,?,'published',?)",
                [
                    (
                        mid,
                        i["entity_id"],
                        i["element_key"],
                        i["kind"],
                        i["title"],
                        i["one_liner"],
                        i["version"],
                        i["identity_key"],
                    )
                    for i in frozen["elements"]
                ],
            )
            conn.executemany(
                "INSERT INTO fed_module_relations(fed_module_id,relation_id,source_entity_id,target_entity_id,type) "
                "VALUES(?,?,?,?,?)",
                [(mid, e["id"], e["source"], e["target"], e["type"]) for e in frozen["edges"]],
            )
            conn.execute(
                "UPDATE fed_modules SET status='published',active_batch=?,release_id=?,release_version=?,"
                "sharing_level=?,stats=?,published_at=?,updated_at=? WHERE id=?",
                (
                    body.batch_id,
                    r["release_id"],
                    frozen["release_version"],
                    min(src["sharing_level"], frozen["level"]),
                    encode({"elements": len(frozen["elements"]), "relations": len(frozen["edges"])}),
                    db.now(),
                    db.now(),
                    mid,
                ),
            )
        for c in conn.execute(
            "SELECT id,resolution,resolution_note,refs FROM fed_conflicts WHERE batch_id=?", (body.batch_id,)
        ):
            if c["resolution"] == "propose_group":
                ref = unpack(c["refs"])
                cs = governance.proposal(
                    conn, ctx, "纳入集团标准：" + ref["local"], [ref["local_definition"], c["resolution_note"]]
                )
                conn.execute("UPDATE fed_conflicts SET result_ref=? WHERE id=?", (cs, c["id"]))
        conn.execute(
            "UPDATE fed_conflicts SET status='resolved',resolved_by=?,resolved_at=? WHERE batch_id=?",
            (p.user_id, db.now(), body.batch_id),
        )
        conn.execute(
            "UPDATE fed_alignments SET status='confirmed',confirmed_by=?,decided_at=? WHERE batch_id=?",
            (p.user_id, db.now(), body.batch_id),
        )
        conn.execute(
            "UPDATE fed_onboarding SET reviewer=?,decision_note=? WHERE batch_id=?",
            (p.user_id, body.reason, body.batch_id),
        )
        conn.execute(
            "UPDATE fed_org_ontologies SET status='published',first_published_at=COALESCE(first_published_at,?),"
            "updated_at=? WHERE tenant_id=?",
            (db.now(), db.now(), tenant),
        )
        return advance(conn, p, rows, "published", body.reason)


def withdraw(ctx: CapabilityContext, module: str, reason: str) -> dict:
    person = ctx.principal
    with control(person, write=True) as conn:
        local = local_module(conn, person, module, lock=True)
        manager(person, local)
        mid = module_id(person.tenant_id, module)
        row = conn.execute("SELECT * FROM fed_modules WHERE id=? FOR UPDATE", (mid,)).fetchone()
        if not row or row["status"] not in {"published", "withdrawing"}:
            raise ApiError("NOT_FOUND")
        covers_institution = local["module_type"] == "org_common"
        where, value = ("tenant_id=?", person.tenant_id) if covers_institution else ("id=?", mid)
        parts = conn.execute(
            "SELECT * FROM fed_modules WHERE " + where + " AND status IN ('published','withdrawing') FOR UPDATE",
            (value,),
        ).fetchall()
        bid, stamp = token("FED"), db.now()
        for part in parts:
            if conn.execute(
                "SELECT 1 FROM fed_onboarding WHERE fed_module_id=? AND stage='withdraw_review'", (part["id"],)
            ).fetchone():
                raise ApiError("VERSION_CONFLICT", "已有撤回申请等待集团核对。")
            # The source can stop access immediately. The independent officer later records the final withdrawal.
            conn.execute(
                "UPDATE fed_modules SET status='withdrawing',sharing_level=0,updated_at=? WHERE id=?",
                (stamp, part["id"]),
            )
            conn.execute(
                "UPDATE " + own_schema(person) + "ont_modules SET sharing_level=0 WHERE id=?", (part["module_id"],)
            )
            conn.execute(
                "UPDATE fed_onboarding SET stage='returned',revision=revision+1,decision_note=? "
                "WHERE fed_module_id=? AND stage IN ('checking','reviewing')",
                (reason, part["id"]),
            )
            conn.execute(
                "INSERT INTO fed_onboarding(id,batch_id,fed_module_id,release_id,expected_release,stage,checks,"
                "submitted_by,timeline,created_at,updated_at) VALUES(?,?,?,?,?,'withdraw_review',?,?,?,?,?)",
                (
                    token("ON"),
                    bid,
                    part["id"],
                    part["release_id"],
                    part["release_id"],
                    encode(
                        {"release_version": part["release_version"], "elements": [], "excluded": 0, "hidden_refs": 0}
                    ),
                    person.user_id,
                    encode([{"stage": "withdraw_review", "by": person.user_id, "at": stamp, "reason": reason}]),
                    stamp,
                    stamp,
                ),
            )
        if covers_institution:
            conn.execute(
                "UPDATE fed_org_ontologies SET status='withdrawing',updated_at=? WHERE tenant_id=?",
                (stamp, person.tenant_id),
            )
        audit(conn, person, "group_withdraw_request", bid, reason=reason)
        return {"id": mid, "batch_id": bid, "stage": "withdraw_review", "revision": 1}


def decide_withdrawal(conn: db.Connection, person: Principal, rows: list[dict], body: model.Decide) -> dict:
    if body.decision == "publish":
        for row in rows:
            if row["module_status"] != "withdrawing":
                raise ApiError("VERSION_CONFLICT")
            why = unpack(row["timeline"])[0]["reason"]
            conn.execute(
                "UPDATE fed_modules SET status='withdrawn',release_id=NULL,policy=?,updated_at=? WHERE id=?",
                (encode({"withdrawal": why, "review": body.reason}), db.now(), row["fed_module_id"]),
            )
            if row["module_id"] == "MOD-DEFAULT":
                conn.execute(
                    "UPDATE fed_org_ontologies SET status='withdrawn',updated_at=? WHERE tenant_id=?",
                    (db.now(), row["tenant_id"]),
                )
    conn.execute(
        "UPDATE fed_onboarding SET reviewer=?,decision_note=? WHERE batch_id=?",
        (person.user_id, body.reason, body.batch_id),
    )
    return advance(conn, person, rows, "withdrawn" if body.decision == "publish" else "returned", body.reason)


def ratify(ctx: CapabilityContext, body: model.Ratify, *, conflict: bool) -> dict:
    p = ctx.principal
    steward(p)
    with control(p, write=True) as conn:
        rows = rows_for(conn, body.batch_id, lock=True)
        available(p, rows)
        revision(rows, body.revision, "reviewing")
        if rows[0]["submitted_by"] == p.user_id:
            raise ApiError("PERMISSION_DENIED")
        table, actor, stamp = (
            ("fed_conflicts", "resolved_by", "resolved_at")
            if conflict
            else ("fed_alignments", "confirmed_by", "decided_at")
        )
        item = conn.execute(
            f"SELECT id,proposed_by,status FROM {table} WHERE id=? AND batch_id=? FOR UPDATE",
            (body.item_id, body.batch_id),
        ).fetchone()
        if not item:
            raise ApiError("NOT_FOUND")
        if item["proposed_by"] == p.user_id:
            raise ApiError("PERMISSION_DENIED")
        if not body.approve:
            return advance(conn, p, rows, "returned", body.reason)
        status = "resolved" if conflict else "confirmed"
        conn.execute(
            f"UPDATE {table} SET status=?,{actor}=?,{stamp}=? WHERE id=?", (status, p.user_id, db.now(), body.item_id)
        )
        return advance(conn, p, rows, "reviewing", body.reason)
