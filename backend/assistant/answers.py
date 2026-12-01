"""Five-part analyst answers use the same current grants as every visible source receipt."""

import re
from decimal import Decimal, InvalidOperation

from backend import db
from backend.assistant import analysis
from backend.security.context import Principal


def asks_for_scope(message: dict) -> bool:
    explicit = message.get("request")
    if isinstance(explicit, dict) and explicit.get("capability") == "rule.evaluate":
        return True
    return bool(
        re.search(
            r"(?:达到|满足|超过|进入).{0,14}(?:门槛|阈值|适用条件|适用范围)|"
            r"(?:门槛|适用条件|适用范围).{0,12}(?:多少|几笔|几份|几条)|(?:多少|几笔|几份|几条).{0,12}(?<!不)适用",
            message.get("text", ""),
        )
    )


def requested_money_unit(message: dict) -> str | None:
    text = message.get("text") or ""
    units = set(
        re.findall(
            r"(?:多少|换算为|换算成|折合|折算为|单位为|"
            r"(?:以|按)(?=\s*(?:万元|元)(?:人民币)?\s*(?:为?单位|计[算价量]|[显展表列]示|口径|统计|[，。！？、,.!?]|$)))"
            r"\s*(万元|元)(?!素|件|数据)(?:人民币)?",
            text,
        )
    )
    return units.pop() if len(units) == 1 else None


def money_display(fact: dict, requested: str | None) -> str:
    value, unit = fact["value"], fact.get("unit", "")
    original = f"{value}{unit}"
    if (unit, requested) not in {("元", "万元"), ("万元", "元")}:
        return original
    try:
        number = Decimal(str(value))
    except InvalidOperation:
        return original
    if not number.is_finite() or abs(number.adjusted()) > 100:
        return original
    sign, digits, exponent = number.as_tuple()
    converted = format(Decimal((sign, digits, exponent + (-4 if unit == "元" else 4))), "f")
    if "." in converted:
        converted = converted.rstrip("0").rstrip(".")
    return f"{converted}{requested}（原回执 {original}）"


