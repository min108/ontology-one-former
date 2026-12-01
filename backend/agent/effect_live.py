"""Run the original-material and product arms with the same configured model and signed demo analysts."""

import asyncio
import hashlib
import json
from contextlib import ExitStack, closing
from pathlib import Path
from time import monotonic

from fastapi import HTTPException
from fastapi.testclient import TestClient
from pydantic import ValidationError

from backend import agent_tasks, db, demo_blueprints, demo_pack, jobs
from backend.agent.effect_raw import RawSources
from backend.agent.evals import Site
from backend.agent.scoring import require
from backend.assistant.models import Plan
from backend.core.errors import ApiError
from backend.domains.analysis_tables import Operation
from backend.security import demo_space, store
from backend.security.context import Principal, use_context


class World:
    def __init__(self, stack: ExitStack, install: bool) -> None:
        self.site = Site(stack)
        self.raw_actor = self.site.fixture.identity(self.site.clients["analyst"])
        self.clients: dict[str, TestClient] = {}
        if not install:
            return
        from backend.main import app

        admin = self.site.fixture.login("fixture.superadmin")
        stack.callback(admin.close)
        real = self.site.fixture.identity(admin)

        def remember_disposable_mirrors() -> None:
            # The fixture drops only its own random database namespace.
            for tenant in demo_space.MIRRORS:
                row = store.get_tenant(tenant)
                if row and row["status"] != "demo_cleared":
                    self.site.fixture.names[tenant] = row["db_name"]

        stack.callback(remember_disposable_mirrors)
        demo_pack.run(real, "world", "load")
        demo_pack.run(real, "world", "connect_construction")
        # The demonstration seeds the refund report synchronously. Its earlier queue notification
        # may still precede the first evaluated turn. Let the normal worker acknowledge it first.
        while asyncio.run(jobs.run_one(agent_only=True)):
            pass
        for tenant in demo_space.MIRRORS:
            token, person = demo_space.enter(real, tenant, "analyst")
            stack.callback(store.revoke_session, person, person.session_id)
            client = TestClient(app)
            stack.callback(client.close)
            client.cookies.set(store.COOKIE_NAME, token)
            client.headers.update({"X-CSRF-Token": store.csrf_token(token), "X-Workspace-Id": tenant})
            self.clients[tenant] = client


RAW_PROTOCOL = (
    '每轮提交一个 JSON 对象。检索全文示例 {"action":"search","query":"关键词","file":"清单中的材料路径"}，'
    'file 可省略。计算示例 {"action":"table","source":"文件名或上一计算回执","operations":[{"op":"group_aggregate",'
    '"columns":[],"measures":[{"function":"count","name":"合同笔数"}]}]}。operations 为空可读取表头和原行。'
    "连接可在 join 操作内指定 right_source。来源清单给出每列的 formula_fields。"
    '操作均只读取数据。写答案用 {"action":"answer","paragraphs":["结论","业务依据","观察时点与局限","下一步"],'
    '"facts":[{"label":"业务量名称","value":123,"unit":"元"}],"citations":["真实回执编号"]}。'
    "只可引用本次返回的回执。没有证据时明确说明；不要照抄格式示例中的数值。"
)


def asked(question: dict) -> str:
    return question["question"] + " 演示资料的统一观察日为 2026-11-01。"


