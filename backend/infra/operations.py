"""Deployment probes and bounded, institution-local task metadata for operations staff."""

import asyncio
import os
import secrets
import threading
import time
from contextlib import suppress
from pathlib import Path

import pymysql
from fastapi import HTTPException

from backend import platform_io, skill_harness
from backend.infra import migrations
from backend.security import store
from backend.security.context import Principal

_CACHE_SECONDS = 10
_lock = threading.Lock()
_cache: tuple[tuple, float, dict] | None = None
RETRY_FROM_QUEUE = {"material_extract", "experience_analysis", "special_refinement"}


def state_directory() -> Path:
    root = migrations.state_path().parent / ".ontology-operations"
    platform_io.ensure_private_directory(root)
    return root


def heartbeat(*, agent_only: bool = False) -> None:
    name = "assistant" if agent_only else "worker"
    platform_io.atomic_write(state_directory() / (name + ".heartbeat"), str(time.time()).encode("ascii"))


async def worker_heartbeat(stop: asyncio.Event | None, *, agent_only: bool) -> None:
    while stop is None or not stop.is_set():
        # The worker keeps its lease if storage fails. Readiness reports the stale heartbeat.
        with suppress(OSError):
            await asyncio.to_thread(heartbeat, agent_only=agent_only)
        await asyncio.sleep(12)


def _recent(name: str) -> bool:
    try:
        path = state_directory() / (name + ".heartbeat")
        platform_io.reject_reparse_points(path)
        return 0 <= time.time() - float(path.read_text("ascii")) <= 60
    except (OSError, ValueError):
        return False


def _storage() -> bool:
    path = state_directory() / ("probe-" + secrets.token_hex(12))
    try:
        platform_io.atomic_write(path, b"ok", overwrite=False)
        return path.read_bytes() == b"ok"
    finally:
        path.unlink(missing_ok=True)


def _queue() -> bool:
    with store.control_connection() as conn, conn.cursor() as cur:
        cur.execute("SELECT job_id FROM ontology_task_queue LIMIT 1")
        cur.fetchone()
    return True


def _database() -> bool:
    with store.control_connection() as conn, conn.cursor() as cur:
        cur.execute("SELECT 1 AS present")
        return cur.fetchone()["present"] == 1


def readiness(*, force: bool = False) -> dict:
    global _cache
    config = store._config()
    key = (
        config["database"],
        config["host"],
        config["port"],
        str(migrations.state_path()),
        bool(os.getenv("ONTOLOGY_AGENT_SERVICE_URL")),
    )
    with _lock:
        stamp = time.monotonic()
        if not force and _cache and _cache[0] == key and stamp - _cache[1] < _CACHE_SECONDS:
            return _cache[2]
        checks = {}
        probes = {
            "database": _database,
            "migration": lambda: migrations.validate_runtime() is None,
            "storage": _storage,
            "queue": _queue,
            "runtime": lambda: bool(skill_harness._runtime()),
            "worker": lambda: _recent("worker"),
        }
        if key[-1]:
            probes["assistant"] = lambda: _recent("assistant")
        for name, probe in probes.items():
            if name in {"migration", "queue"} and not checks["database"]:
                checks[name] = False
                continue
            try:
                checks[name] = bool(probe())
            except (OSError, RuntimeError, ValueError, HTTPException, pymysql.MySQLError):
                checks[name] = False
        result = {"ready": all(checks.values()), "checks": checks}
        _cache = (key, stamp, result)
        return result


def queue(principal: Principal, status: str, page: int) -> dict:
    actor = store.require_admin(principal)
    where = " WHERE tenant_id=%s"
    args = [actor.tenant_id]
    if status:
        where += " AND status=%s"
        args.append(status)
    with store.authorized_control_connection(actor) as conn, conn.cursor() as cur:
        cur.execute("SELECT COUNT(*) AS n FROM ontology_task_queue" + where, args)
        total = cur.fetchone()["n"]
        cur.execute(
            "SELECT job_id,kind,status,attempts,max_attempts,updated_at FROM ontology_task_queue"
            + where
            + " ORDER BY updated_at DESC,job_id LIMIT 25 OFFSET %s",
            [*args, (page - 1) * 25],
        )
        items = [
            {
                **row,
                "updated_at": row["updated_at"].isoformat() + "Z",
                "can_retry": row["kind"] in RETRY_FROM_QUEUE and row["status"] in {"failed", "cancelled"},
            }
            for row in cur.fetchall()
        ]
        cur.execute(
            "SELECT job_kind,next_due_at,last_status FROM job_schedule_state WHERE tenant_id=%s ORDER BY job_kind",
            (actor.tenant_id,),
        )
        schedules = cur.fetchall()
    return {**readiness(), "items": items, "page": page, "page_size": 25, "total": total, "schedules": schedules}
