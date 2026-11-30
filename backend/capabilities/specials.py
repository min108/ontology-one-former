"""Signed special-project operations for the browser and construction assistant."""

from contextlib import closing
from typing import Annotated, Literal
from urllib.parse import quote, urlencode

from pydantic import Field

from backend import special_projects
from backend.capabilities.context import CapabilityContext
from backend.capabilities.object_models import InstanceResult
from backend.capabilities.objects import mutation
from backend.capabilities.read import read_capability
from backend.core.errors import ApiError, StrictModel
from backend.domains.work import records
from backend.security import visibility

Ident = Annotated[str, Field(min_length=1, max_length=191, pattern=r"^[^/\\?#\x00-\x1f]+$")]
Text = Annotated[str, Field(max_length=12000)]


class ProjectKey(StrictModel):
    project_id: Ident


class Edition(ProjectKey):
    delivery_id: Ident
    format: Literal["docx", "json", "html"] = "docx"


class Search(StrictModel):
    search: str = Field(default="", max_length=180)
    offset: int = Field(default=0, ge=0, le=100000)
    limit: int = Field(default=30, ge=1, le=100)


class Period(StrictModel):
    subject_label: Text
    role: Text
    start: str = Field(max_length=10)
    end: str = Field(max_length=10)
    org_id: str = Field(default="", max_length=191)


class SaveProject(StrictModel):
    project_id: Ident | None = None
    version: int | None = Field(default=None, ge=1)
    title: str | None = Field(default=None, min_length=1, max_length=200)
    scope: Text | None = None
    objective: Text | None = None
    work_type: Text | None = None
    work_period: Text | None = None
    owner: Text | None = None
    original_work_conclusion: Text | None = None
    original_work_status: Text | None = None
    subject_org_ids: list[Ident] | None = Field(default=None, max_length=100)
    role_periods: list[Period] | None = Field(default=None, max_length=100)


class Registration(StrictModel):
    category: Literal["report", "working_paper", "inquiry", "explanation", "policy", "ledger", "delivery", "other"] = (
        "other"
    )
    disposition: Literal["pending", "usable", "background", "duplicate", "superseded"] = "pending"
    classification_confirmed: bool = False
    reviewed: bool = False
    note: Text = ""
    related_material_id: str = Field(default="", max_length=191)
    batch: Text = ""
    document_stage: Text = ""


class Reopening(ProjectKey):
    version: int = Field(ge=1)
    reason: str = Field(min_length=1, max_length=2000)


class Collection(ProjectKey):
    material_ids: list[Ident] = Field(min_length=1, max_length=150)
    registration: Registration
    matter_ids: list[Ident] = Field(default_factory=list, max_length=150)


class Matter(ProjectKey):
    matter_id: Ident | None = None
    version: int | None = Field(default=None, ge=1)
    title: str | None = Field(default=None, min_length=1, max_length=200)
    description: Text | None = None
    original_finding: Text | None = None
    original_conclusion: Text | None = None
    original_source_note: Text | None = None
    work_period: Text | None = None
    subject_org_ids: list[Ident] | None = Field(default=None, max_length=100)


class MatterDecision(ProjectKey):
    matter_id: Ident
    version: int = Field(ge=1)
    review_state: Literal["pending", "needs_more", "checked", "excluded"]
    review_note: str = Field(min_length=1, max_length=12000)


class Refinement(ProjectKey):
    material_ids: list[Ident] = Field(min_length=1, max_length=40)
    matter_ids: list[Ident] = Field(min_length=1, max_length=150)


class Delivery(ProjectKey):
    note: str = Field(min_length=6, max_length=12000)
    version: int = Field(ge=1)
    archive: bool = True


@read_capability(
    "special.list", "查阅本机构专项整理档案", Search, InstanceResult, permissions=["draft.read"], assistants=["builder"]
)
def listing(ctx: CapabilityContext, body: Search) -> InstanceResult:
    with closing(ctx.connection_factory()) as conn:
        visible, bound = visibility.scope_for(conn).predicate(history="all")
        condition = (
            "e.kind='project' AND e.payload->>'$.project_mode'='special_review' AND "
            + visible
            + " AND LOCATE(?,e.title)>0"
        )
        params = (*bound, body.search.strip())
        total = conn.execute("SELECT COUNT(*) FROM entities e WHERE " + condition, params).fetchone()[0]
        rows = conn.execute(
            "SELECT e.id,e.title,e.status,e.version,e.updated_at FROM entities e WHERE "
            + condition
            + " ORDER BY e.updated_at DESC,e.id LIMIT ? OFFSET ?",
            (*params, body.limit, body.offset),
        )
        return InstanceResult(data={"items": [dict(row) for row in rows], "total": total})


