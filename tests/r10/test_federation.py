"""A newly provisioned institution and an independent group officer use the signed service."""

import os
import unittest

from fastapi.testclient import TestClient

from backend.api.v2.orgs import OrgManageInput
from backend.security import directory, store
from tests.r4b import test_release_actions as baseline


@unittest.skipUnless(os.getenv("RUN_JOBS_MYSQL_TESTS") == "1", "signed institutional databases")
class FederationWorkflow(unittest.TestCase):
    setUpClass = classmethod(baseline.ReleaseActionsHTTP.setUpClass.__func__)
    login = baseline.ReleaseActionsHTTP.login
    identity = baseline.ReleaseActionsHTTP.identity
    receipt = baseline.ReleaseActionsHTTP.receipt
    get = baseline.ReleaseActionsHTTP.get
    invoke = baseline.ReleaseActionsHTTP.invoke
    business = baseline.ReleaseActionsHTTP.business
    evidence = baseline.ReleaseActionsHTTP.evidence
    publish_asset = baseline.ReleaseActionsHTTP.publish_asset

    def test_core_interface_and_term_require_two_actors_and_keep_original_anchor(self) -> None:
        root_client = self.login("fixture.superadmin")
        root = self.identity(root_client)
        for name in ("owner", "review"):
            person = store.create_user(
                root,
                username="core." + name,
                display_name=name,
                tenant_id="hq",
                role="admin",
                password="SyntheticFixture9!",
                must_change_password=False,
            )
            self.invoke(root_client, "user.group_duty", {"user_id": person, "enabled": True, "reason": "核对集团标准"})
        owner, reviewer = self.login("core.owner"), self.login("core.review")

        def core(client: TestClient, action: str, **fields: object) -> dict:
            return self.invoke(
                client, "groupcore.manage", {"action": action, "reason": "独立核对集团业务标准", **fields}
            )

        seed = core(owner, "prepare")
        self.assertEqual((seed["interfaces"], seed["terms"]), (8, 40))
        self.assertEqual(seed, core(owner, "prepare"))
        for key in ("supplier", "agreement", "contract"):
            draft = core(owner, "draft", key=key)
            current = self.invoke(owner, "element.get", {"entity_id": draft["entity_id"]})
            self.assertEqual(current["entity"]["status"], "draft")
            self.assertTrue(current["entity"]["payload"]["source_refs"])
            self.assertEqual(current["entity"]["_meta"]["module_id"], "MOD-GROUP-CORE")
            self.publish_asset(owner, reviewer, current["entity"])
        release = core(owner, "submit_release")
        refused = owner.post(
            "/api/v2/capabilities/groupcore.manage:invoke",
            json={"action": "publish", "release_id": release["id"], "reason": "自我复核"},
        )
        self.assertEqual(refused.status_code, 403, refused.text)
        self.assertEqual(core(reviewer, "publish", release_id=release["id"])["elements"], 3)
        shared = self.invoke(owner, "federation.graph", {"q": "供应商"})["items"]
        self.assertEqual([v["group_key"] for v in shared], ["supplier"])
        self.cross_source_queries(root, reviewer)

    def cross_source_queries(self, root: store.Principal, officer: TestClient) -> None:
        import json
        from contextlib import closing

        from backend import db
        from backend.kernel import elements
        from backend.security.context import use_context

        tenant = directory.manage(
            root, OrgManageInput(action="create", name="工程合同核算机构", category="subsidiary", parent_id="hq")
        )
        self.names[tenant] = store.get_tenant(tenant)["db_name"]
        for n in ("first", "second"):
            store.create_user(
                root,
                username="compute." + n,
                tenant_id=tenant,
                role="admin",
                display_name=n,
                password="SyntheticFixture9!",
                must_change_password=False,
            )
        actor, other = self.login("compute.first"), self.login("compute.second")
        store.grant_access(root, self.identity(officer).user_id, tenant, "read_private", "核对汇总")
        proof = self.evidence(actor)
        standards = {}
        for k, n, unit in [("business_id", "合同业务编号", "个"), ("amount", "合同成交金额", "万元")]:
            d = self.invoke(
                actor,
                "element.create_draft",
                {
                    "kind": "data",
                    "title": n,
                    "summary": "按合同登记。",
                    "meta": {"element_key": k},
                    "payload": {
                        "definition": n + "是每份合同的签署记录。",
                        "unit": unit,
                        "grain": "每份合同",
                        "source_refs": [proof],
                    },
                },
            )["entity"]
            standards[k] = self.publish_asset(actor, other, d)["id"]
        d = self.invoke(
            actor,
            "element.create_draft",
            {
                "kind": "object_type",
                "title": "合同",
                "summary": "明确各方权利义务的书面约定。",
                "meta": {"element_key": "contract"},
                "payload": {
                    "schema": "object_type/1",
                    "definition": "明确各方权利义务的书面约定。",
                    "grain": "每份合同",
                    "identity": {"properties": ["business_id"]},
                    "properties": [
                        {
                            "key": "business_id",
                            "name": "编号",
                            "datatype": "string",
                            "data_id": standards["business_id"],
                        },
                        {
                            "key": "amount",
                            "name": "金额",
                            "datatype": "decimal",
                            "unit": "万元",
                            "data_id": standards["amount"],
                        },
                    ],
                    "source_refs": [proof],
                },
            },
        )["entity"]
        obj = self.publish_asset(actor, other, d)
        with use_context(self.identity(actor)), closing(db.connect()) as local, local:
            dataset = elements.create_draft(
                local,
                {
                    "kind": "dataset",
                    "title": "合同金额合成台账",
                    "payload": {"published_for_analysis": True, "mapping_version": 1},
                    "status": "published",
                },
            )["id"]
            local.execute(
                "INSERT INTO dataset_sheets VALUES(?,'合同',1,?)",
                (dataset, json.dumps({"columns": ["编号", "金额"], "grain_confirmed": True}, ensure_ascii=False)),
            )
            for k, n in [("business_id", "编号"), ("amount", "金额")]:
                v = local.execute("SELECT version FROM entities WHERE id=?", (standards[k],)).fetchone()[0]
                local.execute(
                    "INSERT INTO mappings(dataset_id,column_name,standard_id,transform,status,payload) "
                    "VALUES(?,?,?,'identity','confirmed',?)",
                    (dataset, n, standards[k], json.dumps({"confirmed_standard_version": v})),
                )
            for i, value in enumerate(["1.20", "2.30"], 1):
                local.execute(
                    "INSERT INTO dataset_rows VALUES(?,?,?,?)",
                    (
                        dataset,
                        i,
                        json.dumps(
                            {"编号": "编号" + str(i), "金额": value, "非共享备注": "受控测试原始行"}, ensure_ascii=False
                        ),
                        db.current_org_id(),
                    ),
                )
                local.execute("INSERT INTO dataset_row_sources VALUES(?,?,'合同',?)", (dataset, i, i + 1))
        ref = self.invoke(
            actor,
            "binding.save_draft",
            {
                "object_type": obj["id"],
                "source_kind": "dataset",
                "source_id": dataset,
                "sheet_name": "合同",
                "key_properties": ["business_id"],
            },
        )

        def binding_arg(v: dict) -> dict:
            return {"binding_id": v["id"], "version": v["version"]}

        check = self.invoke(actor, "binding.validate", binding_arg(ref))
        submitted = self.invoke(actor, "binding.submit", {**binding_arg(check), "reason": "核对原始台账"})
        self.invoke(
            other, "binding.decide", {**binding_arg(submitted), "decision": "publish", "reason": "对照金额单位"}
        )
        draft = self.business(actor, "release.create_draft", {"module_id": "MOD-DEFAULT"})
        self.business(actor, "release.submit", {"release_id": draft["id"]})
        rel = self.business(other, "release.publish", {"release_id": draft["id"]})
        batch = self.invoke(
            actor,
            "fedmodule.register",
            {"parts": [{"module_id": "MOD-DEFAULT", "release_id": rel["id"]}], "reason": "共享本机构口径"},
        )
        bid = batch["batch_id"]

        def action(client: TestClient, op: str, **detail: object) -> dict:
            fresh = self.invoke(actor, "alignment.suggest", {"batch_id": bid})
            return self.invoke(
                client,
                op,
                {"batch_id": bid, "revision": fresh["revision"], "reason": "核定每份合同与万元口径", **detail},
            )

        for c in batch["conflicts"]:
            action(actor, "conflict.propose", conflict_id=c["id"], resolution="map_local", unit_factor=10000)
        for a in batch["alignments"]:
            action(
                actor,
                "alignment.accept",
                alignment_id=a["id"],
                relation="exact" if a["group_element_key"] == "contract" else "none",
                difference="万元按一万元折算为一万元人民币对应的元数",
                unit_factor=10000,
                property_map={"amount": "amount"},
            )
        action(actor, "fedmodule.submit")
        action(officer, "onboarding.review", decision="publish")

        def query(mode: str, **fields: object) -> dict:
            return self.invoke(officer, "federation.query", {"group_key": "contract", "mode": mode, **fields})

        self.assertFalse(query("count")["items"])
        for share_level in (2, 3):
            for account in (actor, other):
                self.invoke(
                    account,
                    "sharing.set_level",
                    {"module_id": "MOD-DEFAULT", "level": share_level, "reason": "联合核对范围"},
                )
            self.assertEqual(query("sum", property="amount")["combined"], 35000)
            self.assertEqual(query("count")["combined"], 2)
        self.assertFalse(query("detail", fields=["amount"])["items"])
        self.invoke(
            officer,
            "sharing.register_purpose",
            {"fed_module_id": batch["modules"][0]["id"], "reason": "逐笔复核两项合同"},
        )
        details = query("detail", fields=["business_id"], limit=1)
        self.assertEqual(len(details["items"][0]["rows"]), 1)
        self.assertEqual(set(details["items"][0]["rows"][0]), {"business_id"})
        self.assertTrue(details["items"][0]["truncated"])
        self.assertNotIn("受控测试原始行", json.dumps(details, ensure_ascii=False))

    def test_release_application_review_revocation(self) -> None:
        root_client = self.login("fixture.superadmin")
        root = self.identity(root_client)
        tenant = directory.manage(
            root, OrgManageInput(action="create", name="档案服务机构", category="subsidiary", parent_id="hq")
        )
        self.names[tenant] = store.get_tenant(tenant)["db_name"]
        users = {}
        for name, org, role in [
            ("owner", tenant, "admin"),
            ("reviewer", tenant, "reviewer"),
            ("second", tenant, "admin"),
            ("officer", "hq", "admin"),
            ("reader", "hq", "analyst"),
        ]:
            users[name] = store.create_user(
                root,
                username="fed." + name,
                display_name=name,
                tenant_id=org,
                role=role,
                password="SyntheticFixture9!",
                must_change_password=False,
            )
        for name in ("officer", "reader"):
            store.grant_access(root, users[name], tenant, "read_private", "核对接入版本")
        self.invoke(
            root_client, "user.group_duty", {"user_id": users["officer"], "enabled": True, "reason": "轮值办理集团发布"}
        )
        owner, reviewer, second, officer, reader = [self.login("fed." + n) for n in users]
        original = self.evidence(owner)
        draft = self.invoke(
            owner,
            "element.create_draft",
            {
                "kind": "data",
                "title": "交接清册份数",
                "summary": "移交时按份登记。",
                "meta": {"element_key": "handover_count"},
                "payload": {
                    "definition": "每次交接的清册份数",
                    "unit": "份",
                    "grain": "每次交接",
                    "source_refs": [original],
                },
            },
        )["entity"]
        asset = self.publish_asset(owner, reviewer, draft)
        candidate = self.business(owner, "release.create_draft", {"module_id": "MOD-DEFAULT"})
        self.business(owner, "release.submit", {"release_id": candidate["id"]})
        release = self.business(reviewer, "release.publish", {"release_id": candidate["id"]})
        choices = self.invoke(owner, "fedmodule.workspace", {})
        self.assertEqual(len(choices["domains"]), 24)
        self.assertIn(release["id"], [v["current_release_id"] for v in choices["modules"]])
        pick = {"module_id": "MOD-DEFAULT", "release_id": release["id"], "level": 1}

        def rejected(client: TestClient, name: str, body: dict, status: int) -> None:
            response = client.post("/api/v2/capabilities/" + name + ":invoke", json=body)
            self.assertEqual(response.status_code, status, response.text)

        def graph(client: TestClient) -> dict:
            return self.invoke(client, "federation.graph", {"q": "交接清册份数"})

        rejected(
            owner, "fedmodule.register", {"parts": [{**pick, "module_id": "MOD-MISSING"}], "reason": "仅选择场景"}, 409
        )
        initial = self.receipt(
            owner.post("/api/v2/recipes", json={"recipe": "F", "parts": [pick], "reason": "共享清册定义"})
        )["data"]
        bid = initial["id"]
        detail = self.invoke(owner, "alignment.suggest", {"batch_id": bid})
        self.assertFalse(graph(reader)["items"])
        self.assertEqual(detail["modules"][0]["elements"], 1)
        pending = self.invoke(
            owner, "fedmodule.submit", {"batch_id": bid, "revision": detail["revision"], "reason": "已逐项核对"}
        )
        decision = {
            "batch_id": bid,
            "revision": pending["revision"],
            "decision": "publish",
            "reason": "独立核对冻结版本",
        }
        rejected(owner, "onboarding.review", decision, 403)
        self.assertEqual(self.invoke(officer, "onboarding.review", decision)["stage"], "published")
        self.assertEqual(self.get(owner, "/api/v2/recipes/" + bid)["data"]["status"], "published")
        self.assertEqual([v["entity_id"] for v in graph(reader)["items"]], [asset["id"]])
        reader.headers["X-Query-Scope"] = "self"
        self.assertFalse(graph(reader)["items"])
        reader.headers["X-Query-Scope"] = "org:missing," + tenant
        self.assertEqual(graph(reader)["effective_scope"], [tenant])
        self.assertEqual(self.business(reader, "semantic.search", {"q": "交接清册份数"})["scope"], [tenant])
        reader.headers["X-Query-Scope"] = "group"
        level = {"module_id": "MOD-DEFAULT", "level": 2, "reason": "允许授权总部汇总"}
        self.assertEqual(self.invoke(owner, "sharing.set_level", level)["status"], "pending")
        rejected(owner, "sharing.set_level", level, 403)
        self.assertEqual(self.invoke(second, "sharing.set_level", level)["level"], 2)
        wall = {"a_tenant": "hq", "b_tenant": tenant, "max_level": 0, "reason": "按机构收紧可见范围"}
        self.invoke(officer, "barrier.manage", wall)
        self.assertFalse(graph(reader)["items"])
        elsewhere = officer.get("/api/federation/search", params={"q": "交接清册份数"})
        self.assertFalse(self.receipt(elsewhere)["items"])
        self.invoke(officer, "barrier.manage", {**wall, "max_level": 1})
        self.assertEqual(graph(reader)["items"][0]["level"], 1)
        withdrawal = self.invoke(
            owner, "fedmodule.request_withdraw", {"module_id": "MOD-DEFAULT", "reason": "暂停共享，核对来源"}
        )
        self.assertFalse(graph(reader)["items"])
        self.assertFalse(graph(reader)["tombstones"])
        self.invoke(
            officer,
            "onboarding.review",
            {
                "batch_id": withdrawal["batch_id"],
                "revision": withdrawal["revision"],
                "decision": "publish",
                "reason": "独立确认撤回",
            },
        )
        ending = graph(reader)
        self.assertFalse(ending["items"])
        self.assertEqual(ending["tombstones"][0]["reason"], "暂停共享，核对来源")
        grants = store.list_grants(root)
        grant = next(g for g in grants if g["tenant_id"] == tenant and g["user_id"] == users["reader"])
        store.revoke_grant(root, grant["id"])
        self.assertNotIn(tenant, graph(reader)["effective_scope"])
        self.assertFalse(graph(reader)["tombstones"])
