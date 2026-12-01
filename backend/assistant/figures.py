"""A bounded presentation of the measures and groups in a verified aggregate result."""

from backend import db
from backend.kernel import bindings as source_bindings
from backend.kernel import editions
from backend.security import visibility

CAPABILITIES = {"object.aggregate", "metric.evaluate"}
OPERATIONS = {"count": "计数", "sum": "合计", "avg": "平均值", "min": "最小值", "max": "最大值"}
MAX_FACTS = 20


def display(value: object) -> object:
    if isinstance(value, str) and len(value) > 128:
        return "请在结果表查看完整值"
    return value


def for_result(conn: db.Connection, capability: str, args: dict, result: dict, bindings: list[dict]) -> dict:
    with visibility.assistant_publication(True):
        scope = visibility.scope_for(conn, published_only=True)
        props = {}
        if capability == "object.aggregate":
            obj, props = source_bindings.object_schema(conn, scope, args["object_type"])
        elif basis := result.get("edition"):
            obj, _ = editions.select(scope, basis["requested_id"], basis["as_of"])
        else:
            obj = visibility.visible_entity(conn, args["entity_id"], scope=scope)
        return project(capability, args, result, bindings, obj["title"], props)


def project(
    capability: str, args: dict, result: dict, bindings: list[dict], subject: str = "", properties: dict | None = None
) -> dict:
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
            prop = (properties or {}).get(field, {})
            name = prop.get("name") or fields.get(field, field) or ""
            label = name + OPERATIONS[measure["agg"]] if "agg" in measure else "指标值"
            value = display(row[measure["as"]])
            long_value |= value != row[measure["as"]]
            fact = {"label": " / ".join([*group, label]), "value": value if value is not None else "暂无可核算数值"}
            measure_unit = unit or (prop.get("unit") if measure.get("agg") in {"sum", "avg", "min", "max"} else None)
            if measure_unit and value is not None and value == row[measure["as"]]:
                fact["unit"] = measure_unit
            if subject:
                fact["subject"] = subject
            facts.append(fact)
    groups = result["groups"] if capability == "metric.evaluate" else result["total"]
    return {"facts": facts, "groups": groups, "limited": long_value or groups * len(measures) > len(facts)}
