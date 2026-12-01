"""Guided, versioned construction operations shared by the page and the assistant."""

import asyncio
from base64 import b64decode
from binascii import Error as B64Error
from contextlib import closing
from hashlib import sha256
from typing import Literal

from pydantic import Field, model_validator

from backend import authority, authority_local, db, provenance, skills
from backend.capabilities.assistant import Find, Skill
from backend.capabilities.construction import Sheet, book
from backend.capabilities.context import CapabilityContext, TenantTarget
from backend.capabilities.object_models import InstanceResult
from backend.capabilities.objects import mutation
from backend.capabilities.read import EmptyInput, read_capability
from backend.core.errors import ApiError, StrictModel
from backend.domains import interviews
from backend.infra.runtime_services import scripts_disabled
from backend.kernel import bindings, elements, semantic_graph
from backend.security import visibility


class InterviewId(StrictModel):
    material_id: str = Field(min_length=1, max_length=191)


class InterviewVersion(InterviewId):
    version: int = Field(ge=1)


class Narrative(StrictModel):
    material_id: str | None = Field(default=None, min_length=1, max_length=191)
    version: int | None = Field(default=None, ge=1)
    title: str = Field(default="", max_length=160)
    mode: Literal["interview", "record"] = "interview"
    text: str = Field(min_length=1, max_length=4000)

    @model_validator(mode="after")
    def current(self) -> "Narrative":
        if bool(self.material_id) != (self.version is not None):
            raise ValueError("已有访谈需要当前版本")
        return self


@read_capability(
    "interview.list", "查看访谈与记录稿", EmptyInput, InstanceResult, permissions=["draft.read"], assistants=["builder"]
)
def sessions(ctx: CapabilityContext, body: EmptyInput) -> InstanceResult:
    return InstanceResult(data=interviews.list_sessions(ctx))


@read_capability(
    "interview.get",
    "阅读访谈原话与追问",
    InterviewId,
    InstanceResult,
    permissions=["draft.read"],
    assistants=["builder"],
)
def transcript(ctx: CapabilityContext, body: InterviewId) -> InstanceResult:
    with closing(ctx.connection_factory()) as conn:
        return InstanceResult(data=interviews.view(interviews.source(conn, ctx, body.material_id)))


@mutation("interview.record", "保存一段访谈原话", Narrative)
def record(ctx: CapabilityContext, body: Narrative) -> InstanceResult:
    return InstanceResult(
        data=interviews.record(
            ctx, ident=body.material_id, title=body.title, mode=body.mode, text=body.text, version=body.version
        )
    )


@mutation("interview.finish", "从访谈原话形成经验方案", InterviewVersion)
def finish(ctx: CapabilityContext, body: InterviewVersion) -> InstanceResult:
    return InstanceResult(data=interviews.finish(ctx, body.material_id, body.version))


class SkillDraft(StrictModel):
    title: str = Field(min_length=1, max_length=160)
    summary: str = Field(default="", max_length=2000)
    package_name: str = Field(default="", max_length=64)


class PackageVersion(Skill):
    version: int = Field(ge=1)


class EntrypointEdit(StrictModel):
    version: int = Field(ge=1)
    before: str = Field(min_length=1, max_length=4096)
    after: str = Field(max_length=4096)
    reason: str = Field(min_length=1, max_length=500)


class PackageEdit(Skill):
    edit: skills.SaveBody | None = None
    entrypoint_edit: EntrypointEdit | None = None

    @model_validator(mode="after")
    def one_edit(self) -> "PackageEdit":
        if (self.edit is None) == (self.entrypoint_edit is None):
            raise ValueError("请选择完整保存或在当前入口文件中修订一处。")
        return self


class ImportPackage(StrictModel):
    title: str = Field(default="", max_length=160)
    zip_base64: str = Field(min_length=1, max_length=2796204)


def package_card(full: dict) -> dict:
    entity = full["entity"]
    return {
        "id": entity["id"],
        "title": entity["title"],
        "status": entity["status"],
        "version": entity["version"],
        "package_revision": full["package_revision"],
        "scripts_disabled": scripts_disabled(full["manifest"]),
        "digest": full["digest"],
        "last_test": full["last_test"],
        "validation": full["validation"],
    }


