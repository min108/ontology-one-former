from decimal import Decimal
from unittest import TestCase

from backend.assistant import receipts
from backend.domains.artifacts import rule_tables
from backend.kernel import oxl, rule_evidence

PROPS = {
    "limit_amount": {"name": "签约金额", "datatype": "decimal", "unit": "元"},
    "approved": {"name": "审批凭据", "datatype": "boolean", "unit": "是否"},
}
RELATED = {"charges": {"paid": {"name": "付款额", "datatype": "decimal", "unit": "元"}}}


def parsed(condition: str, requirement: str) -> list:
    return [oxl.parse(x, properties=PROPS, relations=RELATED) for x in (condition, requirement)]


def row(values: dict, table: str = "合同", number: int = 2) -> dict:
    return {
        "input": values,
        "object_ref": {
            "binding_id": "b-" + table,
            "key": {"id": f"000{number}"},
            "row_ref": {"sheet": table, "dataset_id": "d-" + table, "source_row": number},
        },
    }


class RuleReportEvidence(TestCase):
    def test_dated_bound_uses_instantiated_edition_date_without_combining_missing_and_negative(self) -> None:
        forms = parsed("limit_amount >= if(today() < '2026-07-01', 100000, 200000)", "approved == true")
        records = [
            row({"limit_amount": Decimal("230000.10"), "approved": v}, number=i) for i, v in enumerate((None, False), 2)
        ]
        findings = [{"outcome": "needs_review"}, {"outcome": "violate"}]
        for day, expected in (("2026-03-01", 100000), ("2026-07-01", 200000)):
            proof = rule_evidence.for_result(forms, day, records, findings, {})
            self.assertEqual(proof["threshold"]["bound"], expected)
            table = rule_tables.tables(proof)[0]
            self.assertIn("核对值为空", table["rows"][0])
            self.assertIn("否", table["rows"][1])
            self.assertIn(230000.1, table["rows"][0])
        expression = parsed("limit_amount >= limit_amount", "approved == true")
        self.assertEqual(rule_evidence.for_result(expression, "2026-03-01", records, findings, {}), {})

    def test_signed_units_ids_complete_sum_and_bounded_source_lines(self) -> None:
        record = row({"join": "a", "limit_amount": Decimal("9.99")})
        charges = [row({"paid": Decimal("1.01")}, "付款", i) for i in range(2, 17)]
        for rule in ("sum(charges.paid) <= limit_amount", "limit_amount >= sum(charges.paid)"):
            proof = rule_evidence.for_result(
                parsed("true", rule),
                "2026-11-01",
                [record],
                [{"outcome": "violate"}],
                {"charges": ("join", {"a": charges})},
            )
            comparison = proof["excess"]["rows"][0]
            self.assertEqual(
                (comparison["related_count"], comparison["total"], comparison["excess"]), (15, "15.15", "5.16")
            )
            self.assertEqual(len(comparison["related"]), 12)
            summary, detail = rule_tables.tables(proof)
            self.assertIn(5.16, summary["rows"][0])
            self.assertEqual(detail["rows"][0], ["0002", "0002", "付款 · 原表第 2 行", 1.01])
            self.assertEqual(detail["rows"][-1][2], "付款 · 原表第 13 行")
        for state, data in [("needs_review", charges), ("violate", [row({"paid": None}, "付款")])]:
            proof = rule_evidence.for_result(
                parsed("true", "sum(charges.paid) <= limit_amount"),
                None,
                [record],
                [{"outcome": state}],
                {"charges": ("join", {"a": data})},
            )
            self.assertNotIn("excess", proof)

    def test_unchanged_historical_receipt_replays_but_signed_evidence_change_is_detected(self) -> None:
        old = {"counts": {"violate": 1}, "items": [{"outcome": "violate"}]}
        signed = old | {"rule_evidence": {"excess": {"rows": [{"excess": "500.13"}]}}}
        changed = old | {"rule_evidence": {"excess": {"rows": [{"excess": "499.00"}]}}}
        self.assertTrue(receipts.matches_fingerprint("rule.evaluate", signed, receipts.fingerprint(old)))
        self.assertFalse(receipts.matches_fingerprint("rule.evaluate", changed, receipts.fingerprint(signed)))
