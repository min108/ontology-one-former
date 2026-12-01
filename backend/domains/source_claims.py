"""Check high-consequence wording in generated drafts against the caller's verified passages."""

import re
import unicodedata

_OBLIGATION = re.compile(
    r"不得|不予|严禁|禁止|必须|应当|一律|务必|方可|才(?:能|可)|仅可|只能|不(?:能|可|准)(?:径行)?(?:签|收|办|放行)|"
    r"退回|拒收|拒绝(?:签收|受理)|上报|报请|报上级|重新(?:签[字名]|签收|审批)|补签|退件处理|"
    r"(?:暂停|停止|中止)(?:办理|签收|受理)|(?:须|必须|应|要)经.{0,12}(?:审批|批准|签字|同意)"
)
_OPEN = re.compile(r"^(?:请|尚|仍|还|需要|应|需|待)*(?:核实|确认|核对|查明)?(?:是否|能否|可否)")
_EXCEPTION = re.compile(r"^(?:但|除非|例外|除.{0,36}外|另有规定|特殊情况)")


def _sentences(text: str) -> list[str]:
    return [s.strip() for s in re.split(r"[。！？；;!?\n]+", text) if s.strip()]


def _normal(text: str) -> str:
    text = re.sub(r"^\s*(?:[-*#]+\s*|\d+[.、)）]\s*|(?:办理要求|处理要求|摘要|步骤)[:：]\s*)", "", text)
    return re.sub(r"[\s，,、：:。；;“”‘’\"]", "", unicodedata.normalize("NFKC", text))


def unsupported_obligations(text: str, sources: list[str], *, markers: re.Pattern[str] = _OBLIGATION) -> list[str]:
    """Return affirmative obligations absent as complete, equally scoped source sentences."""
    observed = _sentences(text)
    supplied = {_normal(s) for s in observed}
    supported = set()
    for source in sources:
        statements = _sentences(source)
        for i, statement in enumerate(statements):
            following = statements[i + 1 : i + 2]
            if all(not _EXCEPTION.match(s) or _normal(s) in supplied for s in following):
                supported.add(_normal(statement))
    return [
        s
        for s in observed
        if _normal(s) not in supported
        and any(markers.search(part) and not _OPEN.match(part.strip()) for part in re.split(r"[，,：:]", s))
    ]
