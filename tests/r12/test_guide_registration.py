"""A member registers named guide answers against the current dossier and its original sources."""

import os
import unittest
from contextlib import closing

from fastapi.testclient import TestClient
from httpx import Response

from backend import db
from backend.security.context import use_context
from tests.r4b import test_release_actions as fixture


@unittest.skipUnless(os.getenv("RUN_JOBS_MYSQL_TESTS") == "1", "signed actors and a disposable MySQL site")
class GuideRegistration(unittest.TestCase):
    setUpClass = classmethod(fixture.ReleaseActionsHTTP.setUpClass.__func__)
    login = fixture.ReleaseActionsHTTP.login
    identity = fixture.ReleaseActionsHTTP.identity
    invoke = fixture.ReleaseActionsHTTP.invoke

    def test_incremental_panorama_keeps_old_sources_and_membership(self) -> None:
        owner = self.login("b1.modeler")
        member = self.login("b1.analyst")
        outsider = self.login("b1.nonowner")
        original = owner.post(
            "/api/materials/upload",
            files={"file": ("办理依据.txt", "办理后的原始签收单需留存。".encode(), "text/plain")},
        )
        self.assertEqual(original.status_code, 200, original.text)
        original_id = original.json()["id"]
        scene = self.invoke(
            owner, "scenario.propose", {"title": "核对签收回单", "proposition": "按原件确认移交手续。"}
        )["scenario_id"]

        def dossier() -> dict:
            return self.invoke(owner, "scenario.get", {"scenario_id": scene})

        def act(who: TestClient, name: str, fields: dict) -> Response:
            return who.post(
                "/api/v2/capabilities/scenario." + name + ":invoke",
                json={"scenario_id": scene, "version": dossier()["state_version"], **fields},
            )

        def accepted(who: TestClient, name: str, fields: dict) -> None:
            r = act(who, name, fields)
            self.assertEqual(r.status_code, 200, r.text)

        def flow() -> dict:
            with use_context(self.identity(owner)), closing(db.connect()) as conn:
                return db.entity_json(
                    conn.execute("SELECT * FROM entities WHERE id=?", (dossier()["process_id"],)).fetchone()
                )["payload"]

        accepted(owner, "member_invite", {"user_id": self.identity(member).user_id, "role": "contributor"})
        accepted(
            owner,
            "panorama_update",
            {
                "source_id": original_id,
                "steps": [
                    {"key": "receive", "name": "收到原件", "actor": "材料经办人", "confirmed": True},
                    {"key": "check", "name": "核对原件"},
                ],
            },
        )
        old = flow()
        self.assertEqual(old["steps"][1]["source_refs"][0]["entity_id"], original_id)
        supply = {
            "mode": "fill_actor",
            "from_guide": True,
            "steps": [{"key": "check", "name": "核对原件", "actor": "核对经办人"}],
        }
        append = {
            "mode": "append",
            "from_guide": True,
            "steps": [{"key": "archive", "name": "归档回执", "actor": "档案经办人"}],
        }
        before = dossier()
        for client in (member, outsider):
            self.assertEqual(act(client, "panorama_update", supply).status_code, 403)
            self.assertEqual(
                act(
                    client,
                    "problem_save",
                    {"from_guide": True, "title": "为何退回？", "step_keys": ["receive"], "priority": 1},
                ).status_code,
                403,
            )
            self.assertEqual(
                act(
                    client,
                    "usage_save",
                    {
                        "from_guide": True,
                        "question": "核对谁签收？",
                        "problem_ids": [1],
                        "usage_type": "check",
                        "acceptance": "核到原件。",
                        "human_decisions": "本人签收。",
                    },
                ).status_code,
                403,
            )
        self.assertEqual(
            act(
                owner,
                "problem_save",
                {"from_guide": True, "title": "为何退回？", "step_keys": ["receive"], "priority": 1},
            ).status_code,
            409,
        )
        self.assertEqual(dossier()["state_version"], before["state_version"])
        self.assertFalse(dossier()["problems"])
        self.assertFalse(dossier()["decisions"])
        accepted(member, "guide_record", {"text": "我先留一句待核原话。"})
        self.assertEqual(act(owner, "panorama_update", {**supply, "version": before["state_version"]}).status_code, 409)
        self.assertEqual(flow(), old)
        accepted(owner, "panorama_update", supply)
        accepted(owner, "panorama_update", append)
        new = flow()
        self.assertEqual(new["source_refs"], old["source_refs"])
        self.assertEqual(new["steps"][0], old["steps"][0])
        self.assertEqual(new["steps"][1], {**old["steps"][1], "actors": [{"note": "核对经办人"}], "next": ["archive"]})
        self.assertEqual(new["steps"][2]["source_refs"], [])
        self.assertFalse(new["steps"][2]["confirmed"])
        again = dossier()
        self.assertNotEqual(act(owner, "panorama_update", supply).status_code, 200)
        self.assertNotEqual(act(owner, "panorama_update", append).status_code, 200)
        self.assertEqual(dossier()["state_version"], again["state_version"])
        self.assertEqual(
            {(r["speaker_id"], r["text"], r["is_decision"]) for r in again["decisions"]},
            {
                (self.identity(member).user_id, "我先留一句待核原话。", False),
                (self.identity(owner).user_id, "核对经办人", False),
                (self.identity(owner).user_id, "归档回执", False),
            },
        )
