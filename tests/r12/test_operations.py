import os
import unittest
from unittest.mock import patch
from uuid import uuid4

from backend import skill_execution
from backend.infra import operations
from backend.security import store
from tests.r4b import test_release_actions as fixture


@unittest.skipUnless(os.getenv("RUN_JOBS_MYSQL_TESTS") == "1", "operational probes require disposable MySQL")
class IntranetOperations(unittest.TestCase):
    setUpClass = classmethod(fixture.ReleaseActionsHTTP.setUpClass.__func__)
    login = fixture.ReleaseActionsHTTP.login

    def test_optional_execution_is_removed_from_tools_and_does_not_contact_runner(self) -> None:
        analyst = self.login("b1.analyst")
        for setting, enabled in (("on", True), ("off", False)):
            with (
                self.subTest(setting=setting),
                patch.dict(os.environ, {"ONTOLOGY_SKILL_SCRIPTS": setting, "ONTOLOGY_TABLE_ANALYSIS": setting}),
            ):
                response = analyst.get("/api/v2/agent/workspaces/analyst")
                self.assertEqual(response.status_code, 200, response.text)
                data = response.json()["data"]
                self.assertIs(data["table_analysis_enabled"], enabled)
                names = {tool["id"] for tool in data["tools"]}
                self.assertIn("analysis.open", names)
                self.assertIn("analysis.inspect", names)
                self.assertEqual("analysis.compute" in names, enabled)
                if not enabled:
                    with patch.object(skill_execution, "_exchange") as transport:
                        self.assertFalse(skill_execution.runner_status()["available"])
                        cases = [{"name": "样例"}]
                        self.assertEqual(skill_execution.execute_tests({}, "main.py", cases)["outcome"], "unavailable")
                        result = skill_execution.execute_readonly_skill({}, "main.py", {})
                        self.assertEqual(result["code"], "RUNNER_UNAVAILABLE")
                        transport.assert_not_called()

    def test_readiness_and_queue_are_bounded_to_an_authorized_institution(self) -> None:
        admin = self.login("r2.other")
        viewer = self.login("b1.viewer")
        with patch.dict(os.environ, {"ONTOLOGY_AGENT_SERVICE_URL": "http://agent:8766"}):
            operations.heartbeat()
            operations.heartbeat(agent_only=True)
            status = operations.readiness(force=True)
            self.assertTrue(status["ready"], status)
            self.assertEqual(admin.get("/api/ready").json(), {"ready": True})
            job = "ops-" + uuid4().hex
            with store.control_connection() as conn, conn.cursor() as cur:
                for tenant, suffix in (("sub-01", "local"), ("hq", "other")):
                    cur.execute(
                        "INSERT INTO ontology_task_queue(job_id,tenant_id,kind,entity_id,principal_json,args_json,"
                        "status,attempts,max_attempts,available_at,created_at,updated_at) "
                        "VALUES(%s,%s,'material_extract','fixture','{}',%s,'failed',1,3,"
                        "UTC_TIMESTAMP(),UTC_TIMESTAMP(),UTC_TIMESTAMP())",
                        (job + suffix, tenant, '["private-input"]'),
                    )
            api = "/api/v2/system/operations"
            result = admin.get(api, params={"status": "failed"})
            self.assertEqual(result.status_code, 200, result.text)
            matched = [i for i in result.json()["items"] if i["job_id"].startswith(job)]
            self.assertEqual([i["job_id"] for i in matched], [job + "local"])
            self.assertTrue(matched[0]["can_retry"])
            self.assertNotIn("private-input", result.text)
            self.assertEqual(viewer.get(api).status_code, 403)
            pulse = operations.state_directory() / "worker.heartbeat"
            pulse.write_text("0", encoding="ascii")
            self.assertFalse(operations.readiness(force=True)["checks"]["worker"])
            failed = admin.get("/api/ready")
            self.assertEqual((failed.status_code, failed.json()), (503, {"ready": False}))
            operations.heartbeat()
            self.assertTrue(operations.readiness(force=True)["ready"])
