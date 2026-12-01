"""Exercise the documented worker scale, stop and restart on a dedicated offline QA site."""

import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
from collections import defaultdict
from pathlib import Path


def observe(project: str, extras: int, *, stopped: bool = False) -> dict:
    output = subprocess.check_output(
        [
            "docker",
            "ps",
            "--filter",
            f"label=com.docker.compose.project={project}",
            "--format",
            '{{.ID}} {{.Label "com.docker.compose.service"}}',
        ],
        text=True,
    )
    groups = defaultdict(list)
    for line in output.splitlines():
        ident, service = line.split()
        groups[service].append(ident)
    expected = {"mysql": 1} if stopped else {"mysql": 1, "api": 1, "agent": 1, "worker": 1}
    if extras:
        expected["agent-worker"] = extras
    counts = {service: len(ids) for service, ids in groups.items()}
    if counts != expected:
        raise RuntimeError(f"Expected {expected}, observed {counts}")
    for ident in groups.get("agent-worker", []):
        process = subprocess.check_output(["docker", "inspect", "--format", "{{json .Config.Cmd}}", ident], text=True)
        if json.loads(process) != ["python", "scripts/run_worker.py", "--agent-only"]:
            raise RuntimeError("Unexpected assistant worker command")
        if subprocess.check_output(["docker", "exec", ident, "id", "-u"], text=True).strip() != "10001":
            raise RuntimeError("Unexpected assistant worker user")
        deadline = time.monotonic() + 90
        while (
            "Assistant worker ready"
            not in subprocess.check_output(
                ["docker", "logs", "--tail", "100", ident], text=True, stderr=subprocess.STDOUT
            ).splitlines()
        ):
            if time.monotonic() >= deadline:
                raise RuntimeError("Assistant worker did not finish startup")
            time.sleep(1)
    return counts


def replace_settings(path: Path, contents: bytes) -> None:
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as output:
        output.write(contents)
    os.replace(output.name, path)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--media", type=Path, required=True)
    parser.add_argument("--site", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    receipt = json.loads((args.site / "site.json").read_text())
    project = receipt["project"]
    command = [sys.executable, "-B", str(args.media / "deploy.py")]
    settings = args.site / ".env"
    baseline = settings.read_bytes()
    if any(line.strip().startswith(b"ONTOLOGY_AGENT_EXTRA_WORKERS=") for line in baseline.splitlines()):
        parser.error("This drill starts with the default worker count on a dedicated QA installation.")
    report = {"commit": receipt["commit"], "default": observe(project, 0)}
    scaled = baseline + b"\nONTOLOGY_AGENT_EXTRA_WORKERS=2\n"
    replace_settings(settings, scaled)
    try:
        subprocess.run([*command, "start", "--site", str(args.site)], check=True)
        report["scaled"] = observe(project, 2)
        subprocess.run([*command, "stop", "--site", str(args.site)], check=True)
        report["stopped"] = observe(project, 0, stopped=True)
    finally:
        if settings.read_bytes() != scaled:
            raise RuntimeError("Site settings changed during the drill")
        replace_settings(settings, baseline)
        subprocess.run([*command, "start", "--site", str(args.site)], check=True)
    report["restored"] = observe(project, 0)
    args.output.write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()
