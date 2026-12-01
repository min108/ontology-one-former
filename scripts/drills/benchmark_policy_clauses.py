"""Three consecutive signed recipe A rehearsals on two invented intake policies."""

import argparse
import asyncio
import hashlib
import json
import subprocess
from contextlib import ExitStack
from pathlib import Path
from time import monotonic, sleep

from backend import jobs, skill_harness
from backend.agent.effect import write_json
from backend.agent.evals import Site
from backend.domains import policy_clauses

ROOT = Path(__file__).resolve().parents[2]
BODY = """【演示】交接登记细则
第一条 为规范交接登记，制定本细则。
第二条 本细则适用于本机构交接岗。
第三条 经办人应当登记签收编号。复核人应当留存双签回联。
第四条 对于跨站交接，接件人应核对交接单；已通过联网核验的除外。
第五条 本细则由交接办公室负责解释。
"""
DATES = {
    "revision": "（2020年4月1日第一次修订。）\n第六条 本次修订版自2027年7月1日起施行。",
    "phased": "第六条 本细则自2027年4月1日起施行，其中第三条自2027年7月1日起施行。",
}


def one(site: Site, kind: str, repetition: int) -> dict:
    actor = site.clients["owner"]
    text = BODY + DATES[kind]
    content = text.encode("utf-8")
    file = f"【演示】交接登记-{kind}-{repetition}.txt"
    material = site.fixture.receipt(actor.post("/api/materials/upload", files={"file": (file, content, "text/plain")}))[
        "id"
    ]
    original = actor.get("/api/materials/" + material + "/download")
    run = site.invoke("owner", "recipe.start", {"recipe": "A", "material_id": material})
    deadline = monotonic() + 180
    while monotonic() < deadline:
        state = site.invoke("owner", "recipe.status", {"run_id": run["id"]})
        if state["status"] in {"completed", "partial", "failed", "cancelled"}:
            break
        if not asyncio.run(jobs.run_one()):
            sleep(0.2)
    row = {
        "variant": kind,
        "input_sha256": hashlib.sha256(content).hexdigest(),
        "source_id": material,
        "source_download_matches": original.status_code == 200 and original.content == content,
        "run_id": run["id"],
        "status": state["status"],
        "used_model": bool(state.get("used_model")),
        "rules": [],
    }
    if not state.get("changeset_id"):
        row.update(passed=False)
        return row
    proposal = site.invoke("owner", "changeset.get", {"changeset_id": state["changeset_id"]})
    row["changeset_id"] = state["changeset_id"]
    facts = proposal["document_facts"]
    row["file_date"] = facts["valid_from"]["value"]
    row["individual_dates"] = [v["value"] for v in facts.get("valid_from_candidates", [])]
    for item in proposal["items"]:
        candidate = item["after_data"]
        if item.get("kind", candidate.get("kind")) != "rule":
            continue
        quotes = item["evidence"]
        row["rules"].append(
            {
                "title": candidate.get("title") or item.get("title"),
                "content": candidate.get("content") or candidate.get("definition", ""),
                "origin": item["content_origin"],
                "conditions": candidate.get("conditions"),
                "exceptions": candidate.get("exceptions"),
                "date": candidate.get("valid_from"),
                "declared_fields": candidate.get("source_declared_fields", []),
                "anchors": [
                    {"id": r.get("anchor_id"), "source": r.get("source_version"), "quote": r.get("quote")}
                    for r in quotes
                ],
            }
        )
    rules = row["rules"]
    bodies = [r["content"] for r in rules if r["origin"] != "local"]
    row["checks"] = {
        "commercial_extraction": row["used_model"] and bool(bodies),
        "same_article_duties": all(any(word in b for b in bodies) for word in ("签收编号", "双签回联")),
        "no_duplicate_obligation": len({b.rstrip("。； ") for b in bodies}) == len(bodies)
        and all(sum(phrase in b for b in bodies) <= 1 for phrase in ("签收编号", "双签回联", "核对交接单")),
        "all_originals": bool(rules)
        and all(
            r["anchors"] and all(a["id"] and a["source"] and a["quote"] and a["quote"] in text for a in r["anchors"])
            for r in rules
        ),
        "operative_only": not any(policy_clauses.informational(b) for b in bodies)
        and all(any(word in b for word in ("适用", "签收编号", "双签回联", "交接单", "联网核验")) for b in bodies),
        "condition_and_exception": any(
            "跨站" in str(r["conditions"])
            and "联网" in str(r["exceptions"])
            and {"conditions", "exceptions"} <= set(r["declared_fields"])
            for r in rules
        ),
        "file_date": row["file_date"] == "2027-07-01"
        if kind == "revision"
        else not row["file_date"] and set(row["individual_dates"]) >= {"2027-04-01", "2027-07-01"},
        "no_blanket_date": kind != "phased"
        or all(
            not r["date"] or any("施行" in a["quote"] and "2027" in a["quote"] for a in r["anchors"]) for r in rules
        ),
    }
    row["passed"] = row["source_download_matches"] and all(row["checks"].values())
    return row


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    config = skill_harness._configuration()
    if not config["api_key"]:
        raise SystemExit("本演练需要已配置的真实模型。")
    result = {
        "model": config["model"],
        "source_commit": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
        "fixture": "本次公开合成的交接登记细则，含一次修订和分期施行两种版本。",
        "cycles": [],
    }
    with ExitStack() as stack:
        site = Site(stack)
        for n in range(1, 4):
            cycle = {"number": n, "documents": []}
            result["cycles"].append(cycle)
            for variant in DATES:
                cycle["documents"].append(one(site, variant, n))
                write_json(args.output, result)
            cycle["passed"] = all(v["passed"] for v in cycle["documents"])
    result["passed"] = all(c["passed"] for c in result["cycles"])
    write_json(args.output, result)
    print(json.dumps({"passed": result["passed"], "cycles": [c["passed"] for c in result["cycles"]]}))
    raise SystemExit(0 if result["passed"] else 1)


if __name__ == "__main__":
    main()
