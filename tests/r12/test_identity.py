"""An ordinary enterprise sign-in is issued only after real signature validation and live roster checks."""

import base64
import csv
import hashlib
import io
import json
import os
import time
import unittest
from contextlib import closing
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
from httpx import Response

from backend.security import store
from backend.security.idp import oidc
from tests.r4b import test_release_actions as fixture


@unittest.skipUnless(os.getenv("RUN_JOBS_MYSQL_TESTS") == "1", "signed enterprise identity requires disposable MySQL")
class EnterpriseIdentity(unittest.TestCase):
    setUpClass = classmethod(fixture.ReleaseActionsHTTP.setUpClass.__func__)
    login = fixture.ReleaseActionsHTTP.login

    def test_roster_preview_and_verified_sign_in(self) -> None:
        from backend.main import app

        admin = self.login("fixture.superadmin")
        endpoint = "/api/v2/capabilities/user.import:invoke"

        def content(state: str) -> dict:
            buf = io.StringIO()
            csv.writer(buf).writerows(
                [
                    ["工号", "姓名", "机构", "部门", "岗位", "在职状态"],
                    ["S0001", "许平", "sub-01", "采购部", "专员", state],
                ]
            )
            return {"format": "csv", "content": base64.b64encode(buf.getvalue().encode()).decode()}

        def apply(status: str, expected: str) -> dict:
            payload = content(status)
            first = admin.post(endpoint, json={"action": "preview", **payload})
            self.assertEqual(first.status_code, 200, first.text)
            preview = first.json()["data"]
            self.assertEqual(preview["items"][0]["action"], expected)
            rejected = admin.post(
                endpoint, json={"action": "apply", **payload, "confirm": True, "preview_hash": "outdated"}
            )
            self.assertEqual(rejected.status_code, 409, rejected.text)
            done = admin.post(
                endpoint, json={"action": "apply", **payload, "confirm": True, "preview_hash": preview["preview_hash"]}
            )
            self.assertEqual(done.status_code, 200, done.text)
            return done.json()["data"]

        apply("在职", "create")
        apply("在职", "unchanged")
        limited = self.login("fixture.builder").post(endpoint, json={"action": "preview", **content("在职")})
        self.assertEqual(limited.status_code, 403)
        signing = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        jwk = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(signing.public_key()))
        issuer = "https://identity.example.test/enterprise"
        redirect = "https://work.example.test/api/auth/oidc/callback"
        env = {
            "ONTOLOGY_IDP_PROTOCOL": "oidc",
            "ONTOLOGY_OIDC_CLIENT_ID": "portal",
            "ONTOLOGY_OIDC_ISSUER": issuer,
            "ONTOLOGY_OIDC_REDIRECT_URI": redirect,
        }
        authorization = {}
        overrides = {}

        def provider(method: str, url: str, **kwargs: object) -> dict:
            if url.endswith("openid-configuration"):
                return {
                    "issuer": issuer,
                    "authorization_endpoint": issuer + "/authorize",
                    "token_endpoint": issuer + "/token",
                    "jwks_uri": issuer + "/keys",
                }
            if url.endswith("/keys"):
                return {"keys": [{**jwk, "alg": "RS256", "kid": "fixture"}]}
            self.assertEqual((method, url), ("POST", issuer + "/token"))
            self.assertEqual(
                oidc.b64(hashlib.sha256(kwargs["data"]["code_verifier"].encode()).digest()),
                authorization["code_challenge"][0],
            )
            claims = {
                "iss": issuer,
                "sub": "staff-instance-123",
                "aud": "portal",
                "iat": int(time.time()),
                "exp": int(time.time()) + 90,
                "nonce": authorization["nonce"][0],
                "employee_number": "S0001",
                "name": "许平",
                "tenant_id": "sub-01",
                **overrides,
            }
            return {"id_token": jwt.encode(claims, signing, algorithm="RS256", headers={"kid": "fixture"})}

        with (
            patch.dict(os.environ, env),
            patch.object(oidc, "fetch_json", side_effect=provider),
            closing(TestClient(app, base_url="https://work.example.test", follow_redirects=False)) as browser,
        ):

            def start() -> dict:
                response = browser.get("/api/auth/oidc/start")
                self.assertEqual(response.status_code, 303, response.text)
                authorization.clear()
                authorization.update(parse_qs(urlsplit(response.headers["location"]).query))
                return {"code": "temporary-exchange", "state": authorization["state"][0]}

            self.assertTrue(browser.get("/api/auth/oidc/config").json()["enabled"])
            first = start()
            self.assertEqual(browser.get("/api/auth/oidc/callback", params=first).status_code, 303)
            self.assertEqual(browser.get("/api/auth/oidc/callback", params=first).status_code, 401)
            session = browser.get("/api/auth/session").json()
            self.assertEqual((session["workspace"]["tenant_id"], session["user"]["role"]), ("sub-01", "analyst"))
            for wrong in (
                {"aud": "other-portal"},
                {"iss": "https://another.example.test"},
                {"nonce": "another-request"},
                {"exp": int(time.time()) - 120},
                {"azp": "another-portal"},
            ):
                overrides.clear()
                overrides.update(wrong)
                self.assertEqual(browser.get("/api/auth/oidc/callback", params=start()).status_code, 401)
            overrides.clear()
            uid = session["user"]["id"]
            builder = self.login("b1.modeler")
            builder_id = builder.get("/api/auth/session").json()["user"]["id"]
            created = builder.post(
                "/api/v2/capabilities/element.create_draft:invoke",
                json={
                    "kind": "term",
                    "title": "供应商移交核对",
                    "summary": "记录归属接手人。",
                    "payload": {"schema": "term/1", "definition": "核对接手责任。"},
                },
            )
            self.assertEqual(created.status_code, 200, created.text)
            entity = created.json()["data"]["entity"]
            endpoint_handoff = "/api/v2/capabilities/user.handoff:invoke"

            def transfer(source: str, to: str) -> Response:
                return admin.post(
                    endpoint_handoff,
                    json={
                        "action": "transfer",
                        "user_id": source,
                        "successor_id": to,
                        "kind": "element",
                        "item_id": entity["id"],
                        "confirm": True,
                    },
                )

            assigned = transfer(builder_id, uid)
            self.assertEqual(assigned.status_code, 200, assigned.text)
            self.assertEqual(apply("离职", "disable")["items"][0]["pending"], 1)
            directory = admin.get("/api/v2/users").json()["items"]
            self.assertTrue(next(u for u in directory if u["id"] == uid)["handoff_pending"])
            pending = admin.post(endpoint_handoff, json={"action": "list", "user_id": uid})
            self.assertEqual(
                pending.json()["data"]["items"], [{"id": entity["id"], "kind": "element", "title": "供应商移交核对"}]
            )
            foreign = next(u for u in directory if u["home_tenant_id"] != "sub-01")
            self.assertEqual(transfer(uid, foreign["id"]).status_code, 422)
            self.assertEqual(builder.post(endpoint_handoff, json={"action": "list", "user_id": uid}).status_code, 403)
            moved = transfer(uid, builder_id)
            self.assertEqual(moved.status_code, 200, moved.text)
            self.assertEqual(moved.json()["data"]["items"], [])
            self.assertEqual(transfer(uid, builder_id).status_code, 409)
            self.assertFalse(
                next(u for u in admin.get("/api/v2/users").json()["items"] if u["id"] == uid)["handoff_pending"]
            )
            self.assertEqual(browser.get("/api/auth/session").status_code, 401)
            self.assertEqual(browser.get("/api/auth/oidc/callback", params=start()).status_code, 403)
            with store.control_connection() as conn, conn.cursor() as cur:
                cur.execute("SELECT employment FROM sec_user_identities WHERE employee_no=%s", ("S0001",))
                self.assertEqual(cur.fetchone()["employment"], "left")

    def test_closed_local_login_accepts_only_a_direct_named_emergency_account(self) -> None:
        from backend.main import app

        config = {"ONTOLOGY_LOCAL_LOGIN": "off", "ONTOLOGY_EMERGENCY_ADMIN": "fixture.superadmin"}
        with (
            patch.dict(os.environ, config),
            closing(TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 7890))) as client,
        ):

            def enter(name: str, headers: dict | None = None) -> Response:
                return client.post(
                    "/api/auth/login", json={"username": name, "password": "SyntheticFixture9!"}, headers=headers
                )

            self.assertEqual(enter("fixture.superadmin", {"forwarded": "for=192.0.2.4"}).status_code, 403)
            self.assertEqual(enter("fixture.superadmin", {"Host": "office.example.test"}).status_code, 403)
            self.assertEqual(enter("fixture.builder").status_code, 401)
            self.assertEqual(enter("fixture.superadmin").status_code, 200)
