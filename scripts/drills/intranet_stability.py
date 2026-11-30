"""Exercise an installed intranet site with signed sessions and a bounded mixed business workload."""

import argparse
import concurrent.futures
import json
import math
import os
import sys
import threading
import time
from collections import defaultdict
from pathlib import Path

import httpx


def api_rss() -> int:
    total = 0
    for process in Path("/proc").glob("[0-9]*"):
        try:
            # This runs inside the API container's PID namespace. Exclude the probe itself.
            if int(process.name) == os.getpid():
                continue
            total += next(
                int(v.split()[1]) for v in (process / "status").read_text().splitlines() if v.startswith("VmRSS:")
            )
        except (OSError, StopIteration):
            continue
    return total


def main() -> None:
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--username", default="group.admin")
    cli.add_argument("--duration", type=int, default=3600)
    cli.add_argument("--interval", type=float, default=4)
    cli.add_argument("--output", type=Path, required=True)
    args = cli.parse_args()
    if args.duration < 1 or args.interval < 1:
        cli.error("测量时长与请求间隔须为正数。")
    password = sys.stdin.readline(131).rstrip("\r\n")
    began = time.monotonic()
    login = threading.Lock()

    def actor(tenant: str) -> tuple[dict[str, list[float]], dict[str, int]]:
        with httpx.Client(base_url="http://127.0.0.1:8765", timeout=60, trust_env=False) as client:

            def identity() -> None:
                client.headers.pop("X-CSRF-Token", None)
                client.headers.pop("X-Workspace-Id", None)
                session = client.get("/api/auth/session").raise_for_status().json()
                client.headers.update(
                    {"X-CSRF-Token": session["csrf_token"], "X-Workspace-Id": session["workspace"]["tenant_id"]}
                )

            with login:
                client.post(
                    "/api/auth/login", json={"username": args.username, "password": password}
                ).raise_for_status()
                identity()
                if tenant != "hq":
                    client.post("/api/v2/demo/enter", json={"tenant": tenant, "persona": "viewer"}).raise_for_status()
                    identity()
            samples = defaultdict(list)
            failures = defaultdict(int)
            tick = 0
            while time.monotonic() - began < args.duration:
                action = (
                    ("settings", "directory", "ready")[tick % 3]
                    if tenant == "hq"
                    else ("showcase", "directory", "reports")[tick % 3]
                )
                start = time.monotonic()
                try:
                    if action == "showcase":
                        value = (
                            client.post("/api/v2/capabilities/showcase.read:invoke", json={}).raise_for_status().json()
                        )
                        if not value["data"]["organizations"]:
                            raise ValueError("empty world")
                    elif action == "settings":
                        value = (
                            client.put(
                                "/api/v2/prefs/density", json={"value": "comfortable" if tick % 2 else "compact"}
                            )
                            .raise_for_status()
                            .json()
                        )
                        if "density" not in value["preferences"]:
                            raise ValueError("missing setting")
                    elif action == "directory":
                        client.get("/api/v2/elements?kind=rule&page_size=12").raise_for_status()
                    elif action == "reports":
                        client.get("/api/v2/artifacts").raise_for_status()
                    else:
                        client.get("/api/ready").raise_for_status()
                    samples[action].append(round((time.monotonic() - start) * 1000, 2))
                except (httpx.HTTPError, ValueError, KeyError) as exc:
                    failures[action + ":" + type(exc).__name__] += 1
                tick += 1
                time.sleep(
                    max(0, min(args.interval - (time.monotonic() - start), args.duration - (time.monotonic() - began)))
                )
            return samples, failures

    until = began + args.duration
    progress = args.output.with_suffix(".progress.json")
    memory = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        futures = [pool.submit(actor, t) for t in ("hq", "demo-hq", "demo-eqp", "demo-con")]
        while time.monotonic() < until:
            memory.append({"second": round(time.monotonic() - began), "api_process_rss_kib": api_rss()})
            progress.write_text(json.dumps({"samples": len(memory), "last": memory[-1]}) + "\n")
            for task in futures:
                if task.done() and task.exception():
                    raise RuntimeError("A signed session failed during setup") from task.exception()
            time.sleep(max(0, min(60, until - time.monotonic())))
        all_samples = defaultdict(list)
        all_failures = defaultdict(int)
        for f in futures:
            samples, errors = f.result()
            for k, v in samples.items():
                all_samples[k].extend(v)
            for k, n in errors.items():
                all_failures[k] += n
    result = {
        "elapsed_seconds": round(time.monotonic() - began),
        "sessions": 4,
        "interval_seconds": args.interval,
        "requests": {},
        "failures": dict(all_failures),
        "memory": memory,
    }
    for action, s in all_samples.items():
        s.sort()
        result["requests"][action] = {"count": len(s), "p95_ms": s[math.ceil(len(s) * 0.95) - 1], "max_ms": s[-1]}
    args.output.write_text(json.dumps(result, indent=2) + "\n")
    if all_failures:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
