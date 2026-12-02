"""Offline office, web and text editions of a single verified, server-populated report."""

import html as html_text
import io
import json
import math
import re
import struct
import zipfile
import zlib
from datetime import date
from decimal import Decimal
from functools import cache
from pathlib import Path
from typing import Never
from xml.etree import ElementTree as ET

from jsonschema import Draft202012Validator
from openpyxl import Workbook
from openpyxl.cell import Cell
from openpyxl.chart import BarChart, Reference
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet

from backend.core.errors import ApiError
from backend.domains.artifacts import render

CURRENT_OFFICE_LAYOUT = 5
FORMATS = {
    "html": "text/html; charset=utf-8",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "md": "text/markdown; charset=utf-8",
}
TABLES = {"table", "ledger", "appendix_table", "checklist", "metric_cards", "chart"}
TEMPLATES = {"check_report": "核查报告", "ledger_export": "台账清单", "free_form": "要点稿"}
TYPES = TABLES | {"heading", "paragraph", "key_findings", "callout", "limitations", "evidence_list", "rich_text"}
STATUS_COLOR = {"符合": "DDEBDD", "不符": "F6D8DB", "待核实": "FFF0C8", "不适用": "E9EBED"}


def text(value: object) -> str:
    return "" if value is None else render.xml_text(str(value))


DATA_TABLES = {"table", "ledger", "appendix_table", "checklist"}


def display_columns(spec: dict, block: dict) -> list[str]:
    use_labels = spec.get("_office_layout") in (2, 3, 4, 5) and block["type"] in DATA_TABLES
    labels = spec.get("_column_labels", {}) if use_labels else {}
    return [labels.get(column, column) for column in block["columns"]]


def measure_columns(spec: dict) -> dict[str, str]:
    recipe = spec.get("_recipe", {})
    if spec.get("_office_layout") not in (2, 3, 4, 5) or recipe.get("type") != "query":
        return {}
    if recipe.get("capability") == "metric.evaluate":
        return {"value": "metric"}
    if recipe.get("capability") != "object.aggregate":
        return {}
    numeric = set(spec.get("_numeric_measures", ()))
    return {
        m["as"]: m["agg"]
        for m in recipe["arguments"]["measures"]
        if m["agg"] in {"count", "sum", "avg"} or (m["agg"] in {"min", "max"} and m["as"] in numeric)
    }


def excel_measure(value: object) -> object:
    if type(value) not in {int, float, str}:
        return value
    raw = str(value)
    if type(value) is float and not math.isfinite(value):
        return raw
    if not re.fullmatch(r"[+-]?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?", raw):
        return value
    decimal = Decimal(raw)
    number = float(decimal)
    # Excel retains 15 significant decimal digits and does not store subnormals.
    if (
        not math.isfinite(number)
        or (number and abs(number) < float.fromhex("0x1.0p-1022"))
        or Decimal(format(number, ".15g")) != decimal
    ):
        return raw
    return int(number) if decimal == decimal.to_integral_value() and abs(number) < 1e15 else number


@cache
def validator() -> Draft202012Validator:
    schema = json.loads((Path(__file__).parent / "spec" / "report-1.schema.json").read_text(encoding="utf-8"))
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema)