@read_capability(
    "skill.workbench", "查看开发中的技能包", Find, InstanceResult, permissions=["draft.read"], assistants=["builder"]
)
def directory(ctx: CapabilityContext, body: Find) -> InstanceResult:
    TenantTarget.require_local(ctx.principal, None)
    with closing(ctx.connection_factory()) as conn:
        scope = visibility.scope_for(conn)
        cond, ps = scope.predicate("e")
        rows = conn.execute(
            "SELECT e.id,e.title,e.summary,e.status,e.version,d.current_revision "
            "FROM entities e JOIN skill_documents d ON d.entity_id=e.id WHERE "
            + cond
            + " AND e.title LIKE ? ORDER BY e.updated_at DESC,e.id LIMIT ?",
            (*ps, "%" + body.q + "%", body.limit),
        )
        return InstanceResult(data={"items": [dict(r) for r in rows]})


@mutation("skill.draft", "起草本机构技能包", SkillDraft)
def draft(ctx: CapabilityContext, body: SkillDraft) -> InstanceResult:
    TenantTarget.require_local(ctx.principal, None)
    return InstanceResult(
        data=package_card(skills.create_package(skills.CreateBody(**body.model_dump()), ctx.require_transaction()))
    )


def authorize_skill(ctx: CapabilityContext, ident: str) -> None:
    TenantTarget.require_local(ctx.principal, None)
    with closing(ctx.connection_factory()) as conn:
        visibility.visible_entity(conn, ident)


@read_capability(
    "skill.validate",
    "核对技能包与依赖版本",
    PackageVersion,
    InstanceResult,
    permissions=["draft.read"],
    assistants=["builder"],
)
def validate(ctx: CapabilityContext, body: PackageVersion) -> InstanceResult:
    authorize_skill(ctx, body.skill_id)
    return InstanceResult(
        data=skills.validate_package(body.skill_id, skills.VersionBody(expected_version=body.version))
    )


@mutation("skill.test", "运行隔离测试并留存证明", PackageVersion, confirm="L2")
def test_package(ctx: CapabilityContext, body: PackageVersion) -> InstanceResult:
    authorize_skill(ctx, body.skill_id)
    result = asyncio.run(
        skills.test_package(
            body.skill_id, skills.VersionBody(expected_version=body.version), transaction=ctx.require_transaction()
        )
    )
    return InstanceResult(data=result)


@read_capability(
    "skill.explain_failure",
    "解释当前版本的测试结果",
    PackageVersion,
    InstanceResult,
    permissions=["draft.read"],
    assistants=["builder"],
)
def explain(ctx: CapabilityContext, body: PackageVersion) -> InstanceResult:
    authorize_skill(ctx, body.skill_id)
    with closing(ctx.connection_factory()) as conn:
        entity, doc = skills._document(conn, body.skill_id)
        skills._expected(entity, body.version)
        proof = skills._last_check(conn, doc) or {}
        report = proof.get("report") or {}
        reasons = {
            "ASSERTION_FAILED": "实际输出与用例的预期输出不同。请核对字段名称、类型和计算结果。",
            "STDOUT_NOT_JSON": "脚本输出无法解析为 JSON。请只输出契约要求的结果。",
            "SCRIPT_ERROR": "脚本在隔离环境中未能正常结束。请核对入口和输入字段。",
            "TIMEOUT": "执行超过时限。请缩小用例或检查循环。",
            "OUTPUT_LIMIT": "输出超出限制。请返回精简结果。",
            "RESOURCE_LIMIT": "测试达到资源上限。请缩小输入或分步计算。",
            "RUNNER_UNAVAILABLE": "隔离执行服务未就绪，待服务就绪后复测。",
            "RUNNER_BUSY": "隔离执行服务正在处理其他测试，请稍后复测。",
            "INVALID_TEST_REQUEST": "用例输入不符合测试契约。",
            "CANCELLED": "本次测试已停止。",
            "NOT_RUN": "此用例尚未运行。",
        }
        rows = [
            {
                "case": i + 1,
                "name": r.get("name"),
                "code": r.get("code"),
                "message": reasons.get(r.get("code"), "用例未通过，请核对输入和预期。"),
            }
            for i, r in enumerate(report.get("cases", []))
            if r.get("status") != "passed"
        ]
        return InstanceResult(
            data={
                "id": body.skill_id,
                "digest": doc["digest"],
                "outcome": proof.get("outcome", "untested"),
                "failures": rows,
                "next": "请先运行本版本测试。"
                if not proof
                else "请对照失败用例的预期输出修订草稿，再次测试。"
                if rows or proof.get("outcome") != "passed"
                else "本版本已有通过证明，可以提交独立审核。",
            }
        )


