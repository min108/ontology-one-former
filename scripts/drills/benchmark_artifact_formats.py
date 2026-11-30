"""Exercise the production renderers with the report and ledger sizes in blueprint §13.2."""

import argparse
import hashlib
import io
import json
import platform
import zipfile
from pathlib import Path
from time import perf_counter

from openpyxl import load_workbook

from backend.domains.artifacts import editions


def report() -> dict:
    citation = {
        "kind": "query",
        "title": "合成移交清册",
        "version": 1,
        "locator": "验收台账",
        "quote": "验收数据仅用于计时。",
        "path": "/datasets/fixture-ledger",
        "source_ref": "fixture-ledger",
    }
    blocks = []
    for i in range(30):
        category = "table" if i < 5 else "chart" if i < 8 else "paragraph"
        block = {"id": f"B-{i + 1}", "type": category, "title": "清册核对", "text": "", "citations": ["c1"]}
        if category in ("table", "chart"):
            block.update(columns=["事项", "数量"], rows=[[f"签收事项 {n}", n] for n in range(1, 13)])
        else:
            block["text"] = "按经办部门的签收清单复核原件。"
        blocks.append(block)
    return {
        "schema": "report-1",
        "spec": "report/1",
        "title": "移交清册核验",
        "template": "free_form",
        "source_label": "合成移交清册",
        "created_at": "2026-11-30T08:00:00Z",
        "meta": {
            "org": "验收机构",
            "scope_note": "本次计时使用合成台账",
            "as_of": "2026-11-30",
            "classification": "内部",
            "toc": True,
            "formats": list(editions.FORMATS),
        },
        "citations": {"c1": citation},
        "blocks": blocks,
    }


def measure() -> dict:
    result = {
        "python": platform.python_version(),
        "platform": platform.system(),
        "blocks": 30,
        "tables": 5,
        "charts": 3,
        "formats": {},
    }
    for fmt, budget in (("html", 5), ("docx", 15), ("md", 2), ("xlsx", 10)):
        spec = report()
        if fmt == "xlsx":
            spec["blocks"].append(
                {
                    "id": "B-ledger",
                    "type": "ledger",
                    "title": "签收台账",
                    "text": "",
                    "citations": ["c1"],
                    "columns": ["原行", "归属"],
                    "rows": [[n, "签收"] for n in range(1, 10001)],
                }
            )
        start = perf_counter()
        content = editions.produce(spec, fmt)
        duration = perf_counter() - start
        if fmt == "xlsx":
            book = load_workbook(io.BytesIO(content), read_only=True)
            try:
                if not any(tuple(row[:2]) == (10000, "签收") for row in book["签收台账"].values):
                    raise ValueError("Rendered workbook is missing the final ledger row")
            finally:
                book.close()
        elif fmt == "docx":
            with zipfile.ZipFile(io.BytesIO(content)) as office:
                if "word/document.xml" not in office.namelist() or office.testzip():
                    raise ValueError("Invalid rendered Word document")
        elif "移交清册核验" not in content.decode("utf-8"):
            raise ValueError("Rendered report is missing its title")
        result["formats"][fmt] = {
            "seconds": round(duration, 4),
            "limit_seconds": budget,
            "within_limit": duration <= budget,
            "bytes": len(content),
            "sha256": hashlib.sha256(content).hexdigest(),
        }
    result["extra_ledger_rows_in_xlsx"] = 10000
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    result = measure()
    args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    raise SystemExit(0 if all(v["within_limit"] for v in result["formats"].values()) else 1)
