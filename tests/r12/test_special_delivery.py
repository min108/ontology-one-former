import io
import os
import unittest

from docx import Document
from httpx import Response

from tests.r2 import test_build


@unittest.skipUnless(os.getenv("RUN_JOBS_MYSQL_TESTS") == "1", "signed delivery needs disposable MySQL")
class SpecialArchives(unittest.TestCase):
    setUpClass = classmethod(test_build.BuildMySQL.setUpClass.__func__)
    tearDownClass = classmethod(test_build.BuildMySQL.tearDownClass.__func__)
    login = test_build.BuildMySQL.login

    def ok(self, response: Response) -> dict:
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def test_signed_frozen_delivery_opens_in_word_and_survives_reopening(self) -> None:
        maker, reviewer, foreign = (self.login(name) for name in ("fixture.builder", "fixture.reviewer", "r2.other"))
        title, conclusion = "验收冻结专项", "交付时的结论与银行原件一致。"
        project = self.ok(
            maker.post(
                "/api/special-projects",
                json={
                    "title": title,
                    "scope": "以本期回执为范围",
                    "original_work_conclusion": conclusion,
                },
            )
        )["project"]
        base = "/api/special-projects/" + project["id"]
        material = self.ok(
            maker.post(
                "/api/materials/upload",
                files={
                    "file": ("签收回执.txt", "核对一份签收回执。".encode(), "text/plain"),
                },
            )
        )
        self.ok(
            maker.post(
                base + "/materials",
                json={
                    "material_ids": [material["id"]],
                    "registration": {
                        "category": "working_paper",
                        "disposition": "usable",
                        "reviewed": True,
                        "classification_confirmed": True,
                    },
                },
            )
        )
        matter = self.ok(maker.post(base + "/matters", json={"title": "本期签收核对"}))["entity"]
        pending = reviewer.post(base + "/deliveries", json={"note": "核对交付时账面与签收凭据"})
        self.assertEqual(pending.status_code, 409)
        self.ok(
            reviewer.patch(
                base + "/matters/" + matter["id"],
                json={
                    "review_state": "excluded",
                    "review_note": "本期范围以外，留待来期核对。",
                },
            )
        )
        delivery = self.ok(
            reviewer.post(base + "/deliveries", json={"note": "另行核对过事项范围及原件", "archive": True})
        )
        edition = base + "/deliveries/" + delivery["id"]
        self.assertEqual(self.ok(maker.get(edition))["snapshot"], delivery["snapshot"])
        raw = maker.get(edition + "/export?format=docx")
        self.assertEqual(raw.status_code, 200)
        self.assertIn("wordprocessingml", raw.headers["content-type"])
        self.assertIn("special-delivery-v1.docx", raw.headers["content-disposition"])
        doc = Document(io.BytesIO(raw.content))
        text = "\n".join(item.text for item in doc.paragraphs)
        for phrase in (title, conclusion, "本期签收核对", "工作底稿", delivery["snapshot"]["boundary"]):
            self.assertIn(phrase, text)
        self.assertAlmostEqual(doc.sections[0].top_margin.cm, 3.7, places=1)
        self.assertIn(conclusion, maker.get(edition + "/export").text)
        self.assertEqual(self.ok(maker.get(edition + "/export?format=json")), delivery["snapshot"])
        self.ok(
            maker.post(
                "/api/projects/" + project["id"] + "/action",
                json={"action": "revise", "reason": "依照新收凭据复核范围"},
            )
        )
        self.ok(maker.patch(base + "/scope", json={"original_work_conclusion": "下一版正在核对。"}))
        self.assertEqual(maker.get(edition + "/export?format=docx").content, raw.content)
        for suffix in ("", "/export", "/export?format=json", "/export?format=docx"):
            self.assertEqual(foreign.get(edition + suffix).status_code, 404)
