"""Match every externally callable mutation to a reviewed responsibility and regression."""

from __future__ import annotations

import ast
import json
from collections import Counter
from collections.abc import Mapping
from functools import cache
from pathlib import Path

from fastapi import FastAPI
from fastapi.routing import iter_route_contexts

from backend.capabilities.registry import Capability

ROOT = Path(__file__).resolve().parents[2]
RECEIPT = Path(__file__).with_name("write_inventory.json")
SESSION_CALLBACKS = {"/api/auth/oidc/start", "/api/auth/oidc/callback"}
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


def entries(api: FastAPI, agent: FastAPI, capabilities: Mapping[str, Capability]) -> list[str]:
    from backend.capabilities.registry import READ_EFFECTS

    found = []
    for service, application in (("api", api), ("agent", agent)):
        for route in iter_route_contexts(application.routes):
            path = route.path or ""
            if not path.startswith(("/api/", "/internal/")):
                continue
            for method in sorted(route.methods or set()):
                if method in SAFE_METHODS and (method != "GET" or path not in SESSION_CALLBACKS):
                    continue
                function = route.endpoint
                found.append(f"{service} {method} {path} {function.__module__}.{function.__name__}")
    for key, capability in capabilities.items():
        if capability.effect not in READ_EFFECTS:
            function = capability.function
            found.append(f"capability {key} {capability.effect} {function.__module__}.{function.__name__}")
    return found


@cache
def assertions(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    return {
        f"{cls.name}::{test.name}"
        for cls in tree.body
        if isinstance(cls, ast.ClassDef)
        for test in cls.body
        if isinstance(test, (ast.FunctionDef, ast.AsyncFunctionDef))
        if test.name.startswith("test_")
        and any(
            isinstance(n, ast.Assert)
            or (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr.startswith("assert"))
            for n in ast.walk(test)
        )
    }


def check(found: list[str], groups: dict, root: Path = ROOT) -> list[str]:
    expected = []
    errors = []
    for name, group in groups.items():
        if not group["impact"].strip() or not group["entries"] or not group["regressions"]:
            errors.append(f"{name} 缺少职责说明、入口或守卫用例")
        for proof in group["regressions"]:
            relative, _, case = proof.partition("::")
            path = (root / relative).resolve()
            if (
                not path.is_relative_to((root / "tests").resolve())
                or not path.is_file()
                or case not in assertions(path)
            ):
                errors.append(f"{name} 守卫用例缺失 {proof}")
        expected.extend(group["entries"])
    for entry, count in (Counter(found) - Counter(expected)).items():
        errors.append(f"未登记的写入口 {entry} ({count})")
    for entry, count in (Counter(expected) - Counter(found)).items():
        errors.append(f"写入口或实现已变化 {entry} ({count})")
    for entry, count in Counter(expected).items():
        if count > 1:
            errors.append(f"清单重复登记 {entry}")
    return errors


def inventory_errors() -> list[str]:
    from backend.agent_service import app as agent
    from backend.api.v2.routes import registry
    from backend.main import app

    return check(entries(app, agent, registry.entries), json.loads(RECEIPT.read_text(encoding="utf-8")))
