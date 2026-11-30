"""R2 construction contracts; all callers pass the same permission gateway."""

from collections.abc import Callable
from typing import Literal

from pydantic import Field, JsonValue, model_validator

from backend.capabilities.context import CapabilityContext
from backend.capabilities.gate_models import GateWaivers
from backend.capabilities.registry import capability
from backend.core.errors import StrictModel
from backend.domains import build
from backend.domains.federation.model import Part, Register


class BuildResult(StrictModel):
    data: dict[str, JsonValue]


class RecipeStart(StrictModel):
    material_id: str | None = Field(default=None, min_length=1, max_length=191)
    recipe: Literal["A", "B", "C", "D", "E", "F"] = "A"
    dataset_id: str | None = Field(default=None, min_length=1, max_length=191)
    version: int | None = Field(default=None, ge=1)
    sheet: str = Field(default="", max_length=255)

    title: str = Field(default="", max_length=160)
    summary: str = Field(default="", max_length=2000)
    entity_id: str | None = Field(default=None, min_length=1, max_length=191)

    parts: list[Part] = Field(default_factory=list, max_length=25)
    reason: str = Field(default="", max_length=500)

    @model_validator(mode="after")
    def source_for_recipe(self) -> "RecipeStart":
        if self.recipe == "A" and (not self.material_id or self.dataset_id or self.sheet or self.version):
            raise ValueError("请选择原始素材")
        if self.recipe == "B" and (not self.dataset_id or not self.version or self.material_id):
            raise ValueError("请选择台账和当前版本")
        present = self.model_fields_set - {"recipe"}
        legal = {
            "A": {"material_id"},
            "B": {"dataset_id", "sheet", "version"},
            "C": {"material_id", "version"},
            "D": {"title", "summary"},
            "E": {"entity_id", "dataset_id", "sheet"},
            "F": {"parts", "reason"},
        }
        if present - legal[self.recipe]:
            raise ValueError("配方参数与所选建设工作不匹配")
        if self.recipe == "C" and not (self.material_id and self.version):
            raise ValueError("请选择访谈及版本")
        if self.recipe == "D" and not self.title.strip():
            raise ValueError("请填写技能名称")
        if self.recipe == "E" and not self.entity_id:
            raise ValueError("请选择对象类型")
        if self.recipe == "F":
            Register(parts=self.parts, reason=self.reason)
        return self


class RecipeStatus(StrictModel):
    run_id: str = Field(min_length=1, max_length=64)


class ChangesetGet(StrictModel):
    changeset_id: str = Field(min_length=1, max_length=64)


class RetainSource(ChangesetGet):
    source_version: str = Field(min_length=1, max_length=191)
    anchor_id: str = Field(min_length=1, max_length=191)


class CandidatePatch(StrictModel):
    expected_version: int | None = Field(default=None, ge=1)
    title: str = Field(min_length=1, max_length=250)
    content: str = Field(min_length=1, max_length=16000)
    kind: Literal["rule", "data", "knowledge", "skill"]
    definition: str = Field(default="", max_length=4000)
    scope: str = Field(default="", max_length=4000)
    conditions: list[str] = Field(default_factory=list, max_length=50)
    exceptions: str = Field(default="", max_length=4000)
    valid_from: str = Field(default="", max_length=40)
    valid_to: str = Field(default="", max_length=40)
    unit: str = Field(default="", max_length=100)
    grain: str = Field(default="", max_length=1000)
    boundary: str = Field(default="", max_length=4000)
    judgement: dict[str, JsonValue] | None = None
    applies_to_id: str = Field(default="", max_length=191)
    waiver_applications: GateWaivers | None = None


class DecideItems(ChangesetGet):
    item_ids: list[str] = Field(min_length=1, max_length=200)
    decision: Literal["accepted", "edited", "rejected", "pending"]
    edit: CandidatePatch | None = None
    only_ready: bool = False
    expected_versions: dict[str, int] = Field(default_factory=dict, max_length=200)


class ConfirmFacts(ChangesetGet):
    valid_from_candidate_id: str | None = Field(default=None, min_length=1, max_length=191)
    valid_from: str | None = Field(default=None, max_length=10)
    confirm_no_exceptions_item_ids: list[str] = Field(default_factory=list, max_length=200)
    confirm_unconditional_item_ids: list[str] = Field(default_factory=list, max_length=200)
    expected_versions: dict[str, int] = Field(default_factory=dict, max_length=200)


def declaration(ident: str, title: str, model: type[StrictModel], permission: str, *, read: bool = False) -> Callable:
    return capability(
        id=ident,
        version="1.0",
        title=title,
        summary=title + "，只处理当前机构的内容。",
        domain=ident.split(".")[0],
        intent="read" if read else "build",
        effect="read" if read else "write_draft",
        confirm="L0" if read else "L2" if ident.endswith("apply_and_submit") else "L1",
        permissions=[permission],
        assistants=["builder"],
        mcp=False,
        input=model,
        output=BuildResult,
        preconditions=[],
        idempotent=read,
        transactional=ident in {"changeset.apply", "changeset.apply_and_submit", "changeset.decide_items"},
        audit="metadata",
        limits={"timeout_s": 90, "max_result_bytes": 2097152},
    )


