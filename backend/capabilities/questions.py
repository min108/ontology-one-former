"""Deterministic questions over the same published objects, rules and metrics as the business pages."""

import hashlib
from contextlib import closing
from decimal import Decimal, InvalidOperation
from typing import Literal
from uuid import uuid4

from pydantic import Field

from backend import db
from backend.capabilities.context import CapabilityContext, TenantTarget
from backend.capabilities.object_models import InstanceResult, ObjectQuery, RunEvaluation
from backend.capabilities.objects import mutation
from backend.capabilities.read import read_capability
from backend.core.errors import ApiError, StrictModel
from backend.kernel import bindings, instance_evaluation, modules, objects, oxl
from backend.security import store, visibility


class QuestionFilter(StrictModel):
    module_id: str = Field(default="", max_length=64)
    entity_id: str = Field(default="", max_length=191)


class QuestionSave(StrictModel):
    module_id: str = Field(default="MOD-DEFAULT", min_length=1, max_length=64)
    entity_id: str = Field(min_length=1, max_length=191)
    question: str = Field(min_length=2, max_length=500)
    outcome: Literal["pass", "violate", "needs_review", "not_applicable"] = "violate"
    expected: str = Field(min_length=1, max_length=80)
    as_of: str = Field(min_length=10, max_length=10)
    blocking: bool | None = None
    definition_includes: str | None = Field(default=None, min_length=2, max_length=150)
    previous_update: str | None = Field(default=None, max_length=40)


class QuestionRun(StrictModel):
    question_id: str = Field(min_length=1, max_length=64)


def number(raw: object) -> Decimal:
    try:
        value = Decimal(str(raw))
    except InvalidOperation as error:
        raise ApiError("VALIDATION_FAILED", "标准答案需要填写确定的数值。") from error
    if not value.is_finite():
        raise ApiError("VALIDATION_FAILED")
    return value


def summary(row: dict) -> dict:
    spec = bindings.decode(row["check_spec"])
    return {
        **{k: row[k] for k in ("id", "question", "module_id", "kind", "last_result", "last_run_at", "updated_at")},
        **spec,
        "expected": bindings.decode(row["expected"])["value"],
        "blocking": bool(row["blocking"]),
    }


@read_capability("cq.list", "查看可重复核对的必答问题", QuestionFilter, InstanceResult)
def list_questions(ctx: CapabilityContext, body: QuestionFilter) -> InstanceResult:
    TenantTarget.require_local(ctx.principal, None)
    with closing(ctx.connection_factory()) as conn:
        scope = visibility.scope_for(conn, published_only=True)
        where = "status='active'"
        args = []
        if body.module_id:
            modules.get_module(conn, body.module_id)
            where += " AND module_id=?"
            args.append(body.module_id)
        if body.entity_id:
            visibility.visible_entity(conn, body.entity_id, scope=scope)
            where += " AND JSON_UNQUOTE(JSON_EXTRACT(check_spec,'$.entity_id'))=?"
            args.append(body.entity_id)
        rows = [
            summary(r)
            for r in conn.execute("SELECT * FROM competency_questions WHERE " + where + " ORDER BY question,id", args)
        ]
        visible = visibility.visible_entities(conn, {r["entity_id"] for r in rows}, scope=scope)
        return InstanceResult(data={"items": [r for r in rows if r["entity_id"] in visible]})


@mutation("cq.save", "保存必答问题", QuestionSave, "build.edit")
def save_question(ctx: CapabilityContext, body: QuestionSave) -> InstanceResult:
    TenantTarget.require_local(ctx.principal, None)
    conn = ctx.require_transaction()
    modules.get_module(conn, body.module_id)
    entity = visibility.visible_entity(conn, body.entity_id, scope=visibility.scope_for(conn, published_only=True))
    if body.definition_includes:
        if entity["kind"] not in {
            "term",
            "knowledge",
            "rule",
            "data",
            "object_type",
            "metric",
            "process",
            "position",
        } or number(body.expected) not in {0, 1}:
            raise ApiError("VALIDATION_FAILED", "定义核对须选择已发布的业务要素，标准答案为零或一。")
    elif entity["kind"] not in {"rule", "metric", "object_type"}:
        raise ApiError("VALIDATION_FAILED", "必答问题可以核对规则数量、指标数值或对象记录数。")
    try:
        day = oxl.as_of_date(body.as_of).isoformat()
    except oxl.OXLError as error:
        raise ApiError("VALIDATION_FAILED", str(error)) from error
    value = format(number(body.expected), "f")
    ident = (
        "CQ-"
        + hashlib.sha256(bindings.encode([body.module_id, body.entity_id, body.question.strip()]).encode()).hexdigest()[
            :28
        ]
    )
    row = conn.execute("SELECT * FROM competency_questions WHERE id=? FOR UPDATE", (ident,)).fetchone()
    spec = {"entity_id": body.entity_id, "outcome": body.outcome, "as_of": day}
    if body.definition_includes:
        spec["definition_includes"] = body.definition_includes.strip()
    default = conn.execute("SELECT value FROM org_settings WHERE setting_key='cq_blocking_default'").fetchone()
    blocking = body.blocking if body.blocking is not None else bool(default and bindings.decode(default[0]))
    stamp = db.now()
    if row:
        previous = summary(row)
        if (
            previous["expected"] == value
            and previous["blocking"] == blocking
            and bindings.decode(row["check_spec"]) == spec
        ):
            return InstanceResult(data=previous)
        if not body.previous_update or body.previous_update != row["updated_at"]:
            raise ApiError("VERSION_CONFLICT")
        conn.execute(
            "UPDATE competency_questions SET check_spec=?,expected=?,blocking=?,last_result=NULL,"
            "last_run_at=NULL,updated_at=? WHERE id=?",
            (bindings.encode(spec), bindings.encode({"value": value}), blocking, stamp, ident),
        )
    else:
        conn.execute(
            "INSERT INTO competency_questions(id,module_id,question,kind,"
            "check_spec,expected,blocking,created_by,created_at,updated_at) "
            "VALUES(?,?,?,?,?,?,?,?,?,?)",
            (
                ident,
                body.module_id,
                body.question.strip(),
                entity["kind"],
                bindings.encode(spec),
                bindings.encode({"value": value}),
                blocking,
                ctx.principal.user_id,
                stamp,
                stamp,
            ),
        )
    return InstanceResult(
        data=summary(conn.execute("SELECT * FROM competency_questions WHERE id=?", (ident,)).fetchone())
    )


