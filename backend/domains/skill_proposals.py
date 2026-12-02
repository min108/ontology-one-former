"""Check newly proposed business instructions against the sources attached to a skill draft."""

import re
import unicodedata
from collections import Counter
from collections.abc import Iterator
from decimal import Decimal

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


def unsupported_changes(
    files: dict, manifest: dict, proposed: dict, sources: list[str], *, paper: bool = False
) -> list[str]:
    before = business_text(files, manifest)
    after = business_text(proposed["files"], proposed["manifest"])
    issues = []
    for name, body in after.items():
        if body == before.get(name):
            continue
        old = Counter(unsupported_obligations(before.get(name, ""), sources))
        # Markdown's blockquote marker is formatting, including on a line that contains a source exception.
        if paper and name.lower().endswith(".md"):
            body = re.sub(r"(?m)^ {0,3}> ?", "", body)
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


# Only claims that someone actually performed an action need evidence of that event.
# Differences and comparisons are findings a reviewer can derive from the supplied values.
_PAPER_ACTIONS = {
    "sign": re.compile(r"签(?:了|过)?[字名章]|签认|签署|落款|署名|亲签|signature|signed|signoff"),
    "check": re.compile(r"核对|核验|核实|复核(?![人员])|查验|比对|checked|verified|inspected"),
    "receive": re.compile(r"(?:签收|接收|收件)(?![人员方])|收到|received|accepted"),
    "approve": re.compile(r"批准|审批|核准|approved|authori[sz]ed"),
    "file": re.compile(r"归档|存档|filed|archived"),
    "contact": re.compile(r"联系|致电|联络|contacted|called"),
    "complete": re.compile(r"办结|办理完毕|处理完毕|复核完成|流程完成|closed|completed"),
}
_PLANNED = re.compile(
    r"如果|假如|假定|若|预期|规定|要求|计划|原文|应当|应由|须|拟|建议|需(?=.{0,7}(?:签|核|收|批准))|将要|准备|原定|应该|需要|应(?=.{0,6}(?:签|核|收|批准))|核对事项|注意事项|办理步骤|场景名称|标题|expected|planned|instruction|procedure|required|should|source_text|title"
)
_PENDING = re.compile(
    r"待核|待补|待办|待填|待签|待审|待收|能否|可以|可(?:以)?(?:办理|核对|签收)|"
    r"需(?:要)?(?:核实|核对|签字)|pending|ready[ _]to|can[ _]"
)
_NEGATIVE = re.compile(
    r"没有|未|拒绝|缺(?:少)?(?:签|落款)|无签|缺失|空白|"
    r"missing|unsigned|not[ _]|absent"
)
_COMPARISON = re.compile(
    r"是否一致|是否相同|相符|一致|相同|不符|不同|差额|差异|总数|份数|match|compar(?:ison|able)|difference|equal"
)
_DONE = re.compile(
    r"已|签了|签过|成功|通过|做过|完成|确曾|确实|留有|有.{0,3}签名|signed|checked|verified|approved|filed|archived|contacted|received|completed"
)
_BOTH = re.compile(r"双方|两方|both(?:[ _](?:parties|sides))?")
_ROLES = {
    "交件方": re.compile(
        r"交件[人员方]|送件[人员方]|移交[方人]|交接中的交方|交方|交出人|交付[人方]|递交[人方]|sender|transferor"
    ),
    "接件方": re.compile(r"收件[人员方]|接件[人员方]|接收[方人]|受领[人方]|签收[人员]|receiver|recipient"),
    "甲方": re.compile(r"甲方"),
    "乙方": re.compile(r"乙方"),
    "第三人": re.compile(r"第三[方人]|见证|旁观|代签|witness|third[ _]party"),
    "经办人": re.compile(r"经办[人员]|handler"),
    "复核人": re.compile(r"复核[人员]|reviewer"),
}
_NAMED = re.compile(r"[\u4e00-\u9fff]某(?:某)?|[\u4e00-\u9fff](?:先生|女士)")
_SIGNER = re.compile(
    r"(?:^|[ ：:])([\u4e00-\u9fff]{2,4}?|[a-z]+)\s*(?:本人|亲自)?"
    r"(?:已(?:经)?(?:签|核|批|接收|收到|联系)| (?:signed|approved|received)\b)"
)
_PRESENT = re.compile(
    r"到场|在场|出席|就位|备齐|备好|可用|可供|齐全|栏位|有无签字栏|present|available|in[ _]attendance"
)
_CLAUSE = re.compile(r"[，,。；;\n]|并且|同时也|且(?=已)|并(?=已)")


