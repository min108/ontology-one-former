"""Blueprint §13.2. Compute an independently counted rule over a 50,000-row uploaded CSV."""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import platform
import subprocess
from pathlib import Path
from time import perf_counter

from backend import db
from scripts.check_security import Sandbox, Session

ROWS = 50_000
NUMBER = "CAP-D-CONTRACT"
AMOUNT = "CAP-D-AMOUNT"
OBJECT = "CAP-OT-CONTRACT"
RULE = "CAP-RU-AMOUNT"
LIMIT_SECONDS = 20


def upload_file() -> tuple[bytes, dict[str, int]]:
    target = io.StringIO(newline="")
    writer = csv.writer(target)
    writer.writerow(["合同编号", "实际金额"])
    totals = {"pass": 0, "violate": 0, "not_applicable": 0, "needs_review": 0}
    for number in range(1, ROWS + 1):
        amount = number * 13 % 401 if number % 37 else None
        totals["needs_review" if amount is None else "pass" if amount <= 200 else "violate"] += 1
        writer.writerow([f"合同-{number:05}", "" if amount is None else amount])
    return target.getvalue().encode("utf-8"), totals


def install_definitions(box: Sandbox, owner: Session) -> None:
    obj = {
        "identity": {"properties": ["number"]},
        "properties": [
            {"key": "number", "name": "合同编号", "datatype": "string", "data_id": NUMBER},
            {"key": "amount", "name": "实际金额", "datatype": "decimal", "data_id": AMOUNT},
        ],
    }
    rule = {
        "judgement": {
            "applies_to": {"object_type": OBJECT},
            "condition": {"oxl": "true"},
            "requirement": {"oxl": "amount <= 200"},
            "exceptions": [],
        }
    }
    for ident, kind, title, payload in [
        (NUMBER, "data", "合同编号", {"definition": "合同在登记原件上的唯一编号"}),
        (AMOUNT, "data", "实际金额", {"definition": "实际签收凭证上的人民币金额", "unit": "元"}),
        (OBJECT, "object_type", "已登记合同", obj),
        (RULE, "rule", "实际金额不超过二百元", rule),
    ]:
        box.sql(
            "INSERT INTO entities(id,kind,title,summary,domain,org_id,status,source_kind,"
            "payload,created_at,updated_at,version) VALUES(%s,%s,%s,'','采购',%s,'published','demo',%s,%s,%s,1)",
            (ident, kind, title, owner.workspace, json.dumps(payload, ensure_ascii=False), db.now(), db.now()),
            database=box.tenant_db(owner.workspace),
        )


def invoke(actor: Session, capability: str, inputs: dict) -> dict:
    return actor.ok("POST", "/v2/capabilities/" + capability + ":invoke", json=inputs).json()["data"]


def published_binding(actor: Session, reviewer: Session, content: bytes) -> tuple[str, str]:
    uploaded = actor.ok(
        "POST",
        "/datasets/upload",
        data={"org_id": actor.workspace},
        files={"file": ("签收合同原表.csv", content, "text/csv")},
    ).json()["entity"]["id"]
    base = "/datasets/" + uploaded
    profile = actor.ok("GET", base).json()
    if (
        profile["stats"]["rows"] != ROWS
        or hashlib.sha256(actor.ok("GET", base + "/source").content).digest() != hashlib.sha256(content).digest()
    ):
        raise AssertionError("All original CSV bytes and imported rows must be recoverable")
    sheet = profile["sheets"][0]["name"]
    actor.ok("PUT", base + "/sheets/" + sheet + "/grain", json={"grain": "每行一份签收合同", "confirmed": True})
    fields = {"合同编号": NUMBER, "实际金额": AMOUNT}
    actor.ok(
        "PUT",
        base + "/mappings",
        json={
            "mappings": [
                {
                    "column_name": m["column_name"],
                    "standard_id": fields[m["payload"].get("source_column") or m["column_name"]],
                    "status": "confirmed",
                    "transform": "identity",
                    "payload": {"reason": "已核对签收合同编号和人民币原值。"},
                }
                for m in profile["mappings"]
            ],
            "reason": "按同一份签收合同核对两项字段",
        },
    )
    reviewer.ok("POST", base + "/publish", json={"acknowledge_unconfirmed": False})
    draft = invoke(
        actor,
        "binding.save_draft",
        {"object_type": OBJECT, "source_kind": "dataset", "source_id": uploaded, "sheet_name": sheet},
    )

    def action(value: dict) -> dict:
        return {"binding_id": value["id"], "version": value["version"]}

    valid = invoke(actor, "binding.validate", action(draft))
    if not valid["validated"]["passed"]:
        raise AssertionError("Binding must pass its full published-source validation")
    submitted = invoke(actor, "binding.submit", {**action(valid), "reason": "从原件逐行校验合同编号和金额"})
    live = invoke(
        reviewer, "binding.decide", {**action(submitted), "decision": "publish", "reason": "另行核对原件和现行字段"}
    )
    if live["status"] != "published":
        raise AssertionError("Independent reviewer must publish the binding")
    return uploaded, live["id"]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8895)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    content, expected = upload_file()
    report = {
        "status": "preparing",
        "started_at": db.now(),
        "python": platform.python_version(),
        "platform": platform.platform(),
        "backend_sha256": {
            name: hashlib.sha256(
                (Path(__file__).resolve().parents[2] / "backend/kernel" / name).read_bytes()
            ).hexdigest()
            for name in ("objects.py", "instance_evaluation.py", "rules.py")
        },
        "base_commit": subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
        "roles": ["modeler", "reviewer", "viewer"],
        "rows": ROWS,
        "source_sha256": hashlib.sha256(content).hexdigest(),
        "rule": "amount <= 200",
        "expected": expected,
        "limit_seconds": LIMIT_SECONDS,
        "fixture": (
            "Published synthetic dictionary and rule. CSV upload, row confirmation, independent approval "
            "and evaluation use the application HTTP service."
        ),
    }
    try:
        with Sandbox(port=args.port, output=args.output) as box:
            admin = Session(box, box.admin_name, box.admin_password)
            admin.login()
            owner, reviewer, reader = [
                box.user(admin, "sub-01", role, "rule-capacity-" + role) for role in report["roles"]
            ]
            install_definitions(box, owner)
            source, binding = published_binding(owner, reviewer, content)
            report["source_id"], report["binding_id"] = source, binding
            results = []
            for _ in range(3):
                start = perf_counter()
                result = invoke(reader, "rule.evaluate", {"entity_id": RULE, "binding_id": binding, "limit": 2})
                elapsed = perf_counter() - start
                receipt = result["receipt"]
                if (
                    result["counts"] != expected
                    or result["evaluated_rows"] != ROWS
                    or receipt["scanned_rows"] != ROWS
                    or receipt["truncated"]
                    or len(result["items"]) != 2
                    or any(item["object_ref"]["row_ref"]["dataset_id"] != source for item in result["items"])
                ):
                    raise AssertionError("Expected signed read-only findings for all rows and the original source")
                results.append(
                    {
                        "seconds": round(elapsed, 3),
                        "counts": result["counts"],
                        "evaluated_rows": result["evaluated_rows"],
                        "receipt": receipt,
                        "returned_details": len(result["items"]),
                    }
                )
            report["runs"] = results
            report["status"] = "passed" if all(r["seconds"] <= LIMIT_SECONDS for r in results) else "failed"
    finally:
        report["finished_at"] = db.now()
        args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    return int(report["status"] != "passed")


if __name__ == "__main__":
    raise SystemExit(main())