@mutation("cq.run", "运行必答问题并保存结果", QuestionRun, "agent.analyst.use")
def run_question(ctx: CapabilityContext, body: QuestionRun) -> InstanceResult:
    TenantTarget.require_local(ctx.principal, None)
    with closing(ctx.connection_factory()) as read:
        row = read.execute(
            "SELECT * FROM competency_questions WHERE id=? AND status='active'", (body.question_id,)
        ).fetchone()
        if not row:
            raise ApiError("NOT_FOUND")
        question = summary(row)
    ident = question["entity_id"]
    kind = question["kind"]
    if question.get("definition_includes"):
        from backend.capabilities.elements import ElementGet, get_element

        with visibility.assistant_publication(True):
            entity = get_element(ctx, ElementGet(entity_id=ident)).data["entity"]
        actual = int(question["definition_includes"] in (entity["payload"].get("definition") or ""))
        receipt_id = "QRY-" + uuid4().hex
        store.append_audit(
            ctx.principal,
            "definition_query",
            receipt_id,
            "success",
            {"entity_id": ident, "version": entity["version"], "matched": bool(actual)},
        )
        report = {"receipt": {"id": receipt_id, "truncated": False}}
    elif kind == "object_type":
        report = objects.query(ctx, ObjectQuery(object_type=ident, limit=1))
        actual = report["total"]
    else:
        report = instance_evaluation.evaluate(
            ctx, RunEvaluation(entity_id=ident, limit=1, as_of=question["as_of"]), kind
        )
        actual = report["counts"][question["outcome"]] if kind == "rule" else (report["items"] or [{}])[0].get("value")
    state = (
        "unknown"
        if report["receipt"]["truncated"] or actual is None
        else "pass"
        if number(actual) == number(question["expected"])
        else "fail"
    )
    stamp = db.now()
    conn = ctx.require_transaction()
    fresh = conn.execute(
        "SELECT status,updated_at FROM competency_questions WHERE id=? FOR UPDATE", (body.question_id,)
    ).fetchone()
    if not fresh or fresh["status"] != "active" or fresh["updated_at"] != question["updated_at"]:
        raise ApiError("VERSION_CONFLICT")
    receipt = report["receipt"]["id"]
    conn.execute(
        "INSERT INTO cq_runs(cq_id,mode,result,actual,detail,run_by,run_at) VALUES(?,'manual',?,?,?,?,?)",
        (body.question_id, state, bindings.encode({"value": actual}), receipt, ctx.principal.user_id, stamp),
    )
    conn.execute(
        "UPDATE competency_questions SET last_result=?,last_run_at=? WHERE id=?", (state, stamp, body.question_id)
    )
    return InstanceResult(
        data={
            "id": body.question_id,
            "actual": actual,
            "expected": question["expected"],
            "result": state,
            "at": stamp,
            "receipt_id": receipt,
        }
    )


class QuestionRegression(StrictModel):
    module_id: str = Field(min_length=1, max_length=64)


@mutation("cq.regress", "重新核对场景必答问题", QuestionRegression, "agent.analyst.use")
def regress(ctx: CapabilityContext, body: QuestionRegression) -> InstanceResult:
    before = list_questions(ctx, QuestionFilter(module_id=body.module_id)).data["items"]
    results = []
    for q in before:
        current = run_question(ctx, QuestionRun(question_id=q["id"])).data
        results.append(
            {
                **current,
                "question": q["question"],
                "previous": q["last_result"],
                "changed": q["last_result"] is not None and current["result"] != q["last_result"],
            }
        )
    return InstanceResult(
        data={
            "items": results,
            "passed": sum(r["result"] == "pass" for r in results),
            "changed": sum(r["changed"] for r in results),
            "total": len(results),
        }
    )
