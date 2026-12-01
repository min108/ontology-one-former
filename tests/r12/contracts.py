"""Wire examples for sign-in administration and operations."""

INTRANET = {"user.import": ("L3", "admin.users", {"action": "preview", "format": "csv", "content": "YQ=="})}

INTRANET["value.overview"] = ("L0", "artifact.read", {})

INTRANET["user.handoff"] = ("L3", "admin.users", {"action": "list", "user_id": "workforce-user"})

INTRANET.update(
    {
        "special.list": ("L0", "draft.read", {}),
        "special.save": ("L1", "build.edit", {"title": "专项", "scope": "核对本期资料"}),
        "special.reopen": ("L2", "build.edit", {"project_id": "project", "version": 1, "reason": "补充核对原件"}),
        "special.collect": (
            "L1",
            "build.edit",
            {"project_id": "project", "material_ids": ["material"], "registration": {"category": "other"}},
        ),
        "special.save_matter": ("L1", "build.edit", {"project_id": "project", "title": "合同核对"}),
        "special.review_matter": (
            "L2",
            "review.decide",
            {
                "project_id": "project",
                "matter_id": "matter",
                "version": 1,
                "review_state": "excluded",
                "review_note": "不在本期范围",
            },
        ),
        "special.save_evidence": (
            "L1",
            "build.edit",
            {
                "project_id": "project",
                "matter_id": "matter",
                "source_ref": {"source_id": "source", "quote": "收到确认函"},
                "stance": "supports",
            },
        ),
        "special.review_evidence": (
            "L2",
            "review.decide",
            {
                "project_id": "project",
                "evidence_id": "evidence",
                "version": 1,
                "review_state": "confirmed",
                "note": "确认引用",
            },
        ),
        "special.refine": (
            "L1",
            "build.edit",
            {"project_id": "project", "material_ids": ["source"], "matter_ids": ["matter"]},
        ),
        "special.check_delivery": ("L0", "draft.read", {"project_id": "project"}),
        "special.deliver": ("L2", "review.decide", {"project_id": "project", "version": 1, "note": "逐项核对原件存档"}),
        "special.export": ("L0", "draft.read", {"project_id": "project", "delivery_id": "edition", "format": "docx"}),
    }
)

INTRANET.update(
    {
        "special.save_candidate": (
            "L1",
            "build.edit",
            {
                "project_id": "project",
                "version": 1,
                "kind": "knowledge",
                "title": "接单",
                "content": "核对签收件",
                "matter_ids": ["matter"],
                "source_refs": [{"source_id": "original", "quote": "已接单"}],
            },
        ),
        "special.decide_candidate": (
            "L2",
            "build.edit",
            {
                "project_id": "project",
                "version": 1,
                "candidate_id": "candidate",
                "action": "defer",
                "reason": "待收齐凭据",
                "followup_owner": "办理人员",
            },
        ),
        "special.form_proposal": (
            "L1",
            "build.edit",
            {"project_id": "project", "version": 1, "candidate_ids": ["candidate"]},
        ),
    }
)

INTRANET["integration.manage"] = (
    "L3",
    "admin.users",
    {
        "change": {
            "action": "revoke",
            "application_id": "test-application",
            "settings": {"expected_version": 1, "reason": "撤销本次应用凭据"},
        }
    },
)

_WORK = {"entity_id": "project-task", "version": 1}
INTRANET.update(
    {
        "work.impact_assign": (
            "L3",
            "review.decide",
            {
                "source_id": "source",
                "source_version": 1,
                "targets": [{"id": "target", "version": 1}],
                "change_reason": "原文变化",
                "instruction": "核对版本和条件",
                "owner": "责任岗位",
                "due_date": "2035-09-01",
            },
        ),
        "work.project_update": ("L1", "build.edit", {**_WORK, "scope": "本期签收材料"}),
        "work.task_create": (
            "L1",
            "build.edit",
            {**_WORK, "task_type": "material", "title": "查收", "instruction": "核对原件"},
        ),
        "work.task_update": ("L1", "build.edit", {**_WORK, "checklist": [{"done": True}]}),
        "work.object_link": ("L1", "build.edit", {**_WORK, "target_id": "original", "role": "source_material"}),
        "work.object_update": ("L1", "build.edit", {**_WORK, "relation_id": "reference", "done": True}),
        "work.task_act": ("L2", "build.edit", {**_WORK, "action": "claim"}),
        "work.task_decide": ("L3", "review.decide", {**_WORK, "action": "approve", "reason": "独立核对完成"}),
        "work.project_act": ("L2", "build.edit", {**_WORK, "action": "archive", "reason": "已交付"}),
    }
)
