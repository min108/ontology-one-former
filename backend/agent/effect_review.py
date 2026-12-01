"""Bind a full answer-by-answer factual review to one immutable comparison run."""

import hashlib
import json
from copy import deepcopy
from pathlib import Path

from backend.agent import effect_basis
from backend.agent import effect_scoring as scoring


def digest(value: object) -> str:
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()
    ).hexdigest()


def template(report: dict) -> dict:
    if report.get("runtime") != "live" or not report.get("finished_at"):
        raise ValueError("须选择已完成的真实对照回执。")
    entries = []
    for row in report["cases"]:
        for arm in ("B", "C"):
            data = row[arm]
            raw = {key: value for key, value in data.items() if key != "review"}
            entries.append(
                {
                    "id": row["id"],
                    "arm": arm,
                    "answer_sha256": digest(raw),
                    "outcome": "",
                    "note": "",
                    "findings": [
                        {"claim": text, "verdict": "", "reason": "", "references": []}
                        for text in data["score"]["unsupported_candidates"]
                    ],
                }
            )
    pins = {
        k: report.get(k)
        for k in ("model", "profile", "pack_sha256", "questions_sha256", "source_commit", "started_at", "finished_at")
    }
    if "retained_sources" in report:
        pins["retained_sources"] = report["retained_sources"]
    if "basis_policy_sha256" in report:
        pins["basis_policy_sha256"] = report["basis_policy_sha256"]
    pins["answers"] = [(e["id"], e["arm"], e["answer_sha256"]) for e in entries]
    return {"format": 1, "run_sha256": digest(pins), "reviewer": "", "role": "implementation", "entries": entries}


def apply(report: dict, review: dict, pack: Path) -> dict:
    expected = template(report)
    if (
        review.get("format") != 1
        or review.get("run_sha256") != expected["run_sha256"]
        or not isinstance(review.get("reviewer"), str)
        or not review["reviewer"].strip()
        or review.get("role") not in {"implementation", "independent"}
        or len(review.get("entries", [])) != len(expected["entries"])
    ):
        raise ValueError("复核人与受验运行、逐题条目须完整匹配。")
    cases, _, manifest = scoring.checked_cases(pack, use_retained_basis="basis_policy_sha256" in report)
    if (
        report["pack_sha256"] != scoring.checksum(pack / "manifest.json")
        or report["questions_sha256"] != scoring.checksum(pack / "effect/questions.yaml")
        or {q["id"] for q in cases} != {q["id"] for q in report["cases"]}
        or len(report["cases"]) != len(cases)
    ):
        raise ValueError("题集或演示原件与此次运行不一致。")
    originals = set(manifest["files"])
    if "basis_policy_sha256" in report and report["basis_policy_sha256"] != scoring.checksum(
        pack / effect_basis.POLICY
    ):
        raise ValueError("依据计分口径与受验清单不一致。")
    if "retained_sources" in report:
        retained = scoring.retained_sources(pack)
        if retained != report["retained_sources"]:
            raise ValueError("历史原件与受验清单不一致。")
        originals.update(retained)
    output = deepcopy(report)
    rows = {r["id"]: r for r in output["cases"]}
    index = {(r["id"], r["arm"]): r for r in review["entries"]}
    for base in expected["entries"]:
        key = base["id"], base["arm"]
        entry = index.get(key, {})
        row = rows[base["id"]]
        data = row[base["arm"]]
        if entry.get("answer_sha256") != base["answer_sha256"] or not str(entry.get("note") or "").strip():
            raise ValueError("复核原答复或复核说明缺失。")
        answered = data["score"]["answered"]
        findings = entry.get("findings", [])
        claims = {f["claim"] for f in findings}
        if len(claims) != len(findings) or not {f["claim"] for f in base["findings"]} <= claims:
            raise ValueError("须逐条复核全部程序候选并登记额外发现。")
        outcome = entry.get("outcome")
        if (
            (outcome not in {"supported", "unsupported"} if answered else outcome != "no_answer")
            or (outcome == "unsupported") != any(f.get("verdict") == "unsupported" for f in findings)
            or (not answered and findings)
        ):
            raise ValueError("逐题结论与答题或事实判定不符。")
        visible = json.dumps(data["answer"], ensure_ascii=False)
        for item in findings:
            refs = item["references"]
            if (
                not item["claim"]
                or item["claim"] not in visible
                or item["verdict"] not in {"supported", "unsupported", "not_fact"}
                or not str(item.get("reason") or "").strip()
                or (item["verdict"] == "supported" and not refs)
            ):
                raise ValueError("每项事实须对应答复原文，已证实的判断须给出依据。")
            for ref in refs:
                if "receipt" in ref:
                    ident = ref["receipt"]
                    if (
                        ident not in data["answer"].get("citations", [])
                        or not data["receipts"].get(ident, {}).get("valid", True)
                        or ident not in data["receipts"]
                    ):
                        raise ValueError("所列回执无法在本题答复内定位。")
                else:
                    file, line = ref["file"], ref["line"]
                    own = file.startswith("materials/" + row["org"] + "/") or file.startswith(
                        "datasets/" + row["org"].removeprefix("demo-") + "-"
                    )
                    if file not in originals or not own or not file.endswith((".csv", ".md")):
                        raise ValueError("引用原件须属于本题机构。")
                    if type(line) is not int or not 1 <= line <= len(
                        (pack / file).read_text(encoding="utf-8").splitlines()
                    ):
                        raise ValueError("复核行号超出原件。")
        data["review"] = {k: entry[k] for k in ("outcome", "note", "findings")}
    output["review"] = {k: review[k] for k in ("role", "reviewer", "run_sha256")}
    return output