def original_answer(actor: Principal, pack: Path, question: dict) -> tuple[dict, dict, dict]:
    raw = RawSources(pack, question["org"])
    system = (pack / "effect/prompt_raw.txt").read_text(encoding="utf-8") + "\n" + RAW_PROTOCOL
    start = {
        "org": question["org"],
        "as_of": "2026-11-01",
        "question": asked(question),
        "files": raw.sources,
        "table_operation_schema": Operation.model_json_schema(),
    }
    messages = [
        {"role": "system", "content": system},
        {"role": "user", "content": json.dumps(start, ensure_ascii=False)},
    ]
    calls = 0
    log = []
    requested_read = False
    observations = []
    for step in range(8):
        if step == 7:
            messages.append(
                {
                    "role": "user",
                    "content": "这是最后一次答复。请用 action=answer 提交已取得的结论、真实回执和余下缺口。",
                }
            )
        try:
            response = asyncio.run(
                agent_tasks.execute_controlled(
                    actor,
                    mode="task",
                    profile="fast",
                    wait_for_slot=True,
                    metadata={"messages": messages, "json_mode": True},
                    timeout_seconds=75,
                )
            )
        except HTTPException as err:
            return (
                {},
                {},
                {
                    "model_calls": calls,
                    "tool_calls": log,
                    "observations": observations,
                    "error": error_code(err),
                    "user_actions": 1,
                },
            )
        calls += 1
        text = response["text"]
        action, command = "", {}
        try:
            command = json.loads(text)
            action = command.get("action") if isinstance(command, dict) else ""
            if action == "answer":
                if not raw.receipts and not requested_read and step < 7:
                    requested_read = True
                    messages.append(
                        {
                            "role": "user",
                            "content": (
                                "当前实际取得的原件回执为零。需要依据时请直接提交 search 或 table 的 JSON 对象，"
                                "执行器会返回原文。若选择回答证据不足，请仅陈述实际发生的操作。"
                            ),
                        }
                    )
                    continue
                answer = answer_shape(command)
                refs = {
                    k: {
                        "files": list(r["files"]),
                        "line_numbers": r["files"],
                        "hashes": [raw.sources[name]["sha256"] for name in r["files"]],
                        "support": json.dumps(r["sample"], ensure_ascii=False),
                    }
                    for k, r in raw.receipts.items()
                    if k in answer["citations"]
                }
                return (
                    answer,
                    refs,
                    {"model_calls": calls, "tool_calls": log, "observations": observations, "user_actions": 1},
                )
            if action == "search":
                result = raw.search(command.get("query", ""), command.get("file"))
            elif action == "table":
                result = raw.table(command.get("source", ""), command.get("operations", []))
            else:
                raise ValueError("请选择 search、table 或 answer")
            log.append(action)
            observations.append(
                {
                    "action": action,
                    "file": command.get("file") if action == "search" else command.get("source"),
                    "receipts": [h["receipt"] for h in result["hits"]] if action == "search" else [result["receipt"]],
                }
            )
        except ValidationError as err:
            result = {
                "error": "原表操作参数不符合声明式工具定义。",
                "fields": [(v["loc"], v["type"]) for v in err.errors(include_input=False)[:4]],
            }
        except (ValueError, TypeError, KeyError, ApiError):
            result = {"error": "所提操作或答复未通过校验，请核对工具参数、字段和当次回执。"}
        if "error" in result:
            attempted = action if action in ("search", "table", "answer") else "invalid_command"
            name = command.get("file" if action == "search" else "source") if isinstance(command, dict) else None
            observations.append(
                {
                    "action": attempted,
                    "status": "rejected",
                    "file": name if isinstance(name, str) and name in raw.sources else None,
                    "reason": result["error"],
                    "receipts": [],
                }
            )
        messages.extend(
            [
                {"role": "assistant", "content": text[:12000]},
                {"role": "user", "content": json.dumps({"tool_result": result}, ensure_ascii=False)},
            ]
        )
    return (
        {},
        {},
        {
            "model_calls": calls,
            "tool_calls": log,
            "observations": observations,
            "error": "STEP_LIMIT",
            "user_actions": 1,
        },
    )


def answer_shape(command: dict) -> dict:
    paragraphs, facts, citations = (command.get(k) for k in ("paragraphs", "facts", "citations"))
    if not (
        isinstance(paragraphs, list)
        and 1 <= len(paragraphs) <= 12
        and all(isinstance(s, str) for s in paragraphs)
        and isinstance(facts, list)
        and len(facts) <= 40
        and all(
            isinstance(f, dict)
            and isinstance(f.get("label"), str)
            and type(f.get("value")) in (str, int, float)
            and isinstance(f.get("unit", ""), str)
            for f in facts
        )
        and isinstance(citations, list)
        and all(isinstance(s, str) for s in citations)
    ):
        raise ValueError("invalid answer")
    return {"completed": True, "paragraphs": paragraphs, "facts": facts, "citations": list(dict.fromkeys(citations))}


