"""Take one invented scenario through five signed checkpoints on an isolated tenant."""

import argparse
import hashlib
import subprocess
from contextlib import ExitStack
from pathlib import Path

from backend import skill_harness
from backend.agent.effect import write_json
from backend.agent.evals import Site
from backend.agent.guide_fixture import BOUNDARIES, STEPS
from backend.assistant.models import Plan

ROOT = Path(__file__).resolve().parents[2]
PROPOSITION = "柜台交接双方要能从登记的一份回单追溯双方签收的原件。"
SOURCE = "柜台每收到一张双方签收的纸质交接回单，逐份登记；签收登记的单位为份。"
QUESTION = "柜台签收登记按什么原件逐份登记？"


def rehearse(site: Site, evidence: dict, output: Path) -> None:
    owner, reviewer = site.clients["owner"], site.clients["reviewer"]
    read = site.fixture.receipt
    scene = site.invoke("owner", "scenario.propose", {"title": "柜台交接签收", "proposition": PROPOSITION})[
        "scenario_id"
    ]
    evidence.update(scenario=scene, proposition=PROPOSITION, checkpoints=[])
    chat = read(
        owner.post("/api/v2/agent/conversations", json={"assistant": "builder", "context": {"scenario_id": scene}})
    )["data"]["id"]

    def dossier() -> dict:
        return site.invoke("owner", "scenario.get", {"scenario_id": scene})

    def act(operation: str, **arguments: object) -> dict:
        return site.invoke(
            "owner", "scenario." + operation, {"scenario_id": scene, "version": dossier()["state_version"], **arguments}
        )

    def checkpoint(step: int) -> None:
        assert dossier()["current_step"] == step
        details = {}
        run, error = site.worker_turn(
            owner,
            chat,
            "请通过当前场景向导查看这一步应核实哪个问题。只查看，不登记或推进。",
            Plan(),
            "live",
            details,
            scenario_id=scene,
        )
        evidence["checkpoints"].append(
            {
                "step": step,
                "run": run["id"],
                "status": run["status"],
                "capabilities": details.get("called"),
                "commercial_calls": details.get("completed_model_calls"),
                "origin": details.get("plan_origin"),
                "error": error,
            }
        )
        write_json(output, evidence)
        assert not error and run["status"] == "completed" and not run["actions"]
        assert details.get("completed_model_calls") and "scenario.guide" in details["called"]

    checkpoint(1)
    act("save", proposition=PROPOSITION, maintainer_user_id=site.owner.user_id, **BOUNDARIES)
    act("panorama_update", steps=STEPS)
    act("advance", next_step=2)
    checkpoint(2)
    act("problem_save", step_keys=["verify"], title="回单登记缺少统一的计数口径", priority=8)
    problem = dossier()["problems"][0]["id"]
    act("advance", next_step=3)
    checkpoint(3)
    usage = {
        "problem_ids": [problem],
        "question": QUESTION,
        "usage_type": "basis",
        "acceptance": "指出双方签收的纸质交接回单并能打开原件。",
        "human_decisions": "签名不清时由双方复核，不推定已经签收。",
    }
    act("usage_save", **usage)
    act("advance", next_step=4, confirm=True)
    checkpoint(4)
    original = site.fixture.evidence(owner, SOURCE)
    draft = site.invoke(
        "owner",
        "element.create_draft",
        {
            "scenario": {"scenario_id": scene, "version": dossier()["state_version"]},
            "kind": "data",
            "title": "柜台签收登记",
            "payload": {"definition": SOURCE, "unit": "份", "grain": "每张双方签收的回单", "source_refs": [original]},
        },
    )["entity"]
    asset = site.fixture.publish_asset(owner, reviewer, draft)
    module = dossier()["module_id"]
    asset = site.invoke("owner", "element.get", {"entity_id": asset["id"]})["entity"]
    assert asset["_meta"]["module_id"] == module
    item = dossier()["usages"][0]["id"]
    act(
        "requirement_update",
        usage_ids=[item],
        kind="data",
        title=asset["title"],
        status="reuse",
        entity_id=asset["id"],
        core=True,
    )
    spec = site.invoke(
        "owner",
        "cq.save",
        {
            "module_id": dossier()["module_id"],
            "entity_id": asset["id"],
            "question": QUESTION,
            "definition_includes": "双方签收的纸质交接回单",
            "expected": "1",
            "as_of": "2026-11-01",
            "blocking": True,
        },
    )
    act("usage_save", usage_id=item, cq_id=spec["id"], evidence_ids=[asset["id"]], **usage)
    check = site.invoke("owner", "cq.run", {"question_id": spec["id"]})
    evidence["basis"] = {k: original.get(k) for k in ("material_id", "source_version", "anchor_id", "quote")}
    evidence.update(
        source_sha256=hashlib.sha256(SOURCE.encode()).hexdigest(),
        asset={"id": asset["id"], "version": asset["version"], "status": asset["status"]},
        question={"id": spec["id"], "result": check},
    )
    write_json(output, evidence)
    act("advance", next_step=5)
    checkpoint(5)
    assert original["quote"] == SOURCE and asset["status"] == "published"
    accepted = act(
        "record_acceptance", trial="从已发布的签收登记打开签收原句，用原文定义实跑必答问题，逐字核对双方签收的回单。"
    )
    gate = site.invoke("owner", "scenario.merge_check", {"scenario_id": scene})
    evidence.update(acceptance=accepted["result"], gates=gate["checks"])
    write_json(output, evidence)
    assert accepted["result"] == "passed" and gate["passed"]
    release = act("merge_submit", summary="柜台签收口径及其原件、必答问题和办理职责已逐项核对。")
    response = site.fixture.business(reviewer, "release.publish", {"release_id": release["release_id"]})
    published = response.get("data", response)
    after = dossier()
    evidence.update(
        release={"id": release["release_id"], "status": published["status"], "version": published.get("version")},
        lifecycle=after["lifecycle"],
        users={"author": site.owner.user_id, "reviewer": site.fixture.identity(reviewer).user_id},
    )
    assert (
        evidence["users"]["author"] != evidence["users"]["reviewer"]
        and after["lifecycle"] == "online"
        and published["status"] == "published"
        and published["version"] == "1.0.0"
    )
    evidence["passed"] = True


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    config = skill_harness._configuration()
    if not config["api_key"]:
        raise SystemExit("本演练需要已配置的真实模型。")
    evidence = {
        "model": config["model"],
        "source_commit": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
        "fixture": "虚构柜台交接，使用隔离数据库及两个签入岗位。",
        "passed": False,
    }
    try:
        with ExitStack() as stack:
            rehearse(Site(stack), evidence, args.output)
    finally:
        write_json(args.output, evidence)


if __name__ == "__main__":
    main()
