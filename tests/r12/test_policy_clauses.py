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
