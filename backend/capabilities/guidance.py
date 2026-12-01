"""Contracts for member questions, statements, guided rounds and independently reviewed merges."""

from contextlib import closing
from datetime import date
from typing import Literal

from pydantic import Field, field_validator

from backend.capabilities.context import CapabilityContext, TenantTarget
from backend.capabilities.object_models import InstanceResult
from backend.capabilities.read import EmptyInput, read_capability
from backend.capabilities.scenario_models import (
    CreatedScenarioDraft,
    Id,
    Note,
    Requirement,
    ScenarioDraft,
    ScenarioDraftResult,
    ScenarioId,
    ScenarioVersion,
    Short,
)
from backend.capabilities.scenarios import action
from backend.core.errors import StrictModel
from backend.domains import consultations as asks
from backend.domains import scenario_guidance as guide
from backend.kernel.kinds import get_kind


class AskItem(StrictModel):
    kind: Literal["question", "check"] = "question"
    question: Note
    why: Note
    options: list[Short] = Field(default_factory=list, max_length=5)


class AskDraft(ScenarioVersion):
    assignee_id: Id
    items: list[AskItem] = Field(min_length=1, max_length=5)


class AskId(ScenarioVersion):
    ask_id: Id


class Answer(AskId):
    item_id: int = Field(gt=0)
    text: str = Field(min_length=1, max_length=2000)
    unclear: bool = False


class Forward(AskId):
    target: Id


class Extend(AskId):
    date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")

    @field_validator("date")
    @classmethod
    def valid_date(cls, value: str) -> str:
        return date.fromisoformat(value).isoformat()


class Withdrawal(ScenarioVersion):
    statement_id: Id
    reason: Note


class Merge(ScenarioVersion):
    summary: Note


class Narrative(ScenarioVersion):
    answer_field: Literal["start_event", "end_result", "scope_in", "goal"] | None = None
    text: str = Field(min_length=1, max_length=4000)
    entity_id: Id | None = None


@read_capability("scenario.guide", "打开五步场景向导", ScenarioId, InstanceResult, assistants=["builder"])
def guidance(ctx: CapabilityContext, body: ScenarioId) -> InstanceResult:
    return InstanceResult(data=guide.guide(ctx, body))


@action("guide_record", "记录本轮原话", Narrative, "scenario.contribute")
def record(ctx: CapabilityContext, body: Narrative) -> InstanceResult:
    return InstanceResult(data=guide.narrative(ctx, body))


@action("ask_draft", "草拟成员请教", AskDraft, "scenario.contribute")
def draft(ctx: CapabilityContext, body: AskDraft) -> InstanceResult:
    return InstanceResult(data=asks.draft(ctx, body))


@action("ask_send", "发送请教给成员", AskId, "scenario.contribute", "L2")
def send(ctx: CapabilityContext, body: AskId) -> InstanceResult:
    return InstanceResult(data=asks.send(ctx, body))


@action("ask_answer", "答复请教并留存原话", Answer, "scenario.contribute", "L2")
def answer(ctx: CapabilityContext, body: Answer) -> InstanceResult:
    return InstanceResult(data=asks.answer(ctx, body))


@action("ask_withdraw", "撤回未完成的请教", AskId, "scenario.contribute", "L2")
def withdraw(ctx: CapabilityContext, body: AskId) -> InstanceResult:
    return InstanceResult(data=asks.change(ctx, body, "withdraw"))


@action("ask_forward", "转交请教给场景成员", Forward, "scenario.contribute", "L2")
def forward(ctx: CapabilityContext, body: Forward) -> InstanceResult:
    return InstanceResult(data=asks.change(ctx, body, "forward"))


@action("ask_extend", "延长请教期限", Extend, "scenario.contribute", "L2")
def extend(ctx: CapabilityContext, body: Extend) -> InstanceResult:
    return InstanceResult(data=asks.change(ctx, body, "extend"))


@action("statement_withdraw", "撤回自己的陈述", Withdrawal, "scenario.contribute", "L2")
def retract(ctx: CapabilityContext, body: Withdrawal) -> InstanceResult:
    return InstanceResult(data=asks.withdraw_statement(ctx, body))


@read_capability("scenario.ask_inbox", "查看待我回答", EmptyInput, InstanceResult)
def inbox(ctx: CapabilityContext, body: EmptyInput) -> InstanceResult:
    TenantTarget.require_local(ctx.principal, None)
    with closing(ctx.connection_factory()) as conn:
        return InstanceResult(data={"items": asks.list_for(conn, ctx.principal.user_id)})


@read_capability("scenario.gap_analyze", "查看用法的要素缺口", ScenarioId, InstanceResult, assistants=["builder"])
def gaps(ctx: CapabilityContext, body: ScenarioId) -> InstanceResult:
    return InstanceResult(data=guide.gaps(ctx, body))


@action("requirement_update", "核对要素与缺口", Requirement, "scenario.build")
def update(ctx: CapabilityContext, body: Requirement) -> InstanceResult:
    return InstanceResult(data=guide.save_requirement(ctx, body))


@action("create_draft", "起草本场景业务要素", ScenarioDraft, "scenario.build", output=ScenarioDraftResult)
def create_draft(ctx: CapabilityContext, body: ScenarioDraft) -> ScenarioDraftResult:
    payload = (
        {"schema": body.kind + "/1", "definition": body.content}
        if get_kind(body.kind).payload_schema
        else {"content": body.content}
    )
    asset, change = guide.create_draft(
        ctx.require_transaction(),
        ctx.principal,
        body,
        {"kind": body.kind, "title": body.title, "summary": body.content, "payload": payload},
    )
    return ScenarioDraftResult(
        data=CreatedScenarioDraft(
            entity_id=asset["id"],
            title=asset["title"],
            kind=asset["kind"],
            scenario_id=change["scenario_id"],
            version=change["version"],
        )
    )


@read_capability("scenario.fill", "列出需要办理的补齐步骤", ScenarioId, InstanceResult, assistants=["builder"])
def fill(ctx: CapabilityContext, body: ScenarioId) -> InstanceResult:
    data = guide.gaps(ctx, body)
    actions = {
        "material": "interview.record",
        "dataset": "dataset.profile",
        "ask": "scenario.ask_draft",
        "decision": "scenario.decide",
        "ai_draft": "scenario.create_draft",
        "task": "scenario.task_create",
    }
    return InstanceResult(
        data={
            "scenario_id": body.scenario_id,
            "items": [
                {
                    "title": i["title"],
                    "requirement_id": i["id"],
                    "plan": i.get("fill_plan") or "ask",
                    "capability": "scenario.requirement_update"
                    if i.get("fill_plan") == "ai_draft" and not i["can_create_draft"]
                    else actions[i.get("fill_plan") or "ask"],
                }
                for i in data["items"]
                if i["status"] in {"missing", "verify"}
            ],
        }
    )


@read_capability("scenario.merge_check", "检查场景并入条件", ScenarioId, InstanceResult, assistants=["builder"])
def check(ctx: CapabilityContext, body: ScenarioId) -> InstanceResult:
    return InstanceResult(data=guide.merge_check(ctx, body))


@action("merge_submit", "提交场景并入审核", Merge, "scenario.manage", "L2")
def submit(ctx: CapabilityContext, body: Merge) -> InstanceResult:
    return InstanceResult(data=guide.submit(ctx, body))


@action("merge_reopen", "撤回待审候选并继续建设", Merge, "scenario.manage", "L2")
def reopen(ctx: CapabilityContext, body: Merge) -> InstanceResult:
    return InstanceResult(data=guide.reopen(ctx, body))
