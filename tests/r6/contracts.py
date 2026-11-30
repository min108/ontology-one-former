"""Independent page contracts for construction and review operations."""

SCENE = {"scenario_id": "SCN-test"}
V = {**SCENE, "version": 1}
B = {"entity_id": "dataset", "version": 1}
T = {**SCENE, "task_id": "task"}
TV = {**T, "version": 1}
# Each row describes a public declaration, even when its local members-only scope is empty.
CONSTRUCTION = {
    "changeset.set_state": ("L2", "build.edit", {"changeset_id": "draft", "action": "abandon", "token": "a" * 64}),
    "scenario.historical": ("L0", "build.edit", {}),
    "source.list": ("L0", "", {}),
    "source.get": ("L0", "", {"entity_id": "material"}),
    "source.read_text": ("L0", "", {"entity_id": "material"}),
    "source.upload": ("L1", "source.submit", {"kind": "material", "token": "synthetic-file-token"}),
    "dataset.profile": ("L0", "draft.read", {"entity_id": "dataset"}),
    "dataset.rows": ("L0", "draft.read", {"entity_id": "dataset"}),
    "dataset.field_candidates": ("L0", "draft.read", {"entity_id": "dataset", "column": "amount"}),
    "dataset.match_columns": ("L1", "build.edit", B),
    "dataset.confirm_grain": ("L1", "build.edit", {**B, "grain": "一笔合同"}),
    "dataset.confirm_column": ("L1", "build.edit", {**B, "column": "amount", "state": "excluded", "reason": "参考"}),
    "dataset.publish": ("L2", "build.submit", B),
    "workflow.next_actions": ("L0", "", {}),
    "recipe.cancel": ("L2", "build.edit", {"run_id": "run"}),
    "recipe.resume": ("L1", "build.edit", {"run_id": "run"}),
    "review.work": ("L0", "draft.read", {}),
    "review.mapping_decide": (
        "L3",
        "review.decide",
        {"source_id": "src", "mapping_id": "map", "version": 1, "decision": "reject", "reason": "说明"},
    ),
    "scenario.list": ("L0", "", {}),
    "scenario.get": ("L0", "", SCENE),
    "scenario.propose": ("L1", "scenario.propose", {"title": "合同", "proposition": "办理合同"}),
    "scenario.save": (
        "L1",
        "scenario.build",
        {**V, "proposition": "合同", "goal": "核对", "scope_in": "采购", "start_event": "签订", "end_result": "归档"},
    ),
    "scenario.panorama_update": ("L1", "scenario.build", {**V, "steps": [{"key": "sign", "name": "签订"}]}),
    "scenario.problem_save": ("L1", "scenario.build", {**V, "title": "到期吗", "step_keys": ["sign"], "priority": 1}),
    "scenario.usage_save": (
        "L1",
        "scenario.build",
        {
            **V,
            "problem_ids": [1],
            "question": "是否到期",
            "usage_type": "check",
            "acceptance": "列出编号",
            "human_decisions": "经办人决定",
        },
    ),
    "scenario.open_item_save": ("L1", "scenario.build", {**V, "description": "核对"}),
    "scenario.advance": ("L2", "scenario.build", {**V, "next_step": 2}),
    "scenario.decide": ("L2", "scenario.manage", {**V, "context": "到期", "text": "先核对"}),
    "scenario.member_invite": ("L2", "scenario.manage", {**V, "user_id": "other"}),
    "scenario.member_remove": ("L2", "scenario.manage", {**V, "user_id": "other"}),
    "scenario.ref_add": ("L1", "scenario.build", {**V, "entity_id": "material"}),
    "scenario.followup_save": ("L1", "scenario.build", {**V, "title": "跟进", "owner_user_id": "other"}),
    "scenario.migrate_project": ("L2", "build.edit", {"project_id": "project", "version": 1}),
    "scenario.record_acceptance": ("L2", "scenario.manage", {**V, "trial": "人工核对"}),
    "scenario.task_create": (
        "L1",
        "scenario.build",
        {**V, "title": "核对", "instruction": "按原文核对", "task_type": "material", "owner_user_id": "other"},
    ),
    "scenario.owner_transfer": ("L2", "scenario.contribute", {**V, "user_id": "other"}),
    "scenario.leave": ("L1", "scenario.contribute", V),
    "scenario.task_get": ("L0", "", T),
    "scenario.task_save": ("L1", "scenario.build", {**TV, "checklist": [], "delivery_note": "核对"}),
    "scenario.task_link": ("L1", "scenario.build", {**TV, "entity_id": "source", "role": "source_material"}),
    "scenario.task_act": ("L2", "scenario.build", {**TV, "action": "claim"}),
    "scenario.task_decide": ("L3", "review.decide", {**TV, "action": "return", "reason": "核对"}),
}
