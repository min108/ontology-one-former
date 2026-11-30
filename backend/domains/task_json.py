"""Typed task results over the institution's configured Harness, with no direct provider transport."""

import json
import re

from pydantic import BaseModel, ConfigDict, JsonValue

from backend import ai


class TaskResult(BaseModel):
    model_config = ConfigDict(extra="allow", strict=True)


class ReadingPlan(TaskResult):
    segments: list[dict[str, JsonValue]]


class CandidateBatch(TaskResult):
    # Evidence and candidate-level validation belong to the original, recoverable batch.
    candidates: list[JsonValue]
    coverage: list[JsonValue]


class FieldBatch(TaskResult):
    items: list[JsonValue]


async def complete_json(messages: list[dict], contract: type[TaskResult]) -> dict:
    """The caller owns checkpoints and retries; never replay an authorized call behind its back."""
    raw = await ai.complete(messages, json_mode=True)
    if isinstance(raw, str):
        raw = json.loads(re.sub(r"^```(?:json)?\s*|\s*```$", "", raw.strip()))
    return contract.model_validate(raw).model_dump(mode="json")
