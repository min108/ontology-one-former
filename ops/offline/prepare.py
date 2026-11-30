"""Online: build a versioned tool image and collect wheels, npm cache and source."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
from pathlib import Path

from bundle import SOURCE_ROOTS, make_manifest, snapshot_source, verify_manifest, verify_source_locks

ROOT = Path(__file__).resolve().parents[2]


def run(command: list[str]) -> str:
    return subprocess.check_output(command, text=True).strip()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "work/offline/r1")
    parser.add_argument(
        "--export-images", action="store_true", help="Include docker save archive for transfer to another host"
    )
    parser.add_argument(
        "--ca-bundle",
        type=Path,
        default=os.getenv("SSL_CERT_FILE"),
        help="Optional trusted corporate CA bundle for online downloads only",
    )
    parser.add_argument(
        "--reuse-dependencies",
        type=Path,
        help="Reuse a verified bundle only when dependency locks and tool Dockerfile are unchanged",
    )
    parser.add_argument(
        "--deployment", action="store_true", help="Build and export runnable service images and offline site commands"
    )
    args = parser.parse_args()
    source_changes = run(
        [
            "git",
            "-C",
            str(ROOT),
            "status",
            "--porcelain",
            "--untracked-files=all",
            "--",
            *SOURCE_ROOTS,
        ]
    )
    if source_changes:
        parser.error("Commit application/dependency changes before preparing evidence for an exact source SHA")
    output = args.output.resolve()
    if output.exists() and any(output.iterdir()):
        parser.error("Output must be empty; use a fresh directory to regenerate changed dependencies")
    output.mkdir(parents=True, exist_ok=True)
    if args.reuse_dependencies:
        previous = args.reuse_dependencies.resolve()
        previous_images = verify_manifest(previous)["images"]
        images = {key: previous_images[key] for key in ("runner", "mysql")}
        verify_source_locks(previous, ROOT)
    else:
        subprocess.run(
            [
                "docker",
                "build",
                "-f",
                str(ROOT / "ops/offline/Dockerfile"),
                "-t",
                "ontology-offline-tools:r1",
                str(ROOT / "ops/offline"),
            ],
            check=True,
        )
        subprocess.run(["docker", "pull", "mysql:8.4"], check=True)
        images = {
            name: run(["docker", "image", "inspect", "--format", "{{.Id}}", tag])
            for name, tag in {"runner": "ontology-offline-tools:r1", "mysql": "mysql:8.4"}.items()
        }
    snapshot_source(ROOT, output / "source.tar")
    (output / "source.json").write_text(
        json.dumps(
            {
                "commit": run(["git", "-C", str(ROOT), "rev-parse", "HEAD"]),
                "version": (ROOT / "VERSION").read_text().strip(),
            },
            indent=2,
        )
        + "\n"
    )
    preparation = (
        "mkdir /src; tar -xf /bundle/source.tar -C /src; "
        "python -m pip download --only-binary=:all: -r /src/requirements.txt -d /bundle/wheels; "
        "cd /src/frontend; npm ci --cache /bundle/npm-cache --no-audit --no-fund; "
        "rm -rf /bundle/npm-cache/_logs"
    )
    if args.reuse_dependencies:
        for name in ("wheels", "npm-cache"):
            shutil.copytree(previous / name, output / name)
    else:
        certificate = []
        if args.ca_bundle:
            certificate = [
                "-v",
                f"{args.ca_bundle.resolve()}:/online-ca.pem:ro",
                "-e",
                "PIP_CERT=/online-ca.pem",
                "-e",
                "NODE_EXTRA_CA_CERTS=/online-ca.pem",
            ]
        subprocess.run(
            [
                "docker",
                "run",
                "--rm",
                "-v",
                f"{output}:/bundle",
                *certificate,
                images["runner"],
                "bash",
                "-euc",
                preparation,
            ],
            check=True,
        )
    if args.deployment:
        # Use only the previously verified local tool image and locked dependencies.
        tag = "ontology-offline-tools:" + images["runner"].removeprefix("sha256:")[:16]
        subprocess.run(["docker", "tag", images["runner"], tag], check=True)
        source = json.loads((output / "source.json").read_text())
        app_tag = "ontology-one:" + source["version"] + "-" + source["commit"][:12]
        subprocess.run(
            [
                "docker",
                "build",
                "--network=none",
                "--pull=false",
                "--build-arg",
                "OFFLINE_TOOLS=" + tag,
                "--build-arg",
                "ONTOLOGY_REVISION=" + source["commit"],
                "-f",
                str(ROOT / "ops/offline/Runtime.Dockerfile"),
                "-t",
                app_tag,
                str(output),
            ],
            check=True,
        )
        images["app"] = run(["docker", "image", "inspect", "--format", "{{.Id}}", app_tag])
        for name in ("deploy.py", "bundle.py"):
            shutil.copyfile(ROOT / "ops/offline" / name, output / name)
        shutil.copyfile(ROOT / "docker-compose.yml", output / "docker-compose.yml")
        shutil.copyfile(ROOT / "docs/INTRANET.md", output / "INTRANET.md")
    (output / "images.json").write_text(json.dumps(images, indent=2) + "\n")
    if args.export_images or args.deployment:
        subprocess.run(["docker", "save", "-o", str(output / "images.tar"), *images.values()], check=True)
    make_manifest(output, images)
    print(f"Offline bundle prepared: {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
