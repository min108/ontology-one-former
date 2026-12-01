"""Signed paper skill examples distinguish actual observations from the means to perform a task."""

import os
import unittest
from contextlib import ExitStack
from unittest.mock import AsyncMock, patch

from backend.agent.evals import Site
from backend.domains.skill_proposals import retain_source_outline, unsupported_case

SOURCE = "柜台收件时，签收员当面核对交接联并由双方签字。但补办件须先与登记册核实。"
TASK = "依据这份原件起草纸面复核技能，附上纸面输入、输出与一个合成例子。"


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

    def candidate(self, observed: dict) -> dict:
        expected = {"双方已签字": True, "已当面核对交接联": True}

        def schema(example: dict) -> dict:
            return {
                "type": "object",
                "required": list(example),
                "properties": {k: {"type": "boolean"} for k in example},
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