def resolve_values(spec: dict, content: str, block_id: str) -> str:
    """Resolve only the report's captured handle and selected cells, with no expression evaluation."""
    if "{{v:" not in content:
        return content
    table = next((b for b in spec["blocks"] if b["type"] in {"table", "ledger"}), None)

    def fail() -> Never:
        raise ApiError("NUMERIC_CHECK_FAILED", "占位符未能定位到本次核对的数据。", details={"block": block_id})

    def fill(match: re.Match) -> str:
        expr, _, fmt = match[1].partition("|")
        source = re.fullmatch(r"([A-Za-z0-9_-]+)(?:\[(\d{1,5})\])?\.([^{}|]+)", expr)
        if not source or source[1] not in {spec["_handle"], "result"}:
            fail()
        if source[2] is None:
            value = spec["_facts"].get(source[3])
        else:
            index = int(source[2])
            if not table or index >= len(table["rows"]) or source[3] not in table["columns"]:
                fail()
            value = table["rows"][index][table["columns"].index(source[3])]
        if fmt == "date" and isinstance(value, str):
            try:
                return date.fromisoformat(value[:10]).isoformat()
            except ValueError:
                fail()
        if type(value) not in {int, float}:
            fail()
        number = Decimal(str(value))
        if not fmt:
            return str(value)
        if fmt == "wan":
            return format((number / 10000).normalize(), "f")
        shape = re.fullmatch(r"(number|percent):([0-6])", fmt)
        if not shape:
            fail()
        factor = 100 if shape[1] == "percent" else 1
        return f"{number * factor:.{shape[2]}f}" + ("%" if factor == 100 else "")

    resolved = re.sub(r"\{\{v:([^{}]{1,256})\}\}", fill, content)
    if "{{v:" in resolved:
        fail()
    return resolved


def check(spec: dict, *, final: bool = False) -> None:
    error = next(validator().iter_errors(spec), None)
    if error:
        raise ApiError("VALIDATION_FAILED", "成果结构不符合制作规格。", details={"field": list(error.absolute_path)})
    if len({b["id"] for b in spec["blocks"]}) != len(spec["blocks"]):
        raise ApiError("VALIDATION_FAILED", "成果区块编号重复。")
    refs = spec["citations"]
    blocks = spec["blocks"]
    if not refs or not blocks or len(blocks) > 80:
        raise ApiError("EVIDENCE_NOT_FOUND")
    if final:
        types = {b["type"] for b in blocks}
        required = {"limitations", "evidence_list"} | ({"ledger"} if spec["template"] == "ledger_export" else set())
        if not required <= types or not types - set(required | {"heading"}):
            raise ApiError("PRECONDITION_FAILED", "请补全正文、口径与局限和依据清单后定稿。")
    evidence = []
    for b in blocks:
        if b["type"] not in TYPES or set(b["citations"]) - refs.keys():
            raise ApiError("EVIDENCE_NOT_FOUND")
        if b["type"] in TABLES:
            cols = b["columns"]
            if (
                not cols
                or len(cols) > 100
                or len(b["rows"]) > (10000 if b["type"] in {"ledger", "appendix_table"} else 2000)
            ):
                raise ApiError("VALIDATION_FAILED", "表格超出本次报告的展示范围。")
            if any(len(r) != len(cols) for r in b["rows"]):
                raise ApiError("VALIDATION_FAILED", "表格字段数不一致。")
            for row in b["rows"]:
                for col, v in zip(cols, row, strict=True):
                    if type(v) in {int, float}:
                        unit = render.column_unit(col)
                        if not unit and ("金额" in col or col.lower().endswith("amount")):
                            unit = "元"
                        evidence.append((Decimal(str(v)), unit))
            evidence.append((Decimal(len(b["rows"])), "条"))
    valid = [*evidence, *render.quantities("\n".join(s["quote"] for s in refs.values()))]
    issues = []
    for block in [{"title": spec["title"]}, *blocks]:
        parts = []
        key = block.get("id", "title")
        for field in ("title", "text"):
            fragment = block.get(field, "")
            template = spec.get("_templates", {}).get(key, {}).get(field)
            if template:
                if fragment != resolve_values(spec, template, key):
                    raise ApiError("NUMERIC_CHECK_FAILED", "占位符与所选数据不一致。", details={"block": key})
                fragment = re.sub(r"\{\{v:[^{}]+\}\}", "已核数值", template)
            parts.append(fragment)
        body = "\n".join(parts)
        for n, u in render.quantities(body):
            if u and not render.supports(n, u, valid):
                issues.append({"block": block.get("id", "title"), "number": str(n), "unit": u})
    if issues:
        raise ApiError("NUMERIC_CHECK_FAILED", "正文数字与本次依据不符。", details={"issues": issues[:20]})


