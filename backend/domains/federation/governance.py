"""Group responsibilities, standards, purposes and barriers. All writes keep an actor receipt."""

import time
from datetime import date

from backend import db
from backend.capabilities.context import CapabilityContext
from backend.core.errors import ApiError
from backend.domains import interviews
from backend.domains.federation import model, source
from backend.domains.federation.common import (
    audit,
    control,
    core_key,
    encode,
    home,
    local_module,
    manager,
    own_business,
    own_schema,
    steward,
    token,
    unpack,
)
from backend.security import store
from backend.security.context import Principal

# These are proposals for human review. They are never installed as released facts.
STANDARDS = (
    ("supplier", "供应商", "向机构提供货物或服务的外部主体。"),
    ("contract", "合同", "明确各方权利义务的书面约定。"),
    ("payment", "付款", "机构向收款方实际划转资金的记录。"),
    ("deposit", "保证金", "依照合同交付、用于保障约定履行的款项。"),
    ("procurement", "采购项目", "组织取得货物、工程或服务的项目。"),
    ("invoice", "发票", "与经济业务对应的开票凭据。"),
    ("approval", "审批事项", "按照权责安排提交复核和批准的事项。"),
    ("account", "往来账户", "记录机构与对手方收付往来的账户。"),
)
TERMS = (
    ("agreement", "协议", "由有关各方确认的业务约定。"),
    ("counterparty", "交易对手", "与本机构发生特定交易的另一方。"),
    ("beneficiary", "收款方", "在一笔交易中接收款项的主体。"),
    ("payer", "付款方", "在一笔交易中向对方支付款项的主体。"),
    ("payee_account", "收款账户", "办理指定收款业务的账户。"),
    ("ledger", "台账", "按约定字段持续记录同类事项的明细表。"),
    ("milestone", "里程碑", "用来判断项目阶段是否完成的可核对事项。"),
    ("settlement", "结算", "按约定计算、核对并确认应收应付金额的过程。"),
    ("performance", "履约", "按照约定完成应承担事项的过程。"),
    ("acceptance", "验收", "对交付内容是否符合约定作出结论的活动。"),
    ("refund", "退还", "将已收取款项按约定退回的业务行为。"),
    ("due_date", "应付日期", "依约应当履行付款义务的日期。"),
    ("payment_date", "支付日期", "款项实际划出的日期。"),
    ("currency", "币种", "一笔金额所使用的货币单位。"),
    ("amount", "金额", "按指定币种和精度计量的款项数值。"),
    ("gross_amount", "含税金额", "包含相关税额的总价款。"),
    ("net_amount", "不含税金额", "扣除相关税额的价款。"),
    ("tax", "税额", "按计税依据和适用税率计算的税款数额。"),
    ("unit", "计量单位", "表达数量或金额时采用的尺度。"),
    ("grain", "记录粒度", "一行数据所代表的最小业务事项。"),
    ("obligation", "义务", "主体按法规、制度或约定应承担的责任。"),
    ("evidence", "办理依据", "支持某项处置或判断的文件、条款或记录。"),
    ("source", "数据来源", "能够追溯一项数据的原始系统、文件或台账。"),
    ("responsibility", "权责", "岗位或机构获授的权限及应当承担的责任。"),
    ("owner", "负责人", "对特定事项组织落实并承担责任的人员。"),
    ("reviewer", "审核人", "独立核对依据并作出审核意见的人员。"),
    ("decision", "审核决定", "审核人依据核对结果作出的通过、退回等处理。"),
    ("boundary", "适用边界", "一项规则或口径适用的对象、时间与条件。"),
    ("exception", "例外", "满足规定条件时偏离一般办理要求的情形。"),
    ("risk", "风险", "可能影响既定目标实现的事件及其影响。"),
    ("control", "内控措施", "为降低风险而设置的检查、授权或其他措施。"),
    ("request", "申请", "由经办人提出并交由有权人员办理的请求。"),
    ("contract_no", "合同编号", "在约定编号范围内唯一识别合同的编码。"),
    ("supplier_no", "供应商编号", "在登记范围内唯一识别供应商的编码。"),
    ("project_no", "项目编号", "在管理范围内唯一识别项目的编码。"),
    ("valid_from", "生效日期", "一项约定或规则开始发生效力的日期。"),
    ("valid_to", "终止日期", "一项约定或规则结束效力的日期。"),
    ("balance", "余额", "在指定时点按统一口径计算的剩余金额。"),
    ("reconciliation", "核对", "将两项或多项记录逐笔比较并查明差异的活动。"),
    ("receipt", "回单", "金融机构出具的业务办理结果凭据。"),
)


