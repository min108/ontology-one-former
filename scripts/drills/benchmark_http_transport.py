"""Compare the two Uvicorn worker protocols using one signed session and disposable MySQL."""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import math
import os
import signal
import socket
import statistics
import subprocess
import sys
import tempfile
import time
from collections import defaultdict
from collections.abc import Iterator
from contextlib import ExitStack, closing, contextmanager
from datetime import datetime
from pathlib import Path

import httpx
from uvicorn.protocols.http.auto import AutoHTTPProtocol

from backend.infra.http_protocol import HTTPProtocol
from tests.r2.test_build import BuildMySQL

ROOT = Path(__file__).resolve().parents[2]


def observe(transport: asyncio.Transport, variant: str) -> None:
    sock = transport.get_extra_info("socket")
    record = {
        "variant": variant,
        "worker": os.getpid(),
        "protocol": sock.proto,
        "tcp_nodelay": sock.getsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY),
    }
    with Path(os.environ["ONTOLOGY_PROBE_SOCKETS"]).open("a") as evidence:
        evidence.write(json.dumps(record) + "\n")


class ObservedDefault(AutoHTTPProtocol):
    def connection_made(self, transport: asyncio.Transport) -> None:
        super().connection_made(transport)
        observe(transport, "default")


class ObservedProduct(HTTPProtocol):
    def connection_made(self, transport: asyncio.Transport) -> None:
        super().connection_made(transport)
        observe(transport, "product")


@contextmanager
def server(variant: str, scratch: Path) -> Iterator[httpx.Client]:
    with closing(socket.socket()) as available:
        available.bind(("127.0.0.1", 0))
        port = available.getsockname()[1]
    url = f"http://127.0.0.1:{port}"
    protocol = "ObservedDefault" if variant == "default" else "ObservedProduct"
    command = [
        sys.executable,
        "-m",
        "uvicorn",
        "backend.main:app",
        "--host",
        "127.0.0.1",
        "--port",
        str(port),
        "--workers",
        "2",
        "--http",
        "scripts.drills.benchmark_http_transport:" + protocol,
        "--no-access-log",
    ]
    env = dict(os.environ, ONTOLOGY_WORKER_ENABLED="0", ONTOLOGY_PROBE_SOCKETS=str(scratch / "sockets.jsonl"))
    with (scratch / (variant + ".log")).open("w") as log:
        process = subprocess.Popen(
            command, cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT, start_new_session=True
        )
        try:
            with httpx.Client(base_url=url, timeout=30, trust_env=False) as client:
                deadline = time.monotonic() + 60
                while time.monotonic() < deadline and process.poll() is None:
                    try:
                        if client.get("/api/health").status_code == 200:
                            break
                    except httpx.RequestError:
                        pass
                    time.sleep(0.1)
                else:
                    raise RuntimeError(f"Worker startup failed; see {log.name}")
                yield client
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=20)
                except subprocess.TimeoutExpired:
                    os.killpg(process.pid, signal.SIGKILL)
                    process.wait()


def checked(response: httpx.Response) -> httpx.Response:
    response.raise_for_status()
    assert response.status_code == 200
    return response


def login(client: httpx.Client) -> None:
    credentials = {"username": "fixture.admin", "password": "SyntheticFixture9!"}
    result = checked(client.post("/api/auth/login", json=credentials)).json()
    client.headers.update({"X-CSRF-Token": result["csrf_token"], "X-Workspace-Id": result["workspace"]["tenant_id"]})


def summarize(values: list[float]) -> dict:
    return {
        "count": len(values),
        "p50_ms": round(statistics.median(values), 3),
        "p95_ms": round(sorted(values)[math.ceil(0.95 * len(values)) - 1], 3),
    }


