"""Bounded reporting evidence from the exact authorized objects used by a rule."""

from dataclasses import replace
from decimal import Decimal

from backend.kernel import object_values, oxl

MAX_EXCEPTION_ROWS = 8
MAX_RELATED_ROWS = 12
COMPARISONS = {">=": "大于或等于", ">": "大于", "<=": "小于或等于", "<": "小于"}


def _dated_bound(condition: oxl.Expression, day: str | None) -> dict:
    root = condition.root
    if root.kind != "compare" or len(root.value) != 1 or root.value[0] not in COMPARISONS:
        return {}
    field, bound = root.children
    if field.kind != "property":
        return {}
    pending = [bound]
    while pending:
        node = pending.pop()
        if node.kind in {"property", "aggregate"}:
            return {}
        pending.extend(node.children)
    prop = condition.properties[field.value]
    if prop.get("datatype") not in {"decimal", "integer"}:
        return {}
    try:
        value = oxl.evaluate(replace(condition, root=bound), {}, as_of=day)
    except oxl.OXLError:
        return {}
    if type(value) not in (int, float):
        return {}
    return {
        "property": field.value,
        "label": prop.get("name") or field.value,
        "operator": COMPARISONS[root.value[0]],
        "bound": value,
        "unit": prop.get("unit", ""),
    }


def _ledger_row(record: dict) -> dict | None:
    ref = record["object_ref"]
    location = ref.get("row_ref") or {}
    if type(location.get("source_row")) is not int or not location.get("sheet") or not location.get("dataset_id"):
        return None
    return {
        "binding_id": ref["binding_id"],
        "sheet": location["sheet"],
        "source_row": location["source_row"],
        "key": ref["key"],
    }


def for_result(
    formulas: list[oxl.Expression], day: str | None, objects: list, findings: list, related_records: dict
) -> dict:
    condition, requirement = formulas[:2]
    result = {}
    if threshold := _dated_bound(condition, day):
        result["threshold"] = threshold
        # Only referenced object inputs are eligible. Unknown and false stay distinct.
        keys = sorted(
            k
            for k in condition.references | requirement.references
            if condition.properties[k].get("datatype") in {"decimal", "integer", "boolean"}
        )
        fields = [
            {
                "key": k,
                "name": condition.properties[k].get("name") or k,
                "unit": condition.properties[k].get("unit", ""),
                "datatype": condition.properties[k].get("datatype", ""),
            }
            for k in keys
        ]
        rows = []
        for record, finding in zip(objects, findings, strict=False):
            if finding["outcome"] in {"violate", "needs_review"} and (source := _ledger_row(record)):
                rows.append(
                    {"source": source, "values": [object_values.json_scalar(record["input"].get(k)) for k in keys]}
                )
                if len(rows) == MAX_EXCEPTION_ROWS:
                    break
        if rows:
            result["source_values"] = {"fields": fields, "rows": rows}
    root = requirement.root
    if root.kind != "compare" or root.value not in (("<=",), (">=",)):
        return result
    summed, ceiling = root.children if root.value == ("<=",) else reversed(root.children)
    if ceiling.kind != "property" or summed.kind != "aggregate" or summed.value[0] != "sum":
        return result
    _, relation, key = summed.value
    base = requirement.properties[ceiling.value]
    detail = requirement.relations[relation][key]
    unit = base.get("unit")
    if not unit or unit != detail.get("unit") or relation not in related_records:
        return result
    join_key, indexed = related_records[relation]
    comparisons = []
    for record, finding in zip(objects, findings, strict=False):
        if finding["outcome"] != "violate" or not (source := _ledger_row(record)):
            continue
        ceiling_value = record["input"].get(ceiling.value)
        group = indexed.get(record["input"].get(join_key), [])
        amounts = [row["input"].get(key) for row in group]
        if type(ceiling_value) not in {int, Decimal} or any(type(v) not in {int, Decimal} for v in amounts):
            continue
        total = sum(amounts, Decimal(0))
        if total <= ceiling_value:
            continue
        detail_rows = []
        for row in group[:MAX_RELATED_ROWS]:
            if location := _ledger_row(row):
                detail_rows.append({"source": location, "value": object_values.json_scalar(row["input"][key])})
        comparisons.append(
            {
                "source": source,
                "limit": object_values.json_scalar(ceiling_value),
                "total": format(total, "f"),
                "excess": format(total - ceiling_value, "f"),
                "related_count": len(group),
                "related": detail_rows,
            }
        )
        if len(comparisons) == MAX_EXCEPTION_ROWS:
            break
    if comparisons:
        result["excess"] = {
            "limit_name": base.get("name") or ceiling.value,
            "value_name": detail.get("name") or key,
            "unit": unit,
            "rows": comparisons,
        }
    return result
