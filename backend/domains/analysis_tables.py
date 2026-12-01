"""Bounded, declarative operations on authorized rows; tabular values never become code."""

import csv
import io
import re
import zipfile
from collections import defaultdict
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from itertools import islice
from typing import Annotated, Literal, Self

from openpyxl import load_workbook
from pydantic import Field, model_validator

from backend.core.errors import ApiError, StrictModel
from backend.infra.runtime_services import require_analysis

MAX_ROWS = 10000
MAX_COLUMNS = 100
Column = Annotated[str, Field(min_length=1, max_length=100)]
Scalar = str | int | float | bool | None


class Measure(StrictModel):
    name: Column
    function: Literal["count", "sum", "avg", "min", "max"] = "count"
    column: Column | None = None


class Operation(StrictModel):
    op: Literal[
        "filter",
        "select",
        "group_aggregate",
        "sort",
        "join",
        "pivot",
        "derive",
        "top_n",
        "share",
        "rank",
        "compare",
        "dedupe",
        "detect",
    ]
    columns: list[Column] = Field(default_factory=list, max_length=50)
    column: Column | None = None
    right_key: Column | None = None
    comparison: Literal["eq", "ne", "gt", "gte", "lt", "lte", "contains"] = "eq"
    value: Scalar = None
    descending: bool = False
    measures: list[Measure] = Field(default_factory=list, max_length=12)
    join_type: Literal["inner", "left"] = "inner"
    name: Column | None = None
    expression: str | None = Field(default=None, min_length=1, max_length=500)
    as_of: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    limit: int = Field(default=10, ge=1, le=MAX_ROWS)
    period_column: Column | None = None
    baseline: Scalar = None
    current: Scalar = None
    detection: Literal["duplicate", "threshold", "change"] = "duplicate"

    @model_validator(mode="after")
    def validate_shape(self) -> Self:
        trend = self.op == "compare" or (self.op == "detect" and self.detection == "change")
        numeric_test = self.op == "detect" and self.detection in {"threshold", "change"}
        if self.op == "derive" and (not self.name or not self.expression or not self.expression.strip()):
            raise ValueError("请填写新列名和计算式")
        if self.op in {"top_n", "rank"} and "descending" not in self.model_fields_set:
            self.descending = True
        if trend and (
            not self.period_column
            or self.baseline in ("", None)
            or self.current in ("", None)
            or self.baseline == self.current
            or self.period_column in self.columns
        ):
            raise ValueError("请选择期间字段及两个不同的期间，分组字段不能重复包含期间")
        if numeric_test and (type(self.value) not in (int, float) or (self.detection == "change" and self.value < 0)):
            raise ValueError("请填写要核对的数值界限或变动百分比")
        if numeric_test and self.detection == "threshold" and self.comparison not in {"gt", "gte", "lt", "lte"}:
            raise ValueError("请明确数值界限的比较方式")
        if (
            self.op in {"filter", "sort", "join", "pivot", "top_n", "rank", "share"} or trend or numeric_test
        ) and not self.column:
            raise ValueError("请选择操作字段")
        if self.op == "select" and not self.columns:
            raise ValueError("请选择展示字段")
        if self.op in {"group_aggregate", "pivot"} and not self.measures:
            raise ValueError("请填写汇总方式")
        names = [m.name for m in self.measures]
        if len(set(names + self.columns)) != len(names + self.columns):
            raise ValueError("汇总名称和字段不能重复")
        if self.op == "join" and not self.right_key:
            raise ValueError("请选择第二张表的连接字段")
        if self.op == "pivot" and len(self.measures) != 1:
            raise ValueError("每次透视请选择一项汇总")
        return self


def number(value: Scalar) -> Decimal:
    try:
        numeric = Decimal(str(value).replace(",", ""))
        if not numeric.is_finite() or abs(numeric.adjusted()) > 64:
            raise ValueError
        return numeric
    except (ValueError, InvalidOperation) as error:
        raise ApiError("VALIDATION_FAILED", "请选择数值字段再计算。") from error


