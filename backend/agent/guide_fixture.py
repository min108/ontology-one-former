"""Create individual published guide scenarios through the normal signed business actions."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from backend.agent.evals import Site

BOUNDARIES = {
    "start_event": "经办人收到签交登记。",
    "end_result": "双方核对回单并签收。",
    "scope_in": "本次只核对柜台收到的纸质清单。",
    "goal": "找回每笔签收对应的原件。",
}
STEPS = [
    {"key": "receive", "name": "接收清单", "actor": "收件员", "confirmed": True},
    {"key": "verify", "name": "复核单据", "actor": "稽核员", "confirmed": True},
    {"key": "file", "name": "签收归档", "actor": "档案员", "confirmed": True},
]
# Each named starting point is reached by a real observed business transition.
STATES = {
    "new": (),
    "started": ("start_event",),
    "ended": ("start_event", "end_result"),
    "scoped": ("start_event", "end_result", "scope_in"),
    "defined": ("definition",),
    "panorama": ("definition", "panorama"),
    "problems": ("definition", "panorama", "to2"),
    "registered": ("definition", "panorama", "to2", "problem"),
    "usages": ("definition", "panorama", "to2", "problem", "to3"),
    "covered": ("definition", "panorama", "to2", "problem", "to3", "usage"),
    "basis": ("definition", "panorama", "to2", "problem", "to3", "usage", "to4"),
    "reused": ("definition", "panorama", "to2", "problem", "to3", "usage", "to4", "reuse"),
    "trial": ("definition", "panorama", "to2", "problem", "to3", "usage", "to4", "reuse", "to5"),
}


def reference(site: Site) -> str:
    owner, reviewer = site.clients["owner"], site.clients["reviewer"]
    material = site.fixture.evidence(owner, "收件员按签收清单逐笔登记，复核人以双方签交的回单核对。")
    return site.fixture.asset(owner, reviewer, "签收登记数", material)["id"]


class Journey:
    def __init__(self, site: Site, source: str, setup: dict) -> None:
        self.site = site
        self.source = source
        self.proposition = "核对收件清单如何签交并由双方留存。"
        self.id = site.invoke("owner", "scenario.propose", {"title": "柜台签收核对", "proposition": self.proposition})[
            "scenario_id"
        ]
        self.version = 1
        self.statement = ""
        for action in (*STATES[setup["state"]], *setup.get("actions", [])):
            self.setup(action)

    def dossier(self) -> dict:
        return self.site.invoke("owner", "scenario.get", {"scenario_id": self.id})

    def write(self, action: str, *, actor: str = "owner", **args: object) -> dict:
        value = self.site.invoke(actor, "scenario." + action, {"scenario_id": self.id, "version": self.version, **args})
        self.version = value["version"]
        return value

    def setup(self, action: str) -> None:
        if action in BOUNDARIES:
            self.statement = self.write("guide_record", text=BOUNDARIES[action], answer_field=action)["statement_id"]
        elif action == "definition":
            self.write("save", proposition=self.proposition, **BOUNDARIES)
        elif action in {"panorama", "one_step", "missing_actor"}:
            steps = [dict(step) for step in STEPS]
            if action == "missing_actor":
                steps[1]["actor"] = ""
            self.write("panorama_update", steps=steps[:1] if action == "one_step" else steps)
        elif action in {"to2", "to3", "to4", "to5"}:
            self.write("advance", next_step=int(action[-1]), confirm=True, pending_reason="收件人稍后核对缺项。")
        elif action in {"problem", "second_problem"}:
            self.write(
                "problem_save",
                step_keys=["verify"],
                title="复核回单未归档" if action == "problem" else "交接编号重复",
                priority=4 if action == "problem" else 8,
            )
        elif action in {"usage", "count_usage"}:
            problem = self.dossier()["problems"][0]
            self.write(
                "usage_save",
                problem_ids=[problem["id"]],
                question="哪些回单尚待归档" if action == "usage" else "已经签收多少份",
                usage_type="check" if action == "usage" else "compute",
                acceptance="与双方签收的原件逐笔核对",
                human_decisions="回单字迹不清由经办人核对",
            )
        elif action == "reuse":
            usage = self.dossier()["usages"][0]
            self.write(
                "requirement_update",
                usage_ids=[usage["id"]],
                kind="data",
                title="签收登记数",
                status="reuse",
                entity_id=self.source,
            )
        elif action == "partial":
            self.write("record_acceptance", trial="逐笔复核纸质签收清单", limitations="尚待实际必答题")
        elif action == "ref":
            self.write("ref_add", entity_id=self.source)
        elif action in {"member", "builder"}:
            role = "contributor" if action == "member" else "builder"
            user = self.site.fixture.identity(self.site.clients["peer"]).user_id
            self.write("member_invite", user_id=user, role=role)
        elif action == "leave":
            self.write("leave", actor="peer")
        elif action == "withdraw":
            self.write("statement_withdraw", statement_id=self.statement, reason="经本人核对需要重新说明")
        elif action == "plain":
            self.statement = self.write("guide_record", text="我保留已签字的那联回单。")["statement_id"]
        else:
            raise ValueError("Unknown guide fixture action")
