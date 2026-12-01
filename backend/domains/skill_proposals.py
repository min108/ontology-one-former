"""Check newly proposed business instructions against the sources attached to a skill draft."""

import re
import unicodedata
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


def new_paper_skill(instruction: str, files: dict, manifest: dict) -> bool:
    if not any(word in instruction for word in ("纸面", "说明型", "人工办理", "人工复核")):
        return False
    request = re.sub(
        r"(?:无需|不用|不需要|不必|不要|不)(?:编写|生成|执行|运行)?\s*(?:Python\s*)?脚本", "", instruction, flags=re.I
    )
    if re.search(r"(?:编写|生成|创建|执行|运行)\s*(?:Python\s*)?脚本|可执行程序", request, re.I):
        return False
    if set(files) - {"SKILL.md", "assets/ontology-one.json"} or any(
        manifest.get(key)
        for key in (
            "entrypoint",
            "steps",
            "test_cases",
            "applicability",
            "dependencies",
            "tool_dependencies",
            "dependency_note",
        )
    ):
        return False
    if any(manifest.get(key, {"type": "object"}) != {"type": "object"} for key in ("inputs", "outputs")):
        return False
    body = files.get("SKILL.md", "")
    if body.startswith("---\n"):
        _, end, body = body.partition("\n---\n")
        if not end:
            return False
    return bool(re.fullmatch(r"\s*#[^\n]+\n\s*" + re.escape(STARTER_INSTRUCTION) + r"\s*", body))


def paper_refs(manifest: dict) -> list[dict]:
    refs = manifest.get("source_refs", [])
    if not 1 <= len(refs) <= 30 or any(
        not isinstance(r, dict)
        or not r.get("anchor_id")
        or not r.get("locator")
        or not isinstance(r.get("quote"), str)
        or not r["quote"].strip()
        or len(r["quote"]) > 4000
        for r in refs
    ):
        return []
    return refs


def field_name(value: str) -> str:
    value = unicodedata.normalize("NFKC", value).lower()
    value = re.sub(r"^(?:现场观察到的|已观察到的|观察到的|observed_|recorded_)", "", value)
    return re.sub(r"[\W_]|是否", "", value)


def sample_fields(value: object, path: tuple[str, ...] = ()) -> Iterator[tuple[tuple[str, ...], object]]:
    if isinstance(value, dict) and value:
        for key, child in value.items():
            yield from sample_fields(child, (*path, field_name(key)))
    elif isinstance(value, list) and value:
        for i, child in enumerate(value):
            yield from sample_fields(child, (*path, str(i)))
    else:
        yield path, value


def unsupported_case(case: dict) -> bool:
    # Positive business results must be separately provided as observations in this example.
    # The source prescribes actions, while a fixture's schema, title and prerequisites cannot attest to them.
    wrappers = {"办理观察", "现场观察", "observations", "已记录观察", "人工观察"}
    observed: dict[tuple[str, ...], list] = {}
    for path, value in sample_fields(case.get("input")):
        if path and not any(re.search(r"预期|规定|要求|计划|原文|应当|expected|planned|instruction", k) for k in path):
            key = tuple(k for k in path if k not in wrappers)
            observed.setdefault(key, []).append(value)
    pending = {"待核", "待核实", "待核对", "待补证", "尚无办理证据"}
    expected = case.get("expected_output")
    if not isinstance(expected, dict) or not expected:
        return True
    for path, value in sample_fields(expected):
        if isinstance(value, str) and value.strip() in pending:
            continue
        key = tuple(k for k in path if k not in wrappers)
        if key not in observed or any(type(value) is not type(found) or value != found for found in observed[key]):
            return True
    return False


def paper_issue(candidate: dict, original: dict) -> str:
    from backend import skills

    manifest = candidate["manifest"]
    files = candidate["files"]
    if manifest.get("entrypoint") or any(
        n != "assets/ontology-one.json" and not n.lower().endswith(".md") for n in files
    ):
        return "本次请求只编写纸面工作表。"
    refs = paper_refs(original)
    markdown = files.get("SKILL.md", "")
    if manifest.get("source_refs") != original.get("source_refs") or any(
        (r["quote"] not in markdown and r["quote"] not in markdown.replace("\n> ", "\n"))
        or r["locator"] not in markdown
        for r in refs
    ):
        return "请在说明中逐字保留每段原件及其位置，包括相连的例外。"
    if not skills._validation(files, manifest)["valid"] or any(
        not isinstance(manifest.get(key), dict) or not manifest[key].get("properties") for key in ("inputs", "outputs")
    ):
        return "请写明适用场合、办理步骤、观察输入、复核输出和可核对的合成样例。"
    if any(unsupported_case(case) for case in manifest["test_cases"]):
        return "样例结果缺少同一事项的实际观察。到场或备好单据不能证明已核对、签字或办结。"
    return ""


