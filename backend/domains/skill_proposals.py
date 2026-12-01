"""Check newly proposed business instructions against the sources attached to a skill draft."""

from collections import Counter
from collections.abc import Iterator

from backend.domains.source_claims import unsupported_obligations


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