@mutation("special.save", "保存专项名称与整理范围", SaveProject)
def save(ctx: CapabilityContext, body: SaveProject) -> InstanceResult:
    data = body.model_dump(exclude_none=True, exclude={"project_id"})
    conn = ctx.require_transaction()
    if body.project_id:
        if body.version is None or "title" in data or "work_type" in data:
            raise ApiError("VALIDATION_FAILED", "修改档案须提供当前版本，专项名称和类别在建档时确定。")
        ident = records.change_scope(conn, body.project_id, data)
    else:
        ident = records.open_record(conn, data)
    p = special_projects.project(conn, ident)
    return InstanceResult(data={"id": ident, "version": p["version"], "title": p["title"]})


@mutation("special.reopen", "重新打开已交付专项", Reopening, confirm="L2", assistants=[])
def reopen(ctx: CapabilityContext, body: Reopening) -> InstanceResult:
    from backend.projects import apply_project_action

    conn = ctx.require_transaction()
    visibility.require_local_element(conn, body.project_id, lock=True)
    project = special_projects.project(conn, body.project_id)
    if project["status"] not in {"archived", "completed", "published"}:
        raise ApiError("PRECONDITION_FAILED", "该专项已可继续办理。")
    apply_project_action(conn, project, {"action": "revise", "reason": body.reason, "version": body.version})
    return InstanceResult(data={"id": project["id"], "status": project["status"]})


@mutation("special.collect", "归集专项材料并核对分类", Collection)
def collect(ctx: CapabilityContext, body: Collection) -> InstanceResult:
    data = body.model_dump(exclude_unset=True, exclude={"project_id"})
    records.collect(ctx.require_transaction(), body.project_id, data)
    return InstanceResult(data={"project_id": body.project_id, "material_ids": list(dict.fromkeys(body.material_ids))})


@mutation("special.save_matter", "登记专项事项与原工作结论", Matter)
def matter(ctx: CapabilityContext, body: Matter) -> InstanceResult:
    conn = ctx.require_transaction()
    data = body.model_dump(exclude_none=True, exclude={"project_id", "matter_id"})
    if body.matter_id:
        if body.version is None:
            raise ApiError("VALIDATION_FAILED", "请提供事项当前版本。")
        records.change_matter(conn, body.project_id, body.matter_id, data)
        ident = body.matter_id
    else:
        ident = records.add_matter(conn, body.project_id, data)["entity"]["id"]
    return InstanceResult(data={"id": ident, "project_id": body.project_id})


@mutation("special.review_matter", "复核专项事项", MatterDecision, "review.decide", confirm="L2", assistants=[])
def check_matter(ctx: CapabilityContext, body: MatterDecision) -> InstanceResult:
    records.change_matter(
        ctx.require_transaction(), body.project_id, body.matter_id, body.model_dump(exclude={"project_id", "matter_id"})
    )
    return InstanceResult(data={"id": body.matter_id, "review_state": body.review_state})


@mutation("special.refine", "按事项发起跨材料提炼", Refinement)
def refine(ctx: CapabilityContext, body: Refinement) -> InstanceResult:
    return InstanceResult(
        data=records.queue_refinement(
            ctx.require_transaction(), body.project_id, body.model_dump(exclude={"project_id"})
        )
    )


@read_capability(
    "special.check_delivery",
    "核对专项交付前的待办事项",
    ProjectKey,
    InstanceResult,
    permissions=["draft.read"],
    assistants=["builder"],
)
def check_delivery(ctx: CapabilityContext, body: ProjectKey) -> InstanceResult:
    return InstanceResult(data=special_projects.workspace(body.project_id)["audit"])


@mutation("special.deliver", "审定专项并形成冻结交付版本", Delivery, "review.decide", confirm="L2", assistants=[])
def deliver(ctx: CapabilityContext, body: Delivery) -> InstanceResult:
    conn = ctx.require_transaction()
    if special_projects.project(conn, body.project_id, True)["version"] != body.version:
        raise ApiError("VERSION_CONFLICT")
    edition = records.deliver(conn, body.project_id, body.model_dump(exclude={"project_id", "version"}))
    return InstanceResult(data={"id": edition["id"], "version": edition["version"], "project_id": body.project_id})


@read_capability("special.export", "下载已审定的专项交付档案", Edition, InstanceResult, permissions=["draft.read"])
def export(ctx: CapabilityContext, body: Edition) -> InstanceResult:
    version = special_projects.get_delivery(body.project_id, body.delivery_id)["version"]
    path = (
        "/api/special-projects/"
        + quote(body.project_id, safe="")
        + "/deliveries/"
        + quote(body.delivery_id, safe="")
        + "/export"
    )
    query = urlencode({"format": body.format, "workspace_id": ctx.principal.tenant_id})
    return InstanceResult(data={"href": path + "?" + query, "format": body.format, "version": version})


class SourcePosition(StrictModel):
    source_id: Ident
    source_version: str = Field(default="", max_length=191)
    anchor_id: str = Field(default="", max_length=191)
    chunk_id: str = Field(default="", max_length=191)
    start: int | None = Field(default=None, ge=0)
    end: int | None = Field(default=None, ge=0)
    quote: Text = ""
    row_no: int | None = Field(default=None, ge=1)
    column_name: str = Field(default="", max_length=255)


