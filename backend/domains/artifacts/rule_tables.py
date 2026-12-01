"""Editable tables built only from the evidence in the selected, signed rule receipt."""

from backend.domains.artifacts import editions


def _source(ref: dict) -> tuple[str, str]:
    key = " / ".join(str(value) for value in ref["key"].values())
    return key, f"{ref['sheet']} · 原表第 {ref['source_row']} 行"


def _column(name: str, unit: str) -> str:
    return f"{name}（{unit}）" if unit else name


def _cell(value: object, datatype: str) -> object:
    if value is None:
        return "核对值为空"
    if type(value) is bool:
        return "是" if value else "否"
    return editions.excel_measure(value) if datatype in {"integer", "decimal"} else value


def tables(evidence: dict) -> list[dict]:
    result = []
    values = evidence.get("source_values")
    if values:
        fields = values["fields"]
        columns = ["核对对象", "原表位置"]
        for field in fields:
            label = _column(field["name"], "" if field["unit"] == "是否" else field["unit"])
            columns.append(label if label not in columns else f"{label}（{field['key']}）")
        rows = [
            [*_source(row["source"]), *[_cell(v, f["datatype"]) for f, v in zip(fields, row["values"], strict=True)]]
            for row in values["rows"]
        ]
        result.append({"title": "需办理记录的核对字段", "columns": columns, "rows": rows})
    comparison = evidence.get("excess")
    if comparison:
        unit = comparison["unit"]
        limits, inputs = [], []
        for entry in comparison["rows"]:
            ident, position = _source(entry["source"])
            limits.append(
                [
                    ident,
                    position,
                    editions.excel_measure(entry["limit"]),
                    editions.excel_measure(entry["total"]),
                    editions.excel_measure(entry["excess"]),
                    entry["related_count"],
                ]
            )
            for row in entry["related"]:
                inputs.append([ident, *_source(row["source"]), editions.excel_measure(row["value"])])
        result.append(
            {
                "title": "累计数超过上限的依据",
                "columns": [
                    "核对对象",
                    "原表位置",
                    _column("上限 · " + comparison["limit_name"], unit),
                    _column("累计 · " + comparison["value_name"], unit),
                    _column("超出上限", unit),
                    "关联记录数",
                ],
                "rows": limits,
            }
        )
        if inputs:
            result.append(
                {
                    "title": "关联台账原行",
                    "columns": ["核对对象", "关联对象", "原表位置", _column(comparison["value_name"], unit)],
                    "rows": inputs,
                }
            )
    return result
