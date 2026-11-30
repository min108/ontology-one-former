"""Bounded inputs shared by the federation workbench, assistant and confirmed page actions."""

from typing import Annotated, Literal, Self

from pydantic import Field, model_validator

from backend.core.errors import StrictModel

Key = Annotated[str, Field(min_length=1, max_length=191)]
Short = Annotated[str, Field(min_length=1, max_length=64)]
Reason = Annotated[str, Field(min_length=1, max_length=500)]
Level = Annotated[int, Field(ge=0, le=3)]
Relation = Literal["exact", "close", "broader", "narrower", "related", "none"]


class Part(StrictModel):
    module_id: Short
    release_id: Short
    level: Level = 1
    sensitive: list[Key] = Field(default_factory=list, max_length=500)


class Register(StrictModel):
    parts: list[Part] = Field(min_length=1, max_length=25)
    reason: Reason

    @model_validator(mode="after")
    def distinct(self) -> Self:
        if len({p.module_id for p in self.parts}) != len(self.parts):
            raise ValueError("每个组成部分只选择一次")
        return self


class Batch(StrictModel):
    batch_id: Short


class Action(Batch):
    revision: int = Field(ge=1)
    reason: Reason


class Align(Action):
    alignment_id: Short
    relation: Relation
    difference: str = Field(default="", max_length=500)
    unit_factor: float = Field(default=1, gt=0, le=1000000000, allow_inf_nan=False)
    property_map: dict[Short, Short] = Field(default_factory=dict, max_length=80)


class Resolution(Action):
    conflict_id: Short
    resolution: Literal["adopt_group", "map_local", "propose_group", "exception"]
    unit_factor: float = Field(default=1, gt=0, le=1000000000, allow_inf_nan=False)


class Decide(Action):
    decision: Literal["publish", "return"]


class Module(StrictModel):
    module_id: Short


class Share(Module):
    level: Level
    reason: Reason


class Purpose(StrictModel):
    fed_module_id: Short
    reason: Reason


class Barrier(StrictModel):
    a_tenant: Short
    b_tenant: Short
    max_level: Level
    reason: Reason
    valid_to: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")


class Duty(StrictModel):
    user_id: Short
    enabled: bool
    reason: Reason


class Domain(StrictModel):
    code: str = Field(pattern=r"^[a-z][a-z0-9_]{0,63}$")
    name: str = Field(min_length=1, max_length=100)
    status: Literal["active", "inactive"] = "active"


class GroupCatalog(StrictModel):
    q: str = Field(default="", max_length=100)
    domain: str | None = Field(default=None, max_length=64)
    scope: Literal["institution", "authorized"] = "authorized"
    limit: int = Field(default=100, ge=1, le=500)


class Query(StrictModel):
    group_key: Key
    mode: Literal["definition", "count", "sum", "detail"] = "definition"
    property: Short | None = None
    fields: list[Short] = Field(default_factory=list, max_length=20)
    limit: int = Field(default=20, ge=1, le=200)


class CoreSeed(StrictModel):
    reason: Reason


class CorePublish(StrictModel):
    release_id: Short
    reason: Reason


class Withdraw(Module):
    reason: Reason


class Core(StrictModel):
    action: Literal["prepare", "draft", "submit_release", "publish"]
    key: Short | None = None
    release_id: Short | None = None
    reason: Reason


class Ratify(Action):
    item_id: Short
    approve: bool