def sample_fields(value: object, path: tuple[str, ...] = ()) -> Iterator[tuple[tuple[str, ...], object]]:
    if isinstance(value, dict):
        party = tuple(
            v.lower()
            for k, v in value.items()
            if k.lower() in {"角色", "当事方", "办理方", "role", "party"} and isinstance(v, str)
        )
        for key, child in value.items():
            yield from sample_fields(child, (*path, *party, unicodedata.normalize("NFKC", key).lower()))
    elif isinstance(value, list):
        for child in value:
            yield from sample_fields(child, path)
    else:
        yield path, value


def paper_events(record: object, *, conclusion: bool = False) -> Iterator[tuple[str, frozenset[str], bool, str]]:
    """Extract performed actions, including conflicting observations. Keep the subject of each observation."""
    for path, value in sample_fields(record):
        label = " ".join(path)
        if _PLANNED.search(label) or value is None or type(value) not in {str, bool}:
            continue
        for clause in _CLAUSE.split(value.lower()) if isinstance(value, str) else [""]:
            text = label + " " + clause
            if _PENDING.search(text) or _PLANNED.search(clause) or (_PRESENT.search(text) and not conclusion):
                continue
            positive = value is not False and clause not in {"否", "无", "false", "no"} and not _NEGATIVE.search(text)
            for action, pattern in _PAPER_ACTIONS.items():
                if not pattern.search(text):
                    continue
                # A result such as "两处签名一致" or "核对结果=缺件" describes data, not a performed act.
                verbal = pattern.search(clause) and (
                    _DONE.search(clause)
                    or re.search(r"实际观察|现场所见|已完成|已执行|steps_done|actions_taken", label)
                    or (conclusion and re.search(r"状态|结果|结论|status|result|outcome", label))
                )
                if _COMPARISON.search(text) and not (verbal and _DONE.search(clause)):
                    continue
                if (
                    action == "check"
                    and re.search(r"结果|result|结论", label)
                    and not verbal
                    and isinstance(value, str)
                ):
                    continue
                status = clause in {"是", "有", "true", "yes", "已完成", "完成", "通过", "已通过"}
                if (
                    isinstance(value, str)
                    and positive
                    and not (verbal or status or (conclusion and _DONE.search(text)))
                    and (action != "sign" or not pattern.search(label) or not clause.strip())
                ):
                    continue
                # Reading a signature field can attest to that signature, but the word "签名" within
                # an observation about checking it does not attest to the observer signing anything.
                if (
                    action == "sign"
                    and re.search(r"(?:核实|核对|比对|查验|检查).{0,10}(?:签名|签字)", clause)
                    and not re.search(r"已签|签[了过]", clause)
                ):
                    continue
                actors = {"姓名/" + n for n in _NAMED.findall(text)}
                actors.update(role for role, wording in _ROLES.items() if wording.search(text))
                names = _SIGNER.findall(label) + _SIGNER.findall(clause)
                signature_cell = (
                    action == "sign"
                    and not status
                    and re.fullmatch(r"[\u4e00-\u9fff]{1,4}|[a-z]+(?: [a-z]+)?", clause)
                    and not (_DONE.search(clause) or _NEGATIVE.search(clause) or pattern.search(clause))
                )
                if signature_cell:
                    names.append(clause)
                actors.update(
                    "姓名/" + name
                    for name in names
                    if name not in {"是否", "现场", "记录"}
                    and not (_BOTH.search(name) or any(r.search(name) for r in _ROLES.values()))
                )
                if _BOTH.search(text) and not signature_cell:
                    actors.add("双方")
                yield action, frozenset(actors), bool(positive), text.strip()


