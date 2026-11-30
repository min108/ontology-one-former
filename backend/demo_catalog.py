"""Scenario catalog and locally owned, source-backed definitions in the synthetic world."""

SCENES = {
    "hq": {},
    "eqp": {"M1": ("采购合同付款合规核对", "procurement")},
    "con": {"M2": ("施工合同支付核对", "procurement"), "M3": ("保证金按期退还", "finance")},
    "fin": {"M4": ("付款审批权限执行", "finance")},
    "risk": {"M5": ("合同审查要点", "risk")},
    "audit": {"M6": ("审计问题整改跟踪", "audit")},
    "fns": {"M7": ("产业链金融往来风险监测", "risk")},
}
PRIMARY = {
    "hq": "procurement-v2",
    "fin": "payment-authority",
    "risk": "contract-review",
    "audit": "rectification",
    "fns": "funding-paper",
    "eqp": "procurement",
    "con": "deposits",
}
# Published business definitions with an independently specified answer fragment used by the dossier regression.
CONCEPTS = {
    "fin": [
        (
            "payment_account",
            "付款账户",
            "付款账户指本单位付款银行账户，由出纳核对后用于发起划款。",
            "谁负责核对付款账户？",
            "出纳",
        ),
        (
            "approval_ceiling",
            "授权限额",
            "授权限额指审批人依法或依书面授权可以批准的最高付款金额。",
            "权限表中哪项限制审批金额？",
            "最高付款金额",
        ),
        (
            "dual_control",
            "岗位分离",
            "岗位分离要求付款经办人与授权审批人由不同人员承担。",
            "付款经办与审批可否由一人兼任？",
            "不同人员",
        ),
        (
            "approval_receipt",
            "审批回执",
            "审批回执是保存审批决定、审批人员和决定时间的书面记录。",
            "付款决定须保存哪些记录？",
            "审批人员和决定时间",
        ),
        (
            "payment_recheck",
            "付款复核",
            "付款复核要求按合同编号查到凭证并核对付款账户归属。",
            "出纳复核凭证时按什么定位？",
            "合同编号",
        ),
    ],
    "risk": [
        (
            "contract_party",
            "签约主体",
            "签约主体指实际承担合同权利与义务的单位，以登记主体确认为准。",
            "谁承担合同权利与义务？",
            "登记主体",
        ),
        (
            "delegation",
            "签约授权",
            "签约授权以书面授权书为依据，须确认代理事项和授权期限。",
            "代理签约须核对什么期限？",
            "授权期限",
        ),
        (
            "guarantee_clause",
            "担保条款",
            "担保条款约定责任形式、担保范围与期间，应由合同审查人复核。",
            "担保约定需要复核哪些范围？",
            "担保范围与期间",
        ),
        (
            "dispute_terms",
            "争议解决",
            "争议解决约定明确争议管辖及处理方式，应与签约主体及合同版本一致。",
            "争议约定与什么资料交叉核对？",
            "签约主体及合同版本",
        ),
        (
            "missing_authority",
            "授权证据补充",
            "签约授权证据缺失时退回补充，核对原件后再形成审查结论。",
            "缺少授权书时如何处理？",
            "退回补充",
        ),
    ],
    "audit": [
        (
            "issue_record",
            "问题线索",
            "问题线索以问题登记单记录事实、原始证据和发现时间。",
            "问题线索以什么登记？",
            "问题登记单",
        ),
        (
            "remediation_owner",
            "整改责任人",
            "整改责任人是负责制定措施、提交凭据并按期反馈的经办人员。",
            "谁提交整改凭据？",
            "经办人员",
        ),
        (
            "remediation_due",
            "整改到期日",
            "整改到期日是完成约定整改措施的最后日期；延期应另行说明。",
            "何时需要补记延期说明？",
            "延期",
        ),
        (
            "verification",
            "独立复核",
            "独立复核由未办理该项整改的复核人对照原始证据和整改措施。",
            "整改验收应由何人复核？",
            "未办理该项整改",
        ),
        (
            "closure",
            "整改验收",
            "整改验收需留存签署意见和签收时间，可从已结事项查回问题底稿。",
            "验收完成后保留什么时间？",
            "签收时间",
        ),
    ],
    "fns": [
        (
            "finance_client",
            "融资客户",
            "融资客户是按合成统一社会信用代码识别的借款主体。",
            "通过什么识别融资客户？",
            "合成统一社会信用代码",
        ),
        ("balance", "融资余额", "融资余额是观察日在账融资的未清偿金额，以元计量。", "余额采用什么时间口径？", "观察日"),
        (
            "statistical_share",
            "统计共享",
            "统计共享仅提供经授权的汇总结果，不包含融资客户的原始台账行。",
            "对集团开放的统计包含什么？",
            "经授权的汇总结果",
        ),
        (
            "industry_barrier",
            "实业信息隔离",
            "实业信息隔离将对实业子公司的可见级别限制为已发布定义。",
            "实业子公司能读取哪类信息？",
            "已发布定义",
        ),
        (
            "reconciliation",
            "主体比对",
            "主体比对依据统一社会信用代码核查供应商与融资客户的重合情况。",
            "跨机构主体按什么比对？",
            "统一社会信用代码",
        ),
    ],
}


