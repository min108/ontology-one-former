"""Actually transfer only the allowlisted configuration, with an authenticated dry run and replay."""

import json
import os
import unittest

from fastapi import HTTPException
from pydantic import ValidationError

from backend import skill_harness
from backend.infra import deployment_config as transfer
from backend.infra.portable_settings import SiteConfig
from backend.security import store
from backend.security.context import use_context
from tests.r2 import test_build


@unittest.skipUnless(
    os.getenv("RUN_JOBS_MYSQL_TESTS") == "1", "configuration transfer needs isolated MySQL and storage"
)
class DeploymentConfig(unittest.TestCase):
    setUpClass = classmethod(test_build.BuildMySQL.setUpClass.__func__)
    tearDownClass = classmethod(test_build.BuildMySQL.tearDownClass.__func__)
    login = test_build.BuildMySQL.login

    def test_export_preview_stale_apply_and_repeat(self) -> None:
        admin = self.login("fixture.superadmin")
        raw = admin.cookies["ontology_session"]
        actor = transfer.authorized(raw)
        key = "local-test-credential-config"
        with use_context(actor):
            skill_harness._save_configuration(
                skill_harness.HarnessConfiguration(
                    base_url="https://endpoint.example.test/private", model="initial-fast", api_key=key
                )
            )
        before = transfer.snapshot(actor)
        exported = transfer.document(before)
        for marker in (
            key.encode(),
            b"endpoint.example.test",
            b"password_hash",
            b"demo-eqp",
            b"api_key",
            raw.encode(),
            b"fixture.superadmin",
        ):
            self.assertNotIn(marker, exported)
        data = json.loads(exported)
        data["organizations"]["dept-01"]["name"] = "综合采购部"
        data["settings"]["dept-01"]["ask_due_workdays"] = 6
        data["models"]["hq"] = {"model": "validated-fast", "deep_model": "validated-deep"}
        data["roles"]["fixture.builder"]["role"] = "reviewer"
        wanted = SiteConfig.model_validate(data)
        plan = transfer.synchronize(raw, wanted, transfer.SECTIONS)
        self.assertEqual(plan["blocked"], [])
        self.assertEqual({d["section"] for d in plan["changes"]}, {"organizations", "settings", "models", "roles"})
        self.assertEqual(transfer.snapshot(actor), before)
        with self.assertRaises(ValueError):
            transfer.synchronize(raw, wanted, transfer.SECTIONS, "0" * 64)
        result = transfer.synchronize(raw, wanted, transfer.SECTIONS, plan["preview_hash"])
        self.assertEqual((result["applied"], result["remaining"]), (4, 0))
        self.assertEqual(transfer.synchronize(raw, wanted, transfer.SECTIONS)["changes"], [])
        self.assertEqual(before.roles["fixture.builder"].institution, "dept-01")
        with use_context(actor):
            active = skill_harness._configuration()
            self.assertEqual(
                (active["model"], active["deep_model"], active["api_key"], active["base_url"]),
                ("validated-fast", "validated-deep", key, "https://endpoint.example.test/private"),
            )
        changed = transfer.snapshot(actor)
        self.assertEqual(changed.organizations["dept-01"].name, "综合采购部")
        self.assertEqual(changed.settings["dept-01"].ask_due_workdays, 6)
        self.assertEqual(changed.roles["fixture.builder"].role, "reviewer")
        self.assertNotIn(key.encode(), transfer.document(changed))
        with self.assertRaises(HTTPException):
            transfer.authorized(self.login("fixture.admin").cookies["ontology_session"])
        bad = data.copy()
        bad["models"] = {"hq": {"model": "a", "api_key": "never-transfer"}}
        with self.assertRaises(ValidationError):
            SiteConfig.model_validate(bad)
        wrong = json.loads(exported)
        wrong["roles"]["fixture.builder"]["grants"]["sub-01"] = "write"
        with self.assertRaises(ValidationError):
            SiteConfig.model_validate(wrong)
        other = json.loads(exported)
        other["roles"]["not.provisioned"] = other["roles"].pop("fixture.builder")
        incomplete = transfer.synchronize(raw, SiteConfig.model_validate(other), ["roles"])
        self.assertTrue(incomplete["blocked"])
        with self.assertRaises(ValueError):
            transfer.synchronize(raw, SiteConfig.model_validate(other), ["roles"], incomplete["preview_hash"])
        self.assertEqual(store.get_tenant("dept-01")["name"], "综合采购部")

    def test_new_org_domain_and_named_grants_use_actual_directory(self) -> None:
        owner = transfer.authorized(self.login("fixture.superadmin").cookies["ontology_session"])
        new_admin_id = store.create_user(
            owner,
            username="config.steward",
            display_name="配置治理管理员",
            tenant_id="hq",
            role="admin",
            password="SyntheticFixture9!",
            must_change_password=False,
        )
        store.create_user(
            owner,
            username="config.reader",
            display_name="集团查阅人员",
            tenant_id="hq",
            role="viewer",
            password="SyntheticFixture9!",
            must_change_password=False,
        )
        from backend.capabilities.context import CapabilityContext
        from backend.domains.federation import governance, model

        governance.duties(
            CapabilityContext(owner), model.Duty(user_id=new_admin_id, enabled=True, reason="配置复核分工")
        )
        raw = self.login("config.steward").cookies["ontology_session"]
        actor = transfer.authorized(raw)
        before = transfer.snapshot(actor)
        data = json.loads(transfer.document(before))
        tid = "org-12fe206a"
        data["organizations"][tid] = dict(
            data["organizations"]["sub-01"],
            name="配置迁移的机构",
            parent_id="hq",
            short_name="核对机构",
            org_code="QA12",
        )
        data["domains"]["supply_quality"] = {"name": "采购质量", "status": "active"}
        data["roles"]["config.reader"]["grants"][tid] = "read_published"
        wanted = SiteConfig.model_validate(data)
        refused = transfer.preview(wanted, before, transfer.SECTIONS, owner)
        self.assertTrue(refused["blocked"])
        plan = transfer.synchronize(raw, wanted, transfer.SECTIONS)
        self.assertEqual(plan["blocked"], [])
        try:
            completed = transfer.synchronize(raw, wanted, transfer.SECTIONS, plan["preview_hash"])
            self.assertEqual(completed["remaining"], 0)
            persisted = transfer.snapshot(actor)
            self.assertEqual(
                (persisted.organizations[tid].org_code, persisted.domains["supply_quality"].name), ("QA12", "采购质量")
            )
            self.assertEqual(persisted.roles["config.reader"].grants[tid], "read_published")
            del data["roles"]["config.reader"]["grants"][tid]
            updated = SiteConfig.model_validate(data)
            delta = transfer.synchronize(raw, updated, ["roles"])
            self.assertEqual(len(delta["changes"]), 1)
            transfer.synchronize(raw, updated, ["roles"], delta["preview_hash"])
            self.assertNotIn(tid, transfer.snapshot(actor).roles["config.reader"].grants)
        finally:
            created = store.get_tenant(tid)
            if created:
                self.names[tid] = created["db_name"]
