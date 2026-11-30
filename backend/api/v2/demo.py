"""A demo role uses a separate session, explicitly linked to the initiating browser session."""

from typing import Literal

from fastapi import APIRouter, Request, Response

from backend import identity
from backend.capabilities.object_models import InstanceResult
from backend.core.errors import ApiError, StrictModel
from backend.security import demo_space, store
from backend.security.context import Principal, require_context

router = APIRouter(prefix="/demo")


class Entry(StrictModel):
    tenant: Literal["demo-eqp", "demo-con"]
    persona: str


def origin(request: Request, person: Principal) -> tuple[str, Principal]:
    if not person.session_id.startswith("DMS-"):
        return identity._raw(request), person
    raw = request.cookies.get(demo_space.ORIGIN_COOKIE, "")
    real = store.authenticate_session(raw, person.request_id)
    with store.control_connection() as conn, conn.cursor() as cur:
        linked = demo_space.active_origin(cur, person.session_id, person.tenant_id)
    if not real or not linked or real[0].session_id != linked["origin_session_id"]:
        raise ApiError("PERMISSION_DENIED")
    return raw, real[0]


@router.post("/enter", response_model=InstanceResult)
def enter(body: Entry, request: Request, response: Response) -> InstanceResult:
    person = require_context()
    raw, real = origin(request, person)
    # Check a completed installation under this caller's discovery scope.
    from backend.capabilities.context import CapabilityContext
    from backend.capabilities.demo import list_spaces
    from backend.capabilities.read import EmptyInput

    spaces = list_spaces(CapabilityContext(real), EmptyInput()).data["items"]
    if not any(row["tenant"] == body.tenant and row["status"] == "ready" for row in spaces):
        raise ApiError("NOT_FOUND")
    synthetic, _ = demo_space.enter(real, body.tenant, body.persona)
    if person.session_id.startswith("DMS-"):
        store.revoke_session(person, person.session_id)
    identity._cookie(response, request, raw, name=demo_space.ORIGIN_COOKIE, path=demo_space.COOKIE_PATH)
    identity._cookie(response, request, synthetic)
    return InstanceResult(data={"tenant": body.tenant, "persona": body.persona})


@router.post("/exit", response_model=InstanceResult)
def leave(request: Request, response: Response) -> InstanceResult:
    person = require_context()
    if not person.session_id.startswith("DMS-"):
        raise ApiError("DEMO_ONLY")
    raw, real = origin(request, person)
    store.revoke_session(person, person.session_id)
    identity._cookie(response, request, raw)
    response.delete_cookie(demo_space.ORIGIN_COOKIE, path=demo_space.COOKIE_PATH, httponly=True, samesite="lax")
    return InstanceResult(data={"tenant": real.tenant_id})