def proposal(conn: db.Connection, ctx: CapabilityContext, title: str, lines: list[str]) -> str:
    from dataclasses import replace

    with own_business(conn, ctx.principal) as local:
        local_ctx = replace(ctx, transaction=local)
        original = interviews.record(
            local_ctx, ident=None, title=title, mode="record", text="\n".join(lines), version=None
        )
        result = interviews.finish(local_ctx, original["id"], original["version"])
        local.execute(
            "UPDATE changesets SET origin='federation',summary=? WHERE id=?",
            ("源自集团标准治理，逐项核对并提交独立审核。", result["changeset_id"]),
        )
        return result["changeset_id"]


def duties(ctx: CapabilityContext, body: model.Duty) -> dict:
    person = ctx.principal
    home(person)
    store.require_admin(person, superadmin=True)
    if person.home_tenant_id != "hq" or body.user_id == person.user_id:
        raise ApiError("PERMISSION_DENIED", "总部平台管理员须为另一位总部账号办理集团治理职责。")

    with control(person, write=True) as conn:
        target = conn.execute(
            "SELECT * FROM sec_users WHERE id=? AND home_tenant_id='hq' AND is_active=1 FOR UPDATE", (body.user_id,)
        ).fetchone()
        if not target:
            raise ApiError("NOT_FOUND")
        values = set(unpack(target["duties"], []))
        if body.enabled:
            values.add("group_steward")
        else:
            values.discard("group_steward")
        if sorted(values) != sorted(unpack(target["duties"], [])):
            conn.execute(
                "UPDATE sec_users SET duties=?,auth_version=auth_version+1 WHERE id=?",
                (encode(sorted(values)), body.user_id),
            )
            conn.execute(
                "UPDATE sec_sessions SET revoked_at=? WHERE user_id=? AND revoked_at IS NULL",
                (time.time(), body.user_id),
            )
        audit(conn, person, "group_duty", body.user_id, enabled=body.enabled, reason=body.reason)
    return {"user_id": body.user_id, "enabled": body.enabled}


def domain(ctx: CapabilityContext, body: model.Domain) -> dict:
    steward(ctx.principal)
    with control(ctx.principal, write=True) as conn:
        if body.code == "general" and body.status != "active":
            raise ApiError("PRECONDITION_FAILED", "公共部分使用综合领域。")
        conn.execute(
            "INSERT INTO fed_domains(code,name,sort_order,status) VALUES(?,?,100,?) "
            "ON DUPLICATE KEY UPDATE name=VALUES(name),status=VALUES(status)",
            (body.code, body.name, body.status),
        )
        audit(conn, ctx.principal, "group_domain", body.code, status=body.status)
    return body.model_dump()


