"""A bounded presentation of the measures and groups in a verified aggregate result."""

CAPABILITIES = {"object.aggregate", "metric.evaluate"}
OPERATIONS = {"count": "计数", "sum": "合计", "avg": "平均值", "min": "最小值", "max": "最大值"}
MAX_FACTS = 20


def display(value: object) -> object:
    if isinstance(value, str) and len(value) > 128:
        return "请在结果表查看完整值"
    return value


def project(capability: str, args: dict, result: dict, bindings: list[dict]) -> dict:
    fields = {
        item["property"]: item["column"]
        for binding in bindings
        for item in binding["property_map"]
        if item.get("column")
    }
    unit = result.get("unit") if capability == "metric.evaluate" else None
    measures = [{"as": "value"}] if capability == "metric.evaluate" else args["measures"]
    facts = []
    rows = result["items"]
    long_value = False
    for row in rows[:MAX_FACTS]:
        group = []
        for key in args.get("group_by", []):
            value = display(row[key])
            long_value |= value != row[key]
            group.append(f"{fields.get(key, key)} · {value if value is not None else '未填写'}")
        for measure in measures:
            if len(facts) >= MAX_FACTS:
                break
            field = measure.get("property")
            name = fields.get(field, field) or ""
            label = name + OPERATIONS[measure["agg"]] if "agg" in measure else "指标值"
            value = display(row[measure["as"]])
            long_value |= value != row[measure["as"]]
            fact = {"label": " / ".join([*group, label]), "value": value if value is not None else "暂无可核算数值"}
            if unit and value is not None and value == row[measure["as"]]:
                fact["unit"] = unit
            facts.append(fact)
    groups = result["groups"] if capability == "metric.evaluate" else result["total"]
    return {"facts": facts, "groups": groups, "limited": long_value or groups * len(measures) > len(facts)}
