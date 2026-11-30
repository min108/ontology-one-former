"""Deployment-owned switches for optional local execution services."""

import os

from backend.core.errors import ApiError


def skill_scripts_enabled() -> bool:
    return os.getenv("ONTOLOGY_SKILL_SCRIPTS", "on").strip().lower() in {"on", "1", "true"}


def scripts_disabled(manifest: dict) -> bool:
    return bool(manifest.get("entrypoint")) and not skill_scripts_enabled()


def analysis_enabled() -> bool:
    return os.getenv("ONTOLOGY_TABLE_ANALYSIS", "on").strip().lower() in {"on", "1", "true"}


def require_analysis() -> None:
    if not analysis_enabled():
        raise ApiError("SANDBOX_UNAVAILABLE", "站点已关闭表格计算。仍可查阅原表及已保存的成果。")