class PackageSubmission(PackageVersion):
    reason: str = Field(min_length=1, max_length=500)


@mutation("skill.submit", "提交有通过证明的技能包审核", PackageSubmission, "build.submit", confirm="L2")
def submit_package(ctx: CapabilityContext, body: PackageSubmission) -> InstanceResult:
    TenantTarget.require_local(ctx.principal, None)
    conn = ctx.require_transaction()
    visibility.require_local_element(conn, body.skill_id, lock=True)
    decision = skills.ActionBody(action="submit", expected_version=body.version, reason=body.reason)
    return InstanceResult(data=package_card(skills._action(body.skill_id, decision, conn)))


@mutation("skill.repair", "保存修订后的技能包", PackageEdit, confirm="L2")
def repair(ctx: CapabilityContext, body: PackageEdit) -> InstanceResult:
    TenantTarget.require_local(ctx.principal, None)
    conn = ctx.require_transaction()
    visibility.require_local_element(conn, body.skill_id, lock=True)
    edit = body.edit
    if change := body.entrypoint_edit:
        entity, document = skills._document(conn, body.skill_id, lock=True)
        skills._expected(entity, change.version)
        path = document["manifest"].get("entrypoint")
        files = document["files"]
        if not path or path not in files or files[path].count(change.before) != 1 or change.before == change.after:
            raise ApiError("ITEM_CHANGED", "请在当前入口文件中选择一处能够唯一定位、确实需要修订的原文。")
        edit = skills.SaveBody(
            expected_version=change.version,
            title=entity["title"],
            summary=entity["summary"],
            manifest=document["manifest"],
            files={**files, path: files[path].replace(change.before, change.after, 1)},
            reason=change.reason,
        )
    assert edit is not None
    return InstanceResult(data=package_card(skills._save_skill(body.skill_id, edit, conn)))


@mutation("skill.import_package", "导入并重新核对技能包", ImportPackage)
def import_zip(ctx: CapabilityContext, body: ImportPackage) -> InstanceResult:
    TenantTarget.require_local(ctx.principal, None)
    try:
        raw = b64decode(body.zip_base64, validate=True)
    except (B64Error, ValueError) as error:
        raise ApiError("VALIDATION_FAILED") from error
    result = skills.import_package(raw, body.title, ctx.require_transaction())
    return InstanceResult(data={**package_card(result), "warnings": result["import_warnings"]})


@read_capability(
    "skill.export",
    "取得指定版本的技能包下载入口",
    PackageVersion,
    InstanceResult,
    permissions=["draft.read"],
    assistants=["builder"],
)
def export_zip(ctx: CapabilityContext, body: PackageVersion) -> InstanceResult:
    authorize_skill(ctx, body.skill_id)
    with closing(ctx.connection_factory()) as conn:
        entity, doc = skills._document(conn, body.skill_id)
        skills._expected(entity, body.version)
        from urllib.parse import quote

        return InstanceResult(
            data={
                "id": body.skill_id,
                "digest": doc["digest"],
                "revision": doc["current_revision"],
                "download": "/api/skills/"
                + quote(body.skill_id, safe="")
                + "/export?version="
                + str(doc["current_revision"]),
            }
        )