def comparative_assets(org: str, object_id: str = "") -> list[tuple[dict, str, str]]:
    """Real, separately versioned definitions referenced by PF12 to PF15."""
    from backend import demo_blueprints as spec

    out = []

    def add(kind: str, key: str, label: str, source: str, phrase: str, payload: dict, **meta: str) -> None:
        out.append((spec.asset(org, kind, key, label, payload, element_key=key, **meta), source, phrase))

    if org in {"eqp", "hq"}:
        headquarters = org == "hq"
        add(
            "data",
            "gross_net_contract",
            "新签合同额",
            "metric-handbook" if headquarters else "operating-statistics",
            "新签合同额",
            {
                "definition": "期间内新签合同按不含税金额统计。"
                if headquarters
                else "期间内新签合同按含税金额登记；税额单列后才可与集团比较。",
                "unit": "元" if headquarters else "万元",
                "grain": "每份新签合同",
            },
        )
    if org in {"hq", "fin", "eqp"}:
        eqp = org == "eqp"
        add(
            "term",
            "payer_account",
            "付款账户",
            "operating-statistics" if eqp else "payment-authority" if org == "fin" else "group-minutes",
            "账户",
            {"definition": "收款方开户银行用于收取货款的账户。" if eqp else "本机构向对手划款的银行结算账户。"},
        )
    if org in {"con", "hq"}:
        if org == "hq":
            object_id = spec.ident(org, "object_type", "approval_facts")
            add(
                "object_type",
                "approval_facts",
                "采购审批核对对象",
                "procurement-v2",
                "审批",
                {
                    "schema": "object_type/1",
                    "definition": "核对采购合同的审批金额和材料状态。",
                    "grain": "每份采购合同",
                    "identity": {"properties": ["contract_no"]},
                    "properties": [
                        {
                            "key": "contract_no",
                            "name": "合同编号",
                            "datatype": "string",
                            "note": "采购合同在来源机构内的唯一编号。",
                        },
                        {
                            "key": "contract_amount",
                            "name": "合同金额",
                            "datatype": "decimal",
                            "unit": "元",
                            "note": "采购审批采用以元计量的合同金额。",
                        },
                        {
                            "key": "approved",
                            "name": "具备审批材料",
                            "datatype": "boolean",
                            "note": "有材料为是，明确缺失为否，未知保留空值。",
                        },
                    ],
                },
            )
        else:
            object_id = spec.ident(org, "object_type", "contracts")
        threshold = 200000 if org == "hq" else 100000
        add(
            "rule",
            "approval_threshold",
            "审批门槛",
            "procurement-v2" if org == "hq" else "subcontract",
            "审批",
            {
                "definition": f"合同金额达到{threshold // 10000}万元须具备审批材料。",
                "scope": "采购合同审批核对",
                "conditions": "达到本版规定的审批门槛。",
                "exceptions": "框架协议订单按原授权另行复核。" if org == "hq" else "按本机构现行条款逐份办理。",
                "judgement": {
                    "applies_to": {"object_type": object_id},
                    "condition": {"oxl": f"contract_amount >= {threshold}"},
                    "requirement": {"oxl": "approved == true"},
                    "exceptions": [],
                    "test_cases": [
                        {
                            "name": "达到门槛并获批",
                            "input": {"contract_amount": threshold, "approved": True},
                            "expected": "pass",
                        },
                        {
                            "name": "达到门槛且明确未获批",
                            "input": {"contract_amount": threshold, "approved": False},
                            "expected": "violate",
                        },
                        {
                            "name": "不足门槛",
                            "input": {"contract_amount": threshold - 1, "approved": False},
                            "expected": "not_applicable",
                        },
                    ],
                },
            },
            valid_from="2026-07-01",
        )
    return out