def scalar(value: object) -> Scalar:
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    raise ApiError("VALIDATION_FAILED", "该字段不能作为表格单元格。")


def grid(columns: list[str], rows: list[dict], truncated: bool = False) -> dict:
    if len(columns) > MAX_COLUMNS or len(set(columns)) != len(columns):
        raise ApiError("VALIDATION_FAILED", "字段重复或过多，请缩小查询。")
    return {"columns": columns, "rows": rows[:MAX_ROWS], "truncated": truncated or len(rows) > MAX_ROWS}


def table_file(filename: str, raw: bytes, selected: str = "") -> tuple[dict, str, list[str]]:
    workbook = None
    try:
        if filename.lower().endswith(".csv"):
            try:
                decoded = raw.decode("utf-8-sig")
            except UnicodeDecodeError:
                decoded = raw.decode("gb18030")
            sheets = ["数据"]
            if selected and selected not in sheets:
                raise ApiError("NOT_FOUND")
            rows = iter(csv.reader(io.StringIO(decoded, newline="")))
        elif filename.lower().endswith(".xlsx"):
            with zipfile.ZipFile(io.BytesIO(raw)) as container:
                if len(container.infolist()) > 2000 or sum(v.file_size for v in container.infolist()) > 64 * 1024**2:
                    raise ApiError("VALIDATION_FAILED", "工作簿解压后过大，请缩小工作表。")
            workbook = load_workbook(io.BytesIO(raw), read_only=True, data_only=True, keep_links=False)
            sheets = workbook.sheetnames
            if not sheets or (selected and selected not in sheets):
                raise ApiError("NOT_FOUND")
            page = workbook[selected or sheets[0]]
            if (page.max_column or 0) > MAX_COLUMNS:
                raise ApiError("VALIDATION_FAILED", "请先选择或整理不超过一百列的附件。")
            rows = iter(page.values)
        else:
            raise ApiError("VALIDATION_FAILED", "请选择会话中的表格附件。")
        first = next((row for row in rows if any(v not in ("", None) for v in row)), None)
        if not first or len(first) > MAX_COLUMNS:
            raise ApiError("VALIDATION_FAILED", "找不到可用表头，或列数超过上限。")
        columns = [str(v).strip() if v is not None else "" for v in first]
        if any(not c or len(c) > 100 for c in columns) or len(columns) != len(set(columns)):
            raise ApiError("VALIDATION_FAILED", "表头需要使用互不重复的字段名称。")
        values = []
        for row in rows:
            if not any(v not in ("", None) for v in row):
                continue
            if len(row) > len(columns) and any(v not in ("", None) for v in row[len(columns) :]):
                raise ApiError("VALIDATION_FAILED", "数据列数超过表头，请核对原附件。")
            values.append({c: scalar(row[i]) if i < len(row) else None for i, c in enumerate(columns)})
            if len(values) > MAX_ROWS:
                break
        if filename.lower().endswith(".csv"):
            for column in columns:
                if any(tag in column.casefold() for tag in ("编号", "编码", "代码", "账号", "证号", "id", "code")):
                    continue
                populated = [r[column] for r in values if r[column] not in ("", None)]
                if populated and all(
                    isinstance(v, str) and re.fullmatch(r"-?(?:0|[1-9]\d{0,14})(?:\.\d{1,10})?", v) for v in populated
                ):
                    for r in values:
                        v = r[column]
                        r[column] = scalar(Decimal(v)) if v not in ("", None) else None
        return grid(columns, values), selected or sheets[0], sheets
    except (ValueError, UnicodeError, OSError, zipfile.BadZipFile, csv.Error) as exc:
        raise ApiError("VALIDATION_FAILED", "无法读取该表格，请检查工作表和编码。") from exc
    finally:
        if workbook:
            workbook.close()


def reduced(rows: list[dict], metric: Measure) -> Scalar:
    if metric.function == "count" and metric.column is None:
        return len(rows)
    vals = [r[metric.column] for r in rows if r[metric.column] not in (None, "")]
    if metric.function == "count":
        return len(vals)
    if not vals:
        return None
    nums = [number(v) for v in vals]
    if metric.function == "min":
        return scalar(min(nums))
    if metric.function == "max":
        return scalar(max(nums))
    total = sum(nums, Decimal(0))
    return scalar(total / len(nums) if metric.function == "avg" else total)