def barrier(ctx: CapabilityContext, body: model.Barrier) -> dict:
    person = ctx.principal
    steward(person)
    if body.a_tenant == body.b_tenant or any(
        v.startswith("demo-") != person.tenant_id.startswith("demo-") for v in (body.a_tenant, body.b_tenant)
    ):
        raise ApiError("VALIDATION_FAILED")
    if body.valid_to:
        try:
            date.fromisoformat(body.valid_to)
        except ValueError as exc:
            raise ApiError("VALIDATION_FAILED") from exc
    a, b = sorted((body.a_tenant, body.b_tenant))
    with control(person, write=True) as conn:
        for tenant in (a, b):
            if not conn.execute(
                "SELECT id FROM sec_tenants WHERE id=? AND status='active' FOR UPDATE", (tenant,)
            ).fetchone():
                raise ApiError("NOT_FOUND")
        conn.execute(
            "UPDATE fed_barriers SET valid_to='1970-01-01' WHERE a_tenant=? AND b_tenant=? "
            "AND (valid_to IS NULL OR valid_to>=?)",
            (a, b, db.now()[:10]),
        )
        ident = token("WALL")
        conn.execute(
            "INSERT INTO fed_barriers(id,a_tenant,b_tenant,max_level,reason,valid_to,created_by,created_at) "
            "VALUES(?,?,?,?,?,?,?,?)",
            (ident, a, b, body.max_level, body.reason, body.valid_to, person.user_id, db.now()),
        )
        audit(conn, person, "group_barrier", ident, max_level=body.max_level, reason=body.reason)
    return {"id": ident, "max_level": body.max_level}


def core_seed(ctx: CapabilityContext, body: model.CoreSeed) -> dict:
    person = ctx.principal
    steward(person)
    with control(person, write=True) as conn:
        prefix = own_schema(person)
        prior = conn.execute(
            "SELECT preferences FROM " + prefix + "ont_modules WHERE id='MOD-GROUP-CORE' FOR UPDATE"
        ).fetchone()
        if prior:
            return unpack(prior["preferences"], {})
        stamp = db.now()
        conn.execute(
            "INSERT INTO " + prefix + "ont_modules(id,module_key,module_type,name,domain_code,owner_user_id,status,"
            "created_by,created_at,updated_at) VALUES('MOD-GROUP-CORE','group_core','group_core','集团核心','general',"
            "?,'active',?,?,?)",
            (person.user_id, person.user_id, stamp, stamp),
        )
        source_lines = [n + "。" + definition for _, n, definition in (*STANDARDS, *TERMS)]
        source_lines.append("集团岗位序列建议。财务经办、合同复核、业务审批分别维护权责边界。")
        ident = proposal(conn, ctx, "集团核心起步建设方案", source_lines)
        info = {"module_id": "MOD-GROUP-CORE", "changeset_id": ident, "terms": len(TERMS), "interfaces": len(STANDARDS)}
        conn.execute("UPDATE " + prefix + "ont_modules SET preferences=? WHERE id='MOD-GROUP-CORE'", (encode(info),))
        audit(conn, person, "group_core_seed", ident, reason=body.reason)
        return info


def core_choices(conn: db.Connection, person: Principal) -> list[dict]:
    prefix = own_schema(person)
    if not conn.execute("SELECT 1 FROM " + prefix + "ont_modules WHERE id='MOD-GROUP-CORE'").fetchone():
        return []
    created = {
        v["element_key"]: v["entity_id"]
        for v in conn.execute(
            "SELECT element_key,entity_id FROM " + prefix + "entity_meta WHERE module_id='MOD-GROUP-CORE'"
        )
    }
    return [
        {"key": key, "name": name, "kind": kind, "entity_id": created.get(key)}
        for kind, candidates in (("object_type", STANDARDS), ("term", TERMS))
        for key, name, _ in candidates
    ]


