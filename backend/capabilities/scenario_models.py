"""Input contracts for a scenario's manual five-step dossier."""

from typing import Annotated, Literal, Self

from pydantic import Field, StringConstraints, model_validator

from backend.core.errors import StrictModel

Id = Annotated[str, Field(min_length=1, max_length=191)]
Note = Annotated[str, Field(min_length=1, max_length=500)]
Short = Annotated[str, Field(min_length=1, max_length=100)]
DraftKind = Literal["data", "rule", "knowledge", "skill", "object_type", "metric", "term", "process"]


class ScenarioId(StrictModel):
    scenario_id: str = Field(min_length=1, max_length=64)


class ScenarioVersion(ScenarioId):
    version: int = Field(ge=1)


class ScenarioDraftTarget(ScenarioVersion):
    requirement_id: int | None = Field(default=None, gt=0)
    usage_id: int | None = Field(default=None, gt=0)

    @model_validator(mode="after")
    def one_gap(self) -> Self:
        if self.requirement_id is not None and self.usage_id is not None:
            raise ValueError("请选择一个已登记的缺口或一项尚未登记缺口的用法。")
        return self


class ScenarioDraft(ScenarioDraftTarget):
    kind: DraftKind
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=250)]
    content: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=16000)]


class CreatedScenarioDraft(ScenarioVersion):
    entity_id: Id
    kind: DraftKind
    title: str


class ScenarioDraftResult(StrictModel):
    data: CreatedScenarioDraft


class Requirement(ScenarioVersion):
    requirement_id: int | None = Field(default=None, gt=0)
    usage_ids: list[int] = Field(min_length=1, max_length=25)
    kind: Literal[
        "material", "dataset", "data", "rule", "knowledge", "skill", "object_type", "metric", "term", "process"
    ]
    title: Short
    core: bool = True
    status: Literal["reuse", "drafting", "missing", "verify", "excluded"]
    entity_id: Id | None = None
    plan: Literal["material", "dataset", "ask", "decision", "ai_draft", "task"] | None = None
    reason: str = Field(default="", max_length=500)


class ScenarioStart(StrictModel):
    title: Short
    proposition: Note
    domain: str = Field(default="general", max_length=64)
    source_id: Id | None = None


class ScenarioDefinition(ScenarioVersion):
    proposition: Note
    goal: Note
    scope_in: Note
    scope_out: str = Field(default="", max_length=500)
    start_event: Note
    end_result: Note
    maintainer_user_id: Id | None = None


class Step(StrictModel):
    key: str = Field(min_length=1, max_length=64, pattern=r"^[a-zA-Z0-9_-]+$")
    name: Short
    actor: str = Field(default="", max_length=160)
    confirmed: bool = False


class GuidedEntry(ScenarioVersion):
    from_guide: bool = False
    source_id: Id | None = None


class Panorama(GuidedEntry):
    mode: Literal["replace", "append", "fill_actor"] = "replace"
    steps: list[Step] = Field(min_length=1, max_length=60)

    @model_validator(mode="after")
    def distinct_steps(self) -> "Panorama":
        if self.mode != "replace" and len(self.steps) != 1:
            raise ValueError("请一次登记一个办理步骤。")
        if self.mode == "fill_actor" and not self.steps[0].actor.strip():
            raise ValueError("请填写这一步的经办方。")
        if self.from_guide and (self.mode == "replace" or self.steps[0].confirmed):
            raise ValueError("请从向导登记当前办理步骤。")
        if len({s.key for s in self.steps}) != len(self.steps):
            raise ValueError("办理步骤编号重复")
        return self


class Problem(GuidedEntry):
    problem_id: int | None = Field(default=None, ge=1)
    title: Note
    step_keys: list[str] = Field(min_length=1, max_length=60)
    priority: int = Field(ge=1, le=10)
    current_practice: str = Field(default="", max_length=500)


class Usage(GuidedEntry):
    cq_id: Id | None = None
    usage_id: int | None = Field(default=None, ge=1)
    problem_ids: list[int] = Field(min_length=1, max_length=10)
    question: Note
    usage_type: Literal["basis", "check", "compute", "advise"]
    acceptance: Note
    human_decisions: Note
    evidence_ids: list[Id] = Field(default_factory=list, max_length=24)


class OpenItem(ScenarioVersion):
    item_id: int | None = Field(default=None, ge=1)
    description: Note
    resolution: str = Field(default="", max_length=500)
    status: Literal["open", "resolved", "limitation"] = "open"


class Advance(ScenarioVersion):
    next_step: int = Field(ge=1, le=5)
    confirm: bool = False
    pending_reason: str = Field(default="", max_length=500)


class Member(ScenarioVersion):
    user_id: Id
    role: Literal["builder", "contributor"] = "contributor"


class Decision(ScenarioVersion):
    context: Note
    text: Note


class Followup(ScenarioVersion):
    title: Note
    owner_user_id: Id
    due_date: str = Field(default="", max_length=10)


class Adoption(ScenarioVersion):
    entity_id: Id


class Transfer(ScenarioVersion):
    user_id: Id


class MigrateProject(StrictModel):
    project_id: Id
    version: int = Field(ge=1)


class Acceptance(ScenarioVersion):
    trial: Note
    limitations: str = Field(default="", max_length=500)


class TaskStart(ScenarioVersion):
    title: Short
    instruction: Note
    task_type: str = Field(min_length=1, max_length=40)
    owner_user_id: Id


class Join(ScenarioId):
    reason: Note


class TaskRef(ScenarioId):
    task_id: Id


class TaskVersion(TaskRef):
    version: int = Field(ge=1)


class TaskSave(TaskVersion):
    owner_user_id: Id | None = None
    checklist: list[bool] = Field(max_length=32)
    delivery_note: str = Field(max_length=4000)


class TaskAction(TaskVersion):
    action: Literal["claim", "submit", "complete", "revise"]
    reason: str = Field(default="", max_length=500)


class TaskReview(TaskVersion):
    action: Literal["approve", "return"]
    reason: Note


class TaskLink(TaskVersion):
    entity_id: Id
    role: Literal["work_object", "source_material", "dataset", "produced_asset"]
