"""Install and operate an offline Compose deployment with durable site-owned state."""

from __future__ import annotations

import argparse
import atexit
import fcntl
import getpass
import json
import os
import re
import secrets
import subprocess
import sys
import time
from pathlib import Path

sys.dont_write_bytecode = True  # The transferred release is a read-only, hash-checked artifact.
from bundle import verify_manifest  # noqa: E402

BUNDLE = Path(__file__).resolve().parent
SERVICES = ("agent", "worker", "agent-worker", "api")
KEY_INIT = """import os,secrets
p='/keys/agent.key'
fd=os.open(p,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
with os.fdopen(fd,'wb') as f:
    f.write(secrets.token_bytes(32))
    f.flush()
    os.fsync(f.fileno())
    os.fchown(f.fileno(),10001,10001)
"""


def private_write(path: Path, contents: str, *, replace: bool = False) -> None:
    temporary = path.with_name("." + path.name + "-" + secrets.token_hex(6))
    with os.fdopen(os.open(temporary, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "w") as stream:
        stream.write(contents)
        stream.flush()
        os.fsync(stream.fileno())
    try:
        if replace:
            os.replace(temporary, path)
        else:
            os.link(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def run(args: list[str], *, capture: bool = False, payload: str | None = None, env: dict | None = None) -> str:
    result = subprocess.run(
        args,
        check=True,
        text=True,
        input=payload,
        stdin=subprocess.DEVNULL if payload is None else None,
        stdout=subprocess.PIPE if capture else None,
        env=env,
    )
    return (result.stdout or "").strip()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "command",
        choices=(
            "install",
            "upgrade",
            "start",
            "stop",
            "status",
            "backup",
            "restore",
            "export-config",
            "import-config",
        ),
    )
    parser.add_argument("--site", type=Path, required=True)
    parser.add_argument("--project", default="ontology-one-v020")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument(
        "--isolated", action="store_true", help="Use an internal Docker network without an outbound route"
    )
    parser.add_argument("--username", default="group.admin")
    parser.add_argument("--password-stdin", action="store_true")
    parser.add_argument("--checkpoint")
    parser.add_argument("--config", type=Path, help="正式机构配置交换文件")
    parser.add_argument("--sections", nargs="+", choices=("organizations", "domains", "settings", "models", "roles"))
    parser.add_argument("--apply", metavar="PREVIEW_SHA256")
    args = parser.parse_args()
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,47}", args.project) or not 1 <= args.port <= 65535:
        parser.error("部署名称或端口无效。")
    site = args.site.expanduser().resolve()
    if site == BUNDLE or site.is_relative_to(BUNDLE) or any(c in str(site) for c in "\n\r'"):
        parser.error("请为持久部署指定发行包以外的独立目录。")
    password = None
    exchange = args.command in {"export-config", "import-config"}
    if exchange and (
        not args.config or args.config.resolve().is_relative_to(BUNDLE) or args.config.resolve().is_relative_to(site)
    ):
        parser.error("请指定站点及发行包以外的配置交换文件。")
    if args.command == "export-config" and args.config.exists():
        parser.error("配置输出文件已经存在。")
    if args.apply and (args.command != "import-config" or not re.fullmatch(r"[a-f0-9]{64}", args.apply)):
        parser.error("应用配置需要本次导入预览的完整摘要。")
    if args.command == "install" or exchange:
        password = sys.stdin.readline(131).rstrip("\r\n") if args.password_stdin else getpass.getpass("总部管理员密码 ")
        if args.command == "install" and (
            not 12 <= len(password) <= 128 or not re.search("[A-Za-z]", password) or not re.search("[0-9]", password)
        ):
            parser.error("密码需要 12 至 128 个字符、英文字母和数字。")
        if args.command == "install" and not args.password_stdin and password != getpass.getpass("再次输入密码 "):
            parser.error("两次密码不一致。")
    manifest = verify_manifest(BUNDLE)
    images = manifest["images"]
    source = json.loads((BUNDLE / "source.json").read_text())
    if "app" not in images or not re.fullmatch(r"[a-f0-9]{40}", source["commit"]):
        parser.error("需要含服务镜像的完整离线发行包。")
    receipt, settings, private = site / "site.json", site / ".env", site / ".private"
    site.mkdir(mode=0o700, exist_ok=True, parents=True)
    directory_fd = os.open(site, os.O_DIRECTORY | os.O_RDONLY)
    atexit.register(os.close, directory_fd)
    try:
        fcntl.flock(directory_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        parser.error("该站点另有维护操作正在进行。")
    if not receipt.exists():
        if args.command != "install" or any(site.iterdir()):
            parser.error("首次安装需要独立空目录。已有站点请使用其原目录。")
        volumes = run(
            ["docker", "volume", "ls", "-q", "--filter", "label=com.docker.compose.project=" + args.project],
            capture=True,
        )
        if volumes:
            parser.error("部署名称已有持久卷，请使用其原站点目录或指定独立名称。")
        state = {"project": args.project, "port": args.port, "isolated": args.isolated, "installed": False}
        private_write(receipt, json.dumps(state))
    state = json.loads(receipt.read_text())
    if args.command == "install" and state["installed"]:
        parser.error("已有部署，请使用 upgrade 或 start。")
    if args.command != "install" and not state["installed"]:
        parser.error("请继续已中断的 install。")
    if args.command == "restore" and not re.fullmatch(r"upgrade-[0-9A-Za-z.+_-]+", args.checkpoint or ""):
        parser.error("恢复需要指定本部署的备份目录名称。")
    target = state.get("checkpoints", {}).get(args.checkpoint)
    if args.command == "restore" and not target:
        parser.error("此站点没有登记该恢复点，请核对站点与备份编号。")
    pending = state.get("pending_upgrade")
    if pending and (
        args.command not in {"status", "stop", "restore", "upgrade"}
        or (args.command == "upgrade" and pending["target"] != source["commit"])
    ):
        parser.error("此前升级尚未完成。请用同一目标版本重试，或从登记的恢复点恢复。")
    if not settings.exists():
        if state["installed"]:
            parser.error("站点数据库配置缺失，请恢复原站点配置。")
        private_write(
            settings,
            "MYSQL_ROOT_PASSWORD="
            + secrets.token_urlsafe(36)
            + "\nMYSQL_PASSWORD="
            + secrets.token_urlsafe(36)
            + f"\nONTOLOGY_PORT={state['port']}\nONTOLOGY_TRUSTED_ORIGINS=http://127.0.0.1:{state['port']},http://localhost:{state['port']}\n"
            + "ONTOLOGY_DATA_KEY_PATH='"
            + str(private / "agent.key")
            + "'\n",
        )
    env = {k: v for k, v in os.environ.items() if not k.startswith(("ONTOLOGY_", "MYSQL_", "COMPOSE_"))}
    version = source["version"] + "-" + source["commit"][:12]
    app_tag = "ontology-one:" + version
    mysql_tag = "ontology-offline-mysql:" + images["mysql"].removeprefix("sha256:")[:16]
    env.update(ONTOLOGY_APP_VERSION=version)
    overlay = site / "offline-compose.json"
    overlay_body = {"services": {"mysql": {"image": mysql_tag}}}
    if state["isolated"]:
        overlay_body["networks"] = {"default": {"internal": True}}
    private_write(overlay, json.dumps(overlay_body), replace=True)
    compose = [
        "docker",
        "compose",
        "--project-name",
        state["project"],
        "--project-directory",
        str(site),
        "--env-file",
        str(settings),
        "-f",
        str(BUNDLE / "docker-compose.yml"),
        "-f",
        str(overlay),
    ]

    def dc(*arguments: str, capture: bool = False, payload: str | None = None) -> str:
        return run([*compose, *arguments], capture=capture, payload=payload, env=env)

    def services() -> None:
        dc("up", "-d", "--no-build", "--pull", "never", "--no-deps", *SERVICES)
        check = (
            "import urllib.request; print(urllib.request.urlopen('http://127.0.0.1:8765/api/ready',timeout=30).status)"
        )
        for _ in range(60):
            probe = subprocess.run(
                [*compose, "exec", "-T", "api", "python", "-c", check],
                env=env,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            if probe.returncode == 0:
                return
            time.sleep(2)
        raise SystemExit("应用未就绪，请通过 status 和系统运行页核对进程与数据库。")

    if args.command in {"stop", "status"}:
        dc("stop", *SERVICES) if args.command == "stop" else dc("ps", "-a")
        return
    if args.command in {"install", "upgrade", "start"}:
        if args.command == "start" and state.get("commit") != source["commit"]:
            parser.error("站点版本不同，请先运行 upgrade。")
        run(["docker", "load", "-i", str(BUNDLE / "images.tar")], capture=True)
        for name, tag in (("app", app_tag), ("mysql", mysql_tag)):
            run(["docker", "tag", images[name], tag])
    if (
        args.command in {"backup", "restore", "export-config", "import-config"}
        and state.get("commit") != source["commit"]
    ):
        parser.error("请使用与当前站点一致的发行包执行备份或恢复。")
    key = private / "agent.key"
    if not key.is_file():
        if state["installed"] or args.command != "install":
            parser.error("原部署的加密密钥缺失，请恢复原密钥。")
        private.mkdir(mode=0o700, exist_ok=True)
        run(
            [
                "docker",
                "run",
                "--rm",
                "--network=none",
                "--user",
                "0:0",
                "--mount",
                f"type=bind,source={private},target=/keys",
                app_tag,
                "python",
                "-c",
                KEY_INIT,
            ]
        )
    if args.command == "start":
        dc("up", "-d", "--no-build", "--pull", "never", "--wait", "mysql")
        services()
        return
    active = set(dc("ps", "--services", "--status", "running", capture=True).splitlines())
    job = ("run", "--rm", "--pull", "never", "--no-deps", "-T", "migrate")
    if exchange:
        if "mysql" not in active or (args.command == "import-config" and active.intersection(SERVICES)):
            parser.error("请保持数据库运行。导入前须用 stop 停止应用服务。")
        if args.command == "export-config":
            value = dc(
                *job,
                "python",
                "scripts/export_config.py",
                "-",
                "--username",
                args.username,
                "--password-stdin",
                payload=password + "\n",
                capture=True,
            )
            if json.loads(value).get("format") != "ontology-deployment/1":
                parser.error("配置导出的格式无效。")
            private_write(args.config, value + "\n")
            print("已导出正式部署配置。")
        else:
            with args.config.open("rb") as stream:
                content = stream.read(16 * 1024 * 1024 + 1)
            if len(content) > 16 * 1024 * 1024:
                parser.error("配置文件超过 16 MiB。")
            options = (["--sections", *args.sections] if args.sections else []) + (
                ["--apply", args.apply] if args.apply else []
            )
            dc(
                *job,
                "python",
                "scripts/import_config.py",
                "-",
                "--username",
                args.username,
                "--password-stdin",
                *options,
                payload=password + "\n" + content.decode("utf-8"),
            )
        return
    dc("stop", *SERVICES)
    dc("up", "-d", "--no-build", "--pull", "never", "--wait", "mysql")

    def checkpoint(*, installed_image: bool = False) -> str:
        previous = env["ONTOLOGY_APP_VERSION"]
        try:
            if installed_image:
                env["ONTOLOGY_APP_VERSION"] = state["version"] + "-" + state["commit"][:12]
            point = dc(*job, "python", "scripts/backup_deployment.py", capture=True).splitlines()[-1]
        finally:
            env["ONTOLOGY_APP_VERSION"] = previous
        if not re.fullmatch(r"upgrade-[0-9A-Za-z.+_-]+", point):
            parser.error("未读到已验证的备份编号。")
        state.setdefault("checkpoints", {})[point] = {"commit": state["commit"], "version": state["version"]}
        return point

    if args.command == "backup":
        try:
            point = checkpoint()
            private_write(receipt, json.dumps(state), replace=True)
            print(point)
        finally:
            running = [name for name in SERVICES if name in active]
            if running:
                dc("up", "-d", "--no-build", "--pull", "never", "--no-deps", *running)
        return
    if args.command == "restore":
        dc(*job, "python", "scripts/restore_upgrade_backup.py", "--maintenance", "/app/backups/" + args.checkpoint)
        state.pop("pending_upgrade", None)
        private_write(receipt, json.dumps({**state, **target}), replace=True)
        print("备份已经复核并恢复。请用该备份对应版本的离线包启动。")
        return
    if args.command == "upgrade" and state["commit"] != source["commit"] and not pending:
        point = checkpoint(installed_image=True)
        state["pending_upgrade"] = {"target": source["commit"], "checkpoint": point}
        private_write(receipt, json.dumps(state), replace=True)
        print("升级前恢复点 " + point, flush=True)
    dc(*job, "python", "ops/provision.py")
    if args.command == "install":
        dc(
            *job,
            "python",
            "scripts/bootstrap_admin.py",
            "--username",
            args.username,
            "--password-stdin",
            payload=password + "\n",
        )
    services()
    state.pop("pending_upgrade", None)
    private_write(
        receipt,
        json.dumps({**state, "installed": True, "commit": source["commit"], "version": source["version"]}),
        replace=True,
    )
    print(f"知元 {source['version']} 已就绪 http://127.0.0.1:{state['port']}")


if __name__ == "__main__":
    main()
