"""Small public contracts for the two durable assistant workspaces."""

from typing import Literal

from pydantic import Field, JsonValue

from backend.core.errors import StrictModel
from backend.domains.task_json import TaskResult

Assistant = Literal["builder", "analyst"]
Profile = Literal["fast", "deep"]


class Workspace(StrictModel):
    assistant: Assistant


class Capsule(StrictModel):
    entity_id: str | None = Field(default=None, min_length=1, max_length=191)
    scenario_id: str | None = Field(default=None, min_length=1, max_length=64)


class ConversationStart(Workspace):
    title: str = Field(default="新会话", min_length=1, max_length=100)
    context: Capsule = Field(default_factory=Capsule)


class ConversationId(StrictModel):
    conversation_id: str = Field(min_length=1, max_length=64)


class ToolRequest(StrictModel):
    capability: str = Field(min_length=1, max_length=100)
    arguments: dict[str, JsonValue] = Field(default_factory=dict, max_length=35)


class Turn(ConversationId):
    text: str = Field(min_length=1, max_length=6000)
    profile: Profile = "fast"
    request: ToolRequest | None = None
    client_token: str = Field(min_length=12, max_length=72, pattern=r"^[a-zA-Z0-9_-]+$")


class RenewAction(ConversationId):
    action_id: str = Field(min_length=1, max_length=64)


class Decision(RenewAction):
    choice: Literal["confirm", "reject"]


class RunId(ConversationId):
    run_id: str = Field(min_length=1, max_length=64)


class EventCursor(RunId):
    after: int = Field(default=0, ge=0, le=1000000)


class Plan(TaskResult):
    reply: str = Field(default="", max_length=4000)
    steps: list[ToolRequest] = Field(default_factory=list, max_length=4)


class Rename(StrictModel):
    title: str = Field(min_length=1, max_length=100)


class Erase(StrictModel):
    confirm: Literal[True]