@declaration("recipe.start", "开始整理", RecipeStart, "build.edit")
def recipe_start(ctx: CapabilityContext, body: RecipeStart) -> BuildResult:
    if body.recipe == "F":
        from backend.core.errors import ApiError
        from backend.domains.federation import onboarding

        if ctx.binding not in {"rest", "recipe"}:
            raise ApiError("PAGE_ONLY_ACTION")
        batch = onboarding.register(ctx, Register(parts=body.parts, reason=body.reason))
        return BuildResult(data=onboarding.recipe_card(batch))
    if body.recipe in {"C", "D", "E"}:
        from backend.capabilities import workbenches as w
        from backend.domains import interviews

        if body.recipe == "C":
            with build.write_session(ctx.transaction) as conn:
                from dataclasses import replace

                return BuildResult(
                    data=interviews.finish(replace(ctx, transaction=conn), body.material_id, body.version)
                )
        if body.recipe == "D":
            with build.write_session(ctx.transaction) as conn:
                from dataclasses import replace

                return BuildResult(
                    data=w.draft(
                        replace(ctx, transaction=conn), w.SkillDraft(title=body.title, summary=body.summary)
                    ).data
                )
        return BuildResult(
            data=w.suggest(
                ctx, w.ObjectSuggest(entity_id=body.entity_id, dataset_id=body.dataset_id, sheet=body.sheet)
            ).data
        )
    if body.recipe == "B":
        from backend.capabilities.registry import registry

        if ctx.binding == "tool":
            # This is the fixed, server-defined implementation of recipe B. Its
            # argument set is derived exclusively from a previously confirmed recipe.
            from dataclasses import replace

            from backend.capabilities.registry import argument_digest

            params = {"entity_id": body.dataset_id, "version": body.version, "sheet": body.sheet}
            ctx = replace(ctx, confirmed_capability="dataset.match_columns", confirmed_digest=argument_digest(params))
        result = registry.invoke(
            "dataset.match_columns", ctx, {"entity_id": body.dataset_id, "version": body.version, "sheet": body.sheet}
        )
        return BuildResult(data=result.data)
    return BuildResult(data=build.start(body.material_id, idempotency_key=ctx.idempotency_key))


@declaration("recipe.status", "查看整理进度", RecipeStatus, "draft.read", read=True)
def recipe_status(ctx: CapabilityContext, body: RecipeStatus) -> BuildResult:
    if body.run_id.startswith("FED-"):
        from backend.domains.federation import onboarding
        from backend.domains.federation.common import control

        with control(ctx.principal) as conn:
            return BuildResult(data=onboarding.recipe_card(onboarding.display_batch(conn, ctx.principal, body.run_id)))
    return BuildResult(data=build.status(body.run_id))


@declaration("changeset.get", "查看建设方案", ChangesetGet, "draft.read", read=True)
def changeset_get(ctx: CapabilityContext, body: ChangesetGet) -> BuildResult:
    return BuildResult(data=build.get(body.changeset_id))


@declaration("changeset.decide_items", "核对建设方案", DecideItems, "build.edit")
def decide_items(ctx: CapabilityContext, body: DecideItems) -> BuildResult:
    return BuildResult(
        data=build.decide(
            body.changeset_id,
            body.item_ids,
            body.decision,
            body.edit.model_dump(exclude_unset=True) if body.edit else None,
            only_ready=body.only_ready,
            expected_versions=body.expected_versions,
            transaction=ctx.transaction,
        )
    )


@declaration("changeset.apply", "采纳为草稿", ChangesetGet, "build.edit")
def apply(ctx: CapabilityContext, body: ChangesetGet) -> BuildResult:
    return BuildResult(data=build.apply(body.changeset_id, submit=False, transaction=ctx.transaction))


@declaration("changeset.apply_and_submit", "采纳并提交审核", ChangesetGet, "build.submit")
def apply_and_submit(ctx: CapabilityContext, body: ChangesetGet) -> BuildResult:
    return BuildResult(data=build.apply(body.changeset_id, submit=True, transaction=ctx.transaction))


@declaration("changeset.confirm_facts", "确认文件事实与缺项", ConfirmFacts, "build.edit")
def confirm_facts(ctx: CapabilityContext, body: ConfirmFacts) -> BuildResult:
    return BuildResult(data=build.confirm_facts(body.changeset_id, body.model_dump(exclude_unset=True)))


@declaration("changeset.retain_source", "按原文保留待核对条目", RetainSource, "build.edit")
def retain_source(ctx: CapabilityContext, body: RetainSource) -> BuildResult:
    return BuildResult(data=build.retain_source(body.changeset_id, body.anchor_id, body.source_version))
