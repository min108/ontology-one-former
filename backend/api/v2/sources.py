"""Accept an actual streamed multipart file under the registered source.upload action."""

from typing import Annotated, Literal

from fastapi import APIRouter, File, Form, UploadFile

from backend.capabilities.construction import Upload, incoming_upload
from backend.capabilities.context import CapabilityContext
from backend.capabilities.object_models import InstanceResult
from backend.capabilities.registry import registry
from backend.security.context import require_context
from backend.security.permissions import permissions_for

router = APIRouter(prefix="/sources")


@router.post("/upload", response_model=InstanceResult)
def upload_file(
    file: Annotated[UploadFile, File()],
    kind: Literal["material", "dataset"] = Form(...),
    token: str = Form(..., min_length=1, max_length=80),
    header_start: int | None = Form(default=None, ge=1, le=100),
    header_rows: int | None = Form(default=None, ge=1, le=10),
    domain: str = Form(default="综合管理", max_length=100),
) -> InstanceResult:
    params = Upload(kind=kind, token=token, header_start=header_start, header_rows=header_rows, domain=domain)
    capture = incoming_upload.set(file)
    try:
        person = require_context()
        return registry.invoke(
            "source.upload",
            CapabilityContext(person, permissions=frozenset(permissions_for(person))),
            params.model_dump(),
        )
    finally:
        incoming_upload.reset(capture)