class SpecialEvidenceDraft(ProjectKey):
    matter_id: Ident
    source_ref: SourcePosition
    stance: Literal["supports", "explains", "contradicts", "gap"]
    note: Text = ""


class EvidenceDecision(ProjectKey):
    evidence_id: Ident
    version: int = Field(ge=1)
    review_state: Literal["pending", "confirmed", "excluded"]
    note: str = Field(min_length=1, max_length=12000)


@mutation("special.save_evidence", "登记事项的原文依据与立场", SpecialEvidenceDraft)
def add_evidence(ctx: CapabilityContext, body: SpecialEvidenceDraft) -> InstanceResult:
    row = records.add_evidence(
        ctx.require_transaction(), body.project_id, body.model_dump(exclude_unset=True, exclude={"project_id"})
    )
    return InstanceResult(data={"id": row["entity"]["id"], "matter_id": body.matter_id})


@mutation(
    "special.review_evidence",
    "核对事项引文的作用与立场",
    EvidenceDecision,
    "review.decide",
    confirm="L2",
    assistants=[],
)
def review_evidence(ctx: CapabilityContext, body: EvidenceDecision) -> InstanceResult:
    records.check_evidence(
        ctx.require_transaction(),
        body.project_id,
        body.evidence_id,
        body.model_dump(exclude={"project_id", "evidence_id"}),
    )
    return InstanceResult(data={"id": body.evidence_id, "review_state": body.review_state})


class CandidateSource(SourcePosition):
    matter_id: Ident | None = None
    evidence_id: Ident | None = None


class CandidateDraft(ProjectKey):
    candidate_id: Ident | None = None
    version: int = Field(ge=1)
    kind: Literal["rule", "knowledge", "skill", "data"]
    title: str = Field(min_length=1, max_length=150)
    content: str = Field(min_length=1, max_length=12000)
    matter_ids: list[Ident] = Field(min_length=1, max_length=150)
    source_refs: list[CandidateSource] = Field(min_length=1, max_length=150)
    boundary: Text = ""
    questions: Text = ""


class CandidateDecision(ProjectKey):
    candidate_id: Ident
    version: int = Field(ge=1)
    action: Literal["adopt", "reject", "merge", "defer", "restore"]
    reason: str = Field(min_length=1, max_length=12000)
    existing_asset_id: Ident | None = None
    target_id: Ident | None = None
    followup_owner: Text = ""
    merged_content: Text = ""


class Formation(ProjectKey):
    version: int = Field(ge=1)
    candidate_ids: list[Ident] = Field(min_length=1, max_length=150)


def current(ctx: CapabilityContext, project_id: str, version: int) -> dict:
    record = special_projects.project(ctx.require_transaction(), project_id, True)
    if record["version"] != version:
        raise ApiError("VERSION_CONFLICT")
    return record


@mutation("special.save_candidate", "从已归集的依据起草候选", CandidateDraft)
def save_candidate(ctx: CapabilityContext, body: CandidateDraft) -> InstanceResult:
    from backend.domains.work import candidates

    current(ctx, body.project_id, body.version)
    data = body.model_dump(exclude_none=True, exclude={"project_id", "candidate_id", "version"})
    conn = ctx.require_transaction()
    row = (
        candidates.edit(conn, body.project_id, body.candidate_id, data)
        if body.candidate_id
        else candidates.create(conn, body.project_id, data)
    )
    return InstanceResult(data={"id": row["id"], "status": row["status"]})


@mutation("special.decide_candidate", "核对并处置专项候选", CandidateDecision, confirm="L2")
def decide_candidate(ctx: CapabilityContext, body: CandidateDecision) -> InstanceResult:
    from backend.domains.work import candidates

    current(ctx, body.project_id, body.version)
    row = candidates.decide(
        ctx.require_transaction(), body.project_id, body.candidate_id, body.model_dump(exclude_none=True)
    )["candidate"]
    return InstanceResult(data={"id": row["id"], "status": row["status"], "entity_id": row.get("entity_id")})


@mutation("special.form_proposal", "把已选专项候选纳入建设方案", Formation)
def form(ctx: CapabilityContext, body: Formation) -> InstanceResult:
    from backend.domains.work import proposals
    from backend.projects import _save

    p = current(ctx, body.project_id, body.version)
    keys = set(body.candidate_ids)
    chosen = [x for x in p["payload"].get("asset_candidates", []) if x["id"] in keys]
    if len(chosen) != len(keys):
        raise ApiError("NOT_FOUND")
    ident = proposals.create(ctx.require_transaction(), p, chosen)
    _save(ctx.require_transaction(), p, "形成专项建设方案", detail=f"纳入 {len(chosen)} 项待核对候选。")
    return InstanceResult(data={"changeset_id": ident, "project_id": p["id"]})
