"""Build the two synthetic institution ledgers reproducibly, including portable Excel files."""

import csv
import hashlib
import json
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from openpyxl import Workbook

ROOT = Path(__file__).resolve().parents[1]
SEED = 20261113
AS_OF = date(2026, 11, 1)
SHAPES = {"eqp": (120, 310, 45, 4, 5), "con": (80, 205, 38, 3, 2)}


def money(cents: int, unit: int = 1) -> str:
    return format(Decimal(cents) / (100 * unit), ".2f" if unit == 1 else ".6f")


def ledger(org: str) -> dict:
    n, count, parties, excess, duplicated = SHAPES[org]
    tag = org.upper()
    unit = 1 if org == "eqp" else 10000
    party_rows = []
    for i in range(parties):
        code = f"SYN-SH-{i + 1:03}" if i < 18 else f"SYN-{tag}-{i + 1:03}"
        party_rows.append(
            {"主体编号": f"{tag}-S{i + 1:03}", "合成统一社会信用代码": code, "单位名称": f"【演示】供货单位 {code}"}
        )
    # Every party is represented. Three common suppliers each receive at least 14% of contracts.
    concentrated = (n - parties) * 3 // 4 + 1
    contracts = []
    payments = []
    to_review, missing = 0, 0
    for i in range(n):
        j = (
            i
            if i < parties
            else (i - parties) % 3
            if i - parties < concentrated
            else 3 + (i - parties - concentrated) % (parties - 3)
        )
        cents = (80000, 125000, 175000, 220000, 290000)[i % 5] * 100 + (SEED + 179 * i) % 20000
        cid = f"{tag}-C{i + 1:03}"
        proof = "是"
        if org == "eqp" and cents >= 200000 * 100:
            if to_review < 6:
                proof = ""
                to_review += 1
            elif missing < 2:
                proof = "否"
                missing += 1
        contracts.append(
            {
                "合同编号": cid,
                "主体编号": party_rows[j]["主体编号"],
                "签订日期": (date(2025, 7, 1) + timedelta(days=i)).isoformat(),
                "合同金额（元）" if unit == 1 else "签约金额（万元）": money(cents, unit),
                "已具备审批材料": proof,
            }
        )
        num = 2 + int(i < count - 2 * n)
        total = cents + 50013 if i < excess else cents * 3 // 4
        first = total // num - 137
        values = [first + k * 173 for k in range(num - 1)]
        values.append(total - sum(values))
        repeat = excess <= i < excess + duplicated
        if repeat:
            values[1] = values[0]
            if num == 3:
                values[2] = total - 2 * values[0]
        for k, v in enumerate(values):
            payments.append(
                {
                    "付款编号": f"{tag}-P{len(payments) + 1:03}",
                    "合同编号": cid,
                    "付款日期": (date(2026, 5, 1) + timedelta(days=i + (k if repeat else 8 * k))).isoformat(),
                    "支付金额（元）" if unit == 1 else "支付金额（万元）": money(v, unit),
                    "收款账户": f"【演示】账户-{j + 1:03}",
                }
            )
    result = {"suppliers": party_rows, "contracts": contracts, "payments": payments}
    if org == "con":
        deposits = []
        for i in range(90):
            kind = "履约" if i < 11 or i % 2 == 0 else "投标"
            basis = date(2026, 6, 1) + timedelta(days=i)
            days = 30 if kind == "履约" else 5
            deposits.append(
                {
                    "保证金编号": f"CON-G{i + 1:03}",
                    "合同编号": contracts[i % n]["合同编号"],
                    "保证金类型": kind,
                    "合同状态": "" if 8 <= i < 11 else "已验收" if kind == "履约" else "已签订",
                    "起算日期": basis.isoformat(),
                    "应退日期": (basis + timedelta(days=days)).isoformat(),
                    "实退日期": "" if i < 11 else (basis + timedelta(days=days - 2)).isoformat(),
                    "保证金金额（元）": money(250000 + i * 1347),
                }
            )
        result["deposits"] = deposits
    return result


def workbook(path: Path, rows: list[dict], sheet: str) -> None:
    book = Workbook()
    ws = book.active
    ws.title = sheet
    ws.append(list(rows[0]))
    for row in rows:
        ws.append(list(row.values()))
    fixed = datetime(2026, 11, 1)
    book.properties.created = book.properties.modified = fixed
    with TemporaryDirectory() as tmp:
        intermediate = Path(tmp) / "book.xlsx"
        book.save(intermediate)
        with ZipFile(intermediate) as old, ZipFile(path, "w") as new:
            for name in sorted(old.namelist()):
                content = old.read(name)
                if name == "docProps/core.xml":
                    import re

                    content = re.sub(
                        rb"(<dcterms:modified[^>]*>).*?(</dcterms:modified>)", rb"\g<1>2026-11-01T00:00:00Z\2", content
                    )
                info = ZipInfo(name, (2026, 11, 1, 0, 0, 0))
                info.compress_type = ZIP_DEFLATED
                new.writestr(info, content)


def generate(root: Path = ROOT) -> None:
    files = {}
    directory = root / "datasets"
    directory.mkdir(parents=True, exist_ok=True)
    for org in SHAPES:
        for name, rows in ledger(org).items():
            stem = directory / (org + "-" + name)
            with stem.with_suffix(".csv").open("w", encoding="utf-8", newline="") as stream:
                writer = csv.DictWriter(stream, fieldnames=list(rows[0]), lineterminator="\n")
                writer.writeheader()
                writer.writerows(rows)
            workbook(
                stem.with_suffix(".xlsx"),
                rows,
                {"contracts": "合同", "payments": "付款", "suppliers": "单位", "deposits": "保证金"}[name],
            )
            for ext in (".csv", ".xlsx"):
                path = stem.with_suffix(ext)
                files[path.relative_to(root).as_posix()] = {
                    "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                    "rows": len(rows),
                }
    import importlib.util

    spec = importlib.util.spec_from_file_location("demo_world_documents", Path(__file__).with_name("world.py"))
    documents = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(documents)
    documents.add_world(root, files, workbook)
    if root.resolve() != ROOT.resolve():
        for source in sorted((ROOT / "materials").glob("demo-*/retained/*.md")):
            destination = root / source.relative_to(ROOT)
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(source.read_bytes())
    manifest = {
        "version": "2.0.0",
        "seed": SEED,
        "as_of": AS_OF.isoformat(),
        "tenants": ["demo-hq", "demo-fin", "demo-risk", "demo-audit", "demo-eqp", "demo-con", "demo-fns"],
        "files": files,
    }
    (root / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


if __name__ == "__main__":
    generate()
