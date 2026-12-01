"""Analysis and deliberately confirmed report/feedback actions share one capability gateway."""

from collections.abc import Callable
from contextlib import closing
from typing import Annotated, Literal, Self

from pydantic import Field, model_validator

from backend.assistant import analysis
from backend.capabilities.context import CapabilityContext, TenantTarget
from backend.capabilities.object_models import InstanceResult
from backend.capabilities.read import EmptyInput, read_capability
from backend.capabilities.registry import capability
from backend.core.errors import StrictModel
from backend.domains import feedback
from backend.domains.analysis_tables import Column, Operation
from backend.domains.artifacts import workshop

Id = Annotated[str, Field(min_length=1, max_length=64)]
Title = Annotated[str, Field(min_length=1, max_length=240)]
Note = Annotated[str, Field(min_length=1, max_length=500)]
Template = Literal["check_report", "ledger_export", "free_form"]
TextBlock = Literal["heading", "paragraph", "key_findings", "callout", "limitations", "rich_text"]


class Conversation(StrictModel):
    conversation_id: Id


class Open(Conversation):
    receipt_id: Id | None = None
    attachment_id: Id | None = None
    sheet: str = Field(default="", max_length=128)

    @model_validator(mode="after")
    def one_source(self) -> Self:
        if bool(self.receipt_id) == bool(self.attachment_id):
            raise ValueError("请选择一次查询或一个会话附件")
        return self


class Handle(Conversation):
    handle: Id


class Compute(Handle):
    operation: Operation
    right_handle: Id | None = None

    @model_validator(mode="after")
    def join_required(self) -> Self:
        if (self.operation.op == "join") != bool(self.right_handle):
            raise ValueError("连接需要第二张表")
        return self


class Compose(Handle):
    title: Title
    template: Template = "check_report"
    columns: list[Column] = Field(default_factory=list, max_length=50)


class Large(Compose):
    confirm: Literal[True]


class Version(StrictModel):
    artifact_id: Id
    expected_version: int = Field(ge=1)


class BlockContent(Version):
    kind: TextBlock = "paragraph"
    title: str = Field(default="", max_length=180)
    text: str = Field(default="", max_length=8000)
    citations: list[Id] = Field(min_length=1, max_length=50)


class Update(BlockContent):
    block_id: Id


class Remove(Version):
    block_id: Id


class Source(StrictModel):
    artifact_id: Id | None = None
    conversation_id: Id | None = None
    run_id: Id | None = None

    @model_validator(mode="after")
    def one_source(self) -> Self:
        if bool(self.conversation_id) != bool(self.run_id) or bool(self.artifact_id) == bool(self.run_id):
            raise ValueError("请选择本人回答或可读成果")
        return self


class Feedback(Source):
    title: Title
    kind: Literal[
        "useful", "gap_definition", "gap_data", "gap_rule", "counter_example", "error", "outdated", "suggestion"
    ]
    detail: str = Field(default="", max_length=2500)
    element_id: Id | None = None


class Handling(StrictModel):
    id: Id
    version: int = Field(ge=1)
    reason: Note


class Close(Handling):
    outcome: Literal["resolved", "dismissed"]
    element_id: Id | None = None


class EventFilter(StrictModel):
    kind: Literal["qa", "analysis", "check_run", "artifact", "feedback", "cq_saved"] | None = None


class Saved(Source):
    question: Title
    receipt_id: Id

    @model_validator(mode="after")
    def answer_only(self) -> Self:
        if self.artifact_id:
            raise ValueError("请从已完成回答保存必答问题")
        return self


def read(
    ident: str,
    title: str,
    model: type[StrictModel],
    permission: str = "agent.analyst.use",
    assistants: tuple[str, ...] = ("analyst",),
) -> Callable:
    return read_capability(ident, title, model, InstanceResult, permissions=[permission], assistants=list(assistants))


def change(
    ident: str,
    title: str,
    model: type[StrictModel],
    permission: str,
    level: str = "L1",
    assistants: tuple[str, ...] = ("analyst",),
) -> Callable:
    return capability(
        id=ident,
        version="1.0",
        title=title,
        summary=title + "，核对当前办理权限与来源。",
        domain=ident.split(".")[0],
        intent="generate" if level == "L1" else "govern",
        effect="write_draft" if level == "L1" else "state_change",
        confirm=level,
        permissions=[permission],
        assistants=list(assistants),
        mcp=False,
        input=model,
        output=InstanceResult,
        preconditions=[],
        idempotent=False,
        audit="metadata",
        limits={"timeout_s": 90, "max_result_bytes": 262144},
        transactional=True,
    )


@read("analysis.open", "从查询或表格附件读取数据", Open)
def initial(ctx: CapabilityContext, body: Open) -> InstanceResult:
    return InstanceResult(
        data=analysis.initial(ctx, body.conversation_id, body.receipt_id, body.attachment_id, body.sheet)
    )


