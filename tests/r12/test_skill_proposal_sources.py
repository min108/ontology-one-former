"""Check source-bounded skill authoring across Markdown, business steps and synthetic examples."""

import unittest
from typing import ClassVar
from unittest.mock import AsyncMock, patch

from backend import skill_harness
from backend.domains.skill_proposals import STARTER_INSTRUCTION, retain_source_outline, unsupported_changes


class SourceBoundAuthoring(unittest.IsolatedAsyncioTestCase):
    files: ClassVar[dict] = {"SKILL.md": "# 借还核验\n核实交件人签名。"}
    manifest: ClassVar[dict] = {"steps": [], "test_cases": [], "source_refs": [{"quote": "核实交件人签名。"}]}

    async def run_author(self, responses: list[dict], manifest: dict | None = None) -> tuple:
        invoke = AsyncMock(side_effect=responses)
        guard = AsyncMock()
        with patch.object(skill_harness, "_invoke", invoke):
            result = await skill_harness.propose_skill(
                object(),
                "依据原件编写借还核验说明",
                self.files,
                self.manifest if manifest is None else manifest,
                [],
                "source-test",
                before_repair=guard,
            )
        return result, guard, invoke

    async def test_review_reuses_originals_and_rechecks_before_a_single_repair(self) -> None:
        unsafe = {"files": self.files, "manifest": {**self.manifest, "steps": [{"instruction": "必须当面重新签字。"}]}}
        fixed = {"files": {**self.files, "说明.md": "核实交件人签名。"}, "manifest": self.manifest}
        result, guard, invoke = await self.run_author([unsafe, fixed])
        self.assertEqual(result, fixed)
        guard.assert_awaited_once()
        self.assertEqual(invoke.await_count, 2)
        first, second = invoke.await_args_list
        self.assertEqual(first.args[2:5], second.args[2:5])
        self.assertNotEqual(first.args[-1], second.args[-1])

    async def test_unsupported_expected_action_returns_existing_package_and_question(self) -> None:
        bad = {"files": self.files, "manifest": {**self.manifest, "test_cases": [{"expected_output": "退回并上报。"}]}}
        result, _, invoke = await self.run_author([bad, bad])
        self.assertEqual(invoke.await_count, 2)
        self.assertEqual(result["files"], self.files)
        self.assertEqual(result["manifest"], self.manifest)
        self.assertIn("退回并上报", result["summary"])

    def test_recorded_exception_and_unchanged_old_file_are_preserved(self) -> None:
        source = "超过两份必须上报。但经办人已退件的除外。"
        files = {"SKILL.md": "原有说明。", "此前记录.md": "必须重新签字。"}

        def draft(body: str) -> dict:
            return {"files": {**files, "SKILL.md": body}, "manifest": {}}

        self.assertEqual(unsupported_changes(files, {}, draft(source), [source]), [])
        self.assertEqual(unsupported_changes(files, {}, draft("超过两份必须上报。"), [source]), ["超过两份必须上报"])

    def test_new_manual_skill_retains_whole_authorized_excerpt_and_does_not_invent_example_evidence(self) -> None:
        text = "资料缺页时不得签收。但已补齐原件的除外。"
        ref = {"anchor_id": "a-1", "quote": text, "locator": "第二条"}
        files = {"SKILL.md": "# 收件核对\n\n" + STARTER_INSTRUCTION + "\n"}
        manifest = {"source_refs": [ref], "steps": [], "test_cases": []}
        result = retain_source_outline("起草一份纸面复核技能", files, manifest, "需财务书面确认")
        self.assertEqual(result["manifest"]["steps"][0]["instruction"], text)
        self.assertIn(text, result["manifest"]["applicability"])
        self.assertIn(text, result["files"]["SKILL.md"])
        self.assertNotIn("需财务书面确认", result["files"]["SKILL.md"])
        sample = result["manifest"]["test_cases"][0]
        self.assertEqual(sample["input"], {"原件位置": "第二条", "核对事项": text, "办理观察": []})
        self.assertEqual(sample["expected_output"]["待核事项"], [text])
        self.assertEqual(sample["expected_output"]["复核状态"], "待核")
        self.assertEqual(manifest["steps"], [])
        self.assertEqual(retain_source_outline("编写计算脚本", files, manifest, "退回")["files"], files)
        self.assertEqual(
            retain_source_outline("修订纸面说明", {"SKILL.md": "# 手工内容"}, manifest, "退回")["manifest"], manifest
        )

    async def test_unrelated_authoring_without_attached_sources_keeps_its_original_workflow(self) -> None:
        change = {"files": {"SKILL.md": "按经办要求退回。"}, "manifest": {}}
        result, guard, invoke = await self.run_author([change], {})
        self.assertEqual(result, change)
        self.assertEqual(invoke.await_count, 1)
        guard.assert_not_awaited()


class SignedSkillSource(unittest.TestCase):
    def test_revoked_excerpts_are_blocked_before_sync_and_queued_authoring(self) -> None:
        import os
        from contextlib import ExitStack, closing

        from backend import db, harness_runs, skills
        from backend.agent.evals import Site
        from backend.core.errors import ApiError
        from backend.kernel.elements import sync_meta
        from backend.projects import _get
        from backend.security.context import use_context

        if os.getenv("RUN_JOBS_MYSQL_TESTS") != "1":
            self.skipTest("requires a disposable signed site")
        with ExitStack() as stack:
            site = Site(stack)
            author = site.clients["owner"]
            ref = site.fixture.evidence(author, "原表由移交双方核对签名。")
            material = ref["material_id"]
            other = site.fixture.identity(site.clients["peer"])
            body = harness_runs.AuthorBody(
                expected_version=1, instruction="依据原文起草", reference_material_ids=[material]
            )
            with use_context(other), closing(db.connect()) as conn:
                skills.check_author_sources(conn, {"source_refs": [ref]})
                self.assertEqual(harness_runs._references(conn, body)[0][0]["entity_id"], material)
            with use_context(site.owner), closing(db.connect()) as conn, conn:
                sync_meta(
                    conn, _get(conn, material), {"owner_user_id": site.owner.user_id, "sensitivity": "restricted"}
                )
            with use_context(other), closing(db.connect()) as conn:
                with self.assertRaises(ApiError):
                    skills.check_author_sources(conn, {"source_refs": [ref]})
                with self.assertRaises(ApiError):
                    harness_runs._references(conn, body)
            with use_context(site.owner), closing(db.connect()) as conn:
                skills.check_author_sources(conn, {"source_refs": [ref]})
