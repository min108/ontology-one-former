"""Authenticated private workspaces and cursor-based event delivery."""

import asyncio
import json
from collections.abc import AsyncIterator

from fastapi import APIRouter, Request, UploadFile
from fastapi.responses import StreamingResponse

from backend import agent_tasks
from backend.assistant import expiry, gateway, runtime, store
from backend.assistant.models import Assistant, ConversationStart, Decision, Erase, Rename, RenewAction, RunId, Turn
from backend.capabilities.object_models import InstanceResult
from backend.capabilities.read import ReadinessOutput
from backend.core.errors import ApiError
from backend.infra.runtime_services import analysis_enabled
from backend.security.context import require_context

router = APIRouter(prefix="/agent")


@router.get("/workspaces/{assistant}", response_model=InstanceResult)
def workspace(assistant: Assistant, scenario_id: str | None = None) -> InstanceResult:
    p = require_context()
    conversations = store.conversations(p, assistant, scenario_id)
    scene = {}
    if scenario_id:
        state = runtime.scenario_state(p, scenario_id)
        scene = {
            "scenario_id": scenario_id,
            "version": state["version"],
            "consultation_members": [{k: m[k] for k in ("id", "label")} for m in state["consultation_members"]],
        }
    return InstanceResult(
        data={
            **conversations,
            "tools": gateway.public_tools(p, assistant, scenario_id),
            "table_analysis_enabled": analysis_enabled(),
            **({"scene": scene} if scene else {}),
        }
    )


@router.post("/conversations", response_model=InstanceResult)
def create(body: ConversationStart) -> InstanceResult:
    return InstanceResult(data=store.create(require_context(), body))


@router.get("/conversations/{cid}", response_model=InstanceResult)
def detail(cid: str) -> InstanceResult:
    return InstanceResult(data=store.detail(require_context(), cid))


@router.post("/turns", response_model=InstanceResult)
def post(body: Turn) -> InstanceResult:
    return InstanceResult(data=store.post(require_context(), body))


@router.post("/decisions", response_model=InstanceResult)
def decide(body: Decision) -> InstanceResult:
    return InstanceResult(data=store.decide(require_context(), body))


@router.post("/renew", response_model=InstanceResult)
def renew(body: RenewAction) -> InstanceResult:
    return InstanceResult(data=expiry.renew(require_context(), body))


@router.post("/cancel", response_model=InstanceResult)
def cancel(body: RunId) -> InstanceResult:
    return InstanceResult(data=store.cancel(require_context(), body.conversation_id, body.run_id))


@router.post("/conversations/{cid}/archive", response_model=InstanceResult)
def archive(cid: str) -> InstanceResult:
    return InstanceResult(data=store.archive(require_context(), cid))


@router.get("/runs/{rid}/events")
async def events(rid: str, request: Request, after: int = 0) -> StreamingResponse:
    person = require_context()
    try:
        cursor = max(after, int(request.headers.get("Last-Event-ID", "0")))
    except ValueError:
        raise ApiError("VALIDATION_FAILED") from None
    if not 0 <= cursor <= 1000000:
        raise ApiError("VALIDATION_FAILED")
    await asyncio.to_thread(store.replay, person, rid, cursor)

    async def stream() -> AsyncIterator[str]:
        seq = cursor
        beats = 0
        while not await request.is_disconnected():
            try:
                await asyncio.to_thread(agent_tasks.current, person)
                frame = await asyncio.to_thread(store.replay, person, rid, seq)
            except Exception:
                yield "event: reset\ndata: {}\n\n"
                return
            for item in frame["items"]:
                seq = item["seq"]
                yield f"id: {seq}\nevent: progress\ndata: {json.dumps(item, ensure_ascii=False)}\n\n"
            if frame["status"] in (*store.FINAL, "waiting_user") and len(frame["items"]) < 200:
                return
            if beats % 15 == 0:
                yield ": keepalive\n\n"
            beats += 1
            await asyncio.sleep(0.65)

    return StreamingResponse(
        stream(), media_type="text/event-stream", headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"}
    )


@router.get("/readiness")
def readiness() -> ReadinessOutput:
    from backend.capabilities.context import CapabilityContext
    from backend.capabilities.read import EmptyInput, readiness

    return readiness(CapabilityContext(require_context()), EmptyInput())


@router.post("/conversations/{cid}/attachments", response_model=InstanceResult)
def attach(cid: str, file: UploadFile) -> InstanceResult:
    from backend.assistant.attachments import add

    return InstanceResult(data=add(require_context(), cid, file))


@router.patch("/conversations/{cid}", response_model=InstanceResult)
def rename(cid: str, body: Rename) -> InstanceResult:
    return InstanceResult(data=store.rename(require_context(), cid, body.title))


@router.post("/conversations/{cid}/erase", response_model=InstanceResult)
def erase(cid: str, body: Erase) -> InstanceResult:
    return InstanceResult(data=store.erase(require_context(), cid))


@router.get("/activity", response_model=InstanceResult)
def active_work() -> InstanceResult:
    from backend import jobs
    from backend.assistant import inline
    from backend.capabilities.context import TenantTarget

    person = require_context()
    TenantTarget.require_local(person, None)
    rows = jobs.harness_queue_summaries(person, 40)
    own = {r["id"]: r for r in inline.listing(person, 40)}
    for r in rows:
        own.setdefault(r["id"], r)
    return InstanceResult(
        data={
            "items": sorted(own.values(), key=lambda r: r.get("updated_at") or r.get("created_at") or "", reverse=True)[
                :40
            ]
        }
    )
