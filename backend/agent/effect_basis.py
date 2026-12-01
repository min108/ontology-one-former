"""Check the two editions and the cited passage for each approved, version-neutral benchmark question."""

import hashlib
import json
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from backend.agent.scoring import require
from backend.demo_blueprints import RETAINED_MATERIALS

POLICY = "effect/retained-basis.json"


def approved_line(root: Path, source: dict) -> str:
    content = (root / source["file"]).read_bytes()
    lines = content.decode("utf-8").splitlines()
    number = source["line"]
    require(
        hashlib.sha256(content).hexdigest() == source["sha256"]
        and type(number) is int
        and 1 <= number <= len(lines)
        and lines[number - 1].startswith(source["locator"] + "　")
        and source["quote"]
        and source["quote"] in lines[number - 1],
        "approved wording or original line changed",
    )
    return lines[number - 1]


def bind(root: Path, questions: list[dict], manifest: dict) -> None:
    cases = {q["id"]: q for q in questions}
    for decision in json.loads((root / POLICY).read_text(encoding="utf-8")):
        q = cases[decision["id"]]
        require(
            "retained_basis" not in q
            and q["question"] == decision["question"]
            and q["org"] == decision["org"]
            and decision["scope"].strip(),
            "retained basis approval differs from the original question",
        )
        primary, old = decision["primary"], decision["retained"]
        org = q["org"].removeprefix("demo-")
        require(
            {"file": primary["file"], "locator": primary["locator"]} in q["expected"]["basis"]
            and primary["file"].startswith(f"materials/{q['org']}/")
            and manifest["files"][primary["file"]]["sha256"] == primary["sha256"]
            and RETAINED_MATERIALS[org][1:] == (old["file"], old["sha256"]),
            "the approved editions differ from the checked-in originals",
        )
        approved_line(root, primary)
        line = approved_line(root, old)
        # Frozen product receipts append verified full source lines without a per-line file key.
        # A line can identify this edition only while it is unique among the institution's source files.
        others = (root / "materials" / q["org"]).glob("*.md")
        require(
            all(line not in f.read_text(encoding="utf-8").splitlines() for f in others),
            "the retained source line is ambiguous across editions",
        )
        material_id = "material_" + hashlib.sha256(("ONTOLOGY-DEMO14-SOURCE-" + org).encode()).hexdigest()[:24]
        q["retained_basis"] = {**decision, "line_text": line, "material_id": material_id}


def matches(question: dict, receipt: dict) -> bool:
    decision = question.get("retained_basis")
    if (
        not decision
        or not receipt.get("valid", True)
        or any(question[key] != decision[key] for key in ("id", "org", "question"))
    ):
        return False
    old = decision["retained"]
    files = receipt.get("files", [])
    support = receipt.get("support", "")
    if old["file"] not in files or not isinstance(support, str) or old["quote"] not in support:
        return False
    if "line_numbers" in receipt or "hashes" in receipt:
        # Each successful raw document search issues one receipt for exactly one source line.
        return (
            files == [old["file"]]
            and receipt.get("hashes") == [old["sha256"]]
            and receipt.get("line_numbers") == {old["file"]: [old["line"]]}
        )
    if receipt.get("valid") is not True:
        return False
    summary, _, traced = support.partition("\n")
    if decision["line_text"] in traced.splitlines():
        return True
    try:
        parsed = json.loads(summary)
    except ValueError:
        return False
    excerpts = parsed.get("excerpts") if isinstance(parsed, dict) else None
    if not isinstance(excerpts, list):
        return False
    for excerpt in excerpts:
        if not isinstance(excerpt, dict) or not isinstance(excerpt.get("href"), str):
            continue
        link = urlsplit(excerpt["href"])
        target = parse_qs(link.query)
        if (
            not link.scheme
            and not link.netloc
            and link.path == "/materials/" + decision["material_id"]
            and target.get("anchor")
            and target.get("source_version")
            and isinstance(excerpt.get("text"), str)
            and old["quote"] in excerpt["text"]
        ):
            return True
    return False