def png_chart(rows: list, width: int = 720) -> bytes:
    pairs = [r for r in rows[:18] if len(r) > 1 and type(r[1]) in {int, float}]
    height = max(32, len(pairs) * 23 + 8)
    maximum = max([abs(float(r[1])) for r in pairs] or [1]) or 1
    data = bytearray()
    for y in range(height):
        index = (y - 4) // 23
        n = (
            int((width - 8) * abs(float(pairs[index][1])) / maximum)
            if 0 <= index < len(pairs) and (y - 4) % 23 < 15
            else 0
        )
        data.extend(b"\x00" + b"\xff\xff\xff" * 4 + b"\x8b\x1b\x32" * n + b"\xff\xff\xff" * (width - 4 - n))

    def chunk(name: bytes, value: bytes) -> bytes:
        return struct.pack(">I", len(value)) + name + value + struct.pack(">I", zlib.crc32(name + value) & 0xFFFFFFFF)

    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">2I5B", width, height, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(data))
        + chunk(b"IEND", b"")
    )


@cache
def _chart_glyphs() -> tuple[int, int, dict]:
    data = zlib.decompress((Path(__file__).parent / "layouts/chart-glyphs.zlib").read_bytes())
    width, height = data[:2]
    glyphs = {
        chr(code): (advance, mask) for code, advance, mask in struct.iter_unpack(f">IB{width * height}s", data[2:])
    }
    return width, height, glyphs


def labelled_chart(rows: list) -> tuple[bytes, str, list[str]]:
    # 14 cm at 200 dpi. Keep exact categories and values as accessible text as well.
    width, line = 1102, 60
    pairs = [
        (text(row[0]), row[1])
        for row in rows
        if len(row) > 1 and (type(row[1]) is int or (type(row[1]) is float and math.isfinite(row[1])))
    ]
    shown = pairs[:18]
    pixels = [bytearray(width) for _ in range(max(line, len(shown) * line + 12))]
    gw, gh, glyphs = _chart_glyphs()
    legend = []

    def label(value: str, x: int, y: int, limit: int) -> None:
        marks = [glyphs.get(char, glyphs["?"]) for char in value]
        if sum(advance for advance, _ in marks) > limit:
            ellipsis = glyphs["…"]
            used = 0
            for stop, (advance, _) in enumerate(marks):
                if used + advance + ellipsis[0] > limit:
                    marks = [*marks[:stop], ellipsis]
                    break
                used += advance
        for advance, mask in marks:
            for offset in range(gh):
                start = offset * gw
                pixels[y + offset][x : x + advance] = mask[start : start + advance]
            x += advance

    values = [Decimal(str(v)) for _, v in shown]
    low, high = min([Decimal(0), *values]), max([Decimal(0), *values])
    scale = high - low or Decimal(1)
    origin = 305 + int(555 * -low / scale)
    for index, ((category, raw), number) in enumerate(zip(shown, values, strict=True)):
        y = index * line + 6
        if any(char not in glyphs for char in category):
            marker = f"第{index + 1}类"
            legend.append(f"{marker}　{category}")
            category = marker
        label(category, 8, y + 7, 273)
        label(str(raw), 886, y + 7, 208)
        edge = 305 + int(555 * (number - low) / scale)
        left, right = sorted((origin, edge))
        for scan in pixels[y + 10 : y + 36]:
            scan[left:right] = bytes([16]) * (right - left)
            scan[origin] = 10
    if not shown:
        label("无数值记录", 8, 10, width - 16)

    def chunk(name: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + name + data + struct.pack(">I", zlib.crc32(name + data))

    palette = b"".join(bytes([255 - i * 15]) * 3 for i in range(16)) + bytes((139, 27, 50))
    png = (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">2I5B", width, len(pixels), 8, 3, 0, 0, 0))
        + chunk(b"PLTE", palette)
        + chunk(b"pHYs", struct.pack(">IIB", 7874, 7874, 1))
        + chunk(b"IDAT", zlib.compress(b"".join(b"\0" + row for row in pixels), 9))
        + chunk(b"IEND", b"")
    )
    return png, "，".join(f"{category} {n}" for category, n in shown), legend


