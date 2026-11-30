"""Company-specific synthetic definitions for the procurement and deposit scenarios."""

from collections.abc import Iterator

LABELS = {
    "financing": "融资客户余额",
    "contracts": "采购合同",
    "payments": "付款记录",
    "suppliers": "供应商档案",
    "deposits": "保证金记录",
}
SHEETS = {"financing": "融资", "contracts": "合同", "payments": "付款", "suppliers": "单位", "deposits": "保证金"}
FIELDS = {
    "融资编号": ("finance_no", "string", "编号"),
    "融资余额（元）": ("balance", "decimal", "元"),
    "观察日期": ("observation", "date", "日"),
    "合同编号": ("contract_no", "string", "编号"),
    "主体编号": ("supplier_no", "string", "编号"),
    "签订日期": ("signed_on", "date", "日"),
    "合同金额（元）": ("contract_amount", "decimal", "元"),
    "签约金额（万元）": ("contract_amount", "decimal", "元"),
    "已具备审批材料": ("approved", "boolean", "是否"),
    "付款编号": ("payment_no", "string", "编号"),
    "付款日期": ("paid_on", "date", "日"),
    "支付金额（元）": ("paid_amount", "decimal", "元"),
    "支付金额（万元）": ("paid_amount", "decimal", "元"),
    "收款账户": ("account", "string", "账户"),
    "单位名称": ("name", "string", "名称"),
    "合成统一社会信用代码": ("credit_code", "string", "代码"),
    "保证金编号": ("deposit_no", "string", "编号"),
    "保证金类型": ("deposit_kind", "string", "类别"),
    "合同状态": ("contract_status", "string", "状态"),
    "起算日期": ("begins_on", "date", "日"),
    "应退日期": ("due_on", "date", "日"),
    "实退日期": ("returned_on", "date", "日"),
    "保证金金额（元）": ("deposit_amount", "decimal", "元"),
}
IDENTITIES = {
    "financing": "finance_no",
    "suppliers": "supplier_no",
    "contracts": "contract_no",
    "payments": "payment_no",
    "deposits": "deposit_no",
}
MATERIALS = {
    "eqp": (
        "采购实施细则",
        "第一条　按合同编号逐笔归集付款。合同累计付款不得超过已签合同含税金额。\n"
        "第二条　以二〇二六年七月一日为界，大额审批门槛由十万元调整为二十万元。"
        "审批材料空缺时列为待核实，明确未具备材料时登记不符。\n"
        "第三条　同一合同、同一金额与收款账户在三日内出现两笔不同付款，应回看两行凭证核实。",
    ),
    "con": (
        "保证金管理细则",
        "第十一条　投标保证金应在合同签订后五日内退还，履约保证金应在验收合格后三十日内退还。\n"
        "第十二条　应退日已过三十日而履约保证金仍未退还时，需登记复核。缺少实退日期和合同状态时，应先查清合同履行情况。"
        "\n"
        "第十三条　每笔保证金保留合同编号、缴付金额、起算日、应退日和实退日，复核人按台账行定位原始记录。",
    ),
}


def ident(org: str, kind: str, key: str) -> str:
    return "DEMO14-" + org.upper() + "-" + kind + "-" + key


def asset(org: str, kind: str, key: str, title: str, payload: dict, **meta: str) -> dict:
    return {
        "id": ident(org, kind, key),
        "kind": kind,
        "title": "【演示】" + title,
        "summary": payload["definition"],
        "source_kind": "demo",
        "domain": "招标采购" if org == "eqp" else "财务资金",
        "payload": ({"schema": "term/1", **payload} if kind == "term" else payload),
        "meta": {
            "element_key": (
                {
                    "contracts": "contract",
                    "suppliers": "supplier",
                    "payments": "payment",
                    "deposits": "deposit",
                    "financing": "financing",
                }.get(key, key)
                if kind == "object_type"
                else kind + "_" + key
            ),
            **meta,
        },
    }


