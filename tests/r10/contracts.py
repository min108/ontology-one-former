"""Independent sample requests and confirmation boundaries for group governance."""

PART = {"module_id": "part", "release_id": "r", "level": 1}
REG = {"parts": [PART], "reason": "登记发布内容"}
A = {"batch_id": "batch", "revision": 1, "reason": "核对本次共享边界"}
R = {**A, "item_id": "item", "approve": True}
GROUP = {
    "fedmodule.workspace": ("L0", "", {}),
    "fedmodule.register": ("L2", "build.edit", REG),
    "fedmodule.update": ("L2", "build.edit", REG),
    "alignment.suggest": ("L0", "", {"batch_id": "batch"}),
    "alignment.accept": ("L2", "build.edit", {**A, "alignment_id": "a", "relation": "exact"}),
    "conflict.propose": ("L2", "build.edit", {**A, "conflict_id": "c", "resolution": "exception"}),
    "alignment.ratify": ("L3", "federation.steward", R),
    "conflict.resolve": ("L3", "federation.steward", R),
    "fedmodule.submit": ("L2", "build.edit", A),
    "onboarding.review": ("L3", "federation.steward", {**A, "decision": "publish"}),
    "fedmodule.request_withdraw": ("L2", "build.edit", {"module_id": "p", "reason": "范围调整"}),
    "sharing.set_level": ("L3", "build.edit", {"module_id": "p", "level": 2, "reason": "复核合计"}),
    "sharing.register_purpose": ("L3", "federation.steward", {"fed_module_id": "f", "reason": "核对付款"}),
    "barrier.manage": (
        "L3",
        "federation.steward",
        {"a_tenant": "a", "b_tenant": "b", "max_level": 1, "reason": "仅公开定义"},
    ),
    "domainmap.manage": ("L3", "federation.steward", {"code": "general", "name": "综合"}),
    "groupcore.manage": ("L3", "federation.steward", {"action": "prepare", "reason": "形成起步方案"}),
    "user.group_duty": ("L3", "admin.org", {"user_id": "u", "enabled": True, "reason": "总部治理"}),
    "federation.graph": ("L0", "", {}),
    "federation.query": ("L0", "federation.read", {"group_key": "supplier"}),
}
