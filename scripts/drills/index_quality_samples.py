"""Prepare a seeded blind-review index from signed, synthetic construction and guide records."""

from __future__ import annotations

import argparse
import hashlib
import json
import random
from collections import defaultdict
from pathlib import Path

from scripts.drills.capture_quality_samples import SEED, fields, review_fields, save, summary_blocks

CHAINS = ("regulation", "mapping", "interview", "skill", "object")


def live(audits: list[dict]) -> bool:
    return any(a["outcome"] == "success" and a.get("usage", {}).get("model_responses", 0) > 0 for a in audits)


def durable(row: dict, operation: str) -> bool:
    return any(
        t["model"].get("completed_model_calls", 0) and any(r["capability"] == operation for r in t["receipts"])
        for t in row.get("assistant_turns", [])
    )


def eligible(row: dict) -> list[tuple[str, int]]:
    family = row["family"]
    if family == "regulation":
        return [
            ("online_clause", n)
            for n, item in enumerate(row.get("proposal", {}).get("items", []))
            if item["after_data"].get("extraction_mode") == "online" and row.get("recipe_receipt", {}).get("used_model")
        ]
    if family == "mapping" and live(row.get("model_audits", [])):
        receipt = row.get("persisted_recognition", {})
        return [
            ("online_mapping", n)
            for n, item in enumerate(receipt.get("items", []))
            if item["column_name"] not in receipt["failed_columns"]
        ]
    if family == "interview":
        if live(row.get("model_audits", [])):
            return [("experience_analysis", i) for i in range(len(row.get("generated_candidates", [])))]
        if row.get("persisted_item_after", {}).get("decision") == "edited" and durable(row, "changeset.decide_items"):
            return [("experience_edit", 0)]
    if family == "skill" and live(row.get("authoring_model_receipts", [])) and row.get("persisted_draft"):
        return [("skill_package", 0)]
    if family == "object" and durable(row, "element.update_draft"):
        return [("object_summary", 0)]
    if family == "object" and (saved := row.get("editor_receipt")):
        draft = row["persisted_draft"]
        if (
            any(
                t["model"].get("completed_model_calls") and saved["summary"] in summary_blocks(t)
                for t in row["assistant_turns"]
            )
            and saved["summary"] == draft["summary"] == row["signed_adoption_arguments"]["summary"]
            and draft["version"] > row["signed_revision_before"]["version"]
        ):
            return [("object_editor", 0)]
    return []


def compact(row: dict, kind: str, index: int) -> dict:
    turns = row.get("assistant_turns", [])
    record = {
        "样本原材料编号": row["id"],
        "建设链": row["family"],
        "商用模型": row["model"],
        "签入经办人": row["signed_user"],
        "原材料": row["source"],
        "用户任务": [t["user_task"] for t in turns] if turns else [row["user_task"]],
        "助手办理回执": turns,
    }
    if kind == "online_clause":
        record.update(
            模型用途="建设助手拟办，确认后配方 A 在线提炼条目，产品在原文版本内定位引文。",
            产品产物=row["proposal"]["items"][index],
            产品回执=fields(
                row["recipe_receipt"],
                "id status stage stage_message changeset_id used_model degraded created_at finished_at",
            ),
        )
    elif kind == "online_mapping":
        observed = row["persisted_recognition"]
        record.update(
            模型用途="台账工作台在线字段识别，产品保存一份等待人工复核的识别回执。",
            产品产物=observed["items"][index],
            标准项原件=row["standard_records"],
            模型完成回执=row["model_audits"],
            产品回执=fields(
                observed,
                "id sheet_name dataset_version mode model state failed_columns applied_columns "
                "workflow_version input_scope created_at",
            ),
        )
    elif kind == "experience_analysis":
        record.update(
            模型用途="经验工作台对签入叙述进行在线分析，保存经验点与原文位置。",
            产品产物=row["generated_candidates"][index],
            原文版本=row["original"],
            原文分段=row["chunks"],
            模型完成回执=row["model_audits"],
            产品回执=row["analysis_receipt"],
        )
    elif kind == "experience_edit":
        record.update(
            模型用途="访谈工作台先按原话形成条目，建设助手再根据经办人要求拟定编辑内容，经确认后写入条目。",
            产品产物=row["persisted_item_after"],
            原文版本=row["signed_original"],
            编辑前=next(i for i in row["proposal"]["items"] if i["id"] == row["persisted_item_after"]["id"]),
        )
    elif kind == "skill_package":
        generated = row["generated_proposal"]
        record.update(
            模型用途="技能工作台在线起草候选文件与清单，经办人采用后保存到草稿版本。",
            产品产物=fields(generated, "summary files manifest"),
            模型完成回执=row["authoring_model_receipts"],
            产品验证回执=row["validation_receipt"],
            产品回执=fields(generated, "request_id base_version base_digest retention")
            | fields(row["persisted_draft"], "digest package_revision last_test"),
            已保存版本=fields(row["persisted_draft"]["entity"], "id title version status summary"),
        )
    elif kind == "object_summary":
        record.update(
            模型用途="建设助手依据签入的办理说明拟定对象修订摘要，经办人确认后从对象草稿重新读取。",
            修订前=row["signed_revision_before"],
            产品产物=row["persisted_draft"],
        )
    elif kind == "object_editor":
        record.update(
            模型用途="建设助手起草摘要正文，经办人在要素编辑入口逐字采用；重新读取对象草稿得到已保存版本。",
            修订前=row["signed_revision_before"],
            产品产物=row["persisted_draft"],
            编辑页签入参数=row["signed_adoption_arguments"],
            编辑页办理回执=row["editor_receipt"],
        )
    else:
        raise ValueError("Unknown acquisition route")
    return record


