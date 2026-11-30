"""REST binding: contracts are composed from the startup-time registry."""

import importlib
from functools import reduce
from operator import or_

from fastapi import APIRouter, Request
from pydantic import BaseModel

from backend.api.v2.system import router as system_router
from backend.capabilities.context import CapabilityContext
from backend.capabilities.registry import registry
from backend.core.errors import ErrorResponse
from backend.security.context import require_context
from backend.security.permissions import permissions_for

importlib.import_module("backend.capabilities.read")
importlib.import_module("backend.capabilities.model")
importlib.import_module("backend.capabilities.backup")
importlib.import_module("backend.capabilities.identity")
importlib.import_module("backend.capabilities.build")
importlib.import_module("backend.capabilities.reviews")
importlib.import_module("backend.capabilities.artifacts")
importlib.import_module("backend.capabilities.elements")
importlib.import_module("backend.capabilities.kernel")
importlib.import_module("backend.capabilities.relations")
importlib.import_module("backend.capabilities.semantic")
importlib.import_module("backend.capabilities.releases")
importlib.import_module("backend.capabilities.collections")
importlib.import_module("backend.capabilities.objects")
importlib.import_module("backend.capabilities.graph_view")
importlib.import_module("backend.capabilities.demo")
importlib.import_module("backend.capabilities.questions")
importlib.import_module("backend.capabilities.scenarios")
importlib.import_module("backend.capabilities.construction")
importlib.import_module("backend.capabilities.review_work")
importlib.import_module("backend.capabilities.assistant")
importlib.import_module("backend.capabilities.guidance")
importlib.import_module("backend.capabilities.workbenches")
importlib.import_module("backend.capabilities.specials")
importlib.import_module("backend.capabilities.work")
importlib.import_module("backend.capabilities.integrations")
importlib.import_module("backend.capabilities.analysis")
importlib.import_module("backend.capabilities.federated")
router = APIRouter(prefix="/api/v2")

router.include_router(system_router)
# The MCP server can register read tools before the HTTP app starts.
# A stable order keeps the OpenAPI contract identical in both processes.
contracts = sorted(registry.entries.values(), key=lambda item: item.id)
CapabilityInput = reduce(or_, (item.input for item in contracts))
CapabilityOutput = reduce(or_, (item.output for item in contracts))
ERROR_RESPONSES = {code: {"model": ErrorResponse} for code in (401, 403, 404, 409, 422, 500, 503)}


@router.post("/capabilities/{id}:invoke", response_model=CapabilityOutput, responses=ERROR_RESPONSES)
def invoke(id: str, body: CapabilityInput, request: Request) -> BaseModel:
    person = require_context()
    ctx = CapabilityContext(
        person, permissions=frozenset(permissions_for(person)), idempotency_key=request.headers.get("Idempotency-Key")
    )
    return registry.invoke(id, ctx, body.model_dump(exclude_unset=True, by_alias=True))


for module in (
    "orgs",
    "users",
    "grants",
    "audit",
    "prefs",
    "build",
    "artifacts",
    "elements",
    "materials",
    "meta",
    "releases",
    "collections",
    "demo",
    "sources",
    "agent",
):
    router.include_router(importlib.import_module("backend.api.v2." + module).router)
