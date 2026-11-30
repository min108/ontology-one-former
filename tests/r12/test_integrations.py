import os
import unittest

from fastapi.testclient import TestClient
from httpx import Response

from backend import mcp_worker
from backend.security import applications
from tests.r2 import test_build


@unittest.skipUnless(
    os.getenv("RUN_JOBS_MYSQL_TESTS") == "1", "delegated applications use the isolated control database"
)
class IntegrationLifecycle(unittest.TestCase):
    setUpClass = classmethod(test_build.BuildMySQL.setUpClass.__func__)
    tearDownClass = classmethod(test_build.BuildMySQL.tearDownClass.__func__)
    login = test_build.BuildMySQL.login

    def test_registered_action_one_time_keys_and_scoped_activity(self) -> None:
        admin, other, reader = (self.login(x) for x in ("fixture.superadmin", "r2.other", "fixture.builder"))
        route = "/api/v2/capabilities/integration.manage:invoke"
        options = admin.get("/api/integrations/applications/options").json()
        self.assertEqual({t["version"] for t in options["tools"]}, {"v1", "v2"})
        delegate = options["users"][0]["id"]
        tools = ["ontology_discover", next(t["name"] for t in options["tools"] if t["version"] == "v2")]

        def change(client: TestClient, action: str, settings: dict, ident: str = "") -> Response:
            return client.post(
                route,
                json={
                    "change": {"action": action, "settings": settings, **({"application_id": ident} if ident else {})}
                },
            )

        def data(r: Response) -> dict:
            self.assertEqual(r.status_code, 200, r.text)
            return r.json()["data"]

        body = {"name": "业务检索接入", "delegate_user_id": delegate, "tool_scopes": tools, "expires_days": 3}
        self.assertEqual(change(reader, "register", body).status_code, 403)
        response = change(admin, "register", body)
        self.assertIn("no-store", response.headers["cache-control"])
        issued = data(response)
        ident = issued["application"]["id"]
        secret = issued["credential"]["token"]
        identity = applications.authenticate_application(secret, "real-call-1")
        mcp_worker._audit(identity, "ontology_discover", "real-call-1", "started")
        mcp_worker._audit(identity, "ontology_discover", "real-call-1", "finished")

        def directory() -> dict:
            listing = admin.get("/api/integrations/applications")
            self.assertNotIn(secret, listing.text)
            return next(a for a in listing.json()["items"] if a["id"] == ident)

        app = directory()
        self.assertEqual(sorted(app["tool_scopes"]), sorted(tools))
        self.assertEqual((app["recent_calls"]["total"], app["recent_calls"]["failed"]), (1, 0))
        self.assertFalse(any(a["id"] == ident for a in other.get("/api/integrations/applications").json()["items"]))
        self.assertEqual(
            change(other, "rotate", {"expected_version": app["version"], "reason": "异机构试签"}, ident).status_code,
            404,
        )
        rotated = data(
            change(
                admin, "rotate", {"expected_version": app["version"], "expires_days": 7, "reason": "按期轮换"}, ident
            )
        )
        self.assertNotEqual(rotated["credential"]["token"], secret)
        app = directory()
        self.assertEqual(sum(k["usable"] for k in app["credentials"]), 1)
        self.assertEqual(change(admin, "revoke", {"expected_version": 1, "reason": "过期请求"}, ident).status_code, 409)
        data(change(admin, "revoke", {"expected_version": app["version"], "reason": "办理结束，撤销访问"}, ident))
        self.assertFalse(any(k["usable"] for k in directory()["credentials"]))
