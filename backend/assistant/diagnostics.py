"""Probe this deployment and institution without disclosing model configuration or secrets."""

import httpx
from fastapi import HTTPException

from backend import agent_proxy, skill_harness
from backend.assistant import crypto
from backend.core.errors import ApiError
from backend.security.context import Principal


def checks(person: Principal) -> list[dict]:
    rows = [
        {"id": "session", "label": "已登录当前机构", "ready": person.tenant_id == person.home_tenant_id},
        {"id": "capabilities", "label": "内容读取服务可用", "ready": True},
    ]
    try:
        crypto.key()
        key_ready = True
    except ApiError:
        key_ready = False
    rows.append({"id": "encryption", "label": "私有会话加密密钥", "ready": key_ready})
    try:
        cfg = skill_harness._configuration()
        configured = bool(cfg.get("api_key"))
        verified = cfg.get("verified") is True
    except (HTTPException, RuntimeError, OSError):
        configured = verified = False
    try:
        with httpx.Client(trust_env=False, timeout=1) as client:
            health = client.get(agent_proxy.endpoint() + "/internal/health")
            worker = health.status_code == 200 and health.json().get("durable_worker") is True
    except (ValueError, HTTPException, httpx.HTTPError):
        worker = False
    rows.extend(
        {"id": kind, "label": label, "ready": ready}
        for kind, label, ready in (
            ("model", "本机构模型配置", configured),
            ("verified", "模型连接已验证", verified),
            ("worker", "助手后台进程", worker),
        )
    )
    return rows
