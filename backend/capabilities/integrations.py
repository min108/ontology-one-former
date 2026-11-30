"""Page-only management of delegated applications, using their existing control-store transactions."""

from typing import Annotated, Literal

from pydantic import Field

from backend.capabilities.context import CapabilityContext
from backend.capabilities.object_models import InstanceResult
from backend.capabilities.registry import capability
from backend.core.errors import StrictModel
from backend.security import applications

AppId = Annotated[str, Field(min_length=1, max_length=64)]


class Register(StrictModel):
    action: Literal["register"]
    settings: applications.ApplicationCreate


class Update(StrictModel):
    action: Literal["update"]
    application_id: AppId
    settings: applications.ApplicationPatch


class Rotate(StrictModel):
    action: Literal["rotate"]
    application_id: AppId
    settings: applications.CredentialRotate


class Revoke(StrictModel):
    action: Literal["revoke"]
    application_id: AppId
    settings: applications.ApplicationRevoke


class IntegrationChange(StrictModel):
    change: Annotated[Register | Update | Rotate | Revoke, Field(discriminator="action")]


@capability(
    id="integration.manage",
    version="1.0",
    title="登记调用方和管理委托凭据",
    summary="在本机构确认委托账号、工具与映射范围，办理凭据轮换和撤销。",
    domain="integration",
    intent="admin",
    effect="state_change",
    confirm="L3",
    permissions=["admin.users"],
    assistants=[],
    mcp=False,
    input=IntegrationChange,
    output=InstanceResult,
    preconditions=[],
    idempotent=False,
    audit="metadata",
    limits={"timeout_s": 60, "max_result_bytes": 1048576},
)
def manage(ctx: CapabilityContext, body: IntegrationChange) -> InstanceResult:
    change = body.change
    if isinstance(change, Register):
        result = applications.create_application(change.settings)
    elif isinstance(change, Update):
        result = applications.update_application(change.application_id, change.settings)
    elif isinstance(change, Rotate):
        result = applications.rotate_credential(change.application_id, change.settings)
    else:
        result = applications.revoke_application(change.application_id, change.settings)
    return InstanceResult(data=result)
