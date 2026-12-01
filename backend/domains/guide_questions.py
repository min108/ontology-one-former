"""Choose one next question from the facts already saved in a member's five-step dossier."""

BOUNDARIES = (
    ("start_event", "什么事情发生时，这项办理就开始了？"),
    ("end_result", "看到什么结果，经办人就可以结束这项办理？"),
    ("scope_in", "本次先核对哪一类业务？"),
    ("goal", "办完这件事，希望解决什么具体问题？"),
)


def question_subject(value: str) -> str:
    return " ".join(value.replace("？", " ").replace("?", " ").split())[:60].rstrip("。")


def boundary(scene: dict) -> tuple[str, str] | None:
    return next(((field, question) for field, question in BOUNDARIES if not (scene.get(field) or "").strip()), None)


def next_question(scene: dict, requirements: list[dict], checks: list[dict]) -> tuple[str, str, str]:
    step = scene["current_step"]
    if scene["lifecycle"] == "merging":
        return "review", "要查看本次送审所依据的试跑和验收记录吗？", "scenario.merge_check"
    if scene["lifecycle"] == "online":
        return "online", "要回看本次上线所采用的依据吗？", "scenario.get"
    if step == 1:
        if missing := boundary(scene):
            return *missing, "scenario.save"
        if not scene["steps"]:
            return "first_step", "开始办理后，经办人先做哪一步？", "scenario.panorama_update"
        for part in scene["steps"]:
            if not part.get("actors"):
                return "actor", f"“{question_subject(part['name'])}”由谁经办？", "scenario.panorama_update"
        if len(scene["steps"]) < 3:
            return "next_step", "按已记录的顺序，接下来还有哪一步？", "scenario.panorama_update"
        return "panorama_ready", "业务全景已经有步骤和经办方，现在开始梳理容易返工的问题吗？", "scenario.advance"
    problems = [row for row in scene["problems"] if row["status"] == "active"]
    if step == 2:
        if problems:
            return "problem_ready", "已登记优先问题，现在明确希望怎样用它来核对业务吗？", "scenario.advance"
        if not scene["steps"]:
            return "revisit_steps", "当前还没有可以挂接问题的办理步骤，先回看业务全景吗？", "scenario.get"
        return "problem", "已登记的办理步骤里，哪一步最容易耽误或返工？", "scenario.problem_save"
    if step == 3:
        usages = [row for row in scene["usages"] if row["status"] == "active"]
        covered = {pid for usage in usages for pid in usage["problem_ids"]}
        for problem in sorted(problems, key=lambda row: (-(row["priority"] or 0), row["id"])):
            if problem["id"] not in covered:
                subject = question_subject(problem["title"])
                return "usage", f"围绕“{subject}”，经办人需要回答哪个问题？", "scenario.usage_save"
        if not problems:
            return "revisit_problems", "当前还没有已登记的业务问题，要回看问题清单吗？", "scenario.get"
        return "usage_ready", "各项问题都有对应的用法，现在核对这些用法的依据吗？", "scenario.advance"
    if step == 4:
        if not requirements:
            return "revisit_usages", "缺口清单尚无对应的用法，先核对希望回答的业务问题吗？", "scenario.get"
        for r in requirements:
            if r["core"] and r["status"] in {"missing", "verify", "drafting"}:
                return "basis", f"可以用哪份原件核对“{question_subject(r['title'])}”？", "scenario.requirement_update"
        return "basis_ready", "核心依据已逐项处理，现在进入试跑验收吗？", "scenario.advance"
    missing = {r["key"] for r in checks if not r["passed"]}
    if not scene["acceptances"]:
        return "trial", "这次实际试跑得到了什么结果？", "scenario.record_acceptance"
    if "questions" in missing:
        return "verify_questions", "哪条必答问题还需要实际试跑来核对？", "scenario.merge_check"
    if "requirements" in missing:
        return "verify_basis", "要回看尚待核对的核心依据吗？", "scenario.gap_analyze"
    if "open" in missing:
        return "resolve_open", "本次验收还有哪些待确认或阻断事项需要办理？", "scenario.get"
    if "trial" in missing:
        return "repeat_trial", "上次试跑留有待核事项，现在重新核对试跑结果吗？", "scenario.record_acceptance"
    return "merge_ready", "试跑和依据均已通过，要将本次验收送交独立审核吗？", "scenario.merge_submit"