def exercise(clients: dict[str, httpx.Client], rounds: int, evidence: Path) -> dict:
    from backend.security import store

    default, product = clients["default"], clients["product"]
    login(default)
    token = default.cookies.get("ontology_session")
    product.cookies.set("ontology_session", token)
    for header in ("X-CSRF-Token", "X-Workspace-Id"):
        product.headers[header] = default.headers[header]
    actor = store.authenticate_session(token, "transport-probe")[0]
    seed = checked(
        default.post("/api/entities", json={"id": "WIRE-ITEM", "kind": "data", "title": "收据核对种子"})
    ).json()
    paths = {
        "health": "/api/health",
        "list": "/api/entities?page_size=30&kind=data",
        "search": "/api/search?q=收据核对",
        "graph": "/api/graph?view=focus&node=" + seed["id"],
    }
    originals = {"file": ("采购材料正文。" * 2333).encode(), "streaming_file": ("采购原始附件。" * 15000).encode()}
    assert len(originals["file"]) < 64 * 1024 < len(originals["streaming_file"])
    for key, content in originals.items():
        result = checked(default.post("/api/materials/upload", files={"file": (key + ".txt", content, "text/plain")}))
        paths[key] = "/api/materials/" + result.json()["id"] + "/download"
    timings = {kind: defaultdict(list) for kind in (*paths, "write")}
    confirmed_writes, identical_reads = 0, 0
    for index in range(rounds + 4):
        for kind in timings:
            comparable = {}
            for name in ("default", "product") if index % 2 == 0 else ("product", "default"):
                client = clients[name]
                started = time.perf_counter()
                if kind == "write":
                    ident = f"WIRE-POST-{index}-{name}"
                    response = client.post("/api/entities", json={"id": ident, "kind": "data", "title": "新收入库"})
                else:
                    response = client.get(paths[kind])
                elapsed = (time.perf_counter() - started) * 1000
                checked(response)
                if index >= 4:
                    timings[kind][name].append(elapsed)
                if kind == "write":
                    body = response.json()
                    assert body["id"] == ident and body["org_id"] == actor.tenant_id
                    assert body == checked(client.get("/api/entities/" + ident)).json()
                    confirmed_writes += 1
                elif kind in originals:
                    assert response.content == originals[kind]
                    comparable[name] = (
                        response.content,
                        response.headers["content-type"],
                        response.headers["content-disposition"],
                    )
                else:
                    body = response.json()
                    if kind == "health":
                        assert datetime.fromisoformat(body.pop("time")).tzinfo
                    if kind in {"list", "search"}:
                        assert body["items"]
                    if kind == "search":
                        assert seed["id"] in {item["id"] for item in body["items"]}
                    if kind == "graph":
                        assert seed["id"] in {item["id"] for item in body["nodes"]}
                    comparable[name] = body
            if comparable:
                assert comparable["default"] == comparable["product"], kind
                identical_reads += int(kind != "health")
    # A separate signed session now revokes the measured cookie. Both workers must deny it.
    with httpx.Client(base_url=str(default.base_url), trust_env=False) as other:
        login(other)
        checked(other.delete("/api/auth/sessions/" + actor.session_id))
    denied = {}
    for name, client in clients.items():
        for kind in ("list", "file"):
            result = client.get(paths[kind], headers={"Cookie": "ontology_session=" + token})
            assert result.status_code == 401
            assert originals["file"] not in result.content
            denied[name + "/" + kind] = result.status_code
    events = [json.loads(line) for line in evidence.read_text().splitlines()]
    socket_options = {}
    for variant, expected in (("default", 0), ("product", 1)):
        flags = sorted({(entry["protocol"], entry["tcp_nodelay"]) for entry in events if entry["variant"] == variant})
        assert flags == [(0, expected)], (variant, flags)
        socket_options[variant] = {"protocol": flags[0][0], "tcp_nodelay": flags[0][1]}
    return {
        "source_commit": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
        "method": "Loopback HTTP, two independent two-worker Uvicorn services, same signed cookie and MySQL namespace, "
        "one in flight, alternated AB/BA per endpoint, first four pairs excluded",
        "measured_pairs_per_endpoint": rounds,
        "accepted_socket": socket_options,
        "endpoints": {
            kind: {name: summarize(values) for name, values in both.items()} for kind, both in timings.items()
        },
        "identical_read_pairs_including_warmup": identical_reads,
        "persisted_writes": confirmed_writes,
        "tested_originals": {
            key: {"bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()} for key, data in originals.items()
        },
        "revoked_http_status": denied,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--rounds", type=int, default=40)
    args = parser.parse_args()
    if args.rounds < 1 or os.environ.get("RUN_JOBS_MYSQL_TESTS") != "1":
        parser.error("A positive round count and opt-in disposable MySQL fixture are required.")
    BuildMySQL.setUpClass()
    try:
        with tempfile.TemporaryDirectory() as root, ExitStack() as stack:
            scratch = Path(root)
            clients = {name: stack.enter_context(server(name, scratch)) for name in ("default", "product")}
            metrics = exercise(clients, args.rounds, scratch / "sockets.jsonl")
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(json.dumps(metrics, ensure_ascii=False, indent=2) + "\n")
    finally:
        BuildMySQL.tearDownClass()


if __name__ == "__main__":
    main()
