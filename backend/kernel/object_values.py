"""Typed, deterministic operations over authorized object properties."""

from collections import defaultdict
from collections.abc import Iterable
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from math import isfinite

from backend.capabilities.object_models import Condition, Measure, PairWindow
from backend.core.errors import ApiError


def property_value(
    raw: object, datatype: str, transform: str = "identity", factor: object = 1
) -> str | int | Decimal | bool | None:
    """Return a typed scalar; an unparseable or absent cell remains missing."""
    if raw is None or isinstance(raw, (dict, list)) or (isinstance(raw, str) and not raw.strip()):
        return None
    text = str(raw).strip()
    if datatype in {"decimal", "integer"}:
        if isinstance(raw, bool):
            return None
        try:
            value = Decimal(text.replace(",", "")) * Decimal(str(factor))
            if transform == "scale10000":
                value *= 10000
            elif transform == "scale0.0001":
                value /= 10000
            if not value.is_finite():
                return None
            if datatype == "integer":
                return int(value) if value == value.to_integral_value() else None
            return value
        except (InvalidOperation, ArithmeticError, ValueError):
            return None
    if datatype == "boolean":
        if text.casefold() in {"true", "是", "1", "有"}:
            return True
        if text.casefold() in {"false", "否", "0", "无"}:
            return False
        return None
    if datatype in {"date", "datetime"}:
        try:
            if isinstance(raw, datetime):
                return raw.date().isoformat() if datatype == "date" else raw.isoformat()
            if datatype == "date":
                return date.fromisoformat(text.replace("/", "-")).isoformat()
            return datetime.fromisoformat(text.replace("/", "-")).isoformat()
        except ValueError:
            return None
    return text if transform == "trim" else str(raw)


def json_scalar(value: object) -> object:
    if isinstance(value, Decimal):
        # Keep significant digits in the response and defer localized formatting to the UI.
        return format(value, "f")
    if isinstance(value, float) and not isfinite(value):
        return None
    return value


def compile_conditions(conditions: list[Condition], properties: dict) -> list[tuple]:
    result = []
    for condition in conditions:
        key, op = condition.property, condition.op
        if key not in properties:
            raise ApiError("VALIDATION_FAILED", "筛选条件引用了未绑定的属性。")
        value = condition.value
        kind = properties[key].get("datatype", "string")
        if op in {"is_null", "is_not_null"}:
            # Explicit boolean false negates the unary test. Zero, a blank cell
            # and a missing property must remain distinct throughout a scan.
            expected_null = op == "is_null"
            result.append((key, "is_null", not expected_null if value is False else expected_null))
            continue
        if op == "between":
            if kind not in {"integer", "decimal", "date"} or not isinstance(value, list) or len(value) != 2:
                raise ApiError("VALIDATION_FAILED", "区间需包含同一数值或日期属性的下限和上限。")
            low, high = (property_value(endpoint, kind) for endpoint in value)
            if low is None or high is None or low > high:
                raise ApiError("VALIDATION_FAILED", "请核对区间两端的类型及先后次序。")
            result.extend([(key, "gte", low), (key, "lte", high)])
            continue
        values = value if op == "in" else [value]
        if not isinstance(values, list) or not 1 <= len(values) <= 50:
            raise ApiError("VALIDATION_FAILED", "筛选条件的值不符合此操作。")
        typed = [property_value(v, kind) for v in values]
        if any(v is None for v in typed) or (op == "contains" and kind not in {"string", "enum"}):
            raise ApiError("VALIDATION_FAILED", "筛选值与业务属性的类型不一致。")
        result.append((key, op, frozenset(typed) if op == "in" else typed[0]))
    return result


def matches(values: dict, conditions: list[tuple]) -> bool:
    for key, op, wanted in conditions:
        value = values.get(key)
        if op == "is_null":
            if (value is None) != wanted:
                return False
        elif (
            value is None
            or (op == "eq" and value != wanted)
            or (op == "ne" and value == wanted)
            or (op == "gt" and value <= wanted)
            or (op == "gte" and value < wanted)
            or (op == "lt" and value >= wanted)
            or (op == "lte" and value > wanted)
            or (op == "in" and value not in wanted)
            or (op == "contains" and wanted.casefold() not in value.casefold())
        ):
            return False
    return True


def aggregate(rows: Iterable[dict], group_by: list[str], measures: list[Measure]) -> list[dict]:
    groups: dict[tuple, dict] = {}
    if not group_by:
        groups[()] = {}
    for row in rows:
        key = tuple(row.get(field) for field in group_by)
        group = groups.setdefault(key, {})
        for item in measures:
            bucket = group.setdefault(item.alias, [0, None])
            value = row.get(item.property) if item.property else 1
            if value is None:
                continue
            bucket[0] += 1
            if item.agg == "count":
                continue
            if item.agg in {"sum", "avg"}:
                if isinstance(value, bool) or not isinstance(value, (Decimal, int)):
                    raise ApiError("VALIDATION_FAILED", "求和与平均只适用于数值属性。")
                bucket[1] = (bucket[1] or 0) + value
            elif bucket[1] is None:
                bucket[1] = value
            elif item.agg == "min":
                bucket[1] = min(bucket[1], value)
            else:
                bucket[1] = max(bucket[1], value)
    output = []
    for key, group in groups.items():
        total = dict(zip(group_by, key, strict=True))
        for item in measures:
            count, value = group.get(item.alias, (0, None))
            if item.agg == "count":
                value = count
            elif item.agg == "avg" and count:
                value = Decimal(value) / count
            total[item.alias] = value
        output.append(total)
    return output


def nearby_pairs(rows: list[dict], spec: PairWindow, limit: int) -> tuple[int, int, list[dict]]:
    """Count each unordered pair once. Keep only the requested sample, even for a large equal-key group."""
    groups = defaultdict(list)
    incomplete = 0
    for row in rows:
        fields, ref = row["input"], row["object_ref"]
        keys = tuple(fields.get(k) for k in spec.same_properties)
        when = fields.get(spec.date_property)
        if when is None or any(v is None for v in keys):
            incomplete += 1
            continue
        groups[(ref["binding_id"], *keys)].append((date.fromisoformat(when).toordinal(), ref))
    count, examples = 0, []
    for members in groups.values():
        members.sort(key=lambda member: member[0])
        left = 0
        for right, (day, ref) in enumerate(members):
            while day - members[left][0] > spec.within_days:
                left += 1
            count += right - left
            for index in range(left, min(right, left + limit - len(examples))):
                earlier, other = members[index]
                examples.append({"left_ref": other, "right_ref": ref, "days_apart": day - earlier})
    return count, incomplete, examples