def record_schema(properties: dict) -> dict:
    return {"type": "object", "properties": properties, "required": list(properties), "additionalProperties": False}


def retain_source_outline(instruction: str, files: dict, manifest: dict, issue: str) -> dict:
    """Build a source-labelled manual worksheet only from passages already bound to a new paper package."""
    if not new_paper_skill(instruction, files, manifest):
        return {
            "files": files,
            "manifest": manifest,
            "summary": "请补充原文依据，确认以下候选要求是否适用：“" + issue[:300] + "”。",
        }
    refs = paper_refs(manifest)
    if not refs:
        return {
            "files": files,
            "manifest": manifest,
            "summary": "已保留原包。请补充可定位的原件，核实候选中的疑问：“" + issue[:300] + "”。",
        }
    observation = record_schema(
        {
            "核对事项": {"type": "string", "description": "这条观察对应的原件事项。"},
            "凭据位置": {"type": "string", "description": "当次纸件名称及页、栏或其他可复查位置。"},
            "现场所见": {"type": "string", "description": "经办人从该位置实际看到的文字、标记或差异。"},
        }
    )
    observations = {
        "type": "array",
        "items": observation,
        "description": "逐项登记实际见到的凭据。没有观察时填写空列表。",
    }
    locator = {"type": "string", "description": "本次对照的已附原件段落位置。"}
    passage = {"type": "string", "description": "从该位置抄录需核对的完整事项，保留条件和例外。"}
    lines = [
        "## 按所附原件整理的人工复核工作表",
        "原件给出办理办法。经办人把本次看到的凭据另行记入工作表，逐项核实条件和例外。",
    ]
    for ref in refs:
        lines += [
            "### " + ref["locator"],
            "> " + ref["quote"].replace("\n", "\n> "),
            "本次凭据名称及页栏 ______　现场所见 ______　仍待核实 ______",
        ]
    lines += [
        "## 怎样填写",
        "输入原件位置和完整核对事项，填写本次纸件及所见内容。没有提供办理凭据时，办理观察留空。",
        "输出已记录观察、待核事项和复核状态。有凭据的部分记录原话及位置，缺少依据的部分标为待核。",
        "权限、数量、时限或特殊处理如需确认，请补充相应原文。此表记录人工复核情况，业务决定仍需相应的办理凭据。",
        "## 合成练习",
        "本例只有上面的办理原件。当次办理观察为空，首段事项列为待核。",
    ]
    quote = refs[0]["quote"]
    at = refs[0]["locator"]
    procedure = "\n".join(r["quote"] for r in refs)
    applicability = "经办人对照当次纸件复核以下原文规定的场合、条件和例外时使用。\n" + procedure
    steps = [
        {
            "title": "对照所附原件",
            "instruction": procedure
            if len(procedure) <= 4000
            else "按工作表所列段落逐字核对本次涉及的原件事项、条件和例外。",
        },
        {
            "title": "填写本次办理观察",
            "instruction": "为每项实际观察填写对应事项、当次凭据的位置和现场所见。没有看到的事项留在待核栏。",
        },
        {
            "title": "整理人工复核记录",
            "instruction": "归集有据的观察及剩余待核事项，将适用边界不明的部分交经办人核实。",
        },
    ]
    sheet = {
        **manifest,
        "applicability": applicability
        if len(applicability) <= 4000
        else "经办人复核当次纸件时，请逐段对照工作表所列的适用场合、条件和例外。",
        "steps": steps,
        "inputs": record_schema({"原件位置": locator, "核对事项": passage, "办理观察": observations}),
        "outputs": record_schema(
            {
                "原件位置": locator,
                "已记录观察": observations,
                "待核事项": {
                    "type": "array",
                    "items": {"type": "string", "description": "缺少当次凭据或适用边界不明的事项。"},
                },
                "复核状态": {"type": "string", "enum": ["待核", "已记录观察，供人工复核"]},
            }
        ),
        "test_cases": [
            {
                "name": "仅有办理原件，尚未提供现场凭据（合成）",
                "input": {"原件位置": at, "核对事项": quote, "办理观察": []},
                "expected_output": {"原件位置": at, "已记录观察": [], "待核事项": [quote], "复核状态": "待核"},
            }
        ],
    }
    body = files["SKILL.md"].rsplit(STARTER_INSTRUCTION, 1)[0] + "\n\n".join(lines) + "\n"
    return {
        "files": {**files, "SKILL.md": body},
        "manifest": sheet,
        "summary": "按所附原件整理了人工复核工作表，保留逐字原话与位置。合成例没有办理凭据，结果为待核。",
    }
