"""Invocation samples and permission boundaries for the leadership view and scenario regression."""

SHOWCASE = {
    "demo.clear_preview": ("L0", "admin.demo", {}),
    "showcase.read": ("L0", "", {}),
    "cq.regress": ("L1", "agent.analyst.use", {"module_id": "part"}),
}
