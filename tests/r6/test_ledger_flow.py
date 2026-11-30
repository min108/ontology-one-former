"""A signed member imports an actual source file, confirms only governed columns and publishes."""

import json
import os
import unittest
from contextlib import closing

from backend import db
from backend.security.context import use_context
from tests.r4b import test_release_actions as fixture


@unittest.skipUnless(os.getenv("RUN_JOBS_MYSQL_TESTS") == "1", "signed ledger on disposable MySQL")
class LedgerFlow(unittest.TestCase):
    setUpClass = classmethod(fixture.ReleaseActionsHTTP.setUpClass.__func__)
    login = fixture.ReleaseActionsHTTP.login
    identity = fixture.ReleaseActionsHTTP.identity
    receipt = fixture.ReleaseActionsHTTP.receipt
    business = fixture.ReleaseActionsHTTP.business

    def test_actual_upload_original_rows_three_states_and_published_mapping(self) -> None:
        member = self.login("b1.modeler")
        ident = self.identity(member)
        stamp = db.now()
        with use_context(ident), closing(db.connect()) as conn, conn:
            for entity_id, kind, title, payload in (
                ("sub-01", "organization", "本地业务单位", {}),
                ("R6-AMT", "data", "合同金额", {"definition": "每份合同签订的人民币金额", "unit": "元"}),
            ):
                conn.execute(
                    "INSERT IGNORE INTO entities(id,kind,title,summary,domain,org_id,"
                    "status,source_kind,payload,created_at,updated_at,version) "
                    "VALUES(?,?,?,'','采购','sub-01','published','demo',?,?,?,1)",
                    (entity_id, kind, title, json.dumps(payload, ensure_ascii=False), stamp, stamp),
                )
        content = "合同金额,内部备注\r\n1200,原文甲\r\n3000,原文乙\r\n".encode("utf-8-sig")

        def upload() -> dict:
            return self.receipt(
                member.post(
                    "/api/v2/sources/upload",
                    data={"kind": "dataset", "token": "r6-ledger-fixture"},
                    files={"file": ("合同台账.csv", content, "text/csv")},
                )
            )["data"]

        book = upload()["id"]
        self.assertEqual(upload()["id"], book)

        def action(name: str, **fields: object) -> dict:
            return self.business(member, "dataset." + name, {"entity_id": book, **fields})["data"]

        profile = action("profile")
        self.assertEqual((profile["rows"], [c["state"] for c in profile["columns"]]), (2, ["pending", "pending"]))
        self.assertEqual(action("rows")["items"][1]["values"]["内部备注"], "原文乙")
        select = {c["name"]: c["column"] for c in profile["columns"]}

        def act() -> int:
            return action("profile")["version"]

        action("confirm_grain", version=act(), grain="一行一份采购合同")
        match = action("match_columns", version=act())
        self.assertFalse(match["used_model"])
        self.assertTrue(any(s["id"] == "R6-AMT" for p in match["columns"] for s in p["candidates"]))
        self.assertEqual(action("profile")["suggestions"], match["columns"])
        action(
            "confirm_column",
            version=act(),
            column=select["合同金额"],
            state="confirmed",
            standard_id="R6-AMT",
            reason="已核对单位为元且一行一份合同",
        )
        action(
            "confirm_column",
            version=act(),
            column=select["内部备注"],
            state="excluded",
            reason="仅保留原文，不参与合计",
        )
        fresh = action("profile")
        self.assertEqual(sorted(c["state"] for c in fresh["columns"]), ["confirmed", "excluded"])
        stale = member.post(
            "/api/v2/capabilities/dataset.publish:invoke",
            json={"entity_id": book, "version": profile["version"], "acknowledge_unconfirmed": True},
        )
        self.assertEqual(stale.status_code, 409, stale.text)
        action("publish", version=act(), acknowledge_unconfirmed=True)
        self.assertEqual(action("profile")["status"], "published")
        self.assertEqual(action("rows")["items"][0]["values"]["内部备注"], "原文甲")
        self.assertTrue(
            any(i["href"].endswith(book) for i in self.business(member, "workflow.next_actions", {})["data"]["items"])
        )

    def test_material_checkpoint_can_resume_and_a_proposal_can_reopen(self) -> None:
        import asyncio
        from unittest.mock import patch

        from backend.domains.build import run_recipe

        member = self.login("b1.modeler")
        outsider = self.login("b1.nonowner")
        paragraph = "每笔履约保证金到期后必须核对原合同及付款凭证。"
        upload = self.receipt(
            member.post(
                "/api/v2/sources/upload",
                data={"kind": "material", "token": "r6-material-file-checkpoint"},
                files={"file": ("保证金制度.txt", paragraph.encode(), "text/plain")},
            )
        )["data"]

        def act(name: str, **body: object) -> dict:
            return self.business(member, name, body)["data"]

        self.assertIn(paragraph, act("source.read_text", entity_id=upload["id"])["text"])
        run = act("recipe.start", material_id=upload["id"])["id"]
        denial = outsider.post("/api/v2/capabilities/recipe.cancel:invoke", json={"run_id": run})
        self.assertEqual(denial.status_code, 404)
        self.assertEqual(act("recipe.cancel", run_id=run)["status"], "cancelled")
        self.assertEqual(act("recipe.status", run_id=run)["status"], "cancelled")
        self.assertEqual(act("recipe.resume", run_id=run)["status"], "queued")
        with use_context(self.identity(member)), patch("backend.domains.build.model_available", return_value=False):
            asyncio.run(run_recipe(run))
        receipt = act("recipe.status", run_id=run)
        proposal = act("changeset.get", changeset_id=receipt["changeset_id"])
        self.assertTrue(proposal["items"])
        self.assertEqual(
            act("changeset.set_state", changeset_id=proposal["id"], token=proposal["control_token"], action="abandon")[
                "status"
            ],
            "abandoned",
        )
        closed = act("changeset.get", changeset_id=proposal["id"])
        self.assertEqual(len(closed["items"]), len(proposal["items"]))
        self.assertNotEqual(closed["control_token"], proposal["control_token"])
        self.assertEqual(
            act("changeset.set_state", changeset_id=proposal["id"], token=closed["control_token"], action="reopen")[
                "status"
            ],
            "open",
        )