class ObjectSuggest(StrictModel):
    entity_id: str = Field(min_length=1, max_length=191)
    dataset_id: str | None = Field(default=None, min_length=1, max_length=191)
    sheet: str = Field(default="", max_length=255)


class ObjectAdopt(ObjectSuggest):
    version: int = Field(ge=1)
    dataset_version: int = Field(ge=1)
    keys: list[str] = Field(min_length=1, max_length=40)
    identity: list[str] = Field(default_factory=list, max_length=10)


def object_proposal(conn: db.Connection, body: ObjectSuggest) -> dict:
    scope = visibility.scope_for(conn)
    obj, props = bindings.object_schema(conn, scope, body.entity_id)
    candidates = []
    dataset_version = None
    if body.dataset_id:
        data, _, sheet, fields = book(conn, Sheet(entity_id=body.dataset_id, sheet=body.sheet))
        dataset_version = data["version"]
        existing = {v["name"] for v in props.values()}
        standards = visibility.visible_entities(
            conn,
            {v["standard_id"] for v in fields.values() if v.get("standard_id")},
            scope=visibility.scope_for(conn, published_only=True),
        )
        for label, col in fields.items():
            original_key = data["id"] + "|" + sheet["name"] + "|" + col["column_name"]
            key = "col_" + sha256(original_key.encode()).hexdigest()[:12]
            if label in existing or col["column_name"] in existing or key in props:
                continue
            std = standards.get(col.get("standard_id"))
            candidates.append(
                {
                    "key": key,
                    "name": label,
                    "datatype": "string",
                    "data_id": std["id"] if std else None,
                    "note": "" if std else f"取自工作表“{sheet['name']}”的“{label}”列，标准数据项尚待核对。",
                    "source": data["id"],
                    "sheet": sheet["name"],
                    "identity_candidate": label.endswith(("编号", "编码", "ID", "代码")),
                    "needs_confirmation": True,
                }
            )
    impact = semantic_graph.analyze(conn, scope, body.entity_id)
    adjacent = semantic_graph.neighbors(conn, scope, body.entity_id, 1, "")
    return {
        "id": obj["id"],
        "title": obj["title"],
        "version": obj["version"],
        "status": obj["status"],
        "dataset_version": dataset_version,
        "properties": candidates,
        "identity": obj["payload"].get("identity", {}),
        "relations": [n for n in adjacent["nodes"] if n["kind"] == "link_type"],
        "rules": [n for n in adjacent["nodes"] if n["kind"] == "rule"],
        "impact": impact,
    }


@read_capability(
    "object.suggest",
    "核对对象属性、标识、关系及波及范围",
    ObjectSuggest,
    InstanceResult,
    permissions=["draft.read"],
    assistants=["builder"],
)
def suggest(ctx: CapabilityContext, body: ObjectSuggest) -> InstanceResult:
    TenantTarget.require_local(ctx.principal, None)
    with closing(ctx.connection_factory()) as conn:
        return InstanceResult(data=object_proposal(conn, body))


@mutation("object.adopt_properties", "把已核对的属性加入对象草稿", ObjectAdopt, confirm="L2")
def adopt(ctx: CapabilityContext, body: ObjectAdopt) -> InstanceResult:
    TenantTarget.require_local(ctx.principal, None)
    conn = ctx.require_transaction()
    entity = db.entity_json(
        conn.execute(
            "SELECT * FROM entities WHERE id=? AND kind='object_type' FOR UPDATE", (body.entity_id,)
        ).fetchone()
    )
    proposal = object_proposal(conn, body)
    if proposal["status"] not in {"draft", "returned"}:
        raise ApiError("PRECONDITION_FAILED", "请先阅读影响范围并发起修订。")
    if proposal["version"] != body.version or proposal["dataset_version"] != body.dataset_version:
        raise ApiError("VERSION_CONFLICT")
    chosen = {c["key"]: c for c in proposal["properties"] if c["key"] in body.keys}
    if len(chosen) != len(body.keys):
        raise ApiError("ITEM_CHANGED")
    payload = dict(entity["payload"])
    props = list(payload.get("properties", []))
    props.extend(
        {k: v for k, v in c.items() if k in {"key", "name", "datatype", "data_id", "note"} and v}
        for c in chosen.values()
    )
    if body.identity:
        if not set(body.identity) <= {p["key"] for p in props}:
            raise ApiError("VALIDATION_FAILED")
        payload["identity"] = {"properties": body.identity}
    updated = elements.update_draft(
        conn,
        entity,
        {
            "expected_version": body.version,
            "payload": {**payload, "properties": props},
            "reason": "依据台账核对对象属性",
        },
    )
    return InstanceResult(data={k: updated[k] for k in ("id", "title", "version", "status")})


