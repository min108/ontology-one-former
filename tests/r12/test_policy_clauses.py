import unittest
from unittest.mock import AsyncMock, patch

from backend import materials
from backend.domains import build_sources, policy_clauses


class OperativeClauses(unittest.IsolatedAsyncioTestCase):
    async def test_shared_article_keeps_its_two_duties_and_drops_only_the_duplicate(self) -> None:
        chunks = [
            "为规范采购，制定本办法。",
            "本办法由采购部负责解释。",
            "本办法自2026年1月1日起施行。",
            "部门必须登记采购需求，经办人应当保留审批记录。",
        ]
        group = [{"id": str(i), "content": t} for i, t in enumerate(chunks)]

        def candidate(i: int, title: str, text: str) -> dict:
            return {
                "kind": "rule",
                "title": title,
                "content": text,
                "source_chunk_ids": [str(i)],
                "source_quotes": [{"chunk_id": str(i), "quote": chunks[i]}],
            }

        rows = [candidate(i, t, t) for i, t in enumerate(chunks[:3])]
        rows.extend(
            [
                candidate(3, "登记", "部门必须登记采购需求"),
                candidate(3, "登记要求", "部门必须登记采购需求。"),
                candidate(3, "留存", "经办人应当保留审批记录"),
            ]
        )
        data = {"candidates": rows, "coverage": [{"chunk_id": r["id"], "reason": "已读"} for r in group]}
        with patch("backend.domains.task_json.complete_json", new=AsyncMock(return_value=data)):
            result, coverage = await materials.online_candidates("M1", group, {})
        self.assertEqual([r["title"] for r in result], ["登记", "留存"])
        self.assertEqual(set(coverage), {"0", "1", "2", "3"})

    def test_headings_and_mixed_requirements(self) -> None:
        texts = ["集团采购管理办法", "第二章 审批", "采购经办人应当保留审批记录。"]
        rows = [{"id": str(i), "content": s} for i, s in enumerate(texts)]
        material = {"payload": {"coverage": {r["id"]: {"mode": "online"} for r in rows}}}
        self.assertEqual(build_sources.unformed_chunks(material, rows), {"2": "uncovered"})
        self.assertFalse(policy_clauses.informational("本办法自发布之日起施行。各部门必须登记申请。"))

    async def test_second_reading_needs_each_exact_original_or_preserves_initial_review(self) -> None:
        first = "第五条 保管人必须登记归档凭据。"
        second = "档案员应当保留交接记录。"
        chunk = {"id": "c", "content": first + second}
        duties = policy_clauses.parallel_duties([chunk])
        self.assertEqual(duties, {"c": [first, second]})
        fabricated_prefix = {
            "kind": "rule",
            "source_chunk_ids": ["c"],
            "source_quotes": [{"chunk_id": "c", "quote": "第五条 " + second}],
        }
        self.assertFalse(policy_clauses.own_sentence(fabricated_prefix, "c", second))
        base = {
            "kind": "rule",
            "title": "归档",
            "content": first,
            "source_chunk_ids": ["c"],
            "source_quotes": [{"chunk_id": "c", "quote": first + second + "\n"}],
        }
        for corrected in (second, "档案员应当保留未经核对的其他资料。"):
            guessed = {
                "items": [
                    {"title": "存证", "chunk_id": "c", "quote": corrected},
                    {"title": "登记", "chunk_id": "c", "quote": first},
                ]
            }
            with patch("backend.domains.task_json.complete_json", new=AsyncMock(return_value=guessed)):
                result = await policy_clauses.review_duties({"candidates": [dict(base)]}, duties)
            if corrected == second:
                self.assertEqual([r["content"] for r in result], [first, second])
                self.assertEqual([r["source_quotes"][0]["quote"] for r in result], [first, second])
            else:
                self.assertEqual(len(result), 1)
                self.assertEqual(result[0]["source_quotes"], base["source_quotes"])
                self.assertTrue(result[0]["questions"])
        self.assertFalse(policy_clauses.parallel_duties([dict(chunk, content=first + "但档案员必须在核准后办理。")]))
        self.assertFalse(policy_clauses.parallel_duties([dict(chunk, content=first + "第六条 档案员不得独自签收。")]))

    def test_commencement_rules_keep_substantive_duties(self) -> None:
        dates = "第六条 本办法自2027年1月1日起施行，其中第三条自2027年7月1日起施行。"
        self.assertTrue(policy_clauses.informational(dates))
        self.assertTrue(policy_clauses.informational("本次修订版自2027年1月1日起施行。"))
        self.assertFalse(policy_clauses.informational(dates + "部门必须在施行前完成交接。"))