def grouping(rows: list[dict], fields: list[str]) -> dict:
    groups = defaultdict(list)
    for row in rows:
        groups[tuple(row[k] for k in fields)].append(row)
    if not fields and not groups:
        groups[()] = []
    return groups


def matches(cell: Scalar, action: Operation) -> bool:
    value, op = action.value, action.comparison
    if op == "contains":
        return cell is not None and value is not None and str(value) in str(cell)
    if op in {"eq", "ne"}:
        same = cell == value
        return same if op == "eq" else not same
    if cell in (None, "") or value is None:
        return False
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        left, right = number(cell), number(value)
    else:
        left, right = str(cell), str(value)
    return {"gt": left > right, "gte": left >= right, "lt": left < right, "lte": left <= right}[op]


def compute(left: dict, action: Operation, right: dict | None = None) -> dict:
    require_analysis()
    columns, rows = left["columns"], left["rows"]
    requested = set(action.columns) | ({action.column} if action.column else set())
    requested.update(m.column for m in action.measures if m.column)
    if requested - set(columns) or any(m.function != "count" and not m.column for m in action.measures):
        raise ApiError("VALIDATION_FAILED", "计算使用了表格之外的字段。")
    from backend.domains import analysis_comparisons

    if action.op in analysis_comparisons.EXTENDED:
        return analysis_comparisons.compute(left, action)
    clipped = left["truncated"]
    if action.op == "filter":
        return grid(columns, [r for r in rows if matches(r[action.column], action)], clipped)
    if action.op == "select":
        return grid(action.columns, [{k: r[k] for k in action.columns} for r in rows], clipped)
    if action.op == "sort":
        ready = [r for r in rows if r[action.column] is not None]

        def ordering(row: dict) -> tuple:
            v = row[action.column]
            return (0, number(v)) if isinstance(v, (int, float)) and not isinstance(v, bool) else (1, str(v))

        result = sorted(ready, key=ordering, reverse=action.descending) + [r for r in rows if r[action.column] is None]
        return grid(columns, result, clipped)
    if action.op == "join":
        if not right or action.right_key not in right["columns"]:
            raise ApiError("VALIDATION_FAILED", "连接需要来自同一会话的第二张表及其字段。")
        idx = defaultdict(list)
        for row in right["rows"]:
            key = row[action.right_key]
            if key is not None and key != "":
                idx[key].append(row)
        mapped = {k: ("右表·" + k if k in columns else k) for k in right["columns"] if k != action.right_key}
        joined = (
            row | {name: second.get(key) for key, name in mapped.items()}
            for row in rows
            for second in (idx.get(row[action.column]) or ([{}] if action.join_type == "left" else []))
        )
        return grid(columns + list(mapped.values()), list(islice(joined, MAX_ROWS + 1)), clipped or right["truncated"])
    groups = grouping(rows, action.columns)
    if action.op == "group_aggregate":
        return grid(
            action.columns + [m.name for m in action.measures],
            [
                dict(zip(action.columns, keys, strict=True)) | {m.name: reduced(members, m) for m in action.measures}
                for keys, members in groups.items()
            ],
            clipped,
        )
    buckets = list(dict.fromkeys(str(r[action.column]) for r in rows if r[action.column] is not None))
    if len(buckets) + len(action.columns) > MAX_COLUMNS or set(buckets) & set(action.columns):
        raise ApiError("VALIDATION_FAILED", "透视结果字段过多或重名，请先筛选。")
    result = []
    for keys, members in groups.items():
        parts = defaultdict(list)
        for member in members:
            if member[action.column] is not None:
                parts[str(member[action.column])].append(member)
        result.append(
            dict(zip(action.columns, keys, strict=True)) | {b: reduced(parts[b], action.measures[0]) for b in buckets}
        )
    return grid(action.columns + buckets, result, clipped)