def json_lines(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    data = "".join(json.dumps(review_fields(row), ensure_ascii=False, separators=(",", ":")) + "\n" for row in rows)
    temp = path.with_suffix(".tmp")
    temp.write_text(data, encoding="utf-8")
    temp.replace(path)


def build(root: Path, source_commit: str) -> None:
    inventory, samples, counts = [], {}, {}
    by_family = {name: defaultdict(list) for name in CHAINS}
    population = dict.fromkeys(CHAINS, 0)
    review = root / "review"
    for path in sorted((root / "builder").glob("*/*.json")):
        raw = json.loads(path.read_text(encoding="utf-8"))
        row = review_fields(raw)
        if raw != row:
            save(path, row)
        family = row["family"]
        choices = eligible(row)
        relative = str(path.relative_to(root))
        inventory.append(
            {
                "原材料编号": row["id"],
                "建设链": family,
                "原始取样记录": relative,
                "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                "可抽取实物数": len(choices),
                "采集事件": row.get("collection_error"),
                "模型请求结果": row.get("authoring_http", row.get("recognition_http")),
                "助手终态": [turn.get("final_status") for turn in row.get("assistant_turns", [])],
            }
        )
        population[family] += len(choices)
        for kind, i in choices:
            by_family[family][row["id"]].append((relative, kind, i, row))
    for family in CHAINS:
        output = []
        sources = sorted(by_family[family])
        random.Random(f"{SEED}/review/{family}").shuffle(sources)
        for ident in sources[:12]:
            pool = by_family[family][ident]
            relative, kind, i, row = random.Random(f"{SEED}/review/{family}/{ident}").choice(pool)
            output.append({"完整记录": relative, **compact(row, kind, i)})
        name = family + ".jsonl"
        json_lines(review / name, output)
        counts[family] = {
            "模型实物总数": population[family],
            "有实物的不同原材料数": len(sources),
            "抽取数": len(output),
        }
        samples[family] = ["review/" + name, [r["样本原材料编号"] for r in output]]
    guides = []
    for path in sorted((root / "guide").glob("*.json")):
        raw = json.loads(path.read_text(encoding="utf-8"))
        row = review_fields(raw)
        if row != raw:
            save(path, row)
        relative = str(path.relative_to(root))
        inventory.append(
            {"向导任务": row["id"], "原始取样记录": relative, "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
        )
        if not row.get("assistant", {}).get("model", {}).get("completed_model_calls"):
            continue
        guides.append(
            {
                "样本编号": row["id"],
                "完整记录": relative,
                "商用模型": row["model"],
                "签入经办人": row["signed_user"],
                "模型用途": "商用模型拟办或答复，向导根据签入场景计算下一问及备选输入。"
                "写入以实际确认回执与后续档案为准。",
                "起始档案": row["source"],
                "办理前向导": row["guide_before"],
                "用户任务及实际答复": row["assistant"],
                "办理后向导": row["guide_after"],
                "办理后签入档案": row["signed_dossier_after"],
            }
        )
    random.Random(f"{SEED}/review/guide").shuffle(guides)
    json_lines(review / "guide.jsonl", guides)
    samples["guide"] = ["review/guide.jsonl", [row["样本编号"] for row in guides]]
    save(
        root / "construction-guide-index.json",
        {
            "受验产品提交": source_commit,
            "随机种子": SEED,
            "数据性质": "全部业务输入为合成样例。",
            "取样框": "公开建设库 60 份分链原材料及另行签入的合成原材料。公开向导 39 项助手任务和 3 项真实起草任务。"
            "两项成员问卷没有商用模型回合，在排除目录中单独列出。",
            "抽样办法": "全部返回的模型实物按建设链、原材料编号分层。将不同原材料编号排序，"
            "用固定种子打乱后抽十二份，"
            "再用相同种子和材料编号在该份的全部模型实物中均匀抽一条。"
            "向导收录所有已调用真实模型的任务，包括拒绝、部分执行及无业务回执的回合。",
            "实物口径": "建设链保留在线提炼的制度条目、线上识别的台账字段、模型提炼或实际保存的经验修订、"
            "工作台生成并保存的技能包和模型起草且已保存的对象修订摘要。"
            "准备材料、单独查阅、规则列建议、仅有拟办及调用失败在完整采集记录中保留。",
            "分链数量": counts,
            "向导回合数": len(guides),
            "抽样文件与顺序": samples,
            "盲核文件 SHA256": {
                filename: hashlib.sha256((root / filename).read_bytes()).hexdigest() for filename, _ in samples.values()
            },
            "排除目录": [
                {"公开题": name, "入口": "签入成员问卷"} for name in ("colleague-account", "contributor-question")
            ],
            "全部原始采集记录": inventory,
        },
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--source-commit", required=True)
    args = parser.parse_args()
    build(args.root, args.source_commit)
