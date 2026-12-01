"""The analyst's seven additional table operations and independently calculated source-ledger answers."""

import json
import unittest
from pathlib import Path

from pydantic import ValidationError

from backend.core.errors import ApiError
from backend.domains.analysis_comparisons import PERIOD_FIELDS, formula_fields
from backend.domains.analysis_tables import Operation, compute, grid, table_file

PACK = Path(__file__).resolve().parents[2] / "demo/packs/group-demo"


def calculated(table: dict, op: str, **arguments: object) -> dict:
    return compute(table, Operation.model_validate({"op": op, **arguments}))


class ComparisonTables(unittest.TestCase):
    def test_calculation_symbols_replay_dates_and_nulls(self) -> None:
        columns = ["到账金额（元）", "col_1", "小计", "if", "_oxl_if", "day", "true"]
        symbols = formula_fields(columns)
        self.assertEqual(
            symbols,
            {
                "col_1_": columns[0],
                "col_1": "col_1",
                "col_3": "小计",
                "col_4": "if",
                "col_5": "_oxl_if",
                "day": "day",
                "col_7": "true",
            },
        )
        table = grid(
            columns,
            [
                dict(zip(columns, values, strict=True))
                for values in (
                    [120, 20, 3, 0, 0, "2026-10-30", False],
                    ["", 5, 6, 0, 0, None, False],
                )
            ],
            truncated=True,
        )
        derived = calculated(table, "derive", name="余款", expression="col_1_ - col_1")
        self.assertEqual([r["余款"] for r in derived["rows"]], [100, None])
        dated = calculated(
            table, "derive", name="相隔天数", expression="days_between(day, today())", as_of="2026-11-01"
        )
        self.assertEqual([r["相隔天数"] for r in dated["rows"]], [2, None])
        self.assertTrue(dated["truncated"])
        for args in (
            {"name": "日期", "expression": "today()", "as_of": "2026-02-31"},
            {"name": "未知", "expression": "unregistered_field + 1"},
            {"name": "小计", "expression": "col_1"},
        ):
            with self.subTest(args=args), self.assertRaises(ApiError):
                calculated(table, "derive", **args)

    def test_group_ranks_shares_and_comparison_of_unknown_and_zero(self) -> None:
        table = grid(
            ["单位", "期", "额"],
            [
                {"单位": group, "期": period, "额": value}
                for group, period, value in (
                    ("甲", "上", 20),
                    ("甲", "本", 10),
                    ("甲", "本", 20),
                    ("甲", "本", None),
                    ("乙", "上", 0),
                    ("乙", "本", 15),
                    ("丙", "上", -10),
                    ("丁", "本", 0),
                    ("戊", "上", None),
                )
            ],
        )
        options = {"columns": ["单位"], "column": "额"}
        top = calculated(table, "top_n", **options, limit=1)
        self.assertEqual([r["额"] for r in top["rows"]], [20, 15, -10, 0])
        ranks = calculated(table, "rank", **options)
        self.assertEqual([r["名次"] for r in ranks["rows"][:4]], [1, 3, 1, None])
        self.assertEqual(
            [r["名次"] for r in calculated(table, "rank", descending=False, **options)["rows"][:4]], [2, 1, 2, None]
        )
        shares = calculated(table, "share", name="本组占比", **options)
        self.assertEqual([r["本组占比"] for r in shares["rows"]], [40, 20, 40, None, 0, 100, 100, None, None])
        periods = {**options, "period_column": "期", "baseline": "上", "current": "本"}
        compared = calculated(table, "compare", **periods)
        self.assertEqual(
            [[r[k] for k in PERIOD_FIELDS] for r in compared["rows"]],
            [
                [20, 30, 10, 50],
                [0, 15, 15, None],
                [-10, None, None, None],
                [None, 0, None, None],
                [None, None, None, None],
            ],
        )
        changed = calculated(table, "detect", detection="change", value=50, **periods)
        self.assertEqual([r["单位"] for r in changed["rows"]], ["甲"])
        above = calculated(table, "detect", detection="threshold", column="额", comparison="gte", value=15)
        self.assertEqual([r["额"] for r in above["rows"]], [20, 20, 15])
        for args in (
            {"op": "compare", **periods, "current": "上"},
            {"op": "compare", **periods, "columns": ["期"]},
            {"op": "detect", "column": "额", "detection": "threshold", "comparison": "gte", "value": True},
        ):
            with self.subTest(args=args), self.assertRaises(ValidationError):
                Operation.model_validate(args)
        with self.assertRaises(ApiError):
            calculated(table, "compare", **(periods | {"period_column": "不存在"}))

    def test_duplicate_rows_do_not_merge_missing_identifiers_or_text_codes(self) -> None:
        values = [1, 1.0, "001", None, "", None, True, "001"]
        table = grid(["编号", "原行"], [{"编号": v, "原行": i} for i, v in enumerate(values, 1)])
        for op, args, expected in (
            ("dedupe", {}, [1, 3, 4, 5, 6, 7]),
            ("detect", {"detection": "duplicate"}, [1, 2, 3, 8]),
        ):
            result = calculated(table, op, columns=["编号"], **args)
            self.assertEqual([r["原行"] for r in result["rows"]], expected)
        self.assertEqual(len(calculated(table, "dedupe")["rows"]), len(values))

    def test_overpayments_and_close_payment_pairs_match_all_four_original_lists(self) -> None:
        answers = json.loads((PACK / "expected/ledger-facts.json").read_text(encoding="utf-8"))
        for org, excess, duplicates in (("eqp", "PF01", "PF03"), ("con", "PF02", "PF04")):
            with self.subTest(org=org):

                def original(name: str, organization: str = org) -> dict:
                    f = PACK / "datasets" / f"{organization}-{name}.csv"
                    return table_file(f.name, f.read_bytes())[0]

                payments, contracts = original("payments"), original("contracts")
                amount = next(c for c in payments["columns"] if c.startswith("支付金额"))
                contract_amount = next(c for c in contracts["columns"] if "金额" in c)
                paid = calculated(
                    payments,
                    "group_aggregate",
                    columns=["合同编号"],
                    measures=[{"name": "已付", "column": amount, "function": "sum"}],
                )
                join = Operation(op="join", column="合同编号", right_key="合同编号")
                combined = compute(contracts, join, paid)
                by_title = {v: k for k, v in formula_fields(combined["columns"]).items()}
                balance = calculated(
                    combined, "derive", name="超额", expression=f"{by_title['已付']} - {by_title[contract_amount]}"
                )
                over = calculated(balance, "detect", detection="threshold", column="超额", comparison="gt", value=0)
                self.assertEqual(sorted(r["合同编号"] for r in over["rows"]), answers[excess])

                candidates = calculated(
                    payments, "detect", detection="duplicate", columns=["合同编号", "收款账户", amount]
                )
                pairs = compute(candidates, join, candidates)
                symbols = {v: k for k, v in formula_fields(pairs["columns"]).items()}

                def pair(field: str, columns: dict = symbols) -> tuple[str, str]:
                    return columns[field], columns["右表·" + field]

                left_id, right_id = pair("付款编号")
                left_day, right_day = pair("付款日期")
                left_account, right_account = pair("收款账户")
                left_amount, right_amount = pair(amount)
                expr = (
                    f"{left_id} < {right_id} and {left_account} == {right_account} and "
                    f"{left_amount} == {right_amount} and abs(days_between({left_day}, {right_day})) <= 3"
                )
                paired = calculated(pairs, "derive", name="三日同额", expression=expr)
                found = calculated(paired, "filter", column="三日同额", value=True)
                self.assertEqual(
                    sorted([r["付款编号"], r["右表·付款编号"]] for r in found["rows"]), answers[duplicates]
                )