def html(spec: dict) -> bytes:
    root = ET.Element("html", lang="zh-CN")
    head = ET.SubElement(root, "head")
    ET.SubElement(head, "meta", charset="utf-8")
    ET.SubElement(head, "meta", {"http-equiv": "Content-Security-Policy", "content": render.CSP})
    ET.SubElement(head, "title").text = spec["title"]
    ET.SubElement(head, "style").text = (
        "body{font:16px/1.75 system-ui,sans-serif;color:#24272c;margin:2rem auto;padding:0 1.5rem;max-width:980px}"
        "h1,h2{line-height:1.3}h1{border-bottom:3px solid #8b1b32;padding-bottom:.6em}a{color:#7d1a2b}"
        "table{border-collapse:collapse;width:100%;font-size:14px}"
        "th,td{border:1px solid #c8c9cb;padding:5px 9px;text-align:left}"
        "th{background:#f0eeee}section{margin:1.8rem 0}p{white-space:pre-wrap}"
        "meter{width:12rem}blockquote{margin-left:0}"
        "@media print{body{max-width:none;margin:0}nav{display:none}tr{break-inside:avoid}}"
    )
    body = ET.SubElement(root, "body")
    ET.SubElement(body, "h1").text = spec["title"]
    ET.SubElement(body, "p").text = spec["source_label"] + " · " + spec["created_at"][:10]
    nav = ET.SubElement(body, "nav", {"aria-label": "目录"})
    toc = ET.SubElement(nav, "ul")
    for index, b in enumerate(spec["blocks"]):
        key = "section-" + str(index + 1)
        title = b.get("title") or ("依据清单" if b["type"] == "evidence_list" else "")
        area = ET.SubElement(body, "section", id=key)
        if title:
            ET.SubElement(ET.SubElement(toc, "li"), "a", href="#" + key).text = text(title)
            ET.SubElement(area, "h2").text = text(title)
        if b.get("text"):
            ET.SubElement(area, "p").text = text(b["text"])
        if b["type"] in TABLES:
            if b["type"] == "chart":
                numeric = [r for r in b["rows"][:20] if len(r) > 1 and type(r[1]) in {int, float}]
                upper = max([abs(r[1]) for r in numeric] or [1]) or 1
                for r in numeric:
                    line = ET.SubElement(area, "p")
                    ET.SubElement(line, "span").text = text(r[0]) + " "
                    ET.SubElement(line, "meter", min="0", max=str(upper), value=str(abs(r[1])))
                    ET.SubElement(line, "span").text = " " + text(r[1])
            table = ET.SubElement(area, "table")
            tr = ET.SubElement(ET.SubElement(table, "thead"), "tr")
            for c in display_columns(spec, b):
                ET.SubElement(tr, "th", scope="col").text = text(c)
            tb = ET.SubElement(table, "tbody")
            for row in b["rows"][:2000]:
                tr = ET.SubElement(tb, "tr")
                for v in row:
                    ET.SubElement(tr, "td").text = text(v)
            if len(b["rows"]) > 2000:
                ET.SubElement(area, "p").text = f"网页展示前 2000 行，完整 {len(b['rows'])} 行见工作簿。"
        if b["type"] == "evidence_list":
            for k, source in spec["citations"].items():
                ref = ET.SubElement(area, "details", id=k, open="open")
                ET.SubElement(ref, "summary").text = text(source["title"])
                ET.SubElement(ref, "blockquote").text = text(source["quote"])
                ET.SubElement(ref, "p").text = text(source["locator"])
        else:
            for k in b["citations"]:
                ET.SubElement(area, "a", href="#" + k).text = "[" + k + "] "
    return b"<!doctype html>" + ET.tostring(root, encoding="utf-8", method="html")


