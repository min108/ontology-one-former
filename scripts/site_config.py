"""Shared command line for moving a deployment's named settings without credentials."""

import argparse
import getpass
import json
import os
import sys
from pathlib import Path

from fastapi import HTTPException
from pydantic import ValidationError

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend.infra import deployment_config as transfer
from backend.infra.portable_settings import SiteConfig
from backend.maintenance import runtime_guard
from backend.security import store
from backend.security.idp.oidc import local_login


def unique(pairs: list[tuple[str, object]]) -> dict:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("配置文件含重复字段。")
        result[key] = value
    return result


def main(importing: bool) -> int:
    parser = argparse.ArgumentParser(
        description="导入部署配置并预览差异" if importing else "导出不含密钥的正式部署配置"
    )
    parser.add_argument("file", type=Path)
    parser.add_argument("--username", default="group.admin")
    parser.add_argument("--password-stdin", action="store_true")
    if importing:
        parser.add_argument("--sections", nargs="+", choices=transfer.SECTIONS, default=transfer.SECTIONS)
        parser.add_argument("--apply", metavar="PREVIEW_SHA256", help="重新核对后应用指定预览")
    args = parser.parse_args()
    raw = None
    try:
        password = sys.stdin.readline(131).rstrip("\r\n") if args.password_stdin else getpass.getpass("总部管理员密码 ")
        if importing:
            limit = 16 * 1024 * 1024
            if str(args.file) == "-":
                content = sys.stdin.read(limit + 1).encode()
            else:
                with args.file.open("rb") as stream:
                    content = stream.read(limit + 1)
            if len(content) > limit:
                parser.error("配置文件超过 16 MiB。")
            desired = SiteConfig.model_validate(json.loads(content, object_pairs_hook=unique))
        raw = store.login(
            args.username, password, "127.0.0.1", "local-deployment-config", emergency_only=not local_login()
        )
        actor = transfer.authorized(raw)
        if importing:
            result = transfer.synchronize(raw, desired, args.sections, args.apply)
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return int(bool(result.get("blocked")))
        with runtime_guard(shared=True):
            packed = transfer.document(transfer.snapshot(actor))
        if str(args.file) == "-":
            sys.stdout.buffer.write(packed)
            return 0
        with os.fdopen(os.open(args.file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as output:
            output.write(packed)
        print("已导出正式机构的部署配置。")
        return 0
    except ValidationError as error:
        print(
            "配置字段无效。",
            ", ".join(".".join(map(str, issue["loc"])) for issue in error.errors(include_input=False)[:10]),
            file=sys.stderr,
        )
    except (ValueError, RuntimeError, OSError, HTTPException) as error:
        print(str(error), file=sys.stderr)
    finally:
        if raw:
            current = store.authenticate_session(raw, "deployment-config-end")
            if current:
                store.revoke_session(current[0], current[0].session_id)
    return 1
