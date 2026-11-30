"""Five-part analyst answers use the same current grants as every visible source receipt."""

from backend import db
from backend.assistant import analysis
from backend.security.context import Principal


def for_run(receipts: list[dict]) -> dict:
    available = [r for r in receipts if r.get("status") != "unavailable"]
    facts = []
    limited = []
    basis = []
    for r in available:
        summary = r.get("summary", {})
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
        counts = summary.get("counts")
        if isinstance(counts, dict):
            facts.extend(
                {"label": analysis.OUTCOMES.get(k, k), "value": v} for k, v in counts.items() if k in analysis.OUTCOMES
            )
            if counts.get("needs_review"):
                limited.append("待核实记录需返回台账确认，单列于不符记录之外。")
        elif summary.get("row_count") is not None:
            facts.append({"label": "本次结果", "value": summary["row_count"]})
        elif r.get("row_count") is not None:
            facts.append({"label": "匹配记录", "value": r["row_count"]})
        elif summary.get("total") is not None:
            facts.append({"label": "匹配内容", "value": summary["total"]})
        for item in summary.get("items", [])[:5]:
            if isinstance(item, dict) and item.get("title"):
                facts.append({"label": "已发布内容", "value": item["title"]})
        for k in ("value", "result"):
            if type(summary.get(k)) in {int, float}:
                facts.append({"label": "执行结果", "value": summary[k]})
    if len(available) < len(receipts):
        limited.append("部分历史依据的授权或版本已变化，已隐藏对应结果。")
    limited.append("仅覆盖当前工作区及本人获准使用的来源，其他机构和未发布内容不计入。")
    if not basis:
        conclusion = "本次没有可核验的查询依据，暂不能给出业务结论。"
    elif any(x["label"] == "不符" for x in facts):
        conclusion = (
            "本次规则核对中，"
            + "，".join(f"{x['label']} {x['value']} 条" for x in facts if x["label"] in analysis.OUTCOMES.values())
            + "。"
        )
    elif facts:
        first = facts[0]
        conclusion = f"{first['label']}：{first['value']}。"
    else:
        conclusion = "已取得本次业务操作的回执，可按执行时点和来源版本复查。"
    return {
        "conclusion": conclusion,
        "facts": facts[:20],
        "sources": basis,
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
