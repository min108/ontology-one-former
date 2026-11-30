"""The portable deployment format admits named business settings only."""

from datetime import date
from typing import Annotated, Literal, Self

from pydantic import Field, StrictBool, field_validator, model_validator

from backend.api.v2.orgs import Category
from backend.core.errors import StrictModel

OrgId = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_-]{0,63}$")]
Username = Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9_.@-]{2,79}$")]
Code = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]{0,63}$")]
ModelName = Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,199}$")]
Access = Literal["read_published", "read_private", "write"]


class Institution(StrictModel):
    name: str = Field(min_length=1, max_length=200)
    category: Category
    short_name: str | None = Field(max_length=120)
    org_code: str | None = Field(max_length=120)
    parent_id: OrgId | None
    sort_order: int = Field(strict=True, ge=0, le=1000000)
    status: Literal["active", "disabled"]


class Domain(StrictModel):
    name: str = Field(min_length=1, max_length=100)
    status: Literal["active", "inactive"]


class Role(StrictModel):
    institution: OrgId
    role: Literal["admin", "modeler", "reviewer", "analyst", "viewer"]
    group_steward: StrictBool
    grants: dict[OrgId, Access] = Field(max_length=1000)


class Calendar(StrictModel):
    workdays: list[str] = Field(default_factory=list, max_length=3660)
    holidays: list[str] = Field(default_factory=list, max_length=3660)

    @field_validator("workdays", "holidays")
    @classmethod
    def dates(cls, values: list[str]) -> list[str]:
        if any(date.fromisoformat(v).isoformat() != v for v in values):
            raise ValueError("工作日表应使用实际的年-月-日日期。")
        return sorted(set(values))


class Settings(StrictModel):
    demo_space_enabled: StrictBool | None = None
    cq_blocking_default: StrictBool | None = None
    ask_due_workdays: int | None = Field(default=None, strict=True, ge=1, le=10)
    ask_open_limit: int | None = Field(default=None, strict=True, ge=3, le=10)
    workday_calendar: Calendar | None = None


class ModelTiers(StrictModel):
    model: ModelName
    deep_model: ModelName | None = None


class SiteConfig(StrictModel):
    format: Literal["ontology-deployment/1"] = "ontology-deployment/1"
    organizations: dict[OrgId, Institution] = Field(min_length=1, max_length=1000)
    domains: dict[Code, Domain] = Field(max_length=1000)
    roles: dict[Username, Role] = Field(max_length=20000)
    settings: dict[OrgId, Settings] = Field(max_length=1000)
    models: dict[OrgId, ModelTiers] = Field(max_length=1000)

    @model_validator(mode="after")
    def references(self) -> Self:
        orgs = self.organizations
        if (
            "hq" not in orgs
            or orgs["hq"].category != "headquarters"
            or orgs["hq"].status != "active"
            or orgs["hq"].parent_id
        ):
            raise ValueError("正式机构目录须含启用的总部根节点。")
        if self.domains.get("general") and self.domains["general"].status != "active":
            raise ValueError("综合领域须保持启用。")
        for ident, org in orgs.items():
            if ident.startswith("demo-") or (ident != "hq" and org.category == "headquarters"):
                raise ValueError("仅允许正式机构和唯一的总部。")
            seen = {ident}
            parent = org.parent_id
            while parent:
                if parent in seen or parent not in orgs:
                    raise ValueError("机构上下级不完整或存在循环。")
                seen.add(parent)
                parent = orgs[parent].parent_id
        if any(key not in orgs or orgs[key].status != "active" for key in self.settings.keys() | self.models.keys()):
            raise ValueError("机构设置须引用正式目录中的启用机构。")
        for role in self.roles.values():
            home = orgs.get(role.institution)
            if (
                not home
                or (role.institution == "hq" and role.role == "admin")
                or (role.group_steward and role.institution != "hq")
            ):
                raise ValueError("角色或集团治理职责与正式机构不一致。")
            for target, access in role.grants.items():
                if target not in orgs or target == role.institution or access == "write":
                    raise ValueError("普通账户的跨机构授权无效。")
                if role.institution != "hq" and not (
                    access == "read_published"
                    and home.category == "headquarters_department"
                    and orgs[target].category in {"headquarters", "headquarters_department"}
                ):
                    raise ValueError("该机构不能接受这项跨机构授权。")
        return self