def for_run(receipts: list[dict], *, include_rule_scope: bool = False, money_unit: str | None = None) -> dict:
    available = [r for r in receipts if r.get("status") != "unavailable"]
    facts = []
    limited = []
    basis = []
    locations = []
    excerpts = []
    rule_results = []
    for r in available:
        summary = r.get("summary", {})
        first_fact = len(facts)
        if summary.get("receipt", {}).get("truncated") or r.get("truncated") or summary.get("truncated"):
            limited.append("来源达到扫描或展示上限，当前数字仅覆盖已读取的部分。")
        basis.append(
            {
                "receipt_id": r["id"],
                "capability": r["capability"],
                "as_of": r.get("as_of"),
                "sources": r.get("sources", []),
            }
        )
        for position in summary.get("row_locations", []):
            outcome = analysis.OUTCOMES.get(position.get("outcome"))
            locations.append({**position, "outcome": outcome, "receipt_id": r["id"]})
        excerpts.extend({**excerpt, "receipt_id": r["id"]} for excerpt in summary.get("excerpts", []))
        if summary.get("definition"):
            facts.append({"label": "当时有效的定义", "value": summary["definition"]})
        if summary.get("edition", {}).get("notice"):
            limited.append(summary["edition"]["notice"])
        counts = summary.get("counts")
        aggregate = summary.get("aggregation")
        if pair := summary.get("pair_window"):
            facts.append(
                {"subject": summary.get("subject"), "label": "疑似重复记录", "value": pair["pairs"], "unit": "对"}
            )
            limited.append(
                "按同一绑定内的"
                + "、".join(pair["same_fields"])
                + f"逐项相同且{pair['date_field']}相隔不超过 {pair['within_days']} 日核对。"
            )
            if pair["missing_rows"]:
                limited.append(f"{pair['missing_rows']} 条记录缺少配对字段或日期，须回到台账核实。")
        elif isinstance(aggregate, dict):
            facts.extend(dict(fact) for fact in aggregate["facts"])
            if not aggregate["groups"]:
                facts.append({"label": "匹配分组", "value": 0})
            if aggregate["limited"]:
                limited.append("分组或取值超过答复的展示范围，可打开结果表查看。")
        elif isinstance(counts, dict):
            scope = summary.get("rule_scope") or {}
            title = scope.get("title")
            description = "，".join(
                f"{analysis.OUTCOMES[k]} {v} 条" for k, v in counts.items() if k in analysis.OUTCOMES
            )
            rule_results.append((f"按《{title}》核对" if title else "本次规则核对中") + "，" + description + "。")
            facts.extend(
                {"label": analysis.OUTCOMES[k], "value": v} for k, v in counts.items() if k in analysis.OUTCOMES
            )
            if include_rule_scope and type(scope.get("met")) is int:
                label = "满足适用条件" + (f"（{scope['condition']}）" if scope.get("condition") else "")
                facts.append({"label": label, "subject": title, "value": scope["met"], "unit": "条"})
                rule_results[-1] = f"本次满足适用条件的记录有 {scope['met']} 条。" + rule_results[-1]
                if scope.get("unknown"):
                    limited.append(f"另有 {scope['unknown']} 条记录的适用条件待核实。")
            if counts.get("needs_review"):
                limited.append("待核实记录需返回台账确认，单列于不符记录之外。")
        elif summary.get("row_count") is not None:
            facts.append({"label": "本次结果", "value": summary["row_count"]})
        elif r.get("row_count") is not None:
            facts.append(
                {
                    "label": "匹配记录",
                    "value": r["row_count"],
                    **({"subject": summary["subject"]} if summary.get("subject") else {}),
                }
            )
        elif summary.get("total") is not None:
            facts.append({"label": "匹配内容", "value": summary["total"]})
        for item in (summary.get("items", []) if aggregate is None else [])[:5]:
            if isinstance(item, dict) and item.get("title"):
                facts.append({"label": "已发布内容", "value": item["title"]})
        for k in ("value", "result"):
            if type(summary.get(k)) in {int, float}:
                facts.append({"label": "执行结果", "value": summary[k]})
        for fact in facts[first_fact:]:
            fact["receipt_id"] = r["id"]
            if money_unit and fact.get("unit") in {"元", "万元"} and fact["unit"] != money_unit:
                display = money_display(fact, money_unit)
                if display != f"{fact['value']}{fact['unit']}":
                    fact["display_amount"] = display
    if len(facts) > 20:
        limited.append("本轮结论涉及多项数据，完整结果可在各查询依据中查看。")
    if len(available) < len(receipts):
        limited.append("部分历史依据的授权或版本已变化，已隐藏对应结果。")
    limited.append("仅覆盖当前工作区及本人获准使用的来源，其他机构和未发布内容不计入。")
    if not basis:
        conclusion = "本次没有可核验的查询依据，暂不能给出业务结论。"
    elif all(r["capability"] == "semantic.search" and r["summary"].get("total") == 0 for r in available):
        conclusion = "已检索本人可见的已发布内容，暂未找到足够依据。可以用制度名或原话重新查找。"
    elif rule_results:
        conclusion = "".join(rule_results)
    elif excerpts and all(
        r["capability"] in {"semantic.search", "semantic.describe", "evidence.trace"} for r in available
    ):
        passage = excerpts[0]
        conclusion = f"《{passage['title']}》的原文记载“{passage['text']}”。"
    elif facts:
        first = next((f for f in facts if f.get("unit") or f.get("subject")), facts[0])
        if money_unit:
            first = next((f for f in facts if f.get("display_amount") or f.get("unit") == money_unit), first)
        subject = first.get("subject")
        label = f"{subject}的{first['label']}" if subject else first["label"]
        conclusion = f"{label}为 {money_display(first, money_unit)}。"
    else:
        conclusion = "已取得本次业务操作的回执，可按执行时点和来源版本复查。"
    return {
        "conclusion": conclusion,
        "facts": facts[:20],
        "sources": basis,
        "row_locations": locations[:20],
        "excerpts": excerpts[:8],
        "limitations": list(dict.fromkeys(limited)),
        "next": ["analysis" if basis else "search", "feedback", "save_question"],
    }


def record(conn: db.Connection, person: Principal, run: dict) -> None:
    from backend.domains.feedback import event

    row = conn.execute("SELECT assistant FROM ag_conversations WHERE id=?", (run["conversation_id"],)).fetchone()
    if not row or row["assistant"] != "analyst":
        return
    steps = [r[0] for r in conn.execute("SELECT capability_id FROM ag_steps WHERE run_id=? ORDER BY seq", (run["id"],))]
    kind = (
        "check_run"
        if "rule.evaluate" in steps
        else "analysis"
        if any(s.startswith("analysis.") for s in steps)
        else "qa"
    )
    event(
        conn,
        person,
        kind,
        {"qa": "已完成一次应用问答", "analysis": "已完成一次数据分析", "check_run": "已完成一次规则核对"}[kind],
        {"conversation_id": run["conversation_id"], "run_id": run["id"]},
        rid=run["id"],
    )