def definitions(org: str, books: dict) -> Iterator[dict]:
    seen = set()
    for name, rows in books.items():
        props = []
        for column in rows[0]:
            key, datatype, unit = FIELDS[column]
            display = column.split("（")[0]
            if key not in seen:
                yield asset(
                    org,
                    "data",
                    key,
                    display,
                    {"definition": f"记录{display}，供逐笔关联和核对。", "grain": "一条原始台账记录", "unit": unit},
                )
                seen.add(key)
            props.append(
                {"key": key, "name": display, "datatype": datatype, "unit": unit, "data_id": ident(org, "data", key)}
            )
        label = (
            LABELS[name]
            if org != "con" or name == "deposits"
            else {"suppliers": "往来单位", "contracts": "施工合同", "payments": "支付记录"}[name]
        )
        yield asset(
            org,
            "object_type",
            name,
            label,
            {
                "schema": "object_type/1",
                "definition": "向机构提供货物或服务的外部主体。"
                if name == "suppliers"
                else "按编号登记的" + label + "。",
                "identity": {"properties": [IDENTITIES[name]]},
                "properties": props,
                "grain": "每个编号一条记录",
            },
        )
    if org not in {"con", "eqp"}:
        return
    links = [
        ("supplies", "suppliers", "contracts", "supplier_no", "签订", "由其签订"),
        ("payments", "contracts", "payments", "contract_no", "产生付款", "对应合同"),
    ]
    if "deposits" in books:
        links.append(("deposits", "contracts", "deposits", "contract_no", "登记保证金", "归属合同"))
    for key, source, target, field, verb, inverse in links:
        yield asset(
            org,
            "link_type",
            key,
            verb,
            {
                "schema": "link_type/1",
                "definition": "按" + field + "连接两类台账记录。",
                "verb": verb,
                "inverse_verb": inverse,
                "source_type": ident(org, "object_type", source),
                "target_type": ident(org, "object_type", target),
                "cardinality": "one_to_many",
                "join": {"source_property": field, "target_property": field},
            },
            element_key=key,
        )

    def rule(key: str, title: str, ot: str, condition: str, requirement: str, cases: list[dict]) -> dict:
        return asset(
            org,
            "rule",
            key,
            title,
            {
                "definition": title + "，发现差异后回到原台账核实。",
                "scope": "本机构演示台账",
                "conditions": "按适用对象逐笔核对",
                "exceptions": "按制度明列的例外另行说明，本组台账没有批准例外。",
                "judgement": {
                    "applies_to": {"object_type": ident(org, "object_type", ot)},
                    "condition": {"oxl": condition},
                    "requirement": {"oxl": requirement},
                    "exceptions": [],
                    "test_cases": cases,
                },
            },
            valid_from="2026-01-01",
        )

    def case(name: str, values: dict, expected: str, **extra: dict) -> dict:
        return {"name": name, "input": values, "expected": expected, **extra}

    yield rule(
        "overpaid",
        "累计付款须在合同额内",
        "contracts",
        "true",
        "sum(payments.paid_amount) <= contract_amount",
        [
            case("付款未超合同", {"contract_amount": 100}, "pass", related={"payments": [{"paid_amount": 90}]}),
            case(
                "累计超过合同",
                {"contract_amount": 100},
                "violate",
                related={"payments": [{"paid_amount": 70}, {"paid_amount": 40}]},
            ),
        ],
    )
    if org == "eqp":
        yield rule(
            "approval",
            "大额合同审批材料核对",
            "contracts",
            "contract_amount >= if(today() < '2026-07-01', 100000, 200000)",
            "approved == true",
            [
                case("审批已具备", {"contract_amount": 300000, "approved": True}, "pass"),
                case("审批明确未具备", {"contract_amount": 300000, "approved": False}, "violate"),
                case("材料待确认", {"contract_amount": 300000}, "needs_review"),
            ],
        )
    else:
        yield rule(
            "refund",
            "履约保证金逾期未退核对",
            "deposits",
            "deposit_kind == '履约' and is_null(returned_on)",
            "if(is_null(contract_status), contract_status, days_between(due_on, today()) <= 30)",
            [
                case(
                    "退还期限已到",
                    {"deposit_kind": "履约", "contract_status": "已验收", "due_on": "2000-01-01"},
                    "violate",
                ),
                case("缺合同状态", {"deposit_kind": "履约", "due_on": "2000-01-01"}, "needs_review"),
                case("已经退还", {"deposit_kind": "履约", "returned_on": "2026-05-12"}, "not_applicable"),
            ],
        )
        yield rule(
            "deposit_amount",
            "保证金缴付金额应为正数",
            "deposits",
            "true",
            "deposit_amount > 0",
            [case("有缴付金额", {"deposit_amount": 10}, "pass"), case("无缴付金额", {"deposit_amount": 0}, "violate")],
        )
    for key, table, column, title in [
        ("contract_total", "contracts", "contract_amount", "合同金额合计"),
        ("paid_total", "payments", "paid_amount", "付款金额合计"),
    ] + ([("deposit_total", "deposits", "deposit_amount", "保证金金额合计")] if org == "con" else []):
        yield asset(
            org,
            "metric",
            key,
            title,
            {
                "schema": "metric/1",
                "definition": "逐笔相加已登记的" + title + "。",
                "unit": "元",
                "grain": "每笔业务记录",
                "object_type": ident(org, "object_type", table),
                "formula": {"oxl": column},
                "default_aggregation": "sum",
                "test_cases": [
                    {"name": "十元", "input": {column: 10}, "expected": 10},
                    {"name": "零元", "input": {column: 0}, "expected": 0},
                ],
            },
        )