def core_draft(ctx: CapabilityContext, key: str, reason: str) -> dict:
    from backend.kernel import elements

    person = ctx.principal
    steward(person)
    with control(person, write=True) as conn:
        module = local_module(conn, person, "MOD-GROUP-CORE", lock=True)
        changeset = unpack(module["preferences"])["changeset_id"]
        with own_business(conn, person) as local:
            for seq, (code, name, meaning) in enumerate((*STANDARDS, *TERMS), 1):
                if key != code:
                    continue
                present = local.execute(
                    "SELECT entity_id FROM entity_meta WHERE module_id=? AND element_key=?", (module["id"], key)
                ).fetchone()
                if present:
                    return {"entity_id": present["entity_id"]}
                item = local.execute(
                    "SELECT evidence FROM changeset_items WHERE changeset_id=? AND seq=?", (changeset, seq)
                ).fetchone()
                if not item or not unpack(item["evidence"]):
                    raise ApiError("DATA_CHANGED")
                payload = {"definition": meaning, "source_refs": unpack(item["evidence"])}
                kind = "term"
                if seq <= len(STANDARDS):
                    kind = "object_type"
                    payload.update(
                        is_interface=True,
                        grain="每个独立的" + name,
                        identity={"properties": ["business_id"]},
                        title_property="business_id",
                        properties=[
                            {
                                "key": "business_id",
                                "name": "业务编号",
                                "datatype": "string",
                                "required": True,
                                "note": "来源机构分配并在本机构内唯一的业务标识。",
                            }
                        ],
                    )
                if kind == "object_type" and key in {"contract", "payment", "invoice", "deposit"}:
                    payload["properties"].append(
                        {
                            "key": "amount",
                            "name": "金额",
                            "datatype": "decimal",
                            "unit": "元",
                            "note": "按该项业务记录计量的人民币金额。",
                        }
                    )
                payload["schema"] = kind + "/1"
                entity = elements.create_draft(
                    local,
                    {
                        "kind": kind,
                        "title": name,
                        "summary": meaning,
                        "meta": {"element_key": key},
                        "payload": payload,
                    },
                    module_id=module["id"],
                )
                break
            else:
                raise ApiError("NOT_FOUND")
        audit(conn, person, "group_core_draft", entity["id"], reason=reason)
        return {"entity_id": entity["id"], "status": "draft"}


def core_candidate(ctx: CapabilityContext, reason: str) -> dict:
    from backend.kernel import releases

    person = ctx.principal
    steward(person)
    with control(person, write=True) as conn:
        with own_business(conn, person) as local:
            draft = releases.create_draft(local, person, "MOD-GROUP-CORE", changelog=reason)
            if draft["status"] == "draft":
                draft = releases.submit(local, person, draft["id"])
        audit(conn, person, "group_core_candidate", draft["id"], reason=reason)
        return {"id": draft["id"], "status": draft["status"]}


def core_publish(ctx: CapabilityContext, body: model.CorePublish) -> dict:
    person = ctx.principal
    steward(person)
    with control(person, write=True) as conn:
        module = local_module(conn, person, "MOD-GROUP-CORE", lock=True)
        if module["current_release_id"] != body.release_id:
            from backend.kernel import releases

            with own_business(conn, person) as local:
                current = releases.get_release(local, person, body.release_id)
                if current["module_id"] != module["id"] or current["status"] != "candidate":
                    raise ApiError("PRECONDITION_FAILED")
                releases.publish(local, person, body.release_id)
            module = local_module(conn, person, "MOD-GROUP-CORE")
        data = source.project(conn, own_schema(person), module, body.release_id, set())
        if not data["elements"]:
            raise ApiError("PRECONDITION_FAILED", "请先完成核心标准的要素审核与发布版本。")
        rid = data["release_id"]
        prior = conn.execute("SELECT id FROM fed_group_releases WHERE id=?", (rid,)).fetchone()
        if prior:
            return {"id": rid, "version": data["release_version"]}
        key = core_key(person)
        old = {
            r["element_key"]: unpack(r["snapshot"])
            for r in conn.execute(
                "SELECT e.element_key,e.snapshot FROM fed_group_elements e "
                "JOIN fed_group_releases r ON r.id=e.release_id "
                "WHERE r.module_key=? AND e.is_current=1",
                (key,),
            )
        }
        conn.execute(
            "INSERT INTO fed_group_releases(id,module_key,version,manifest_hash,published_by,published_at) "
            "VALUES(?,?,?,?,?,?)",
            (rid, key, data["release_version"], data["manifest_hash"], person.user_id, db.now()),
        )
        conn.execute(
            "UPDATE fed_group_elements e JOIN fed_group_releases r ON r.id=e.release_id SET e.is_current=0 "
            "WHERE e.is_current=1 AND r.module_key=?",
            (key,),
        )
        for item in data["elements"]:
            conn.execute(
                "INSERT INTO fed_group_elements(release_id,element_key,entity_id,kind,title,"
                "card_text,snapshot,is_current) "
                "VALUES(?,?,?,?,?,?,?,1)",
                (
                    rid,
                    item["element_key"],
                    item["entity_id"],
                    item["kind"],
                    item["title"],
                    item["one_liner"],
                    encode(item),
                ),
            )
        current = {e["element_key"]: e for e in data["elements"]}
        for name, previous in old.items():
            if name not in current or any(
                previous.get(f) != current[name].get(f)
                for f in ("kind", "title", "one_liner", "unit", "grain", "properties", "meaning_hash")
            ):
                conn.execute(
                    "UPDATE fed_alignments a JOIN fed_modules m ON m.id=a.fed_module_id SET a.status='reconfirm' "
                    "WHERE a.status='confirmed' AND a.target_module IS NULL AND a.group_element_key=? "
                    "AND (LEFT(m.tenant_id,5)='demo-')=?",
                    (name, person.home_tenant_id.startswith("demo-")),
                )
        audit(conn, person, "group_core_publish", rid, reason=body.reason)
        return {"id": rid, "version": data["release_version"], "elements": len(data["elements"])}


