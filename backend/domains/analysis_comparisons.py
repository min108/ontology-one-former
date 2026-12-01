"""Derived columns, group rankings, period comparisons and exception lists for attachment or query tables."""

from __future__ import annotations

import keyword
from collections import Counter
from decimal import Decimal
from typing import TYPE_CHECKING

from backend.core.errors import ApiError
from backend.kernel import oxl

if TYPE_CHECKING:
    from backend.domains.analysis_tables import Operation

EXTENDED = {"derive", "top_n", "share", "rank", "compare", "dedupe", "detect"}
PERIOD_FIELDS = ("基期值", "本期值", "差额", "变化率（%）")


def formula_fields(columns: list[str]) -> dict[str, str]:
    values = set(columns)
    fields = {}
    for i, label in enumerate(columns, 1):
        symbol = label
        if (
            not symbol.isascii()
            or not symbol.isidentifier()
            or keyword.iskeyword(symbol)
            or symbol in {"true", "false", "null", "_oxl_if"}
        ):
            symbol = f"col_{i}"
            while symbol in fields or symbol in values:
                symbol += "_"
        fields[symbol] = label
    return fields


def new_columns(existing: list[str], extra: tuple[str, ...]) -> list[str]:
    names = [*existing, *extra]
    if len(set(names)) != len(names):
        raise ApiError("VALIDATION_FAILED", "生成的列名已存在，请调整结果列名或分组字段。")
    return names


def ranked(rows: list[dict], column: str, descending: bool) -> list[dict]:
    from backend.domains.analysis_tables import number

    def key(row: dict) -> tuple:
        value = row[column]
        return (0, number(value)) if type(value) in {int, float, Decimal} else (1, str(value))

    return sorted((r for r in rows if r[column] not in ("", None)), key=key, reverse=descending)


def period_values(rows: list[dict], action: Operation) -> dict:
    from backend.domains.analysis_tables import Measure, grid, grouping, number, reduced, scalar

    columns = new_columns(action.columns, PERIOD_FIELDS)
    measure = Measure(function="sum", column=action.column, name="合计")
    periods = (action.baseline, action.current)
    observed = [r[action.period_column] for r in rows if r[action.period_column] not in (None, "")]
    if observed and all(type(v) in (int, float) for v in observed):
        periods = tuple(scalar(number(v)) for v in periods)
    if periods[0] == periods[1]:
        raise ApiError("VALIDATION_FAILED", "请选择两个不同的期间。")
    pairs = [r for r in rows if r[action.period_column] in periods]
    results = []
    for keys, group in grouping(pairs, action.columns).items():
        amounts = [reduced([r for r in group if r[action.period_column] == period], measure) for period in periods]
        left, right = (Decimal(str(v)) if v is not None else None for v in amounts)
        difference = None if left is None or right is None else right - left
        change = None if difference is None or left == 0 else difference * 100 / abs(left)
        results.append(
            dict(zip(action.columns, keys, strict=True))
            | dict(zip(PERIOD_FIELDS, [*amounts, scalar(difference), scalar(change)], strict=True))
        )
    return grid(columns, results)


def duplicate_key(row: dict, columns: list[str]) -> tuple | None:
    if any(row[c] in (None, "") for c in columns):
        return None
    return tuple(value_key(row[c]) for c in columns)


def value_key(value: object) -> tuple:
    return ("number" if type(value) in (int, float, Decimal) else type(value).__name__, value)


def compute(left: dict, action: Operation) -> dict:
    from backend.domains.analysis_tables import grid, grouping, matches, number, scalar

    columns, rows, truncated = left["columns"], left["rows"], left["truncated"]
    if action.op == "derive":
        names = new_columns(columns, (action.name,))
        fields = formula_fields(columns)
        try:
            expr = oxl.parse(action.expression, properties=fields.keys())
            day = oxl.as_of_date(action.as_of)
            values = []
            for row in rows:
                data = {key: None if row[fields[key]] == "" else row[fields[key]] for key in expr.references}
                values.append(row | {action.name: scalar(oxl.evaluate(expr, data, as_of=day))})
        except oxl.OXLError as exc:
            raise ApiError("VALIDATION_FAILED", exc.message) from exc
        return grid(names, values, truncated)
    if action.op == "compare" or (action.op == "detect" and action.detection == "change"):
        if action.period_column not in columns:
            raise ApiError("VALIDATION_FAILED", "所选期间字段不在原表中。")
        compared = period_values(rows, action)
        result = compared["rows"]
        if action.op == "detect":
            result = [
                r
                for r in result
                if r[PERIOD_FIELDS[3]] is not None and abs(number(r[PERIOD_FIELDS[3]])) >= number(action.value)
            ]
        return grid(compared["columns"], result, truncated)
    if action.op == "dedupe" or (action.op == "detect" and action.detection == "duplicate"):
        keys = [duplicate_key(row, action.columns or columns) for row in rows]
        if action.op == "detect":
            counts = Counter(keys)
            return grid(
                columns, [r for r, k in zip(rows, keys, strict=True) if k is not None and counts[k] > 1], truncated
            )
        unique = set()
        kept = []
        for row, key in zip(rows, keys, strict=True):
            if key is None or key not in unique:
                kept.append(row)
            if key is not None:
                unique.add(key)
        return grid(columns, kept, truncated)
    if action.op == "detect":
        threshold = number(action.value)
        test = action.model_copy(update={"value": scalar(threshold)})
        return grid(
            columns,
            [r for r in rows if r[action.column] not in ("", None) and matches(r[action.column], test)],
            truncated,
        )
    grouped = grouping(rows, action.columns)
    if action.op == "top_n":
        result = [
            r for group in grouped.values() for r in ranked(group, action.column, action.descending)[: action.limit]
        ]
        return grid(columns, result, truncated)
    label = action.name or ("占比（%）" if action.op == "share" else "名次")
    names = new_columns(columns, (label,))
    # Store by group and business value. Rows with equal business values receive the same rank.
    scores = {}
    for key, group in grouped.items():
        if action.op == "share":
            values = [r[action.column] for r in group if r[action.column] not in ("", None)]
            total = sum((number(value) for value in values), Decimal(0))
            scores[key] = {value_key(v): scalar(number(v) * 100 / total) if total else None for v in values}
        else:
            positions = {}
            for position, row in enumerate(ranked(group, action.column, action.descending), 1):
                positions.setdefault(value_key(row[action.column]), position)
            scores[key] = positions
    return grid(
        names,
        [r | {label: scores[tuple(r[c] for c in action.columns)].get(value_key(r[action.column]))} for r in rows],
        truncated,
    )
