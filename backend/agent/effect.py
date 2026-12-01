"""Compare work estimates, original files and the signed product against one frozen synthetic question set."""

import argparse
import html
import json
import os
import subprocess
import tempfile
from contextlib import ExitStack
from datetime import UTC, datetime
from pathlib import Path
from statistics import median
from time import monotonic

from backend.agent import effect_basis
from backend.agent import effect_scoring as scoring

ROOT = Path(__file__).resolve().parents[2]
PACK = ROOT / "demo/packs/group-demo"
NOTICE = "基于合成数据；人工用时为估算，不代表真实机构的业务成效。"


def write_json(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, delete=False) as stream:
        temp = Path(stream.name)
        try:
            stream.write(json.dumps(value, ensure_ascii=False, indent=2) + "\n")
        except BaseException:
            temp.unlink(missing_ok=True)
            raise
    os.replace(temp, path)


def replay(arm: str, question: dict, scripts: dict) -> tuple[dict, dict, dict]:
    key = question["id"]
    record = scripts["answers"][key] | scripts["overrides"].get(arm, {}).get(key, {})
    refs = {}
    cited = []
    for n, file in enumerate(record["sources"], 1):
        ident = f"MOCK-{arm}-{n}"
        cited.append(ident)
        if file not in [r["file"] for r in question["expected"]["basis"]]:
            continue
        support = next((s for s in record["paragraphs"] if "第二条" in s), "")
        refs[ident] = {"files": [file], "support": support, "valid": True}
    return (
        {"completed": True, "paragraphs": record["paragraphs"], "facts": record["facts"], "citations": cited},
        refs,
        {"mode": "scripted_replay"},
    )


def percent(numerator: int, denominator: int) -> float | None:
    return round(100 * numerator / denominator, 2) if denominator else None


def metrics(rows: list[dict], arm: str, live: bool) -> dict:
    if arm == "A":
        return {
            "questions": len(rows),
            "median_steps": median(r["A"]["step_count"] for r in rows),
            "estimated_median_minutes": median(r["A"]["estimated_minutes"] for r in rows),
        }
    results = [r[arm] for r in rows]
    nums = [hit for r in results for hit in r["score"]["numbers"]]
    unknown = [r["score"]["unverified"] for r in results if r["score"]["unverified"] is not None]
    candidates = [r for r in results if r["score"]["unsupported_candidates"]]
    reviewed = [r["review"] for r in results if r.get("review")]
    completed = [r for r in results if r["score"]["answered"]]
    return {
        "questions": len(results),
        "answered": len(completed),
        "correct_pct": percent(sum(r["score"]["correct"] for r in results), len(results)),
        "numeric_pct": percent(sum(nums), len(nums)),
        "numeric_count": len(nums),
        "basis_pct": percent(sum(r["score"]["basis_correct"] for r in results), len(results)),
        "unverified_pct": percent(sum(unknown), len(unknown)),
        "unverified_questions": len(unknown),
        "candidate_questions": len(candidates),
        "reviewed_questions": len(reviewed),
        "fabrication_pct": percent(sum(r["outcome"] == "unsupported" for r in reviewed), len(results))
        if len(reviewed) == len(results)
        else None,
        "median_seconds": round(median(r["seconds"] for r in completed), 3) if live and completed else None,
        "median_user_actions": median(r["runtime"].get("user_actions", 1) for r in completed)
        if live and completed
        else None,
    }


def render(report: dict) -> str:
    esc = html.escape
    head = (
        '<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>合成业务效果对照</title>'
        "<main><h1>合成业务效果对照</h1>"
    )
    body = [
        head,
        "<p>" + esc(report["notice"]) + "</p>",
        "<p>" + esc("运行方式 " + report["runtime"] + "　模型 " + (report["model"] or "脚本回放或人工估算")) + "</p>",
    ]
    if "A" in report["metrics"]:
        a = report["metrics"]["A"]["all"]
        body.append(f"<p>人工估算中位数为 {a['median_steps']} 步，{a['estimated_median_minutes']} 分钟。</p>")
    if review := report.get("review"):
        body.append(
            "<p>"
            + esc(
                ("实施方逐题复查" if review["role"] == "implementation" else "独立核查员逐题复核")
                + " · "
                + review["reviewer"]
            )
            + "</p>"
        )
    body.append(
        "<table><caption>按实际运行方式及用法核对</caption><thead><tr><th>配置</th><th>用法</th><th>完成/题数</th><th>答对率</th><th>数值准确率</th><th>依据正确率</th><th>待核实识别率</th><th>含程序候选的题数</th><th>编造率</th></tr></thead><tbody>"
    )
    labels = {"all": "全部", "basis": "查依据", "check": "做核对", "compute": "算数据", "experience": "给经验提示"}
    for arm, groups in report["metrics"].items():
        if arm == "A":
            continue
        for kind, data in groups.items():
            cells = [
                arm,
                labels[kind],
                str(data["answered"]) + "/" + str(data["questions"]),
                *(
                    str(data[k]) + "%" if data[k] is not None else "无适用题"
                    for k in ("correct_pct", "numeric_pct", "basis_pct", "unverified_pct")
                ),
                str(data["candidate_questions"]),
                str(data["fabrication_pct"]) + "%" if data["fabrication_pct"] is not None else "待逐题复核",
            ]
            body.append("<tr>" + "".join("<td>" + esc(c) + "</td>" for c in cells) + "</tr>")
    body.append("</tbody></table><h2>逐题原始结果</h2>")
    for q in report["cases"]:
        body.append(
            "<details><summary>"
            + esc(q["id"] + "　" + q["question"])
            + "</summary><pre>"
            + esc(json.dumps(q, ensure_ascii=False, indent=2))
            + "</pre></details>"
        )
    return "".join(body) + "</main></html>"