def sharing(ctx: CapabilityContext, body: model.Share) -> dict:
    person = ctx.principal
    with control(person, write=True) as conn:
        local = local_module(conn, person, body.module_id, lock=True)
        manager(person, local)
        row = conn.execute(
            "SELECT * FROM fed_modules WHERE tenant_id=? AND module_id=? AND status='published' FOR UPDATE",
            (person.tenant_id, body.module_id),
        ).fetchone()
        if not row:
            raise ApiError("NOT_FOUND")
        if local["module_type"] == "org_common" and body.level == 0:
            raise ApiError("PRECONDITION_FAILED", "已接入的公共部分至少共享定义。")
        policy = unpack(row["policy"], {})
        level = body.level
        if level > 1 and level > local["sharing_level"]:
            pending = policy.get("pending") or {}
            if pending.get("level") != level:
                policy["pending"] = {"level": level, "proposed_by": person.user_id, "reason": body.reason}
                conn.execute("UPDATE fed_modules SET policy=? WHERE id=?", (encode(policy), row["id"]))
                audit(conn, person, "group_share_request", row["id"], level=level, reason=body.reason)
                return {"status": "pending", "level": local["sharing_level"], "requested": level}
            if pending["proposed_by"] == person.user_id:
                raise ApiError("PERMISSION_DENIED", "扩大共享范围须另一位机构负责人确认。")
            manager(person, local_module(conn, person, "MOD-DEFAULT"))
        policy.pop("pending", None)
        policy.pop("purpose", None)
        policy["level_decision"] = {"actor": person.user_id, "at": db.now(), "reason": body.reason}
        conn.execute(
            "UPDATE " + own_schema(person) + "ont_modules SET sharing_level=? WHERE id=?", (level, body.module_id)
        )
        conn.execute(
            "UPDATE fed_modules SET sharing_level=?,policy=?,updated_at=? WHERE id=?",
            (level, encode(policy), db.now(), row["id"]),
        )
        audit(conn, person, "group_share_level", row["id"], level=level, reason=body.reason)
        return {"status": "published", "level": level}


def purpose(ctx: CapabilityContext, body: model.Purpose) -> dict:
    from backend.domains.federation.common import audience

    person = ctx.principal
    steward(person)
    grants = audience(person)
    with control(person, write=True) as conn:
        row = conn.execute(
            "SELECT * FROM fed_modules WHERE id=? AND status='published' AND sharing_level=3 FOR UPDATE",
            (body.fed_module_id,),
        ).fetchone()
        if not row or row["tenant_id"] not in grants:
            raise ApiError("NOT_FOUND")
        policy = unpack(row["policy"], {})
        policy["purpose"] = {"by": person.user_id, "reason": body.reason, "at": db.now()}
        conn.execute("UPDATE fed_modules SET policy=? WHERE id=?", (encode(policy), row["id"]))
        audit(conn, person, "group_detail_purpose", row["id"], reason=body.reason)
    return {"id": row["id"], "registered": True}
