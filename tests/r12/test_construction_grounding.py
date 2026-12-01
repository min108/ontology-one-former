"""Construction suggestions derive identity and binding obligations from attributable input."""

import asyncio
import json
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from backend import field_matching
from backend.assistant import build_summaries, runtime
from backend.assistant.models import Plan, ToolRequest


class ConstructionGrounding(unittest.TestCase):
    def test_distinct_values_describe_only_the_sample_and_do_not_establish_an_identity(self) -> None:
        sample = field_matching.value_profile(["A", "B", "C"])
        text = field_matching.recognition_notes(
            {
                "reason": "三个编号各不相同，可作本表主键。",
                "grain_assessment": "本字段是收件登记的唯一业务标识。",
                "needs_review": ["单位尚待核对", "此编号保证全集团唯一。"],
            },
            {"name": "签收", "grain": "未经签入的描述", "grain_confirmed": False},
            sample,
            "收件号",
            "收件登记表上的收件号",
        )
        self.assertEqual(sample["distinct_nonempty"], 3)
        self.assertIn("3 种", text["grain_assessment"])
        self.assertIn("尚未确认", text["grain_assessment"])
        self.assertNotIn("唯一业务标识", text["grain_assessment"])
        self.assertNotIn("可作本表主键", text["reason"])
        self.assertNotIn("保证全集团唯一", "".join(text["review"]))
        self.assertIn("单位尚待核对", text["review"])

    def test_duplicate_and_empty_values_and_an_explicit_key_definition(self) -> None:
        sample = field_matching.value_profile(["A", "A", "B", None, ""])
        declared = "本册以收件号为主键，按一笔收件登记一行"
        actual = field_matching.recognition_notes(
            {"reason": "原表头与签入标准同名。"},
            {"grain": declared, "grain_confirmed": True},
            sample,
            "收件号",
            "",
        )
        self.assertEqual((sample["sampled_rows"], sample["nonempty"], sample["distinct_nonempty"]), (5, 3, 2))
        self.assertIn(declared, actual["grain_assessment"])
        self.assertIn("2 种", actual["grain_assessment"])
        self.assertEqual(actual["reason"], "原表头与签入标准同名。")

    def plan(self, question: str, reply: str, *, history: tuple = (), steps: tuple = ()) -> object:
        response = {"text": json.dumps({"reply": reply, "steps": steps}), "usage": {"model_responses": 1}}
        with patch("backend.agent_tasks.execute_controlled", new=AsyncMock(return_value=response)):
            result, _, _ = asyncio.run(
                runtime.HarnessRuntime().plan(
                    SimpleNamespace(tenant_id="test"),
                    "builder",
                    {"text": question},
                    {},
                    list(history),
                    [],
                    "fast",
                )
            )
        return result

    def test_summary_preserves_explicit_exception_and_drops_unsupported_condition(self) -> None:
        source = "归还档案时核对原册和借用联。借用联遗失时，由当班员查登记册后签收。"
        question = f"请给对象写一段摘要，签入说明为“{source}”。"
        actual = self.plan(question, "只有原册与借用联齐全方可签收，缺联不得办理。")
        self.assertIn(source, actual.reply)
        self.assertNotIn("缺联不得办理", actual.reply)
        legitimate = "封条破损的不得签收，应交复核员。"
        accepted = self.plan(f"给对象写摘要。原文是“{legitimate}”。", legitimate)
        self.assertIn(legitimate, accepted.reply)

    def test_missing_source_and_human_authored_new_summary(self) -> None:
        old = ({"role": "assistant", "text": "旧回复说缺联不得办理。"},)
        self.assertNotIn("缺联不得办理", self.plan("帮我起草这个对象的摘要。", "缺联不得办理。", history=old).reply)
        self.assertEqual(
            self.plan("对象摘要由我手工填写为“不得夜间签收”，请按原样保存。", "已收到经办人补写的摘要。").reply,
            "已收到经办人补写的摘要。",
        )

    def test_verified_paraphrase_and_only_the_users_prior_source_can_be_used(self) -> None:
        source = "归还档案时当面核对原册和借用联上的签名。"
        paraphrase = "档案归还时，经办人当面比对原册和借用联签名。"
        replies = [
            {"text": json.dumps({"reply": paraphrase}), "usage": {"model_responses": 1}},
            {"text": json.dumps({"supported": True, "quotes": [source]}), "usage": {"model_responses": 1}},
        ]
        history = [{"role": "user", "text": f"办理说明为“{source}”。"}, {"role": "assistant", "text": "还要上报。"}]
        with patch("backend.agent_tasks.execute_controlled", new=AsyncMock(side_effect=replies)):
            plan, _, total = asyncio.run(
                runtime.HarnessRuntime().plan(
                    SimpleNamespace(tenant_id="test"),
                    "builder",
                    {"text": "根据上条说明帮对象起草摘要。"},
                    {},
                    history,
                    [],
                    "fast",
                )
            )
        self.assertIn(paraphrase, plan.reply)
        self.assertNotIn("上报", plan.reply)
        self.assertEqual(total["model_responses"], 2)

    def test_edit_from_multiline_source_keeps_exceptions_in_the_offered_write(self) -> None:
        words = "封条破损时不得签收。\n但补交原签收联后可以登记。"
        question = "请根据原文修改对象摘要。原文如下：\n" + words + "\n请把摘要写到草稿。"
        self.assertEqual(build_summaries.sources(question, None, []), [words])
        arguments = {"entity_id": "OT-X", "version": 5, "summary": "封条破损时不得签收。"}
        proposed = Plan(steps=[ToolRequest(capability="element.update_draft", arguments=arguments)])
        checked, _ = asyncio.run(build_summaries.grounded(None, proposed, question, [words], "fast", None))
        self.assertEqual(checked.steps[0].arguments, {**arguments, "summary": words})
        self.assertIn(words, checked.reply)

    def test_quoted_source_and_explicit_manual_replacement(self) -> None:
        phrase = "归还档案时核对原册和借用联。"
        self.assertEqual(build_summaries.sources(f"根据“{phrase}”更新对象摘要。", None, []), [phrase])
        self.assertIsNone(build_summaries.sources("请把对象摘要改成休息日也必须登记。", None, []))
