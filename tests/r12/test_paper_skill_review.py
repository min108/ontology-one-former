"""Signed paper skill examples distinguish actual observations from the means to perform a task."""

import os
import unittest
from contextlib import ExitStack
from unittest.mock import AsyncMock, patch

from backend.agent.evals import Site
from backend.domains.skill_proposals import retain_source_outline, unsupported_case

SOURCE = "柜台收件时，签收员当面核对交接联并由双方签字。但补办件须先与登记册核实。"
TASK = "依据这份原件起草纸面复核技能，附上纸面输入、输出与一个合成例子。"


class PaperObservations(unittest.TestCase):
    def test_each_party_needs_an_observation_of_the_claimed_action(self) -> None:
        for action in ("签字", "签收", "审批"):
            conclusion = {"办理结果": "双方已" + action}
            for incomplete in (
                {"记录": "交件人已" + action},
                {"记录": "交件人已" + action + "，见证人也已" + action},
                {"原件要求": "双方已" + action},
                {"办理计划": "双方已" + action},
                {"记录": "如果双方已" + action},
                {"记录": "交件人已" + action + "，接件人未" + action},
            ):
                with self.subTest(action=action, incomplete=incomplete):
                    self.assertTrue(unsupported_case({"input": incomplete, "expected_output": conclusion}))
            separate = [{"当事方": role, "实际观察": "已" + action} for role in ("交件人", "接件人")]
            with self.subTest(action=action):
                self.assertFalse(unsupported_case({"input": {"观察": separate}, "expected_output": conclusion}))

    def test_an_observation_identifies_the_paper_and_the_way_it_was_checked(self) -> None:
        claim = {"已当面核对交接联": True}
        for text, supported in (
            ("签收员已核对发票金额。", False),
            ("签收员已当面核对发票金额。", False),
            ("签收员已核对交接联。", False),
            ("签收员已当面核实交接联。", True),
        ):
            with self.subTest(text=text):
                self.assertEqual(
                    unsupported_case({"input": {"现场记录": text}, "expected_output": claim}), not supported
                )
        self.assertFalse(
            unsupported_case(
                {"input": {"现场记录": "签收员已核对发票金额。"}, "expected_output": {"交接联复核状态": "待核"}}
            )
        )

    def test_shortfalls_and_prose_differences_use_the_same_quantities(self) -> None:
        numbers = {"应收份数": 7, "实收份数": 5, "发票金额": 20}
        for claim, supported in (
            ({"缺少份数": 2}, True),
            ({"缺少份数": 3}, False),
            ({"差额说明": "实收比应收少2份。"}, True),
            ({"差额说明": "实收比应收少3份。"}, False),
            ({"差额说明": "应收比实收多2份。"}, True),
            ({"差额说明": "实收比应收多2份。"}, False),
            ({"差额说明": "实收比应收少2元。"}, False),
        ):
            with self.subTest(claim=claim):
                self.assertEqual(unsupported_case({"input": numbers, "expected_output": claim}), not supported)

    def test_two_names_alone_do_not_establish_both_roles(self) -> None:
        for observed in (
            {"手写签名": ["王某", "赵某"]},
            {"见证人签字": "王某", "旁观者签字": "赵某"},
            {"交件方签名": "王某", "接件方签名": "王某"},
        ):
            self.assertTrue(unsupported_case({"input": observed, "expected_output": {"双方已签字": True}}))


