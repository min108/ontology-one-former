"""Narrow instance API contracts. No caller can submit an SQL expression or a scan budget."""

from typing import Annotated, Literal, Self

from pydantic import Field, JsonValue, StrictInt, model_validator

from backend.core.errors import StrictModel

EntityId = Annotated[str, Field(min_length=1, max_length=191)]
Property = Annotated[str, Field(min_length=1, max_length=64, pattern=r"^[a-z][a-z0-9_]*$")]
Scalar = str | int | float | bool | None


class ObjectType(StrictModel):
    object_type: EntityId


class Condition(StrictModel):
    property: Property
    op: Literal["eq", "ne", "gt", "gte", "lt", "lte", "between", "in", "is_null", "is_not_null", "contains"] = Field(
        default="eq",
        description="between 的值为包含两端的数值或日期区间 [下限, 上限]。is_null、is_not_null 均可省略 value。",
    )
    value: Scalar | Annotated[list[Scalar], Field(min_length=1, max_length=50)] = None


class Order(StrictModel):
    property: Property
    dir: Literal["asc", "desc"] = "asc"


class ObjectScope(ObjectType):
    binding_id: EntityId | None = None
    where: list[Condition] = Field(default_factory=list, max_length=12)


class LedgerPosition(StrictModel):
    row_no: StrictInt = Field(ge=1, le=2147483647)
    binding_version: StrictInt = Field(ge=1)
    source_version: StrictInt = Field(ge=1)


class PairWindow(StrictModel):
    """在同一绑定内，按所选字段全等、日期相隔不超过指定自然日核对两条不同记录。"""

    same_properties: list[Property] = Field(min_length=1, max_length=8)
    date_property: Property
    within_days: StrictInt = Field(ge=0, le=3660)

    @model_validator(mode="after")
    def separate_keys(self) -> Self:
        if len(set(self.same_properties)) != len(self.same_properties) or self.date_property in self.same_properties:
            raise ValueError("请选择互不重复的相同字段及另一个日期字段。")
        return self


class ObjectQuery(ObjectScope):
    select: list[Property] | None = Field(default=None, min_length=1, max_length=100)
    order_by: list[Order] = Field(default_factory=list, max_length=8)
    limit: StrictInt = Field(default=50, ge=1, le=200)
    offset: StrictInt = Field(default=0, ge=0, le=50000)
    position: LedgerPosition | None = None
    pair_window: PairWindow | None = Field(default=None, description="核对同键且日期相近的记录对数和两侧原行。")

    @model_validator(mode="after")
    def position_needs_binding(self) -> Self:
        if self.pair_window and (self.select or self.order_by or self.position or self.offset):
            raise ValueError("记录配对按发生日期核对，可用 where 限定范围、limit 限定样例。")
        if self.position and not self.binding_id:
            raise ValueError("查看原行需要指定已发布的数据绑定。")
        return self


class Measure(StrictModel):
    """每项对应用户请求的一个量。count 不指定属性时数全部记录，指定属性时只数有值的记录。"""

    alias: Property = Field(alias="as")
    agg: Literal["count", "sum", "avg", "min", "max"]
    property: Property | None = None

    @model_validator(mode="after")
    def needs_property(self) -> Self:
        if self.agg != "count" and self.property is None:
            raise ValueError("请指定要汇总的属性。")
        return self


class AggregateOrder(StrictModel):
    field: Property
    dir: Literal["asc", "desc"] = "asc"


class ObjectAggregate(ObjectScope):
    group_by: list[Property] = Field(default_factory=list, max_length=8)
    measures: list[Measure] = Field(min_length=1, max_length=12)
    order_by: list[AggregateOrder] = Field(default_factory=list, max_length=8)
    limit: StrictInt = Field(default=100, ge=1, le=200)


class ObjectRef(ObjectType):
    binding_id: EntityId | None = None
    key: dict[Property, Scalar] = Field(min_length=1, max_length=20)


class Traverse(StrictModel):
    origin: ObjectRef = Field(alias="from")
    link: EntityId
    direction: Literal["forward", "reverse"] = "forward"
    select: list[Property] | None = Field(default=None, min_length=1, max_length=100)
    limit: StrictInt = Field(default=50, ge=1, le=200)


class BindingSpec(ObjectType):
    source_kind: Literal["dataset", "source_mapping"]
    source_id: EntityId
    sheet_name: str = Field(default="", max_length=255)


class BindingSave(BindingSpec):
    version: StrictInt | None = Field(default=None, ge=1)
    key_properties: list[Property] | None = Field(default=None, min_length=1, max_length=12)
    columns: dict[Property, str] = Field(default_factory=dict, max_length=100)


class BindingAction(StrictModel):
    binding_id: EntityId
    version: StrictInt = Field(ge=1)
    reason: str = Field(min_length=1, max_length=500)


class RunEvaluation(StrictModel):
    entity_id: EntityId
    binding_id: EntityId | None = None
    where: list[Condition] = Field(default_factory=list, max_length=12)
    group_by: list[Property] = Field(default_factory=list, max_length=8)
    limit: StrictInt = Field(default=50, ge=1, le=200)
    as_of: str | None = Field(default=None, max_length=40)


class InstanceResult(StrictModel):
    data: dict[str, JsonValue]
