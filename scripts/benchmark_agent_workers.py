"""Observe 12 durable signed turns across three real worker processes and their live SSE streams."""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import math
import os
import signal
import subprocess
import sys
import time
from collections import Counter
from collections.abc import Iterator
from contextlib import ExitStack, contextmanager
from datetime import UTC, datetime
from pathlib import Path

import httpx
from check_agent_runtime import Model
from check_security import Sandbox, Session
from check_sources import environment


def stamp() -> str:
    return datetime.now(UTC).isoformat()


def seconds(later: str, earlier: str) -> float:
    return (datetime.fromisoformat(later) - datetime.fromisoformat(earlier)).total_seconds()


@contextmanager
def worker(box: Sandbox, number: int) -> Iterator[subprocess.Popen]:
    path = box.root / f"durable-worker-{number}.log"
    with path.open("w") as log:
        proc = subprocess.Popen(
            [sys.executable, "scripts/run_worker.py", "--agent-only"],
            cwd=box.root,
            env=box.env,
            start_new_session=True,
            stdout=log,
            stderr=subprocess.STDOUT,
        )
        try:
            until = time.monotonic() + 30
            while time.monotonic() < until:
                if proc.poll() is not None:
                    raise RuntimeError(f"Worker {number} exited during startup")
                if "Assistant worker ready" in path.read_text():
                    break
                time.sleep(0.05)
            else:
                raise RuntimeError(f"Worker {number} readiness timed out")
            yield proc
        finally:
            if proc.poll() is None:
                os.killpg(proc.pid, signal.SIGTERM)
                try:
                    proc.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    os.killpg(proc.pid, signal.SIGKILL)
                    proc.wait(timeout=5)


def children(pid: int) -> int:
    # The managed Linux /proc surface exposes PPIDs through stat even when
    # task/<pid>/children is unavailable. Count the actual isolated SDK workers.
    count = 0
    for proc in Path("/proc").iterdir():
        if not proc.name.isdigit():
            continue
        try:
            parent = int((proc / "stat").read_text().rsplit(")", 1)[1].split()[1])
            if parent == pid and b"skill_harness_worker.py" in (proc / "cmdline").read_bytes():
                count += 1
        except (FileNotFoundError, ProcessLookupError, PermissionError):
            continue
    return count


async def turn(box: Sandbox, actor: Session, cid: str, index: int) -> dict:
    async with httpx.AsyncClient(
        base_url=box.url,
        trust_env=False,
        cookies=actor.client.cookies,
        headers={"X-CSRF-Token": actor.csrf, "X-Workspace-Id": actor.workspace},
        timeout=90,
    ) as client:
        start = stamp()
        response = await client.post(
            "/api/v2/agent/turns",
            json={
                "conversation_id": cid,
                "text": "查找共同核对的原件入库目录。",
                "client_token": f"capacity-turn-{index:03}",
            },
        )
        response.raise_for_status()
        accepted = stamp()
        run = response.json()["data"]["id"]
        seen = []
        async with client.stream("GET", "/api/v2/agent/runs/" + run + "/events") as frames:
            frames.raise_for_status()
            async for line in frames.aiter_lines():
                if line.startswith("data: "):
                    event = json.loads(line.removeprefix("data: "))
                    seen.append((event["seq"], seconds(stamp(), event["created_at"])))
        final = await client.get("/api/v2/agent/conversations/" + cid)
        final.raise_for_status()
        detail = next(v for v in final.json()["data"]["runs"] if v["id"] == run)
        if not seen or [seq for seq, _ in seen] != list(range(1, seen[-1][0] + 1)):
            raise AssertionError("A signed client lost or duplicated an event")
        return {
            "run_id": run,
            "sent_at": start,
            "accepted_at": accepted,
            "status": detail["status"],
            "events": len(seen),
            "delivery_seconds": [round(t, 4) for _, t in seen],
            "steps": [s["capability_id"] for s in detail["steps"] if s["status"] == "completed"],
        }


