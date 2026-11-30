"""Independent calculation from the delivered CSV books. Uses only the Python standard library."""

import csv
import json
from collections import Counter, defaultdict
from datetime import date
from decimal import Decimal
from itertools import combinations
from pathlib import Path

ROOT = Path(__file__).resolve().parent
OBSERVATION = date(2026, 11, 1)


def expected(root: Path = ROOT) -> dict:
    facts = {}
    shares = {}
    counterparties = {}
    for org in ("eqp", "con"):

        def read(name: str, institution: str = org) -> list[dict]:
            with (root / "datasets" / f"{institution}-{name}.csv").open(encoding="utf-8", newline="") as stream:
                return list(csv.DictReader(stream))

        eqp = org == "eqp"
        units = 1 if eqp else 10000
        cs = read("contracts")
        suppliers = {r["主体编号"]: r["合成统一社会信用代码"] for r in read("suppliers")}
        counterparties[org] = set(suppliers.values())
        sums = Counter()
        groups = defaultdict(list)
        for r in read("payments"):
            amount = Decimal(r["支付金额（元）" if eqp else "支付金额（万元）"]) * units
            sums[r["合同编号"]] += amount
            groups[(r["合同编号"], r["收款账户"], amount)].append((date.fromisoformat(r["付款日期"]), r["付款编号"]))
        excess = []
        needs = []
        denied = []
        old, new = 0, 0
        exposure = Counter()
        for row in cs:
            ident = row["合同编号"]
            amount = Decimal(row["合同金额（元）" if eqp else "签约金额（万元）"]) * units
            exposure[suppliers[row["主体编号"]]] += amount
            if sums[ident] > amount:
                excess.append(ident)
            if amount >= 100000:
                old += 1
            if amount >= 200000:
                new += 1
                if not row["已具备审批材料"]:
                    needs.append(ident)
                if row["已具备审批材料"] == "否":
                    denied.append(ident)
        duplicates = sorted(
            [
                sorted((a[1], b[1]))
                for group in groups.values()
                for a, b in combinations(group, 2)
                if abs((a[0] - b[0]).days) <= 3
            ]
        )
        facts["PF01" if eqp else "PF02"] = excess
        facts["PF03" if eqp else "PF04"] = duplicates
        if eqp:
            facts.update(PF05=needs, PF06=denied, PF07={"2026-03-01": old, "2026-11-01": new})
        shares[org] = {key for key, val in exposure.items() if val > sum(exposure.values()) / 10}
        if not eqp:
            deposits = read("deposits")
            facts["PF08"] = [
                r["保证金编号"]
                for r in deposits
                if r["合同状态"]
                and r["保证金类型"] == "履约"
                and not r["实退日期"]
                and (OBSERVATION - date.fromisoformat(r["应退日期"])).days > 30
            ]
            facts["PF09"] = [r["保证金编号"] for r in deposits if not r["实退日期"] and not r["合同状态"]]
    facts["PF10"] = sorted(shares["eqp"] & shares["con"])
    with (root / "datasets" / "fns-financing.csv").open(encoding="utf-8", newline="") as stream:
        financing = list(csv.DictReader(stream))
    common = counterparties["eqp"] & counterparties["con"]
    facts["PF11"] = sorted(common & {r["合成统一社会信用代码"] for r in financing})
    if len(common) != 18 or len(financing) != 40 or len(facts["PF11"]) != 6:
        raise ValueError("融资台账与采购主体交集的核对未通过")
    for entry in json.loads((root / "semantic-baseline.json").read_text(encoding="utf-8")):
        for side in ("local", "standard"):
            row = entry[side]
            raw = (root / "materials" / ("demo-" + row["org"]) / (row["source"] + ".md")).read_text(encoding="utf-8")
            if row["term"] not in raw:
                raise ValueError("语义差异缺少原始条款")
        facts[entry["fact"]] = entry
    counts = {key: len(facts[key]) for key in ("PF01", "PF02", "PF03", "PF04", "PF05", "PF06", "PF08", "PF09", "PF10")}
    if (
        list(counts.values()) != [4, 3, 5, 2, 6, 2, 8, 3, 3]
        or facts["PF07"]["2026-03-01"] <= facts["PF07"]["2026-11-01"]
    ):
        raise ValueError(f"合成数据与标准答案不一致：{counts}")
    return dict(sorted(facts.items()))


if __name__ == "__main__":
    (ROOT / "expected" / "ledger-facts.json").write_text(
        json.dumps(expected(), indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