def product_answer(world: World, pack: Path, question: dict) -> tuple[dict, dict, dict]:
    tenant = question["org"]
    org = tenant.removeprefix("demo-")
    actor = world.clients[tenant]
    principal = world.site.fixture.identity(actor)
    receipt = world.site.fixture.receipt
    catalog = {}
    material_lines = {}
    for f in sorted((pack / "materials" / tenant).glob("*.md")):
        identity = hashlib.sha256(("ONTOLOGY-DEMO14-SOURCE-" + org + "-" + f.stem).encode()).hexdigest()[:24]
        catalog["material_" + identity] = f.relative_to(pack).as_posix()
        material_lines[f.relative_to(pack).as_posix()] = f.read_text(encoding="utf-8").splitlines()
    if org in demo_blueprints.RETAINED_MATERIALS:
        _, file, _ = demo_blueprints.RETAINED_MATERIALS[org]
        identity = hashlib.sha256(("ONTOLOGY-DEMO14-SOURCE-" + org).encode()).hexdigest()[:24]
        catalog["material_" + identity] = file
        material_lines[file] = (pack / file).read_text(encoding="utf-8").splitlines()
    for f in sorted((pack / "datasets").glob(org + "-*.csv")):
        catalog[demo_blueprints.ident(org, "dataset", f.stem.removeprefix(org + "-"))] = f.relative_to(pack).as_posix()
    cid = receipt(
        actor.post("/api/v2/agent/conversations", json={"assistant": "analyst", "title": "效果对照 " + question["id"]})
    )["data"]["id"]
    details = {"user_actions": 1}
    try:
        started = monotonic()
        run, _ = world.site.worker_turn(actor, cid, asked(question), Plan(), "live", details)
        details["answer_seconds"] = round(monotonic() - started, 3)
        if run["status"] != "completed":
            return {}, {}, details
        visible = run["answer"]
        answer = {
            "completed": True,
            "paragraphs": [visible["conclusion"], *visible["limitations"], *(v["text"] for v in visible["excerpts"])],
            "facts": visible["facts"],
            "citations": [r["receipt_id"] for r in visible["sources"]],
        }
        mapped = {}
        for item in run["receipts"]:
            if item["id"] not in answer["citations"]:
                continue
            check = actor.post(
                "/api/v2/capabilities/object.requery:invoke", json={"conversation_id": cid, "receipt_id": item["id"]}
            )
            valid = check.status_code == 200 and check.json()["data"].get("changed") is False
            paths = set()
            traced = []
            with use_context(principal), closing(db.connect()) as conn:
                for ref in item.get("sources", []):
                    identity = ref["id"]
                    if ref["kind"] == "binding":
                        row = conn.execute(
                            "SELECT source_id FROM ont_bindings WHERE id=? AND version=?", (identity, ref["version"])
                        ).fetchone()
                        identity = row[0] if row else ""
                    if identity in catalog:
                        paths.add(catalog[identity])
                    if ref["kind"] == "entity" and identity not in catalog:
                        evidence = actor.post(
                            "/api/v2/capabilities/evidence.trace:invoke", json={"entity_id": identity}
                        )
                        if evidence.status_code == 200:
                            for source in evidence.json()["sources"]:
                                file = catalog.get(source.get("material_id"))
                                quote = source.get("quote", "")
                                if file in material_lines and source.get("anchor_id") and quote:
                                    for line in material_lines[file]:
                                        if quote in line or (len(line) > 15 and line in quote):
                                            paths.add(file)
                                            traced.append(line)
            evidence = json.dumps(item.get("summary", {}), ensure_ascii=False) + "\n" + "\n".join(dict.fromkeys(traced))
            mapped[item["id"]] = {"files": sorted(paths), "support": evidence, "valid": valid}
        details.update(model_calls=details.get("completed_model_calls", 0), tool_calls=details["called"])
        return answer, mapped, details
    finally:
        close_evaluation_chat(world, actor, cid)


def close_evaluation_chat(world: World, actor: TestClient, cid: str) -> None:
    receipt = world.site.fixture.receipt
    detail = receipt(actor.get("/api/v2/agent/conversations/" + cid))["data"]
    for run in detail["runs"]:
        if run["status"] in {"queued", "running", "waiting_user"}:
            receipt(actor.post("/api/v2/agent/cancel", json={"conversation_id": cid, "run_id": run["id"]}))
    receipt(actor.post("/api/v2/agent/conversations/" + cid + "/archive", json={}))
    receipt(actor.post("/api/v2/agent/conversations/" + cid + "/erase", json={"confirm": True}))
    require(actor.get("/api/v2/agent/conversations/" + cid).status_code == 404, "evaluation chat still readable")


def error_code(error: Exception) -> str:
    if isinstance(error, HTTPException) and isinstance(error.detail, dict):
        return str(error.detail.get("code", "MODEL_UNAVAILABLE"))
    return type(error).__name__
