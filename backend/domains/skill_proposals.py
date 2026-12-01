"""Check newly proposed business instructions against the sources attached to a skill draft."""

from collections import Counter
from collections.abc import Iterator

from backend.domains.source_claims import unsupported_obligations

STARTER_INSTRUCTION = "请补充技能说明、适用条件与操作步骤。"


def passages(value: object) -> Iterator[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, list):
        for item in value:
            yield from passages(item)
    elif isinstance(value, dict):
        for item in value.values():
            yield from passages(item)


def current_sources(manifest: dict, metadata: dict | list) -> list[str]:
    sources = [ref["quote"] for ref in manifest.get("source_refs", []) if ref.get("quote")]
    if isinstance(metadata, dict):
        for ref in metadata.get("reference_materials", []):
            sources.extend(passages(ref.get("text") or ref.get("content")))
    return sources


def business_text(files: dict, manifest: dict) -> dict[str, str]:
    result = {name: body for name, body in files.items() if name.lower().endswith(".md")}
    for field in ("steps", "test_cases", "applicability"):
        result["manifest/" + field] = "\n".join(passages(manifest.get(field)))
    return result


def unsupported_changes(files: dict, manifest: dict, proposed: dict, sources: list[str]) -> list[str]:
    before = business_text(files, manifest)
    after = business_text(proposed["files"], proposed["manifest"])
    issues = []
    for name, body in after.items():
        if body == before.get(name):
            continue
        old = Counter(unsupported_obligations(before.get(name, ""), sources))
        new = Counter(unsupported_obligations(body, sources))
        issues.extend((new - old).keys())
    return list(dict.fromkeys(issues))


def retain_source_outline(instruction: str, files: dict, manifest: dict, issue: str) -> dict:
    """When a new paper skill needs more evidence, give its author the verified part to edit."""
    summary = "请补充原文依据，确认以下候选要求是否适用：“" + issue[:300] + "”。"
    original = {"files": files, "manifest": manifest, "summary": summary}
    body = files.get("SKILL.md", "")
    if (
        not any(marker in instruction for marker in ("纸面", "人工办理", "说明型"))
        or not body.endswith(STARTER_INSTRUCTION + "\n")
        or set(files) - {"SKILL.md", "assets/ontology-one.json"}
        or manifest.get("entrypoint")
        or manifest.get("steps")
        or manifest.get("test_cases")
    ):
        return original
    # Only quote passages already in this package. A separately selected reference may have narrower access.
    refs = manifest.get("source_refs", [])
    if (
        not refs
        or len(refs) > 30
        or any(not r.get("anchor_id") or not 0 < len(r.get("quote", "")) <= 4000 for r in refs)
    ):
        return original
    steps = [{"title": f"核对{ref.get('locator') or '办理原话'}"[:200], "instruction": ref["quote"]} for ref in refs]
    quotes = "\n\n".join("> " + ref["quote"].replace("\n", "\n> ") for ref in refs)
    body = body.removesuffix(STARTER_INSTRUCTION + "\n") + "## 办理原件\n\n" + quotes
    body += "\n\n## 待经办人核实\n\n请补充一个实际办理例子，说明输入材料、办理结果及适用条件。\n"
    return {
        "files": {**files, "SKILL.md": body},
        "manifest": {**manifest, "steps": steps},
        "summary": "已从本技能所附原件摘录办理步骤。适用条件和示例待经办人核实后填写。" + summary,
    }