def md_escape(value: object) -> str:
    return (
        re.sub(r"([\\`*_\[\]|#~!])", r"\\\1", html_text.escape(text(value), quote=False))
        .replace("\r", "")
        .replace("\n", " ")
    )


def markdown(spec: dict) -> bytes:
    lines = ["# " + md_escape(spec["title"]), "", md_escape(spec["source_label"]), ""]
    for b in spec["blocks"]:
        if b.get("title"):
            lines.extend(["## " + md_escape(b["title"]), ""])
        if b.get("text"):
            lines.extend(md_escape(v) for v in text(b["text"]).splitlines())
        if b.get("columns"):

            def row(values: list) -> str:
                return "| " + " | ".join(md_escape(v) for v in values) + " |"

            lines.extend([row(display_columns(spec, b)), row(["---"] * len(b["columns"]))])
            lines.extend(row(r) for r in b["rows"][:100])
            if len(b["rows"]) > 100:
                lines.append(f"共 {len(b['rows'])} 行，完整清单见工作簿。")
        lines.append(" ".join("[^" + k + "]" for k in b["citations"]))
        lines.append("")
    lines.extend(
        "[^" + k + "]: " + md_escape(v["title"]) + " · " + md_escape(v["quote"]) + " · " + md_escape(v["locator"])
        for k, v in spec["citations"].items()
    )
    return ("\n".join(lines).rstrip() + "\n").encode()