_UNITS = (r"份|copies", r"件", r"元|金额|价款|amount", r"数量|quantity|count")
_NUMBER = r"-?\d+(?:\.\d+)?"
_QUANTITY_DIFFERENCE = re.compile(
    r"(?:(?P<left>实收|应收|清单|实际)(?:份数|数量|件数|金额)?比(?P<right>实收|应收|清单|实际)(?:份数|数量|件数|金额)?)?"
    r"(?P<direction>缺少|短缺|相差|差额|差值|多|少)\s*(?:为|是|了)?\s*(?P<number>" + _NUMBER + r")\s*(?P<unit>份|件|元)"
)


def quantity_difference(
    inputs: list[tuple[str, object]],
    label: str,
    value: Decimal,
    direction: str,
    left: str | None = None,
    right: str | None = None,
) -> bool:
    """Check a signed comparison or an absolute difference between two values in one unit."""
    unit = next((pattern for pattern in _UNITS if re.search(pattern, label)), None)
    quantities = [(key, Decimal(str(v))) for key, v in inputs if type(v) in (int, float)]
    if unit:
        quantities = [(k, v) for k, v in quantities if re.search(unit, k)]
    else:
        units = [pattern for pattern in _UNITS if any(re.search(pattern, k) for k, _ in quantities)]
        if len(units) != 1:
            return False
        quantities = [(k, v) for k, v in quantities if re.search(units[0], k)]
    if len(quantities) != 2:
        return False
    if left and right:
        lhs = [v for k, v in quantities if left in k]
        rhs = [v for k, v in quantities if right in k]
        return (
            len(lhs) == len(rhs) == 1
            and value >= 0
            and (rhs[0] - lhs[0] if direction == "少" else lhs[0] - rhs[0]) == value
        )
    (_, first), (_, second) = quantities
    if direction in {"少", "缺少", "短缺", "shortfall"}:
        listed = [v for k, v in quantities if re.search(r"清单|应收|expected", k)]
        received = [v for k, v in quantities if re.search(r"实收|实际|received", k)]
        return len(listed) == len(received) == 1 and value == max(0, listed[0] - received[0])
    return value == abs(first - second)


def unsupported_comparison(case: dict) -> bool:
    # An expected count is a legitimate operand even when its label describes a requirement.
    inputs = [(" ".join(path), v) for path, v in sample_fields(case.get("input"))]
    for path, value in sample_fields(case.get("expected_output")):
        label = " ".join(path)
        if (
            type(value) in {int, float}
            and (delta := re.search(r"差额|差值|相差|缺少|shortfall|difference", label))
            and not quantity_difference(inputs, label, Decimal(str(value)), delta[0])
        ):
            return True
        if isinstance(value, str):
            for claim in _QUANTITY_DIFFERENCE.finditer(unicodedata.normalize("NFKC", value)):
                if not quantity_difference(
                    inputs, claim["unit"], Decimal(claim["number"]), claim["direction"], claim["left"], claim["right"]
                ):
                    return True
        if (
            type(value) is bool
            and _PAPER_ACTIONS["sign"].search(label)
            and re.search(r"一致|相同|相符|match|equal", label)
        ):
            names = [
                v.strip()
                for key, v in inputs
                if not _PLANNED.search(key)
                and _PAPER_ACTIONS["sign"].search(key)
                and isinstance(v, str)
                and re.fullmatch(r"[\w ·-]{1,40}", v.strip())
                and not (_PENDING.search(v) or _NEGATIVE.search(v) or _DONE.search(v))
            ]
            if len(names) != 2 or (names[0] == names[1]) != value:
                return True
    return False