@read("analysis.compute", "筛选、关联与汇总数据", Compute)
def compute(ctx: CapabilityContext, body: Compute) -> InstanceResult:
    return InstanceResult(
        data=analysis.calculate(ctx, body.conversation_id, body.handle, body.operation, body.right_handle)
    )


@read("analysis.inspect", "重新核对分析结果", Handle)
def inspect(ctx: CapabilityContext, body: Handle) -> InstanceResult:
    with closing(ctx.connection_factory()) as conn:
        recipe, table = analysis.read_handle(conn, ctx.principal, body.conversation_id, body.handle)
        return InstanceResult(data=analysis.describe(body.handle, recipe, table))


def compose(ctx: CapabilityContext, b: Compose, large: bool) -> InstanceResult:
    TenantTarget.require_local(ctx.principal, None)
    return InstanceResult(
        data=workshop.build(
            ctx.require_transaction(), ctx.principal, b.conversation_id, b.handle, b.title, b.template, b.columns, large
        )
    )


@change("artifact.compose", "从本次结果制作成果", Compose, "artifact.create")
def make(ctx: CapabilityContext, body: Compose) -> InstanceResult:
    return compose(ctx, body, False)


@change("artifact.confirm_large_detail", "确认较多明细并制作清单", Large, "artifact.create", "L2")
def large(ctx: CapabilityContext, body: Large) -> InstanceResult:
    return compose(ctx, body, True)


@change("artifact.add_blocks", "添加成果区块", BlockContent, "artifact.create")
def add(ctx: CapabilityContext, body: BlockContent) -> InstanceResult:
    return InstanceResult(data=workshop.edit(ctx, body, "add"))


@change("artifact.update_block", "修订成果区块", Update, "artifact.create")
def update(ctx: CapabilityContext, body: Update) -> InstanceResult:
    return InstanceResult(data=workshop.edit(ctx, body, "update"))


@change("artifact.remove_block", "移除成果区块", Remove, "artifact.create")
def remove(ctx: CapabilityContext, body: Remove) -> InstanceResult:
    return InstanceResult(data=workshop.edit(ctx, body, "remove"))


@change("artifact.finalize", "定稿并锁定核对版本", Version, "artifact.create")
def finalize(ctx: CapabilityContext, body: Version) -> InstanceResult:
    return InstanceResult(data=workshop.decision(ctx, body, "finalize"))


@change("artifact.share", "共享本机构的已定稿成果", Version, "artifact.create", "L2")
def share(ctx: CapabilityContext, body: Version) -> InstanceResult:
    return InstanceResult(data=workshop.decision(ctx, body, "share"))


@change("artifact.archive", "归档本人成果", Version, "artifact.create", "L2")
def archive(ctx: CapabilityContext, body: Version) -> InstanceResult:
    return InstanceResult(data=workshop.decision(ctx, body, "archive"))


@change("feedback.report_gap", "提交反馈或移交建设", Feedback, "feedback.create")
def submit(ctx: CapabilityContext, body: Feedback) -> InstanceResult:
    return InstanceResult(data=feedback.report(ctx, body))


@read("feedback.list", "查看反馈和处理结果", EmptyInput, "feedback.create", ("builder", "analyst"))
def feedback_items(ctx: CapabilityContext, body: EmptyInput) -> InstanceResult:
    return InstanceResult(data=feedback.listing(ctx))


@change("feedback.convert", "将反馈转为有依据的建设方案", Handling, "build.edit", "L2", ("builder",))
def convert(ctx: CapabilityContext, body: Handling) -> InstanceResult:
    return InstanceResult(data=feedback.handle(ctx, body, True))


@change("feedback.close", "向提出者说明处理结果", Close, "build.edit", "L2", ("builder",))
def close(ctx: CapabilityContext, body: Close) -> InstanceResult:
    return InstanceResult(data=feedback.handle(ctx, body, False))


@read("value.overview", "查看本人办理和合成资料效果对照", EmptyInput, "artifact.read", ())
def value_overview(ctx: CapabilityContext, _body: EmptyInput) -> InstanceResult:
    return InstanceResult(data=feedback.value_overview(ctx))


@read("event.list", "查看业务事件簿", EventFilter, "artifact.read", ("analyst", "builder"))
def timeline(ctx: CapabilityContext, body: EventFilter) -> InstanceResult:
    return InstanceResult(data=feedback.events(ctx, body.kind))


@change("cq.create_from_answer", "将问题与执行回执保存为必答问题", Saved, "feedback.create")
def save(ctx: CapabilityContext, body: Saved) -> InstanceResult:
    return InstanceResult(data=feedback.save_question(ctx, body))