def run(runtime: str, configs: list[str], output: Path, selected: str | None = None) -> dict:
    questions, definitions, manifest = scoring.checked_cases(PACK)
    if not configs or set(configs) - {"A", "B", "C"} or len(set(configs)) != len(configs):
        raise ValueError("请选择 A、B、C 中的一项或多项配置")
    if selected:
        questions = [q for q in questions if q["id"] == selected]
        if len(questions) != 1:
            raise ValueError("题号不存在")
    live = runtime == "live"
    scripts = {} if live else scoring.load_json(ROOT / "mock/effect/replay.json")
    report = {
        "runtime": runtime,
        "model": None,
        "profile": "fast",
        "started_at": datetime.now(UTC).isoformat(),
        "pack": manifest["version"],
        "pack_sha256": scoring.checksum(PACK / "manifest.json"),
        "retained_sources": scoring.retained_sources(PACK),
        "questions_sha256": scoring.checksum(PACK / "effect/questions.yaml"),
        "basis_policy_sha256": scoring.checksum(PACK / effect_basis.POLICY),
        "notice": NOTICE,
        "cases": [],
    }
    if (ROOT / ".git").exists():
        report["source_commit"] = subprocess.check_output(
            ["git", "-C", str(ROOT), "rev-parse", "HEAD"], text=True
        ).strip()
        report["worktree_modified"] = bool(
            subprocess.check_output(["git", "-C", str(ROOT), "status", "--porcelain"], text=True).strip()
        )
    with ExitStack() as stack:
        world = None
        if live and any(a in configs for a in ("B", "C")):
            from backend import skill_harness
            from backend.agent import effect_live

            config = skill_harness._configuration()
            if not config["api_key"]:
                raise RuntimeError("真实对照需要已配置的模型")
            report["model"] = config["model"]
            world = effect_live.World(stack, install="C" in configs)
        for question in questions:
            row = {k: question[k] for k in ("id", "usage", "org", "question")}
            if "A" in configs:
                row["A"] = scoring.manual_estimate(question, definitions)
            for arm in (a for a in ("B", "C") if a in configs):
                start = monotonic()
                try:
                    if not live:
                        answer, refs, details = replay(arm, question, scripts)
                    elif arm == "B":
                        answer, refs, details = effect_live.original_answer(world.raw_actor, PACK, question)
                    else:
                        answer, refs, details = effect_live.product_answer(world, PACK, question)
                except Exception as err:
                    if not live:
                        raise
                    answer, refs, details = {}, {}, {"error": effect_live.error_code(err)}
                row[arm] = {
                    "answer": answer,
                    "receipts": refs,
                    "runtime": details,
                    "seconds": details.get("answer_seconds", round(monotonic() - start, 3)) if live else None,
                    "score": scoring.score(question, answer, refs),
                }
            report["cases"].append(row)
            write_json(output / "partial.json", report)
        if world is not None and skill_harness._configuration()["model"] != report["model"]:
            raise RuntimeError("两种配置所用模型发生变化，请重新比较")
    report["finished_at"] = datetime.now(UTC).isoformat()
    report["metrics"] = {
        a: {
            kind: metrics([r for r in report["cases"] if kind == "all" or r["usage"] == kind], a, live)
            for kind in ("all", *scoring.USAGES)
            if kind == "all" or any(r["usage"] == kind for r in report["cases"])
        }
        for a in configs
    }
    write_json(output / "summary.json", report)
    (output / "report.html").write_text(render(report), encoding="utf-8")
    (output / "partial.json").unlink(missing_ok=True)
    if live and not selected:
        from backend.domains.showcase_effect import publication

        published = publication(report)
        if published:
            write_json(ROOT / "data/effect/latest.json", published)
    return report


def main(argv: list[str]) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--runtime", choices=("mock", "live"))
    mode.add_argument("--review-report", type=Path)
    parser.add_argument("--make-review", type=Path)
    parser.add_argument("--adjudication", type=Path)
    parser.add_argument("--config", default="A,B,C")
    parser.add_argument("--case")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)
    output = args.output or ROOT / "data/effect" / datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
    if args.review_report:
        from backend.agent import effect_review

        raw = scoring.load_json(args.review_report)
        if bool(args.make_review) == bool(args.adjudication):
            parser.error("复核须选择生成表格或导入一份完整判定。")
        if args.make_review:
            if args.make_review.exists():
                parser.error("请选择新的复核表文件名。")
            write_json(args.make_review, effect_review.template(raw))
            return
        if (output / "summary.json").resolve() == args.review_report.resolve():
            parser.error("请选择单独目录以保留本次原始答复。")
        report = effect_review.apply(raw, scoring.load_json(args.adjudication), PACK)
        for arm in ("B", "C"):
            for kind in report["metrics"][arm]:
                group = [r for r in report["cases"] if kind == "all" or r["usage"] == kind]
                report["metrics"][arm][kind] = metrics(group, arm, True)
        write_json(output / "summary.json", report)
        (output / "report.html").write_text(render(report), encoding="utf-8")
        from backend.domains.showcase_effect import publication

        if published := publication(report):
            write_json(ROOT / "data/effect/latest.json", published)
    else:
        if args.adjudication or args.make_review:
            parser.error("生成或导入逐题复核需选择原始报告。")
        report = run(args.runtime, args.config.split(","), output, args.case)
    print(json.dumps({k: v["all"] for k, v in report["metrics"].items()}, ensure_ascii=False))
