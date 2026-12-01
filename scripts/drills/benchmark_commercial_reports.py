"""Collect final business reports from signed analyst accounts and the public synthetic comparison pack."""

import argparse
import hashlib
import random
import subprocess
from contextlib import ExitStack
from pathlib import Path

from backend import db, skill_harness
from backend.agent import effect, effect_scoring
from backend.agent.effect_live import World, asked, close_evaluation_chat
from backend.assistant.analysis import TABULAR
from backend.assistant.models import Plan


def collect(world: World, question: dict, output: Path, row: dict) -> None:
    actor = world.clients[question["org"]]
    receipt = world.site.fixture.receipt
    cid = receipt(actor.post("/api/v2/agent/conversations", json={"assistant": "analyst"}))["data"]["id"]
    try:
        details = {}
        run, error = world.site.worker_turn(actor, cid, asked(question), Plan(), "live", details)
        row.update(run_status=run["status"], model_calls=details.get("completed_model_calls", 0), error=error)
        if run["status"] != "completed" or not run.get("answer") or not row["model_calls"]:
            return
        answer = run["answer"]
        row["answer"] = answer
        visible = {
            r["id"]: r for r in run["receipts"] if r.get("status") != "unavailable" and r.get("capability") in TABULAR
        }
        order = [f.get("receipt_id") for f in answer["facts"]] + [s["receipt_id"] for s in answer["sources"]]
        chosen = next((visible[k] for k in order if k in visible), None)
        if not chosen:
            row["error"] = "NO_TABULAR_RECEIPT"
            return
        row["receipt"] = chosen

        def invoke(name: str, body: dict) -> dict:
            return receipt(actor.post(f"/api/v2/capabilities/{name}:invoke", json=body))["data"]

        check = invoke("object.requery", {"conversation_id": cid, "receipt_id": chosen["id"]})
        row["reproduced"] = check["changed"] is False
        if not row["reproduced"]:
            row["error"] = "SOURCE_CHANGED"
            return
        table = invoke("analysis.open", {"conversation_id": cid, "receipt_id": chosen["id"]})
        item = invoke(
            "artifact.compose",
            {
                "conversation_id": cid,
                "handle": table["handle"],
                "title": question["question"],
                "template": "check_report",
            },
        )
        invoke("artifact.finalize", {"artifact_id": item["id"], "expected_version": item["version"]})
        path = "/api/v2/artifacts/" + item["id"]
        dossier = receipt(actor.get(path))["data"]
        target = output / question["id"]
        target.mkdir()
        files = {}
        for fmt in ("docx", "xlsx", "md", "html"):
            response = actor.get(f"{path}/versions/{item['version']}/files/{fmt}")
            response.raise_for_status()
            name = "report." + fmt
            (target / name).write_bytes(response.content)
            files[name] = hashlib.sha256(response.content).hexdigest()
        row["document"] = {"id": item["id"], "version": item["version"], "status": dossier["status"], "files": files}
    finally:
        close_evaluation_chat(world, actor, cid)


def main(output: Path, seed: int) -> None:
    questions, _, _ = effect_scoring.checked_cases(effect.PACK)
    eligible = sorted((q for q in questions if q["usage"] in {"compute", "check"}), key=lambda q: q["id"])
    randomizer = random.Random(seed)
    trial = randomizer.sample(eligible, 10)
    model = skill_harness._configuration()
    if not model.get("api_key"):
        raise ValueError("A live model is required")
    output.mkdir(parents=True, exist_ok=False)
    index = {
        "source_commit": subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
        "model": model["model"],
        "runtime": "live",
        "seed": seed,
        "started": db.now(),
        "eligible": [q["id"] for q in eligible],
        "attempt_order": [q["id"] for q in trial],
        "selection": "Draw ten public check and compute questions, then draw five from all finalized documents.",
        "rows": [],
    }
    with ExitStack() as stack:
        world = World(stack, True)
        for q in trial:
            row = {k: q[k] for k in ("id", "org", "question", "usage")}
            index["rows"].append(row)
            try:
                collect(world, q, output, row)
            except Exception as error:
                # The private diagnostic retains only its class. No session or provider details enter the evidence.
                row["error"] = type(error).__name__
            effect.write_json(output / "index.json", index)
    candidates = sorted(r["id"] for r in index["rows"] if r.get("document"))
    index["sample"] = randomizer.sample(candidates, min(len(candidates), 5))
    index["finished"] = db.now()
    effect.write_json(output / "index.json", index)
    print(f"{len(candidates)} finalized documents, {len(index['sample'])} in the independent sample")
    if len(index["sample"]) < 5:
        raise SystemExit(1)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--seed", type=int, default=20261130)
    options = parser.parse_args()
    main(options.output, options.seed)