@unittest.skipUnless(os.getenv("RUN_JOBS_MYSQL_TESTS") == "1", "signed authoring and contract test on isolated MySQL")
class PaperSkillReview(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.stack = ExitStack()
        cls.addClassCleanup(cls.stack.close)
        cls.site = Site(cls.stack)

    def setUp(self) -> None:
        self.author = self.site.clients["owner"]
        self.ok = self.site.fixture.receipt
        ident = self.site.invoke(
            "owner", "skill.draft", {"title": "纸面收件核对", "summary": "补办件和柜台收件的材料核对。"}
        )["id"]
        self.path = "/api/skills/" + ident
        self.ref = self.site.fixture.evidence(self.author, SOURCE)
        blank = self.ok(self.author.get(self.path))
        self.blank = self.ok(
            self.author.put(
                self.path,
                json={
                    "expected_version": blank["entity"]["version"],
                    "title": blank["entity"]["title"],
                    "files": blank["files"],
                    "manifest": {**blank["manifest"], "source_refs": [self.ref]},
                    "reason": "附上已签入原文",
                },
            )
        )

    def propose(self, draft: dict) -> tuple[dict, int]:
        with patch("backend.skill_harness._invoke", new=AsyncMock(return_value=draft)) as provider:
            result = self.ok(
                self.author.post(
                    self.path + "/assist",
                    json={"expected_version": self.blank["entity"]["version"], "instruction": TASK},
                )
            )
        return result, provider.await_count

    def candidate(self, observed: dict, expected: dict | None = None) -> dict:
        if expected is None:
            expected = {"双方已签字": True, "已当面核对交接联": True}

        def schema(example: dict) -> dict:
            return {
                "type": "object",
                "required": list(example),
                "properties": {
                    k: {"type": {bool: "boolean", str: "string", int: "integer"}[type(v)]} for k, v in example.items()
                },
            }

        sheet = {
            **self.blank["manifest"],
            "applicability": "柜台收件时使用本纸面复核说明。",
            "steps": [{"title": "原文", "instruction": SOURCE}],
            "inputs": schema(observed),
            "outputs": schema(expected),
            "test_cases": [{"name": "合成样例", "input": observed, "expected_output": expected}],
        }
        text = self.blank["files"]["SKILL.md"].replace(
            "请补充技能说明、适用条件与操作步骤。", self.ref["locator"] + "\n\n" + SOURCE
        )
        return {"summary": "已拟定说明。", "files": {**self.blank["files"], "SKILL.md": text}, "manifest": sheet}

    def test_presence_alone_retains_the_full_exception_and_produces_a_testable_manual_sheet(self) -> None:
        result, count = self.propose(self.candidate({"双方在场": True, "交接联在场": True}))
        self.assertEqual(count, 2)
        self.assertIn("按所附原件整理", result["summary"])
        self.assertTrue(result["validation"]["valid"], result["validation"])
        self.assertIn(SOURCE, result["files"]["SKILL.md"])
        self.assertIn(self.ref["locator"], result["files"]["SKILL.md"])
        self.assertEqual(result["manifest"]["source_refs"], self.blank["manifest"]["source_refs"])
        test = result["manifest"]["test_cases"][0]
        self.assertEqual(test["input"]["办理观察"], [])
        self.assertEqual(test["expected_output"]["复核状态"], "待核")
        self.assertEqual(test["expected_output"]["待核事项"], [SOURCE])
        current = self.ok(self.author.get(self.path))
        self.assertEqual(current["digest"], self.blank["digest"])
        adopted = self.ok(
            self.author.put(
                self.path,
                json={
                    "title": current["entity"]["title"],
                    "expected_version": current["entity"]["version"],
                    "files": result["files"],
                    "manifest": result["manifest"],
                    "reason": "采用人工复核表",
                },
            )
        )
        self.assertIsNone(adopted["last_test"])
        proof = self.site.invoke(
            "owner", "skill.test", {"skill_id": adopted["entity"]["id"], "version": adopted["entity"]["version"]}
        )
        self.assertEqual(proof["mode"], "contract")
        self.assertEqual(proof["outcome"], "passed")

    def test_explicit_observations_can_support_the_same_signed_result(self) -> None:
        generated = self.candidate({"双方在场": True, "双方已签字": True, "已当面核对交接联": True})
        result, count = self.propose(generated)
        self.assertEqual(count, 1)
        self.assertIn("模型起草", result["summary"])
        self.assertEqual(result["manifest"]["test_cases"], generated["manifest"]["test_cases"])

    def test_a_planned_or_different_signer_is_not_an_observation_of_this_signature(self) -> None:
        generated = self.candidate({"原文规定双方已签字": True, "接件人已签字": True, "已当面核对交接联": True})
        result, count = self.propose(generated)
        self.assertEqual(count, 2)
        self.assertIn("按所附原件整理", result["summary"])
        self.assertTrue(
            unsupported_case(
                {
                    "input": {"办理观察": {"双方已签字": True}, "现场观察": {"双方已签字": False}},
                    "expected_output": {"双方已签字": True},
                }
            )
        )

    def test_different_field_names_can_describe_the_same_signer_and_an_actual_handling_action(self) -> None:
        observed = {"交件人手写落款": "王某", "接件人在交接联的签名": "赵某", "现场记录": "签收员已经当面核实交接联。"}
        result, count = self.propose(
            self.candidate(observed, {"王某已签字": True, "双方均已签字": True, "已当面核对交接联": True})
        )
        self.assertEqual(count, 1)
        self.assertIn("模型起草", result["summary"])
        for conclusion in ({"孙某已签字": True}, {"双方均已签字": True}):
            incomplete, count = self.propose(self.candidate({"交件人手写落款": "王某", "接件人在场": True}, conclusion))
            self.assertEqual(count, 2)
            self.assertIn("按所附原件整理", incomplete["summary"])

    def test_matching_signatures_and_quantity_differences_are_reviewable_without_asserting_an_action(self) -> None:
        source_values = {"原册签名": "王某", "借用联签名": "王某", "清单份数": 7, "实收份数": 5}
        conclusion = {"两处签名是否一致": True, "缺少份数": 2, "建议": "差额需核实"}
        candidate = self.candidate(source_values, conclusion)
        candidate["files"]["SKILL.md"] = candidate["files"]["SKILL.md"].replace(self.ref["locator"] + "\n\n", "")
        result, count = self.propose(candidate)
        self.assertEqual(count, 1)
        self.assertIn("模型起草", result["summary"])
        self.assertIn("平台逐字附列", result["summary"])
        self.assertIn(self.ref["locator"], result["files"]["SKILL.md"])
        self.assertIn(SOURCE, result["files"]["SKILL.md"])
        called_done, count = self.propose(self.candidate(source_values, {"已当面核对": True, "已联系交件人": True}))
        self.assertEqual(count, 2)
        self.assertIn("按所附原件整理", called_done["summary"])
        for inconsistent in ({"两处签名是否一致": False}, {"缺少份数": 3}):
            self.assertTrue(unsupported_case({"input": source_values, "expected_output": inconsistent}))

    def test_unchanged_model_template_uses_original_but_missing_source_does_not_invent_a_procedure(self) -> None:
        unchanged = {"files": self.blank["files"], "manifest": self.blank["manifest"], "summary": "请补充办法。"}
        result, count = self.propose(unchanged)
        self.assertEqual(count, 2)
        self.assertEqual(result["manifest"]["test_cases"][0]["expected_output"]["复核状态"], "待核")
        self.blank = self.ok(
            self.author.put(
                self.path,
                json={
                    "title": self.blank["entity"]["title"],
                    "expected_version": self.blank["entity"]["version"],
                    "files": self.blank["files"],
                    "manifest": {**self.blank["manifest"], "source_refs": []},
                    "reason": "移除未确认依据",
                },
            )
        )
        result, count = self.propose(self.candidate({"双方在场": True}))
        self.assertEqual(count, 0)
        self.assertIn("保留原包", result["summary"])
        self.assertEqual(result["manifest"], self.blank["manifest"])

    def test_existing_editor_content_and_executable_packages_do_not_enter_worksheet_fallback(self) -> None:
        for suffix in ("经办人已核过的自拟说明。\n\n请补充技能说明、适用条件与操作步骤。", "人工存量正文。"):
            files = {
                **self.blank["files"],
                "SKILL.md": self.blank["files"]["SKILL.md"].replace("请补充技能说明、适用条件与操作步骤。", suffix),
            }
            result = retain_source_outline(TASK, files, self.blank["manifest"], "缺依据")
            self.assertEqual(result["files"], files)
        files = {**self.blank["files"], "scripts/main.py": "pass\n"}
        result = retain_source_outline(
            TASK, files, {**self.blank["manifest"], "entrypoint": "scripts/main.py"}, "缺依据"
        )
        self.assertEqual(result["files"], files)