async def measure(box: Sandbox, model: Model, workers: list, people: list, slots: int) -> dict:
    turns = [asyncio.create_task(turn(box, actor, cid, i)) for i, (actor, cid) in enumerate(people)]
    database = box.tenant_db("sub-01")
    peak, held, children_at_peak = 0, 0, []
    leases = {}
    try:
        until = time.monotonic() + 60
        while time.monotonic() < until:
            states = await asyncio.to_thread(
                box.sql, "SELECT status,COUNT(*) AS n FROM ag_runs GROUP BY status", (), database
            )
            counts = {r["status"]: r["n"] for r in states}
            peak = max(peak, counts.get("running", 0))
            held = model.events().get("held", 0)
            if counts.get("running") == 12 and held >= slots * len(workers):
                children_at_peak = [children(w.pid) for w in workers]
                leases = {
                    rec["job_id"]: rec["claimed"]
                    for rec in box.sql(
                        "SELECT job_id,DATE_FORMAT(updated_at,'%%Y-%%m-%%dT%%H:%%i:%%s.%%f+00:00') AS claimed "
                        "FROM ontology_task_queue WHERE kind='agent_run' AND status='running'",
                        database=box.control,
                    )
                }
                break
            if any(task.done() and task.exception() is not None for task in turns) or counts.get("failed"):
                break
            await asyncio.sleep(0.1)
    finally:
        model.update(mode="normal")
    results = await asyncio.gather(*turns)
    times = {r["id"]: r for r in box.sql("SELECT id,created_at,started_at FROM ag_runs", database=database)}
    for row in results:
        record = times[row["run_id"]]
        started = record["started_at"]
        row["http_ack_seconds"] = round(seconds(row["accepted_at"], row["sent_at"]), 4)
        row["submit_to_start_seconds"] = round(seconds(started, row["sent_at"]), 4) if started else None
        row["enqueue_to_start_seconds"] = round(seconds(started, record["created_at"]), 4) if started else None
        if started and row["run_id"] in leases:
            row["claim_to_start_seconds"] = round(seconds(started, leases[row["run_id"]]), 4)
    start = sorted(r["submit_to_start_seconds"] for r in results if r["submit_to_start_seconds"] is not None)
    events = sorted(t for r in results for t in r["delivery_seconds"])
    elapsed = {
        "start_p95_seconds": start[math.ceil(0.95 * len(start)) - 1] if start else None,
        "event_p95_seconds": events[math.ceil(0.95 * len(events)) - 1] if events else None,
        "start_max_seconds": max(start, default=None),
        "event_max_seconds": max(events, default=None),
    }
    completed = all(r["status"] == "completed" and r["steps"] == ["semantic.search"] for r in results)
    stable = peak == 12 and held == slots * len(workers) and children_at_peak == [slots] * len(workers) and completed
    timely = (
        len(start) == 12 and bool(events) and elapsed["start_max_seconds"] <= 1.5 and elapsed["event_max_seconds"] <= 1
    )
    return {
        "stable": bool(stable),
        "timely": timely,
        "running_peak": peak,
        "held_provider_requests": held,
        "sdk_children_per_worker_at_peak": children_at_peak,
        "statuses": dict(Counter(r["status"] for r in results)),
        "elapsed": elapsed,
        "turns": results,
        "total_provider_requests": model.events().get("requests", 0),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8893)
    parser.add_argument("--model-port", type=int, default=8884)
    parser.add_argument("--sdk-slots", type=int, choices=[2, 4], default=2)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if not Path("/proc/self/task").is_dir():
        parser.error("Linux process observation is required")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    report = {
        "status": "preparing",
        "started_at": stamp(),
        "base_commit": subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
        "source_sha256": {
            path: hashlib.sha256(Path(path).read_bytes()).hexdigest()
            for path in (
                "backend/agent_service.py",
                "backend/agent_tasks.py",
                "backend/assistant/runtime.py",
                "backend/jobs.py",
                "backend/skill_harness.py",
                "scripts/run_worker.py",
                "scripts/benchmark_agent_workers.py",
            )
        },
        "workers": 3,
        "turn_slots_per_worker": 4,
        "sdk_slots_per_worker": args.sdk_slots,
        "model": (
            "Local controlled Messages provider via the pinned SDK. The provider waits "
            "while the twelve accepted runs are observed."
        ),
        "identity": "12 distinct signed local modeler accounts and private conversations in one disposable tenant",
    }
    box = Sandbox(args.port, args.output)
    try:
        with (
            Model(box, args.model_port) as model,
            environment(
                ONTOLOGY_HARNESS_ALLOW_LOOPBACK_TEST="1",
                ONTOLOGY_HARNESS_MAX_CONCURRENT=str(args.sdk_slots),
                ONTOLOGY_WORKER_CONCURRENCY="4",
            ),
            box,
        ):
            superuser = Session(box, box.admin_name, box.admin_password)
            superuser.login()
            admin = box.user(superuser, "sub-01", "admin", "capacity-admin")
            admin.ok(
                "POST",
                "/skills/harness/config",
                json={"base_url": model.url, "api_key": model.key, "model": "deepseek-flash"},
            )
            admin.create("CAP-D-SEARCH", "原件入库目录")
            people = []
            for i in range(12):
                actor = box.user(superuser, "sub-01", "modeler", f"capacity-{i}")
                cid = actor.ok(
                    "POST", "/v2/agent/conversations", json={"assistant": "builder", "title": "原件目录核对"}
                ).json()["data"]["id"]
                people.append((actor, cid))
            model.update(
                mode="hold",
                hold_at=0,
                plan=[
                    {
                        "type": "text",
                        "text": json.dumps(
                            {
                                "reply": "查找已收件的原件目录。",
                                "steps": [{"capability": "semantic.search", "arguments": {"q": "原件入库目录"}}],
                            },
                            ensure_ascii=False,
                        ),
                    }
                ],
            )
            with ExitStack() as stack:
                workers = [stack.enter_context(worker(box, n)) for n in range(3)]
                report.update(asyncio.run(measure(box, model, workers, people, args.sdk_slots)))
                report["status"] = "passed" if report["stable"] and report["timely"] else "failed"
    except Exception as exc:
        report.update(status="failed", failure_type=type(exc).__name__)
        raise
    finally:
        report["finished_at"] = stamp()
        args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    return int(report["status"] != "passed")


if __name__ == "__main__":
    raise SystemExit(main())
