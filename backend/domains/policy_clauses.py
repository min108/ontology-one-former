"""Recognize only unambiguous document furniture; mixed operative clauses stay reviewable."""

import re
import unicodedata

NUMBER = r"[\u3007零一二三四五六七八九十百千两0-9]+"
DOCUMENT = r"(?:本|该)(?:办法|细则|规定|制度|规则|指引|通知|规程|方案)"
OPERATIVE = re.compile(r"应当|必须|不得|严禁|须(?:经|由|于|在|向|提交|提供)|需(?:在|经|向|提供)|负责(?:审核|审批|办理)")
ARTICLE = re.compile(rf"^第{NUMBER}条\s*")
CHAPTER = re.compile(rf"^第{NUMBER}[章节目编篇][ \t　]*[^，。；;！？\n]{{0,28}}$")
TITLE = re.compile(
    r"^[^，。；;：:\n]{2,48}(?:管理办法|实施细则|工作规程|管理规定|管理制度|工作指引)(?:[（(](?:修订|试行|暂行)[）)])?$"
)
PURPOSE = re.compile(rf"^为(?:了)?[^。；;]{{1,220}}(?:特|专门)?(?:制定|制订){DOCUMENT}$")
INTERPRETATION = re.compile(
    rf"^(?:{DOCUMENT}(?:的解释权归|由).{{1,42}}(?:所有|负责解释)|.{{1,42}}负责{DOCUMENT}的解释(?:工作)?)$"
)
EFFECT = re.compile(
    rf"^(?:{DOCUMENT})?(?:自|于)(?:发布之日|公布之日|印发之日|颁布之日|\d{{4}}年\d{{1,2}}月\d{{1,2}}日)(?:起)?(?:施行|执行|生效|实施)$"
)


def heading(text: str) -> bool:
    value = text.strip().strip("# ").strip("《》")
    return bool(not OPERATIVE.search(value) and (CHAPTER.fullmatch(value) or TITLE.fullmatch(value)))


def informational(text: str) -> bool:
    lines = [ARTICLE.sub("", part.strip()) for part in re.split(r"[。；;！？\n]+", text) if part.strip()]
    return bool(lines) and all(
        not OPERATIVE.search(line)
        and (heading(line) or PURPOSE.fullmatch(line) or INTERPRETATION.fullmatch(line) or EFFECT.fullmatch(line))
        for line in lines
    )


def proposition(entry: dict, quotes: list[dict]) -> tuple:
    def clean(value: str) -> str:
        return re.sub(r"\s+", "", unicodedata.normalize("NFKC", value).strip(" 。；;"))

    # Two separate requirements can legitimately quote the same complete article.
    fields = tuple(clean(str(entry.get(k) or "")) for k in ("content", "scope", "exceptions", "valid_from", "valid_to"))
    conditions = tuple(sorted(clean(str(v)) for v in entry.get("conditions", [])))
    return entry["kind"], fields, conditions, tuple(sorted((q["chunk_id"], clean(q["quote"])) for q in quotes))
