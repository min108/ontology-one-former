"""Versioned co-build project and task operations over their original records."""

from typing import Annotated, Literal

from pydantic import Field

from backend import db, impact, projects
from backend.capabilities.context import CapabilityContext
from backend.capabilities.object_models import InstanceResult
from backend.capabilities.objects import mutation
from backend.capabilities.specials import Ident
from backend.core.errors import StrictModel

WorkText = Annotated[str, Field(max_length=12000)]
WorkTitle = Annotated[str, Field(min_length=1, max_length=150)]
TaskKind = Literal["material", "rule", "dictionary", "skill", "experience", "relation", "impact_review"]


class WorkRevision(StrictModel):
    entity_id: Ident
    version: int = Field(ge=1)


class WorkProjectEdit(WorkRevision):
    title: WorkTitle | None = None
    summary: WorkText | None = None
    domain: str | None = Field(default=None, max_length=191)
    owner: str | None = Field(default=None, max_length=191)
    due_date: str | None = Field(default=None, max_length=10)
    objective: WorkText | None = None
    scope: WorkText | None = None
    expected_outputs: list[WorkText] | None = Field(default=None, max_length=100)


class WorkTaskCreate(WorkRevision):
    task_type: TaskKind
    title: WorkTitle
    instruction: str = Field(min_length=1, max_length=12000)
    owner: str = Field(default="", max_length=191)
    due_date: str = Field(default="", max_length=10)
    priority: Literal["normal", "high", "low", "urgent"] = "normal"


class TaskCheck(StrictModel):
    done: bool


class WorkTaskEdit(WorkRevision):
    task_type: TaskKind | None = None
    title: WorkTitle | None = None
    summary: WorkText | None = None
    instruction: WorkText | None = None
    delivery_note: WorkText | None = None
    owner: str | None = Field(default=None, max_length=191)
    due_date: str | None = Field(default=None, max_length=10)
    checklist: list[TaskCheck] | None = Field(default=None, max_length=100)


class WorkObjectLink(WorkRevision):
    target_id: Ident
    role: Literal["work_object", "source_material", "dataset", "produced_asset"]
    required: bool = False
    note: WorkText = ""


class WorkObjectEdit(WorkRevision):
    relation_id: Ident
    remove: bool = False
    required: bool | None = None
    done: bool | None = None
    note: WorkText | None = None


class WorkTaskAct(WorkRevision):
    action: Literal["claim", "submit", "complete", "revise"]
    reason: WorkText = ""
    delivery_note: WorkText | None = None


class WorkTaskDecision(WorkRevision):
    action: Literal["return", "approve"]
    reason: str = Field(min_length=1, max_length=12000)


class WorkProjectAct(WorkRevision):
    action: Literal["archive", "revise"]
    reason: str = Field(min_length=1, max_length=12000)


def receipt(conn: db.Connection, ident: str) -> InstanceResult:
    row = conn.execute("SELECT id,version,status FROM entities WHERE id=?", (ident,)).fetchone()
    return InstanceResult(data=dict(row))


@mutation("work.project_update", "修订共建专题安排", WorkProjectEdit)
def project_update(ctx: CapabilityContext, body: WorkProjectEdit) -> InstanceResult:
    conn = ctx.require_transaction()
    projects.edit_project_in(conn, body.entity_id, body.model_dump(exclude_none=True))
    return receipt(conn, body.entity_id)


@mutation("work.task_create", "为专题分解办理任务", WorkTaskCreate)
def task_create(ctx: CapabilityContext, body: WorkTaskCreate) -> InstanceResult:
    conn = ctx.require_transaction()
    ident = projects.create_task_in(conn, body.entity_id, body.model_dump())
    return receipt(conn, ident)


@mutation("work.task_update", "保存任务安排与核对记录", WorkTaskEdit)
def task_update(ctx: CapabilityContext, body: WorkTaskEdit) -> InstanceResult:
    conn = ctx.require_transaction()
    projects.edit_task_in(conn, body.entity_id, body.model_dump(exclude_none=True))
    return receipt(conn, body.entity_id)


@mutation("work.object_link", "关联专题或任务的办理对象", WorkObjectLink)
def object_link(ctx: CapabilityContext, body: WorkObjectLink) -> InstanceResult:
    conn = ctx.require_transaction()
    projects.link_object_in(conn, body.entity_id, body.model_dump())
    return receipt(conn, body.entity_id)


@mutation("work.object_update", "核对或移出办理对象", WorkObjectEdit)
def object_update(ctx: CapabilityContext, body: WorkObjectEdit) -> InstanceResult:
    conn = ctx.require_transaction()
    projects.edit_object_in(conn, body.entity_id, body.relation_id, body.model_dump(exclude_none=True))
    return receipt(conn, body.entity_id)


@mutation("work.task_act", "认领、送审、办结或重新办理任务", WorkTaskAct, confirm="L2")
def task_act(ctx: CapabilityContext, body: WorkTaskAct) -> InstanceResult:
    conn = ctx.require_transaction()
    projects.task_action_in(conn, body.entity_id, body.model_dump(exclude_none=True))
    return receipt(conn, body.entity_id)


@mutation("work.task_decide", "独立审核任务的交付记录", WorkTaskDecision, "review.decide", confirm="L3")
def task_decide(ctx: CapabilityContext, body: WorkTaskDecision) -> InstanceResult:
    conn = ctx.require_transaction()
    projects.task_action_in(conn, body.entity_id, body.model_dump())
    return receipt(conn, body.entity_id)


@mutation("work.project_act", "归档或重新打开共建专题", WorkProjectAct, confirm="L2")
def project_act(ctx: CapabilityContext, body: WorkProjectAct) -> InstanceResult:
    conn = ctx.require_transaction()
    project = projects._get(conn, body.entity_id, "project", lock=True)
    projects.apply_project_action(conn, project, body.model_dump())
    return receipt(conn, body.entity_id)


class ImpactTarget(impact.SelectedTarget, StrictModel):
    pass


class ImpactBatch(impact.ReviewBatch, StrictModel):
    targets: list[ImpactTarget] = Field(min_length=1, max_length=30)


@mutation("work.impact_assign", "按已核对的版本建立变化复核任务", ImpactBatch, "review.decide", confirm="L3")
def impact_assign(ctx: CapabilityContext, body: ImpactBatch) -> InstanceResult:
    return InstanceResult(data=impact.create_review_tasks_in(ctx.require_transaction(), body))
