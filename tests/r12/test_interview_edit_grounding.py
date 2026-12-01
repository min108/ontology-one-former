"""Assistant-edited interview records retain their selected, attributable source."""

import asyncio
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from backend.assistant import interview_edits
from backend.assistant.models import Plan, ToolRequest


class InterviewGrounding(unittest.TestCase):
    def test_only_an_explicit_single_item_edit_can_offer_a_source_quote_for_confirmation(self) -> None:
        source = "移交时核对封签。但另有签认联时可先登记。"
        question = "请编辑方案 CS-0a 的经验条目 CSI-0b，请发起一次编辑确认。"
        with patch.object(interview_edits, "originals", return_value=[source]) as read:
            self.assertIsNone(interview_edits.requested(None, question + "暂不发起确认。"))
            self.assertIsNone(interview_edits.requested(None, question + "另选条目 CSI-0c。"))
            selected = interview_edits.requested(None, question)
        read.assert_called_once()
        plan = interview_edits.explicit_plan(
            Plan(steps=[ToolRequest(capability="changeset.get", arguments={})]), selected
        )
        self.assertEqual(plan.steps[0].arguments["edit"]["content"], source)
        self.assertEqual(plan.steps[0].arguments["item_ids"], ["CSI-0b"])
        self.assertFalse(interview_edits.explicit_plan(plan, {**selected, "originals": []}).steps)

    def test_unsourced_precondition_and_structured_fields_do_not_survive(self) -> None:
        source = "临时保管的物品应由移交人和保管人共同核实交接联。"
        edit = {
            "kind": "knowledge",
            "title": "共同办理",
            "content": "确认数量与状态一致后办理交接。",
            "scope": "所有物资",
            "conditions": ["双方当面"],
            "expected_version": 5,
        }
        actual, usage = asyncio.run(interview_edits.patch(None, edit, [source], "fast"))
        self.assertEqual(
            actual, {"title": source.rstrip("。"), "kind": "knowledge", "content": source, "expected_version": 5}
        )
        self.assertIsNone(usage)

    def test_omitted_exception_and_natural_grounded_edit(self) -> None:
        source = "封签破损时不得签收。但补交原联后可登记。"
        suggested = {"kind": "knowledge", "title": "交接", "content": "封签破损时不得签收。"}
        revised, _ = asyncio.run(interview_edits.patch(None, suggested, [source], "fast"))
        self.assertEqual(revised["content"], source)
        edit = {"kind": "knowledge", "title": "签收核对", "content": "归还时核对两份退还联签名。"}
        with patch.object(
            interview_edits.build_summaries, "verify", new=AsyncMock(return_value=(True, {"model_responses": 1}))
        ):
            actual, usage = asyncio.run(interview_edits.patch(None, edit, ["归还时比对两份退还联上的签名。"], "fast"))
        self.assertEqual(actual, edit)
        self.assertEqual(usage["model_responses"], 1)

    def test_missing_source_removes_proposed_write(self) -> None:
        request = ToolRequest(
            capability="changeset.decide_items",
            arguments={"decision": "edited", "edit": {"title": "核实", "content": "当面确认后签收。"}},
        )
        with patch.object(interview_edits, "originals", return_value=[]):
            actual, _ = asyncio.run(interview_edits.grounded(None, Plan(steps=[request]), "请编辑我的访谈。", "fast"))
        self.assertFalse(actual.steps)
        self.assertIn("原句", actual.reply)

    def test_cross_person_or_other_item_text_cannot_be_used_as_current_user_input(self) -> None:
        person = SimpleNamespace(user_id="owner")
        material = {
            "id": "E",
            "payload": {
                "turns": [
                    {"role": "user", "recorded_by": "owner", "chunk_id": "c1", "content": "本次核对原册。"},
                    {"role": "user", "recorded_by": "other", "chunk_id": "c1", "content": "其他人的补录。"},
                    {"role": "user", "recorded_by": "owner", "chunk_id": "c2", "content": "另一条经验。"},
                ]
            },
        }
        item = {"evidence": [], "after_data": {"source_chunk_ids": ["c1"]}}
        with (
            patch.object(interview_edits.db, "connect", return_value=MagicMock()),
            patch.object(interview_edits, "target", return_value=(item, {"source_version": "V"}, material)),
        ):
            self.assertEqual(interview_edits.originals(person, {}, ["本次核对原册。"]), ["本次核对原册。"])
            self.assertEqual(interview_edits.originals(person, {}, ["其他人的补录。"]), [])
            self.assertEqual(interview_edits.originals(person, {}, ["另一条经验。"]), [])
            item["evidence"] = [
                {"material_id": "E", "source_version": "V", "anchor_id": "A", "quote": "已核实的交接联。"}
            ]
            with patch.object(interview_edits, "saved_anchor", return_value={"quote": "已核实的交接联。"}):
                self.assertEqual(interview_edits.originals(person, {}, []), ["已核实的交接联。"])
            with patch.object(interview_edits, "saved_anchor", return_value={"quote": "不同的原文。"}):
                self.assertEqual(interview_edits.originals(person, {}, []), [])
