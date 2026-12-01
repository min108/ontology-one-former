"""Independent expected confirmation levels, permissions and example inputs for the guided workbenches."""

S = {"scenario_id": "scene"}
V = {**S, "version": 1}
A = {**V, "ask_id": "ask"}
K = {"skill_id": "skill"}
KV = {**K, "version": 1}
T = {"material_id": "interview"}
GUIDED = {
    "scenario.merge_reopen": ("L2", "scenario.manage", {**V, "summary": "需要补充依据"}),
    "scenario.guide": ("L0", "", S),
    "scenario.gap_analyze": ("L0", "", S),
    "scenario.create_draft": (
        "L1",
        "scenario.build",
        {**V, "usage_id": 1, "kind": "rule", "title": "核对条件", "content": "按已签收的回单逐笔核对。"},
    ),
    "scenario.fill": ("L0", "", S),
    "scenario.merge_check": ("L0", "", S),
    "scenario.ask_inbox": ("L0", "", {}),
    "scenario.guide_record": ("L1", "scenario.contribute", {**V, "text": "检查原话"}),
    "scenario.ask_draft": (
        "L1",
        "scenario.contribute",
        {**V, "assignee_id": "p", "items": [{"question": "何时核对", "why": "明确办理界限"}]},
    ),
    "scenario.ask_send": ("L2", "scenario.contribute", A),
    "scenario.ask_withdraw": ("L2", "scenario.contribute", A),
    "scenario.ask_answer": ("L2", "scenario.contribute", {**A, "item_id": 1, "text": "到账后"}),
    "scenario.ask_forward": ("L2", "scenario.contribute", {**A, "target": "p"}),
    "scenario.ask_extend": ("L2", "scenario.contribute", {**A, "date": "2026-12-04"}),
    "scenario.statement_withdraw": ("L2", "scenario.contribute", {**V, "statement_id": "s", "reason": "核对原件"}),
    "scenario.requirement_update": (
        "L1",
        "scenario.build",
        {**V, "usage_ids": [1], "kind": "rule", "title": "核对条件", "status": "missing"},
    ),
    "scenario.merge_submit": ("L2", "scenario.manage", {**V, "summary": "审核发布候选"}),
    "interview.list": ("L0", "draft.read", {}),
    "interview.get": ("L0", "draft.read", T),
    "interview.record": ("L1", "build.edit", {"title": "采访", "text": "实际原话"}),
    "interview.finish": ("L1", "build.edit", {**T, "version": 1}),
    "skill.workbench": ("L0", "draft.read", {}),
    "skill.package_card": ("L0", "draft.read", K),
    "skill.validate": ("L0", "draft.read", KV),
    "skill.explain_failure": ("L0", "draft.read", KV),
    "skill.export": ("L0", "draft.read", KV),
    "skill.draft": ("L1", "build.edit", {"title": "核对回单"}),
    "skill.submit": ("L2", "build.submit", {**KV, "reason": "按当前测试凭证送审"}),
    "skill.test": ("L2", "build.edit", KV),
    "skill.import_package": ("L1", "build.edit", {"zip_base64": "TQ=="}),
    "skill.repair": (
        "L2",
        "build.edit",
        {
            **K,
            "edit": {
                "expected_version": 1,
                "title": "核对",
                "files": {"SKILL.md": "x"},
                "manifest": {},
                "reason": "复核",
            },
        },
    ),
    "object.suggest": ("L0", "draft.read", {"entity_id": "obj"}),
    "object.adopt_properties": (
        "L2",
        "build.edit",
        {"entity_id": "obj", "dataset_id": "data", "dataset_version": 1, "version": 1, "keys": ["key"]},
    ),
    "authority.list": ("L0", "draft.read", {}),
    "authority.suggest": ("L0", "draft.read", {"text": "业务依据"}),
    "authority.draft": ("L2", "build.edit", {"draft": {"title": "审批", "spec": {}}}),
}