def supported_actors(who: frozenset[str], observations: list[tuple[frozenset[str], bool]]) -> bool:
    positive = [actors for actors, seen in observations if seen]
    negative = [actors for actors, seen in observations if not seen]
    if not positive:
        return False
    if "双方" not in who:
        return any(who <= actors for actors in positive) and not any(
            not who or not actors or who & actors or "双方" in actors for actors in negative
        )
    if any("双方" in actors and "第三人" not in actors for actors in positive) and not negative:
        return True
    for left, right in (("交件方", "接件方"), ("甲方", "乙方")):
        if any(not actors or actors.intersection({left, right, "双方"}) for actors in negative):
            continue
        for first in positive:
            if left not in first or "第三人" in first:
                continue
            for second in positive:
                if (
                    first is not second
                    and right in second
                    and "第三人" not in second
                    and not any(n.startswith("姓名/") for n in first & second)
                ):
                    return True
    return False


def event_details(action: str, wording: str) -> Iterator[str]:
    """Keep how the act was done and its object; the object comes from the claim itself."""
    if re.search(r"当面|面对面|face[ _]to[ _]face", wording):
        yield "当面"
    for match in _PAPER_ACTIONS[action].finditer(wording):
        after = re.match(r"(?:了|过)?([\u4e00-\u9fff]+)", wording[match.end() :])
        if after:
            target = re.split(r"并|且|时|后", after[1], maxsplit=1)[0]
            if target and target not in {"情况", "状态", "结果", "完成", "完毕", "成功", "双方"}:
                yield target
        # Also preserve the document in subject-first wording, for instance “交接联已核对”.
        before = re.search(
            r"([\u4e00-\u9fff]+(?:联|册|金额|单据|发票|清单))(?:(?:是否)?已(?:经)?|当面|完成)*$",
            wording[: match.start()],
        )
        if before:
            yield before[1]


def unsupported_case(case: dict) -> bool:
    expected = case.get("expected_output")
    if not isinstance(expected, dict) or not expected or unsupported_comparison(case):
        return True
    observed = list(paper_events(case.get("input")))
    for action, who, positive, wording in paper_events(expected, conclusion=True):
        if not positive:
            continue
        details = tuple(event_details(action, wording))
        evidence = [
            (actors, seen)
            for kind, actors, seen, text in observed
            if kind == action
            and all(detail in re.sub(r"面对面|face[ _]to[ _]face", "当面", text) for detail in details)
        ]
        if not supported_actors(who, evidence):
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
    if manifest.get("source_refs") != original.get("source_refs"):
        return "请保留本包已附的原件引用。"
    if not skills._validation(files, manifest)["valid"] or any(
        not isinstance(manifest.get(key), dict) or not manifest[key].get("properties") for key in ("inputs", "outputs")
    ):
        return "请写明适用场合、办理步骤、观察输入、复核输出和可核对的合成样例。"
    if any(unsupported_case(case) for case in manifest["test_cases"]):
        return "样例结果缺少同一事项的实际观察。到场或备好单据不能证明已核对、签字或办结。"
    return ""


def cited_paper_result(candidate: dict, original: dict) -> dict:
    """Keep eligible model wording. The server can supply authoritative locators without another model turn."""
    files = candidate["files"]
    markdown = files["SKILL.md"]
    missing = [
        ref
        for ref in paper_refs(original)
        if ref["locator"] not in markdown
        or (ref["quote"] not in markdown and ref["quote"] not in markdown.replace("\n> ", "\n"))
    ]
    summary = "模型起草的纸面复核候选。"
    if missing:
        passages = ["### " + ref["locator"] + "\n\n> " + ref["quote"].replace("\n", "\n> ") for ref in missing]
        files = {
            **files,
            "SKILL.md": markdown.rstrip() + "\n\n## 随稿附列的签入原件\n\n" + "\n\n".join(passages) + "\n",
        }
        summary += "平台逐字附列了所用原件及位置。"
    return {**candidate, "files": files, "summary": summary + candidate.get("summary", "")}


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