class AuthoritySuggestion(StrictModel):
    type: Literal["workflow", "position"] = "workflow"
    subtype: str = Field(default="", max_length=100)
    text: str = Field(default="", max_length=16000)
    material_ids: list[str] = Field(default_factory=list, max_length=5)


@read_capability(
    "authority.suggest",
    "按原文整理权责规范草案",
    AuthoritySuggestion,
    InstanceResult,
    permissions=["draft.read"],
    assistants=["builder"],
)
def authority_suggest(ctx: CapabilityContext, body: AuthoritySuggestion) -> InstanceResult:
    TenantTarget.require_local(ctx.principal, None)
    with closing(ctx.connection_factory()) as conn:
        sources = []
        for ident in dict.fromkeys(body.material_ids):
            entity = visibility.visible_entity(conn, ident)
            if entity["kind"] != "material":
                raise ApiError("NOT_FOUND")
            original = provenance.get_source_version(conn, ident)
            sources.append(
                {
                    "material_id": ident,
                    "title": entity["title"],
                    "text": original["text"],
                    "source_version": original["id"],
                }
            )
        size = len(body.text.strip()) + sum(len(v["text"]) for v in sources)
        if not 1 <= size <= 20000:
            raise ApiError("VALIDATION_FAILED", "请提供两万字以内的办理依据。")
        return InstanceResult(
            data=authority_local.build_local_proposal(body.type, body.subtype, body.text, sources, [], [], [], [])
        )


class AuthorityDraft(StrictModel):
    draft: authority.SaveRequest


@mutation("authority.draft", "将已核对的权责规范保存为草稿", AuthorityDraft, confirm="L2")
def authority_save(ctx: CapabilityContext, body: AuthorityDraft) -> InstanceResult:
    TenantTarget.require_local(ctx.principal, None)
    conn = ctx.require_transaction()
    for ref in body.draft.spec.source_refs:
        visibility.visible_entity(conn, ref.get("material_id") or ref.get("source_id"))
    ident = authority.create_asset_record(conn, body.draft)
    return InstanceResult(data={"id": ident, "title": body.draft.title, "version": 1, "status": "draft"})


@read_capability(
    "skill.package_card", "读取当前技能草稿", Skill, InstanceResult, permissions=["draft.read"], assistants=["builder"]
)
def card(ctx: CapabilityContext, body: Skill) -> InstanceResult:
    authorize_skill(ctx, body.skill_id)
    with closing(ctx.connection_factory()) as conn:
        return InstanceResult(data=package_card(skills._detail(conn, *skills._document(conn, body.skill_id))))


@read_capability(
    "authority.list",
    "查看本机构权责规范",
    EmptyInput,
    InstanceResult,
    permissions=["draft.read"],
    assistants=["builder"],
)
def authority_list(ctx: CapabilityContext, body: EmptyInput) -> InstanceResult:
    TenantTarget.require_local(ctx.principal, None)
    with closing(ctx.connection_factory()) as conn:
        cond, params = visibility.scope_for(conn).predicate("e")
        rows = conn.execute(
            "SELECT e.id,e.title,e.status FROM entities e WHERE e.kind='rule' AND "
            "JSON_EXTRACT(e.payload,'$.authority_spec') IS NOT NULL AND "
            + cond
            + " ORDER BY e.updated_at DESC,e.id LIMIT 100",
            params,
        )
        return InstanceResult(data={"items": [dict(r) for r in rows]})
