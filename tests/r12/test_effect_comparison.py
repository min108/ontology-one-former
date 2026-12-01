"""The original-data control cannot see expected answers, and scripted scores never enter the product."""

import json
import tempfile
import unittest
from pathlib import Path

from backend.agent import effect, effect_review, effect_scoring
from backend.agent.effect_raw import RawSources
from backend.domains import showcase_effect


class EffectComparison(unittest.TestCase):
    def test_two_file_tools_return_real_clause_and_ledger_lines(self) -> None:
        raw = RawSources(effect.PACK, "demo-eqp")
        result = raw.search("累计付款不得超过已签合同金额", "materials/demo-eqp/procurement.md")
        entry = result["hits"][0]
        file = effect.PACK / entry["file"]
        self.assertEqual(entry["text"], file.read_text(encoding="utf-8").splitlines()[entry["line"] - 1])
        book = "datasets/eqp-payments.csv"
        first = raw.table(book, [])["rows"][0]
        self.assertEqual((first["付款编号"], first["原文件行号"]), ("EQP-P001", 2))
        summary = raw.table(book, [{"op": "group_aggregate", "measures": [{"name": "笔数", "function": "count"}]}])
        self.assertEqual(summary["rows"], [{"笔数": 310}])
        self.assertEqual(summary["input_lines"][book], {"first": 2, "last": 311, "count": 310})
        self.assertEqual(raw.table(summary["receipt"], [])["rows"], summary["rows"])
        for path in ("expected/ledger-facts.json", "datasets/con-payments.csv", "../manifest.json"):
            self.assertNotIn(path, raw.sources)
            with self.assertRaises(ValueError):
                raw.table(path, [])

    def test_retained_editions_are_available_as_their_original_bytes(self) -> None:
        from backend.demo_blueprints import RETAINED_MATERIALS

        for org, (title, file, digest) in RETAINED_MATERIALS.items():
            raw = RawSources(effect.PACK, "demo-" + org)
            self.assertEqual(raw.sources[file], {"title": "【演示】" + title, "sha256": digest})
            quote = (effect.PACK / file).read_text(encoding="utf-8").splitlines()[3]
            self.assertEqual(raw.search(quote[:20], file)["hits"][0]["text"], quote)
            other_org = "con" if org == "eqp" else "eqp"
            self.assertNotIn(file, RawSources(effect.PACK, "demo-" + other_org).sources)

    def test_approved_retained_passage_changes_only_the_basis_score(self) -> None:
        cases = {q["id"]: q for q in effect_scoring.checked_cases(effect.PACK)[0]}
        original = {q["id"]: q for q in effect_scoring.checked_cases(effect.PACK, use_retained_basis=False)[0]}
        samples = {
            "effect-basis-005": (
                "保证金应在合同签订后五日内退还",
                "投标保证金在签订后5日内退还，履约保证金在验收后30日内退还。",
            ),
            "effect-check-007": ("审批材料空缺时列为待核实", "材料为空列为待核实，明确填否列为不符。"),
        }
        self.assertEqual({key for key, q in cases.items() if "retained_basis" in q}, set(samples))
        for key, (query, conclusion) in samples.items():
            q = cases[key]
            raw = RawSources(effect.PACK, q["org"])
            file = q["retained_basis"]["retained"]["file"]
            hit = raw.search(query, file)["hits"][0]
            ref = {
                "files": [file],
                "line_numbers": {file: [hit["line"]]},
                "hashes": [raw.sources[file]["sha256"]],
                "support": json.dumps(hit["text"], ensure_ascii=False),
            }
            answer = {"completed": True, "citations": [hit["receipt"]], "paragraphs": [conclusion]}

            def grade(case: dict, receipt: dict, response: dict = answer) -> dict:
                return effect_scoring.score(case, response, {response["citations"][0]: receipt})

            with self.subTest(case=key):
                before = grade(original[key], ref)
                self.assertTrue(before["correct"])
                self.assertFalse(before["basis_correct"])
                self.assertEqual(grade(q, ref), before | {"basis_correct": True})
                primary = q["retained_basis"]["primary"]
                normal = raw.search(primary["quote"], primary["file"])["hits"][0]
                formal = {"files": [normal["file"]], "support": normal["text"]}
                self.assertEqual(grade(q, formal), grade(original[key], formal))
                self.assertTrue(grade(q, formal)["basis_correct"])
                for invalid in (
                    {"line_numbers": {file: [2]}},
                    {"hashes": ["0" * 64]},
                    {"files": ["other.md"]},
                    {"support": q["retained_basis"]["retained"]["locator"]},
                    {"valid": False},
                ):
                    self.assertFalse(grade(q, ref | invalid)["basis_correct"])
                self.assertFalse(grade(q | {"question": "请仅以现行新版的条款回答。"}, ref)["basis_correct"])
                self.assertFalse(grade(q | {"org": "demo-hq"}, ref)["basis_correct"])
                # Mixed product receipts can locate either a verified full original line or an anchored excerpt.
                signed = {"files": [file, "other.md"], "valid": True, "support": "{}\n" + hit["text"]}
                self.assertTrue(grade(q, signed)["basis_correct"])
                url = "/materials/" + q["retained_basis"]["material_id"] + "?anchor=one&source_version=one"

                def excerpt(href: str, passage: str = hit["text"]) -> str:
                    return json.dumps({"excerpts": [{"href": href, "text": passage}]}, ensure_ascii=False)

                self.assertTrue(grade(q, signed | {"support": excerpt(url)})["basis_correct"])
                self.assertFalse(
                    grade(q, signed | {"support": excerpt("/materials/other?anchor=one&source_version=one")})[
                        "basis_correct"
                    ]
                )
                self.assertFalse(grade(q, signed | {"support": hit["text"]})["basis_correct"])
                self.assertFalse(grade(cases["effect-compute-007"], ref)["basis_correct"])

    def test_display_converts_only_explicitly_requested_currency_units(self) -> None:
        from backend.assistant.answers import for_run, money_display, requested_money_unit

        self.assertEqual(requested_money_unit({"text": "按原表的万元口径，签约金额合计多少万元？"}), "万元")
        self.assertEqual(
            money_display({"value": "14246546.80", "unit": "元"}, "万元"), "1424.65468万元（原回执 14246546.80元）"
        )
        self.assertEqual(money_display({"value": "0.10", "unit": "万元"}, "元"), "1000元（原回执 0.10万元）")
        self.assertIsNone(requested_money_unit({"text": "达到二十万元门槛的有几份？"}))
        self.assertIsNone(requested_money_unit({"text": "以元数据为准，按元素归类，共有多少元素？"}))
        self.assertEqual(requested_money_unit({"text": "请以万元为单位列示这个季度的合计。"}), "万元")
        self.assertIsNone(requested_money_unit({"text": "分别按元和万元展示，金额是多少元、多少万元？"}))
        self.assertEqual(money_display({"value": 10, "unit": "份"}, "元"), "10份")
        summary = {
            "aggregation": {
                "facts": [
                    {"label": "合同笔数", "value": 5, "unit": "份"},
                    {"label": "第一组余额", "value": "16000.00", "unit": "元"},
                    {"label": "第二组余额", "value": "24780.40", "unit": "元"},
                ],
                "groups": 2,
                "limited": False,
            }
        }
        answer = for_run([{"id": "R", "capability": "object.aggregate", "summary": summary}], money_unit="万元")
        self.assertIn("第一组余额为 1.6万元", answer["conclusion"])
        self.assertNotIn("display_amount", answer["facts"][0])
        self.assertEqual(answer["facts"][2]["display_amount"], "2.47804万元（原回执 24780.40元）")
        self.assertEqual(answer["facts"][2]["value"], "24780.40")

    def test_arm_labels_tabular_units_and_unlocatable_citations(self) -> None:
        cases, _, _ = effect_scoring.checked_cases(effect.PACK)
        deposit = next(q for q in cases if q["id"] == "effect-check-006")
        ids = ["R1"]
        refs = {"R1": {"files": ["datasets/con-deposits.csv"], "support": "已核对原表。"}}
        answer = {
            "completed": True,
            "paragraphs": ["逾期未退，待核实项单列。"],
            "facts": [{"label": "逾期未退", "value": 8}, {"label": "待核实", "value": 3}],
            "citations": ids,
        }
        result = effect_scoring.score(deposit, answer, refs)
        self.assertTrue(result["correct"] and result["basis_correct"] and result["unverified"])
        changed = answer | {
            "facts": [{"label": "逾期未退", "value": 3}, {"label": "待核实", "value": 8}],
            "citations": ["MISSING"],
        }
        result = effect_scoring.score(deposit, changed, refs)
        self.assertEqual(result["numbers"], [False, False])
        self.assertFalse(result["basis_correct"] or result["unverified"])
        amount = {"unit": "万元", "value": 20}
        self.assertTrue(effect_scoring.correct_number(200999, amount, "元"))
        self.assertFalse(effect_scoring.correct_number(201001, amount, "元"))
        self.assertFalse(effect_scoring.correct_number(20, amount, ""))

    def test_business_threshold_count_uses_the_signed_applicability_label(self) -> None:
        cases, _, _ = effect_scoring.checked_cases(effect.PACK)
        q = next(q for q in cases if q["id"] == "effect-compute-006")
        value = q["expected"]["numbers"][0]["value"]

        def scored(label: str, result: str | int) -> list[bool]:
            return effect_scoring.score(q, {"completed": True, "facts": [{"label": label, "value": result}]}, {})[
                "numbers"
            ]

        self.assertEqual(scored("满足适用条件（合同金额大于或等于审批金额）", value), [True])
        self.assertEqual(scored("原表总数", value), [False])
        self.assertEqual(scored("满足适用条件", int(value) + 1), [False])

    def test_numbers_in_cited_prose_remain_attached_to_the_right_clause(self) -> None:
        cases, _, _ = effect_scoring.checked_cases(effect.PACK)
        q = next(q for q in cases if q["id"] == "effect-basis-005")

        def check(text: str) -> list:
            return effect_scoring.score(q, {"completed": True, "paragraphs": [text]}, {})["numbers"]

        self.assertEqual(check("投标保证金在签订后5日内退还，履约保证金在验收后30日内退还。"), [True, True])
        self.assertEqual(check("投标保证金在签订后30日内退还，履约保证金在验收后5日内退还。"), [False, False])
        self.assertEqual(check("编号为5及30，期限没有提供。"), [False, False])

    def test_review_requires_the_same_answers_all_candidates_and_valid_original_lines(self) -> None:
        from copy import deepcopy

        with tempfile.TemporaryDirectory() as folder:
            # Explicitly manufactured run metadata exercises the importer, never the production dashboard.
            raw = effect.run("mock", ["A", "B", "C"], Path(folder)) | {"runtime": "live", "model": "fixture"}
            review = effect_review.template(raw)
            review["reviewer"] = "测试"
            for entry in review["entries"]:
                entry.update(outcome="supported", note="测试校验录入表。")
                for f in entry["findings"]:
                    f.update(verdict="unsupported", reason="测试资料故意引入该数字。")
                    entry["outcome"] = "unsupported"
            applied = effect_review.apply(raw, review, effect.PACK)
            self.assertEqual(applied["review"]["role"], "implementation")
            previous = {k: v for k, v in raw.items() if k != "basis_policy_sha256"}
            old_pin = effect_review.template(previous)["run_sha256"]
            self.assertNotEqual(old_pin, review["run_sha256"])
            self.assertEqual(
                effect_review.apply(previous, review | {"run_sha256": old_pin}, effect.PACK)["review"]["run_sha256"],
                old_pin,
            )
            changed_policy = raw | {"basis_policy_sha256": "0" * 64}
            with self.assertRaises(ValueError):
                effect_review.apply(
                    changed_policy,
                    review | {"run_sha256": effect_review.template(changed_policy)["run_sha256"]},
                    effect.PACK,
                )
            self.assertTrue(any(r["B"]["review"]["outcome"] == "unsupported" for r in applied["cases"]))
            with self.assertRaises(ValueError):
                effect_review.apply(raw, review | {"entries": review["entries"][1:]}, effect.PACK)
            changed = deepcopy(raw)
            changed["cases"][0]["C"]["answer"]["paragraphs"] = ["改变原始答复"]
            with self.assertRaises(ValueError):
                effect_review.apply(changed, review, effect.PACK)
            bad = deepcopy(review)
            entry = next(v for v in bad["entries"] if v["findings"])
            entry["findings"][0].update(verdict="supported", references=[{"file": "../manifest.json", "line": 1}])
            entry["outcome"] = (
                "unsupported" if any(f["verdict"] == "unsupported" for f in entry["findings"]) else "supported"
            )
            with self.assertRaises(ValueError):
                effect_review.apply(raw, bad, effect.PACK)

    def test_mock_report_checks_all_arms_and_ignores_outdated_model_evidence(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder)
            result = effect.run("mock", ["A", "B", "C"], out)
            self.assertTrue((out / "report.html").is_file() and (out / "summary.json").is_file())
            self.assertEqual(len(result["cases"]), 40)
            self.assertEqual(result["metrics"]["A"]["all"]["estimated_median_minutes"], 11)
            self.assertIsNone(result["metrics"]["B"]["all"]["median_seconds"])
            self.assertFalse(
                next(r for r in result["cases"] if r["id"] == "effect-compute-001")["B"]["score"]["correct"]
            )
            self.assertFalse(
                next(r for r in result["cases"] if r["id"] == "effect-basis-001")["C"]["score"]["basis_correct"]
            )
            self.assertIsNone(showcase_effect.publication(result))
            candidate = out / "latest.json"
            candidate.write_text(json.dumps({"runtime": "mock"}))
            self.assertIsNone(showcase_effect.read(out, candidate))
            synthetic = result | {"runtime": "live", "model": "fixture", "finished_at": "2026-11-01T00:00:00+00:00"}
            validated = showcase_effect.publication(synthetic)
            self.assertEqual(validated["C"]["questions"], 40)
            self.assertEqual(validated["basis_policy_sha256"], result["basis_policy_sha256"])
            self.assertNotIn("cases", validated)
            self.assertIsNone(showcase_effect.publication(synthetic | {"metrics": {"C": synthetic["metrics"]["C"]}}))
