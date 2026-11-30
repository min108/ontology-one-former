"""Authenticated, tenant- and record-bound encryption for private conversation data."""

import json
import os
import secrets
from contextlib import suppress
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from backend import platform_io
from backend.core.errors import ApiError


def key(*, initialize: bool = True) -> bytes:
    configured = os.getenv("ONTOLOGY_DATA_KEY_FILE", "").strip()
    storage = Path(os.getenv("ONTOLOGY_STORAGE_ROOT", str(Path(__file__).resolve().parents[2] / "data" / "tenants")))
    location = Path(configured) if configured else storage.parent / "local" / "data.key"
    marker = location.with_name(".assistant-key-initialized")
    try:
        if not configured and not location.exists():
            if os.getenv("ONTOLOGY_DEPLOYMENT_MODE") == "container":
                raise ApiError("PRECONDITION_FAILED", "容器需挂载本平台专用的加密密钥文件。")
            if not initialize or marker.exists():
                raise ApiError("PRECONDITION_FAILED", "会话密钥缺失，请恢复原安装保存的密钥。")
            platform_io.ensure_private_directory(location.parent)
            with suppress(FileExistsError):
                platform_io.atomic_write(location, secrets.token_bytes(32), overwrite=False)
        with platform_io.secure_open(location, "rb", require_private=True) as reader:
            value = reader.read(33)
        if len(value) != 32:
            raise ValueError("length")
        if not configured and initialize and not marker.exists():
            with suppress(FileExistsError):
                platform_io.atomic_write(marker, b"1", overwrite=False)
        return value
    except (OSError, ValueError) as error:
        raise ApiError("PRECONDITION_FAILED", "无法使用会话加密密钥，请管理员检查文件与权限。") from error


def aad(tenant: str, record: str, purpose: str) -> bytes:
    return json.dumps(["ontology.one.agent.v1", tenant, record, purpose], separators=(",", ":")).encode()


def seal(tenant: str, record: str, purpose: str, value: object) -> bytes:
    nonce = secrets.token_bytes(12)
    plain = json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode()
    return b"AG1" + nonce + AESGCM(key(initialize=False)).encrypt(nonce, plain, aad(tenant, record, purpose))


def unseal(tenant: str, record: str, purpose: str, raw: bytes) -> object:
    raw = bytes(raw)
    try:
        if not raw.startswith(b"AG1"):
            raise ValueError("version")
        return json.loads(AESGCM(key(initialize=False)).decrypt(raw[3:15], raw[15:], aad(tenant, record, purpose)))
    except (ValueError, InvalidTag, UnicodeError) as error:
        raise ApiError("PRECONDITION_FAILED", "这条私有记录未能解密，请核对原安装的密钥。") from error
