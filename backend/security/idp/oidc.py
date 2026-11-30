"""OIDC authorization code, PKCE S256, one-use browser binding and pinned asymmetric ID token validation."""

import base64
import hashlib
import hmac
import ipaddress
import json
import os
import secrets
import time
from dataclasses import dataclass, field
from urllib.parse import urlencode, urlsplit

import httpx
import jwt
from fastapi import HTTPException

from backend.security import store

COOKIE = "ontology_idp_flow"
LIFETIME = 300
ALGORITHMS = {"RS256": "RSA", "PS256": "RSA", "ES256": "EC"}


def local_login() -> bool:
    return os.getenv("ONTOLOGY_LOCAL_LOGIN", "on").lower() not in {"off", "0", "false", "no"}


def loopback(host: str) -> bool:
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def https_url(value: str, *, query: bool = False) -> str:
    parsed = urlsplit(value)
    if (
        parsed.scheme != "https"
        or not parsed.hostname
        or parsed.username is not None
        or parsed.fragment
        or (parsed.query and not query)
    ):
        raise ValueError("OIDC endpoint configuration")
    return value


@dataclass(frozen=True)
class Config:
    issuer: str
    client_id: str
    redirect_uri: str
    secret: str = field(repr=False)


def configuration() -> Config:
    if os.getenv("ONTOLOGY_IDP_PROTOCOL", "none").strip().lower() != "oidc":
        raise HTTPException(503, "企业单点登录尚未启用。")
    try:
        issuer = https_url(os.environ["ONTOLOGY_OIDC_ISSUER"])
        client = os.environ["ONTOLOGY_OIDC_CLIENT_ID"].strip()
        redirect = https_url(os.environ["ONTOLOGY_OIDC_REDIRECT_URI"])
        if not client or urlsplit(redirect).path != "/api/auth/oidc/callback":
            raise ValueError("OIDC client registration")
        return Config(issuer, client, redirect, os.getenv("ONTOLOGY_OIDC_CLIENT_SECRET", ""))
    except (ValueError, KeyError):
        raise HTTPException(503, "企业单点登录配置不完整，请联系平台管理员。") from None


def descriptor() -> dict:
    try:
        configuration()
        enabled = True
    except HTTPException:
        enabled = False
    configured = bool(os.getenv("ONTOLOGY_OIDC_ISSUER"))
    return {
        "enabled": enabled,
        "configured": configured,
        "local_login": local_login(),
        "status": "configured" if enabled else "not_configured",
        "message": "使用企业统一身份登录。" if enabled else "企业单点登录尚未启用。",
    }


def digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def binding(browser: str, state: str, use: str) -> str:
    return b64(hmac.digest(browser.encode(), (use + ":" + state).encode(), "sha256"))


def config_hash(cfg: Config) -> str:
    return digest(json.dumps([cfg.issuer, cfg.client_id, cfg.redirect_uri]))


def fetch_json(method: str, url: str, **kwargs: object) -> dict:
    """Bound the size before parsing; provider errors never surface tokens or raw response bodies."""
    try:
        with (
            httpx.Client(timeout=8, follow_redirects=False, trust_env=False) as client,
            client.stream(method, https_url(url, query=True), **kwargs) as res,
        ):
            res.raise_for_status()
            data = bytearray()
            for chunk in res.iter_bytes():
                data.extend(chunk)
                if len(data) > 262144:
                    raise ValueError("response size")
        result = json.loads(data)
        if not isinstance(result, dict):
            raise ValueError("object required")
        return result
    except (httpx.HTTPError, ValueError, TypeError):
        raise HTTPException(502, "企业身份服务返回的资料无法核对。") from None


def discovery(cfg: Config) -> dict:
    value = fetch_json("GET", cfg.issuer.rstrip("/") + "/.well-known/openid-configuration")
    try:
        if value["issuer"] != cfg.issuer:
            raise ValueError("issuer")
        return {
            key: https_url(value[key], query=True) for key in ("authorization_endpoint", "token_endpoint", "jwks_uri")
        }
    except (KeyError, ValueError, TypeError):
        raise HTTPException(502, "企业身份提供方配置与登记不一致。") from None