def excel(spec: dict) -> bytes:
    book = Workbook()
    info = book.active
    info.title = "说明"
    summary = book.create_sheet("汇总")
    modern = spec.get("_office_layout") in (2, 3, 4, 5)
    measures = measure_columns(spec)

    def add(sheet: Worksheet, row: list) -> None:
        # Retrieving sheet[max_row] rescans all previous cells for every ledger row.
        cells = []
        for v in row:
            value = v if isinstance(v, (int, float, bool)) or v is None else text(v)[:32767]
            cell = Cell(sheet, value=value)
            if isinstance(v, str):
                cell.data_type = "s"
                if modern and v.startswith(("=", "+", "-", "@", "\t", "\r")):
                    cell.quotePrefix = True
                    cell.number_format = "@"
            elif isinstance(v, (float, int)) and not isinstance(v, bool):
                cell.number_format = "#,##0.00;[Red](#,##0.00);0" if isinstance(v, float) else "#,##0"
            cells.append(cell)
        sheet.append(cells)

    add(info, ["成果", spec["title"]])
    add(info, ["来源", spec["source_label"]])
    add(summary, ["工作表", "记录数"])
    reserved = {"说明", "汇总"}
    for b in spec["blocks"]:
        if b.get("text"):
            add(info, [b.get("title") or "说明", b["text"]])
        if not b.get("columns"):
            continue
        name = re.sub(r"[\\/:?*\[\]]", " ", text(b.get("title") or "核对结果清单"))[:28].strip("' ") or "数据"
        base = name
        n = 1
        while name.casefold() in reserved:
            n += 1
            name = base[:27] + " " + str(n)
        reserved.add(name.casefold())
        sheet = book.create_sheet(name)
        headers = display_columns(spec, b)
        add(sheet, headers)
        rows = b["rows"]
        if modern and b["type"] in DATA_TABLES:
            rows = [
                [
                    excel_measure(v) if col in measures or type(v) in {int, float} else v
                    for col, v in zip(b["columns"], row, strict=True)
                ]
                for row in rows
            ]
        for row in rows:
            add(sheet, row)
        end = sheet.max_row
        sheet.freeze_panes = "A2"
        sheet.auto_filter.ref = sheet.dimensions
        for i, col in enumerate(b["columns"], 1):
            values = [r[i - 1] for r in rows if r[i - 1] is not None]
            letter = get_column_letter(i)
            additive = any(k in col.lower() for k in ("金额", "数量", "合计", "amount", "total", "count"))
            if col in measures and b["type"] in DATA_TABLES:
                additive = measures[col] in {"sum", "count"}
                currency = render.column_unit(headers[i - 1]).endswith(("元", "人民币"))
                for j, row in enumerate(rows, 2):
                    value = row[i - 1]
                    if type(value) not in {float, int}:
                        continue
                    decimals = max(0, -Decimal(str(value)).normalize().as_tuple().exponent)
                    places = max(0, decimals - (2 if currency else 0))
                    suffix = ("00" if currency else "") + "#" * min(places, 15)
                    sheet.cell(j, i).number_format = (
                        "General" if decimals > 15 else "#,##0" + ("." + suffix if suffix else "")
                    )
            if values and additive and all(type(v) in {float, int} for v in values):
                sheet.cell(end + 1, i, f"=SUBTOTAL(109,{letter}2:{letter}{end})")
                total = excel_measure(str(sum(Decimal(str(v)) for v in values))) if modern else sum(values)
                add(info, [name + " · " + headers[i - 1] + "合计", total])
            if col == "核对结论":
                for j, v in enumerate(b["rows"], 2):
                    color = STATUS_COLOR.get(v[i - 1])
                    if color:
                        sheet.cell(j, i).fill = PatternFill("solid", fgColor=color)
        if b["type"] == "chart" and len(b["columns"]) > 1 and end > 1:
            chart = BarChart()
            chart.title = b.get("title") or "分布"
            chart.add_data(Reference(sheet, min_col=2, min_row=1, max_row=end), titles_from_data=True)
            chart.set_categories(Reference(sheet, min_col=1, min_row=2, max_row=end))
            sheet.add_chart(chart, "E2")
        add(summary, [name, len(b["rows"])])
    for ref in spec["citations"].values():
        add(info, [ref["title"], ref["quote"], ref["locator"]])
    for sheet in book:
        for c in sheet[1]:
            c.fill = PatternFill("solid", fgColor="782235")
            c.font = Font(color="FFFFFF", bold=True)
        for i in range(1, sheet.max_column + 1):
            sizes = [len(text(sheet.cell(r, i).value)) for r in range(1, min(sheet.max_row, 60) + 1)]
            sheet.column_dimensions[get_column_letter(i)].width = max(14, min(60, max(sizes, default=5) * 1.6 + 3))
        sheet.sheet_view.showGridLines = False
        if sheet == info:
            for row in sheet:
                for cell in row:
                    cell.alignment = Alignment(vertical="top", wrap_text=True)
    stream = io.BytesIO()
    book.save(stream)
    stable = io.BytesIO()
    with zipfile.ZipFile(stream) as src, zipfile.ZipFile(stable, "w") as output:
        for name in src.namelist():
            data = src.read(name)
            if name == "docProps/core.xml":
                data = re.sub(rb"(<dcterms:(created|modified)[^>]*>)[^<]*", rb"\g<1>2000-01-01T00:00:00Z", data)
            entry = zipfile.ZipInfo(name, (1980, 1, 1, 0, 0, 0))
            entry.compress_type = zipfile.ZIP_DEFLATED
            output.writestr(entry, data)
    return stable.getvalue()


def produce(spec: dict, fmt: str) -> bytes:
    if fmt not in FORMATS:
        raise ApiError("VALIDATION_FAILED", "该成果格式尚未提供。")
    if spec.get("schema") == "report-1":
        check(spec)
        return {"html": html, "docx": render.docx, "xlsx": excel, "md": markdown}[fmt](spec)
    render.verify(spec)
    return {"html": render.html, "docx": render.docx, "xlsx": excel, "md": markdown}[fmt](spec)
