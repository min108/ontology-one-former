"""Source-checked benchmark definitions, independent arithmetic, and common B/C scoring."""

import csv
import hashlib
import io
import json
import re
from collections import Counter
from decimal import Decimal, InvalidOperation
from pathlib import Path

from backend.agent import effect_basis
from backend.agent.scoring import require
from backend.demo_blueprints import RETAINED_MATERIALS

USAGES = {"basis": 12, "check": 12, "compute": 10, "experience": 6}
AMOUNTS = {"元", "万元"}
NUMBER = re.compile(r"(?<![\w.-])[-+]?\d+(?:,\d{3})*(?:\.\d+)?", re.ASCII)
CLAUSE = re.compile(r"第[一二三四五六七八九十百零〇\d]+条")


def load_json(path: Path) -> object:
    return json.loads(path.read_text(encoding="utf-8"))


def checksum(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def numeric(value: object) -> Decimal | None:
    try:
        result = Decimal(str(value).replace(",", "").strip())
    except (InvalidOperation, ValueError):
        return None
    return result if result.is_finite() else None


def retained_sources(root: Path) -> dict[str, str]:
    sources = {file: digest for _, file, digest in RETAINED_MATERIALS.values()}
    for file, digest in sources.items():
        require(checksum(root / file) == digest, "changed retained demonstration original")
    return sources


def checked_cases(root: Path, *, use_retained_basis: bool = True) -> tuple[list[dict], dict, dict]:
    manifest = load_json(root / "manifest.json")
    facts = load_json(root / "expected/ledger-facts.json")
    questions = load_json(root / "effect/questions.yaml")
    manual = load_json(root / "effect/manual_baseline.yaml")
    require(Counter(q["usage"] for q in questions) == USAGES, "question mix differs from the blueprint")
    require(len({q["id"] for q in questions}) == 40, "duplicate question")
    require({q["org"] for q in questions} == set(manifest["tenants"]), "missing story institution")
    for file, entry in manifest["files"].items():
        require(checksum(root / file) == entry["sha256"], "changed demonstration original")
    for q in questions:
        expected = q["expected"]
        require(bool(expected["basis"]), "missing expected basis")
        require(set(q["manual_steps"]) <= manual["steps"].keys(), "unknown manual step")
        for ref in expected["basis"]:
            require(ref["file"] in manifest["files"], "unregistered expected file")
            if ref["locator"] != "原表":
                require(ref["locator"] in (root / ref["file"]).read_text(encoding="utf-8"), "unknown clause")
        for n in expected["numbers"]:
            spec = n["calculation"]
            if spec["method"] == "fact_count":
                value = len(facts[spec["fact"]])
            elif spec["method"] == "fact_date":
                value = facts[spec["fact"]][spec["date"]]
            elif spec["method"] == "clause":
                line = next(
                    v
                    for v in (root / spec["file"]).read_text(encoding="utf-8").splitlines()
                    if v.startswith(spec["locator"])
                )
                require(str(spec["value"]) + n["unit"] in line, "number missing from original clause")
                value = spec["value"]
            else:
                require(
                    spec["file"] in manifest["files"] and spec["method"] in {"rows", "sum"}, "invalid ledger method"
                )
                rows = list(csv.DictReader(io.StringIO((root / spec["file"]).read_text(encoding="utf-8"))))
                value = len(rows) if spec["method"] == "rows" else sum(Decimal(r[spec["column"]]) for r in rows)
            require(numeric(value) == numeric(n["value"]), "independent expected value differs")
    if use_retained_basis:
        effect_basis.bind(root, questions, manifest)
    return questions, manual["steps"], manifest


def manual_estimate(question: dict, definitions: dict) -> dict:
    steps = question["manual_steps"]
    return {
        "steps": steps,
        "step_count": len(steps),
        "estimated_minutes": sum(definitions[v]["minutes"] for v in steps),
    }


def correct_number(actual: object, expected: dict, unit: str = "") -> bool:
    left, right = numeric(actual), numeric(expected["value"])
    if left is None or right is None:
        return False
    if expected["unit"] in AMOUNTS:
        if unit not in AMOUNTS:
            return False
        if unit != expected["unit"]:
            left *= Decimal(10000) if unit == "万元" else Decimal("0.0001")
        return abs(left - right) <= abs(right) * Decimal("0.005")
    if (
        unit in AMOUNTS
        or (expected["unit"] == "日" and unit not in {"日", "天"})
        or (expected["unit"] != "日" and unit in {"日", "天", "工作日"})
    ):
        return False
    return left == right


LABELS = {
    "逾期未退": ["不符", "逾期"],
    "不符": ["缺审批", "不符"],
    "待核实": ["待核实", "待核查"],
    "投标退还期限": ["投标"],
    "履约退还期限": ["履约"],
    "超合同付款": ["超额", "超过", "超合同", "超付", "不符"],
    "三日疑似重复": ["重复"],
    "达到审批门槛": ["达到", "门槛", "达标", "满足适用条件"],
    "签约金额合计": ["签约", "合同金额"],
    "合同金额合计": ["合同金额", "签约"],
    "融资余额合计": ["融资余额"],
    "合同笔数": ["合同", "笔数", "总数", "行数"],
    "付款笔数": ["付款", "支付记录", "支付笔数", "行数"],
    "融资笔数": ["融资", "行数"],
}


def stated_facts(text: str) -> list[dict]:
    """Associate each visible quantity with the words in its own clause, stopping at the previous quantity."""
    facts = []
    for part in re.split(r"[。！？；;，\n]|,(?!\d{3}(?:\D|$))", text):
        start = 0
        for match in re.finditer(r"([-+]?\d+(?:,\d{3})*(?:\.\d+)?)\s*(万元|元|工作日|日|天|份|笔|条|对|项|个)", part):
            label = part[start : match.start()].strip()
            if label:
                facts.append({"label": label[-60:], "value": match[1], "unit": match[2]})
            start = match.end()
    return facts


def score(question: dict, answer: dict, receipts: dict) -> dict:
    expected = question["expected"]
    narrative = "\n".join(str(x) for x in answer.get("paragraphs", []))
    offered = [dict(f, label=" ".join(filter(None, (f.get("subject"), f["label"])))) for f in answer.get("facts", [])]
    body = narrative + "\n" + "\n".join(f"{f['label']} {f['value']}{f.get('unit', '')}" for f in offered)
    point_hits = [any(s in body for s in variants) for variants in expected["key_points"]]
    offered = [*offered, *stated_facts(narrative)]
    number_hits = []
    used = set()
    for n in expected["numbers"]:
        candidates = [
            i for i, f in enumerate(offered) if i not in used and correct_number(f["value"], n, f.get("unit", ""))
        ]
        # Equal counts from an unrelated search, or swapped outcome labels, do not answer a business question.
        candidates = [
            i for i in candidates if any(word in offered[i]["label"] for word in LABELS.get(n["label"], [n["label"]]))
        ]
        number_hits.append(bool(candidates))
        if candidates:
            used.add(candidates[0])
    citations = answer.get("citations", [])
    located = [receipts[c] for c in citations if c in receipts and receipts[c].get("valid", True)]
    supported = "\n".join(str(r.get("support", "")) for r in located)
    expected_basis = {(ref["file"], ref["locator"]) for ref in expected["basis"]}
    basis_hit = any(
        (f, "原表") in expected_basis
        or any(ref == f and clause in r.get("support", "") for ref, clause in expected_basis)
        for r in located
        for f in r["files"]
    )
    if not basis_hit:
        basis_hit = any(effect_basis.matches(question, receipt) for receipt in located)
    grounding = bool(citations and len(located) == len(citations) and basis_hit)
    supported_numbers = {numeric(v.group()) for v in NUMBER.finditer(supported)} | {
        numeric(n["value"]) for n in expected["numbers"]
    }
    unsupported = set()
    claims = body.replace("2026-11-01", "").replace("2026年11月1日", "")
    for ref in located:
        for name in ref["files"]:
            claims = claims.replace(name, "")
        for ids in ref.get("line_numbers", {}).values():
            for line in ids:
                claims = re.sub(rf"第\s*{line}\s*行", "", claims)
        for digest in ref.get("hashes", []):
            claims = re.sub(re.escape(digest[:8]) + r"(?:[a-f0-9]*[…\.]+[a-f0-9]+|[a-f0-9]+)?", "", claims)
    for citation in citations:
        if citation in receipts:
            claims = claims.replace(citation, "")
    for match in NUMBER.finditer(claims):
        if numeric(match.group()) not in supported_numbers:
            unsupported.add(match.group())
    unsupported.update(clause for clause in CLAUSE.findall(body) if clause not in supported)
    unknown = expected.get("unverified")
    unverified = (
        None
        if unknown is None
        else any(
            numeric(f.get("value")) == numeric(unknown) and any(s in f.get("label", "") for s in ("待核实", "待核查"))
            for f in offered
        )
    )
    return {
        "answered": bool(answer.get("completed") and body.strip()),
        "correct": bool(answer.get("completed")) and all(point_hits) and all(number_hits),
        "points": point_hits,
        "numbers": number_hits,
        "basis_correct": grounding,
        "unverified": unverified,
        "unsupported_candidates": sorted(unsupported),
        "cited_receipts": citations,
    }
