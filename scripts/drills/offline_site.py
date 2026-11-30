"""Read the installed UI, bind real demo identities, verify the world, and download each report."""

import argparse
import getpass
import hashlib
import io
import json
import re
import sys
import zipfile

import httpx


def check(condition: bool, message: str) -> None:
    if not condition:
        raise RuntimeError(message)


def main() -> None:
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--username", default="group.admin")
    cli.add_argument("--password-stdin", action="store_true")
    cli.add_argument(
        "--existing-world", action="store_true", help="Verify a retained installation without loading any demo records"
    )
    cli.add_argument("--port", type=int, default=8765)
    args = cli.parse_args()
    password = sys.stdin.readline(131).rstrip("\r\n") if args.password_stdin else getpass.getpass("站点管理员密码 ")
    with httpx.Client(base_url=f"http://127.0.0.1:{args.port}", timeout=600, trust_env=False) as client:

        def post(path: str, body: dict) -> dict:
            response = client.post(path, json=body)
            response.raise_for_status()
            return response.json()

        def identity() -> dict:
            client.headers.pop("X-Workspace-Id", None)
            client.headers.pop("X-CSRF-Token", None)
            response = client.get("/api/auth/session")
            response.raise_for_status()
            session = response.json()
            client.headers.update(
                {"X-CSRF-Token": session["csrf_token"], "X-Workspace-Id": session["workspace"]["tenant_id"]}
            )
            return session

        def invoke(name: str, body: dict) -> dict:
            return post("/api/v2/capabilities/" + name + ":invoke", body)["data"]

        def enter(tenant: str) -> None:
            post("/api/v2/demo/enter", {"tenant": tenant, "persona": "viewer"})
            check(identity()["workspace"]["tenant_id"] == tenant, "演示会话机构不符")

        shell = client.get("/")
        shell.raise_for_status()
        bundle = re.search(r'<script type="module"[^>]*src="(/static/[^"]+\.js)"', shell.text)
        check(bool(bundle), "发行包缺少编译后的前端")
        client.get(bundle.group(1)).raise_for_status()
        check(client.get("/api/ready").json() == {"ready": True}, "服务尚未就绪")
        post("/api/auth/login", {"username": args.username, "password": password})
        check(identity()["workspace"]["tenant_id"] == "hq", "需要正式总部管理员")
        if not args.existing_world:
            for action in ("load", "connect_construction"):
                invoke("demo.manage_pack", {"tenant": "world", "action": action, "confirm": True})
        enter("demo-hq")
        tour = invoke("showcase.read", {})
        check((len(tour["organizations"]), len(tour["scenes"])) == (6, 7), "接入或场景数量不符")
        check(all(scene["steps"] == 5 and scene["acceptances"] > 0 for scene in tour["scenes"]), "场景验收不完整")
        counts = {
            key: {q["outcome"]: int(q["actual"]) for q in tour["questions"] if q["entity"] == key}
            for key in ("DEMO14-EQP-rule-approval", "DEMO14-CON-rule-refund")
        }
        for key, (violate, pending) in zip(counts, ((2, 6), (8, 3)), strict=True):
            check((counts[key]["violate"], counts[key]["needs_review"]) == (violate, pending), "必答问题核算不符")
        check((tour["concentration"], tour["financing_overlap"]) == (3, 6), "批准的集团统计不符")
        enter("demo-eqp")
        limited = invoke("showcase.read", {})
        check(
            limited["financing_overlap"] is None and [o["id"] for o in limited["organizations"]] == ["demo-eqp"],
            "子公司可见范围不符",
        )
        enter("demo-con")
        reports = client.get("/api/v2/artifacts").json()["data"]["items"]
        report = next(r for r in reports if r["title"] == "【演示】保证金核查报告")
        files = {}
        for ext in ("html", "docx", "xlsx", "md"):
            file = client.get(f"/api/v2/artifacts/{report['id']}/versions/{report['current_version']}/files/{ext}")
            file.raise_for_status()
            check(len(file.content) > 100, "格式文件为空")
            if ext in ("docx", "xlsx"):
                with zipfile.ZipFile(io.BytesIO(file.content)) as package:
                    check(
                        ("word/document.xml" if ext == "docx" else "xl/workbook.xml") in package.namelist(),
                        "办公文件格式不符",
                    )
            else:
                check("保证金" in file.content.decode("utf-8"), "正文不含业务标题")
            files[ext] = {"bytes": len(file.content), "sha256": hashlib.sha256(file.content).hexdigest()}
        post("/api/v2/demo/exit", {})
        check(identity()["workspace"]["tenant_id"] == "hq", "未返回正式工作区")
        print(
            json.dumps(
                {
                    "ready": True,
                    "source": "signed_http",
                    "scenes": 7,
                    "steps_per_scene": 5,
                    "counts": counts,
                    "group_statistics": [3, 6],
                    "files": files,
                },
                ensure_ascii=False,
                indent=2,
            )
        )


if __name__ == "__main__":
    main()
