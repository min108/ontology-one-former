"""Two authenticated people, a real durable worker and the original physical MySQL rows."""

import asyncio
import os
import unittest
from contextlib import closing

from fastapi.testclient import TestClient

from backend import db, jobs
from backend.assistant import crypto, store
from backend.core.errors import ApiError
from backend.security.context import use_context
from tests.r4b import test_release_actions as release


@unittest.skipUnless(os.getenv("RUN_JOBS_MYSQL_TESTS") == "1", "isolated MySQL")
class AssistantRuns(unittest.TestCase):
    setUpClass = classmethod(release.ReleaseActionsHTTP.setUpClass.__func__)
    login = release.ReleaseActionsHTTP.login
    identity = release.ReleaseActionsHTTP.identity
    receipt = release.ReleaseActionsHTTP.receipt
    rejected = release.ReleaseActionsHTTP.rejected

    def post(self, client: TestClient, path: str, payload: dict) -> dict:
        return self.receipt(client.post("/api/v2/agent/" + path, json=payload))["data"]

    def detail(self, client: TestClient, cid: str) -> dict:
        return self.receipt(client.get("/api/v2/agent/conversations/" + cid))["data"]

    def work(self) -> None:
        self.assertTrue(asyncio.run(jobs.run_one(agent_only=True)))

    def test_confirmation_is_frozen_encrypted_and_replayed_exactly_once(self) -> None:
        person = self.login("b1.modeler")
        other = self.login("b1.nonowner")
        cid = self.post(person, "conversations", {"assistant": "builder", "title": "办理交接"})["id"]
        payload = {
            "conversation_id": cid,
            "text": "保留的一段私有会话",
            "request": {
                "capability": "scenario.propose",
                "arguments": {"title": "确认后才出现的采购场景", "proposition": "核对已签收的合同"},
            },
            "client_token": "stable-request-012345",
        }
        run = self.post(person, "turns", payload)["id"]
        self.assertEqual(self.post(person, "turns", payload)["id"], run)
        self.rejected(
            person.post("/api/v2/agent/turns", json=payload | {"text": "同时更改输入"}), 409, "IDEMPOTENCY_CONFLICT"
        )
        self.work()
        state = self.detail(person, cid)["runs"][0]
        self.assertEqual(state["status"], "waiting_user", state)
        action = state["actions"][0]
        self.assertEqual(action["arguments"], payload["request"]["arguments"])
        owner = self.identity(person)
        with use_context(owner), closing(db.connect()) as conn:
            m = conn.execute("SELECT * FROM ag_messages WHERE run_id=? AND role='user'", (run,)).fetchone()
            self.assertNotIn(payload["text"].encode(), bytes(m["content_enc"]))
            with self.assertRaises(ApiError):
                crypto.unseal(owner.tenant_id, m["id"] + "!", "message", m["content_enc"])
            self.assertFalse(
                conn.execute("SELECT id FROM scn_scenarios WHERE title=?", (action["arguments"]["title"],)).fetchone()
            )
            events = store.replay(owner, run, 0)
            self.assertNotIn(action["arguments"]["title"], str(events))
            self.assertEqual(store.replay(owner, run, events["items"][-1]["seq"])["items"], [])
        response = other.get("/api/v2/agent/conversations/" + cid)
        self.rejected(response, 404)
        decision = {"conversation_id": cid, "action_id": action["id"], "choice": "confirm"}
        self.rejected(other.post("/api/v2/agent/decisions", json=decision), 404)
        self.rejected(person.post("/api/v2/agent/decisions", json=decision | {"arguments": {"title": "覆盖"}}), 422)
        self.post(person, "decisions", decision)
        self.work()
        done = self.detail(person, cid)["runs"][0]
        self.assertEqual((done["status"], done["actions"][0]["status"]), ("completed", "executed"), done)
        self.assertTrue(done["receipts"][0]["result_hash"])
        self.post(person, "decisions", decision)
        with use_context(owner), closing(db.connect()) as conn:
            self.assertEqual(
                conn.execute(
                    "SELECT count(*) FROM scn_scenarios WHERE title=?", (action["arguments"]["title"],)
                ).fetchone()[0],
                1,
            )
        self.assertEqual(self.detail(self.login("b1.modeler"), cid)["id"], cid)
        resume = person.get("/api/v2/agent/runs/" + run + "/events", headers={"Last-Event-ID": "1"})
        self.assertIn("event: progress", resume.text)
        self.assertNotIn("id: 1\n", resume.text)

    def test_reader_directory_and_private_turns(self) -> None:
        client = self.login("b1.viewer")
        person = self.identity(client)
        listing = self.receipt(client.get("/api/v2/agent/workspaces/analyst"))["data"]
        self.assertTrue(listing["tools"])
        private_actions = {
            "artifact.compose",
            "artifact.confirm_large_detail",
            "artifact.add_blocks",
            "artifact.update_block",
            "artifact.remove_block",
            "artifact.finalize",
            "artifact.share",
            "artifact.archive",
            "feedback.report_gap",
            "cq.create_from_answer",
        }
        self.assertEqual({t["id"] for t in listing["tools"] if t["level"] != "L0"}, private_actions)
        self.rejected(client.get("/api/v2/agent/workspaces/builder"), 403)
        cid = self.post(client, "conversations", {"assistant": "analyst"})["id"]
        base = {"conversation_id": cid, "text": "核对合同", "client_token": "read-only-check-001"}
        for cap in (
            "scenario.propose",
            "release.publish",
            "model.configure",
            "dataset.confirm_grain",
            "element.update_draft",
            "binding.decide",
            "review.decide",
            "source.read_text",
            "skill.delete",
            "agent.confirm_action",
            "user.create",
        ):
            with self.subTest(cap=cap):
                self.rejected(client.post("/api/v2/agent/turns", json=base | {"request": {"capability": cap}}), 403)
        task = self.post(
            client, "turns", base | {"request": {"capability": "semantic.search", "arguments": {"q": "合同"}}}
        )
        self.work()
        done = self.detail(client, cid)["runs"][0]
        self.assertEqual(done["status"], "completed", done)
        with use_context(person):
            events = store.replay(person, task["id"], 0)
            self.assertGreaterEqual(len(events["items"]), 4)
        self.post(client, "conversations/" + cid + "/archive", {})
        self.rejected(client.post("/api/v2/agent/turns", json=base | {"client_token": "archived-request-012"}), 409)

    def test_cancelled_queued_run_does_not_write(self) -> None:
        client = self.login("b1.modeler")
        cid = self.post(client, "conversations", {"assistant": "builder"})["id"]
        task = self.post(
            client,
            "turns",
            {
                "conversation_id": cid,
                "text": "停止",
                "client_token": "cancel-request-001",
                "request": {
                    "capability": "scenario.propose",
                    "arguments": {"title": "不执行的任务", "proposition": "检查采购"},
                },
            },
        )
        self.post(client, "cancel", {"conversation_id": cid, "run_id": task["id"]})
        self.work()
        self.assertEqual(self.detail(client, cid)["runs"][0]["status"], "cancelled")

    def test_attachment_only_becomes_an_original_after_its_owner_confirms(self) -> None:
        from backend.assistant import attachments
        from backend.infra.backup import portable_row
        from backend.system import TABLE_CLASSIFICATION

        who = self.login("b1.modeler")
        other = self.login("b1.nonowner")
        person = self.identity(who)
        cid = self.post(who, "conversations", {"assistant": "builder", "title": "私有附件登记"})["id"]
        raw = "这是一个仅用于助手验收的条款原文。".encode()
        filename = "交接制度.txt"
        response = who.post(
            "/api/v2/agent/conversations/" + cid + "/attachments", files={"file": (filename, raw, "text/plain")}
        )
        item = self.receipt(response)["data"]
        self.assertEqual(self.detail(who, cid)["attachments"][0]["status"], "private")
        self.rejected(
            other.post(
                "/api/v2/agent/conversations/" + cid + "/attachments", files={"file": (filename, raw, "text/plain")}
            ),
            404,
        )
        with use_context(person), closing(db.connect()) as conn:
            sealed = attachments.location(item["id"]).read_bytes()
            self.assertNotIn(raw, sealed)
            row = conn.execute("SELECT title,summary_enc FROM ag_conversations WHERE id=?", (cid,)).fetchone()
            self.assertNotIn("私有附件", row["title"])
            portable = portable_row("ag_conversations", dict(row))
            self.assertEqual(
                portable_row("ag_conversations", portable, restore=True)["summary_enc"], row["summary_enc"]
            )
            self.assertEqual(TABLE_CLASSIFICATION["ag_attachments"], "private_conversation")
        payload = {
            "conversation_id": cid,
            "text": "登记原件",
            "client_token": "attachment-012345",
            "request": {
                "capability": "attachment.promote",
                "arguments": {"conversation_id": cid, "attachment_id": item["id"]},
            },
        }
        run = self.post(who, "turns", payload)["id"]
        self.work()
        action = self.detail(who, cid)["runs"][0]["actions"][0]
        self.assertEqual(self.detail(who, cid)["attachments"][0]["material_id"], None)
        self.post(who, "decisions", {"conversation_id": cid, "action_id": action["id"], "choice": "confirm"})
        self.work()
        served = self.detail(who, cid)
        self.assertEqual(served["runs"][0]["status"], "completed", served["runs"][0])
        material = served["attachments"][0]["material_id"]
        self.assertTrue(material)
        with use_context(person), closing(db.connect()) as conn:
            self.assertEqual(
                conn.execute("SELECT kind FROM entities WHERE id=?", (material,)).fetchone()[0], "material"
            )
            trail = store.replay(person, run, 0)
            self.assertNotIn(raw.decode(), str(trail))
            self.assertNotIn(filename, str(trail))

    def test_private_routes_denials_and_frozen_decline(self) -> None:
        owner = self.login("b1.modeler")
        other = self.login("b1.nonowner")
        cid = self.post(owner, "conversations", {"assistant": "builder"})["id"]
        analyst = self.post(owner, "conversations", {"assistant": "analyst"})["id"]
        post = "/api/v2/agent/"
        body = {
            "conversation_id": cid,
            "text": "核对后决定",
            "client_token": "security-freeze-123",
            "request": {
                "capability": "scenario.propose",
                "arguments": {"title": "核对时取消的场景", "proposition": "核对到期规则"},
            },
        }
        self.rejected(other.post(post + "turns", json=body), 404)
        self.rejected(
            owner.post(
                post + "turns",
                json=body
                | {
                    "request": {
                        "capability": "object.requery",
                        "arguments": {"conversation_id": analyst, "receipt_id": "Q-private"},
                    }
                },
            ),
            404,
        )
        task = self.post(owner, "turns", body)
        self.work()
        a = self.detail(owner, cid)["runs"][0]["actions"][0]
        for method, path, payload in (
            ("get", "conversations/" + cid, None),
            ("get", "runs/" + task["id"] + "/events", None),
            ("post", "conversations/" + cid + "/archive", {}),
            ("post", "decisions", {"conversation_id": cid, "action_id": a["id"], "choice": "reject"}),
            ("post", "cancel", {"conversation_id": cid, "run_id": task["id"]}),
        ):
            with self.subTest(route=path):
                self.rejected(
                    other.request(method, post + path, **({"json": payload} if payload is not None else {})), 404
                )
        self.rejected(owner.post(post + "conversations/" + cid + "/archive", json={}), 409)
        self.rejected(owner.post(post + "turns", json=body | {"client_token": "a-second-active-request"}), 409)
        self.rejected(
            owner.post(
                post + "decisions", json={"conversation_id": analyst, "action_id": a["id"], "choice": "confirm"}
            ),
            404,
        )
        self.post(owner, "decisions", {"conversation_id": cid, "action_id": a["id"], "choice": "reject"})
        self.rejected(
            owner.post(post + "decisions", json={"conversation_id": cid, "action_id": a["id"], "choice": "confirm"}),
            409,
        )
        self.assertEqual(self.detail(owner, cid)["runs"][0]["status"], "cancelled")
        self.rejected(owner.get(post + "runs/" + task["id"] + "/events", headers={"Last-Event-ID": "invalid"}), 422)
        self.rejected(owner.get(post + "runs/" + task["id"] + "/events?after=-1", headers={"Last-Event-ID": "-1"}), 422)
        for bad in (
            {"tenant_id": "other"},
            {"confirmed_digest": "x"},
            {"principal": {"role": "admin"}},
            {"run_id": task["id"]},
        ):
            with self.subTest(field=next(iter(bad))):
                self.rejected(owner.post(post + "turns", json=body | bad), 422)

    def test_worker_resume_and_loss_of_source_grant(self) -> None:
        from unittest.mock import patch

        from backend.assistant import orchestrator

        who = self.login("b1.modeler")
        person = self.identity(who)
        cid = self.post(who, "conversations", {"assistant": "builder"})["id"]
        payload = {
            "conversation_id": cid,
            "text": "查询",
            "client_token": "crash-recover-agent-12",
            "request": {"capability": "semantic.search", "arguments": {"q": "合同"}},
        }
        task = self.post(who, "turns", payload)
        original = orchestrator.advance

        def crash(*args: object) -> bool:
            original(*args)
            raise RuntimeError("simulated process interruption after the step commit")

        with (
            use_context(person),
            patch.object(orchestrator, "advance", side_effect=crash),
            self.assertRaises(RuntimeError),
        ):
            asyncio.run(orchestrator.run(task["id"]))
        self.work()
        view = self.detail(who, cid)["runs"][0]
        self.assertEqual((view["status"], len(view["steps"]), len(view["receipts"])), ("completed", 1, 1))
        receipt = view["receipts"][0]
        fresh = self.receipt(
            who.post(
                "/api/v2/capabilities/object.requery:invoke", json={"conversation_id": cid, "receipt_id": receipt["id"]}
            )
        )["data"]
        self.assertFalse(fresh["changed"])
        for reason in ("PERMISSION_DENIED", "DATA_CHANGED"):
            with patch("backend.assistant.receipts.inspect", side_effect=ApiError(reason)):
                self.assertEqual(
                    self.detail(who, cid)["runs"][0]["receipts"], [{"id": receipt["id"], "status": "unavailable"}]
                )

    def test_builder_using_analyst_only_sees_published_and_loses_stale_receipts(self) -> None:
        client = self.login("b1.modeler")
        p = self.identity(client)
        stamp = db.now()
        with use_context(p), closing(db.connect()) as conn, conn:
            for status, title, id_ in (
                ("draft", "待定版", "R7-ONLY-DRAFT"),
                ("published", "执行版", "R7-ONLY-PUBLISHED"),
            ):
                conn.execute(
                    "INSERT INTO entities(id,kind,title,summary,domain,org_id,status,"
                    "source_kind,payload,created_at,updated_at,version) "
                    "VALUES(?,'rule',?,'检索机构文件','采购',?,?,'user','{}',?,?,1)",
                    (id_, "隔离演练条款" + title, p.tenant_id, status, stamp, stamp),
                )
        cid = self.post(client, "conversations", {"assistant": "analyst"})["id"]
        self.post(
            client,
            "turns",
            {
                "conversation_id": cid,
                "text": "核对有效条款",
                "client_token": "published-projection-01",
                "request": {"capability": "semantic.search", "arguments": {"q": "隔离演练条款"}},
            },
        )
        self.work()
        receipt = self.detail(client, cid)["runs"][0]["receipts"][0]
        self.assertIn("执行版", str(receipt))
        self.assertNotIn("待定版", str(receipt))
        with use_context(p), closing(db.connect()) as conn, conn:
            conn.execute("UPDATE entities SET status='archived',version=version+1 WHERE id='R7-ONLY-PUBLISHED'")
        self.assertEqual(
            self.detail(client, cid)["runs"][0]["receipts"], [{"id": receipt["id"], "status": "unavailable"}]
        )
        for cap in (
            "user.manage",
            "org.manage",
            "model.configure",
            "grant.manage",
            "backup.restore",
            "release.publish",
            "relation.decide",
            "element.archive",
            "review.decide",
            "binding.decide",
            "dataset.publish",
            "scenario.member_remove",
            "recipe.start",
            "source.upload",
        ):
            with self.subTest(private_cap=cap):
                self.rejected(
                    client.post(
                        "/api/v2/agent/turns",
                        json={
                            "conversation_id": cid,
                            "text": "请求不适用的操作",
                            "client_token": "role-bound-check-012345",
                            "request": {"capability": cap, "arguments": {}},
                        },
                    ),
                    403,
                )

    def test_different_rows_with_the_same_count_have_different_hashes(self) -> None:
        from backend.assistant.receipts import fingerprint

        base = {"total": 1, "items": [{"values": {"amount": 10}}], "receipt": {"id": "a", "matched_rows": 1}}
        self.assertEqual(fingerprint(base), fingerprint(base | {"receipt": {"id": "b", "matched_rows": 1}}))
        self.assertNotEqual(fingerprint(base), fingerprint(base | {"items": [{"values": {"amount": 11}}]}))

    def test_frozen_rule_receipt_still_requires_the_same_outcomes_rows_and_sources(self) -> None:
        from copy import deepcopy

        from backend.assistant.receipts import fingerprint, matches_fingerprint

        original = {
            "counts": {"pass": 1, "violate": 1, "not_applicable": 0, "needs_review": 0},
            "items": [{"outcome": "violate", "reason": "超期", "object_ref": "R-42"}],
            "receipt": {
                "operation": "rule.evaluate",
                "id": "old",
                "matched_rows": 2,
                "source_version": 3,
                "truncated": False,
            },
        }
        saved = fingerprint(original)
        result = original | {"evaluated_rows": 2, "receipt": original["receipt"] | {"id": "new", "evaluated_rows": 2}}
        intact = deepcopy(result)
        self.assertTrue(matches_fingerprint("rule.evaluate", result, saved))
        self.assertTrue(matches_fingerprint("rule.evaluate", result, fingerprint(result)))
        self.assertEqual(result, intact)
        self.assertFalse(matches_fingerprint("metric.evaluate", result, saved))
        for changed in (
            {"counts": original["counts"] | {"pass": 0, "violate": 2}},
            {"items": [original["items"][0] | {"object_ref": "R-43"}]},
            {"receipt": result["receipt"] | {"source_version": 4}},
            {"receipt": result["receipt"] | {"truncated": True}},
            {"receipt": result["receipt"] | {"evaluated_rows": 1}},
        ):
            with self.subTest(changed=changed):
                self.assertFalse(matches_fingerprint("rule.evaluate", result | changed, saved))
        # Removing the new fields must never make a partial run look like a complete old run.
        partial = original | {
            "counts": original["counts"] | {"pass": 0},
            "receipt": original["receipt"] | {"truncated": True},
        }
        live = partial | {"evaluated_rows": 1, "receipt": partial["receipt"] | {"evaluated_rows": 1}}
        self.assertFalse(matches_fingerprint("rule.evaluate", live, fingerprint(partial)))

    def test_lost_key_never_silently_replaces_existing_conversation_key(self) -> None:
        import tempfile
        from pathlib import Path
        from unittest.mock import patch

        with (
            tempfile.TemporaryDirectory() as folder,
            patch.dict(os.environ, {"ONTOLOGY_STORAGE_ROOT": folder + "/tenants", "ONTOLOGY_DATA_KEY_FILE": ""}),
        ):
            crypto.key()
            raw = crypto.seal("one", "M-1", "message", {"text": "私人记录"})
            with self.assertRaises(ApiError):
                crypto.unseal("two", "M-1", "message", raw)
            with self.assertRaises(ApiError):
                crypto.unseal("one", "M-1", "receipt", raw)
            key = Path(folder) / "local" / "data.key"
            key.unlink()
            with self.assertRaises(ApiError):
                crypto.unseal("one", "M-1", "message", raw)
            with self.assertRaises(ApiError):
                crypto.key()
            self.assertFalse(key.exists())