def begin_login() -> tuple[str, str]:
    cfg = configuration()
    metadata = discovery(cfg)
    state, browser = secrets.token_urlsafe(32), secrets.token_urlsafe(48)
    with store.control_connection() as conn, conn.cursor() as cur:
        cur.execute("DELETE FROM sec_oidc_challenges WHERE expires_at<=UNIX_TIMESTAMP()")
        cur.execute(
            "INSERT INTO sec_oidc_challenges(state_hash,browser_hash,config_hash,expires_at) VALUES(%s,%s,%s,%s)",
            (digest(state), digest(browser), config_hash(cfg), int(time.time()) + LIFETIME),
        )
    args = {
        "client_id": cfg.client_id,
        "redirect_uri": cfg.redirect_uri,
        "response_type": "code",
        "scope": "openid profile",
        "state": state,
        "nonce": binding(browser, state, "nonce"),
        "code_challenge_method": "S256",
        "code_challenge": b64(hashlib.sha256(binding(browser, state, "verifier").encode()).digest()),
    }
    url = metadata["authorization_endpoint"]
    return url + ("&" if urlsplit(url).query else "?") + urlencode(args), browser


def verified_claims(cfg: Config, token: str, nonce: str, jwks: dict) -> dict:
    if not isinstance(token, str) or len(token) > 32768:
        raise ValueError("ID token")
    header = jwt.get_unverified_header(token)
    alg, kid = header.get("alg"), header.get("kid")
    if alg not in ALGORITHMS or not isinstance(kid, str) or not kid or header.get("crit"):
        raise ValueError("signature metadata")
    keys = [
        k
        for k in jwks["keys"]
        if k.get("kid") == kid
        and k.get("kty") == ALGORITHMS[alg]
        and k.get("alg", alg) == alg
        and k.get("use", "sig") == "sig"
        and "verify" in k.get("key_ops", ["verify"])
    ]
    if len(keys) != 1:
        raise ValueError("signing key")
    claims = jwt.decode(
        token,
        jwt.PyJWK.from_dict(keys[0], algorithm=alg).key,
        algorithms=[alg],
        issuer=cfg.issuer,
        audience=cfg.client_id,
        leeway=15,
        options={"require": ["iss", "sub", "aud", "exp", "iat", "nonce"]},
    )
    if not isinstance(claims["nonce"], str) or not secrets.compare_digest(claims["nonce"], nonce):
        raise ValueError("nonce")
    if ((isinstance(claims["aud"], list) and len(claims["aud"]) > 1) or "azp" in claims) and claims.get(
        "azp"
    ) != cfg.client_id:
        raise ValueError("authorized party")
    if not isinstance(claims["sub"], str) or not 1 <= len(claims["sub"]) <= 255:
        raise ValueError("subject")
    return claims


def complete_login(state: str, code: str, browser: str) -> tuple[Config, dict]:
    cfg = configuration()
    if not (20 <= len(state) <= 128 and 20 <= len(browser) <= 128 and 1 <= len(code) <= 4096):
        raise HTTPException(401, "企业登录请求已过期，请重新发起。")
    with store.control_connection() as conn, conn.cursor() as cur:
        cur.execute(
            "DELETE FROM sec_oidc_challenges WHERE state_hash=%s AND browser_hash=%s "
            "AND config_hash=%s AND expires_at>UNIX_TIMESTAMP()",
            (digest(state), digest(browser), config_hash(cfg)),
        )
        if cur.rowcount != 1:
            raise HTTPException(401, "企业登录请求已过期，请重新发起。")
    metadata = discovery(cfg)
    args = {
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": cfg.redirect_uri,
        "code_verifier": binding(browser, state, "verifier"),
        "client_id": cfg.client_id,
    }
    auth = (cfg.client_id, cfg.secret) if cfg.secret else None
    tokens = fetch_json("POST", metadata["token_endpoint"], data=args, auth=auth)
    jwks = fetch_json("GET", metadata["jwks_uri"])
    try:
        return cfg, verified_claims(cfg, tokens["id_token"], binding(browser, state, "nonce"), jwks)
    except (jwt.PyJWTError, TypeError, KeyError, ValueError, AttributeError):
        raise HTTPException(401, "企业身份凭据未通过核验，请重新登录。") from None
