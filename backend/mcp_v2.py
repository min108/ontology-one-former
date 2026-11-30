"""External names for the eleven read-only capabilities introduced with the instance layer."""

from contextlib import closing
from functools import lru_cache
from importlib import import_module

from pydantic import create_model

from backend import db
from backend.capabilities.context import CapabilityContext
from backend.capabilities.registry import READ_EFFECTS, registry
from backend.core.errors import ApiError
from backend.mcp_contracts import Receipt, ToolFailure, ToolInput, WarningMessage
from backend.security import applications, visibility
from backend.security.context import Principal

NAMES = {
    "ontology_search": ("semantic.search", "检索已发布且允许对外展示的本体内容。"),
    "ontology_resolve": ("semantic.resolve", "从名称或编号确定可见的业务要素。"),
    "ontology_describe": ("semantic.describe", "查看已发布要素的业务含义和版本。"),
    "ontology_schema": ("semantic.schema", "查看业务对象的属性、关系与获准使用的数据绑定。"),
    "ontology_neighbors": ("semantic.neighbors", "沿已确认关系查看可见的关联要素。"),
    "ontology_paths": ("semantic.paths", "查找两个可见要素之间至多三层的已确认关系。"),
    "ontology_evidence": ("evidence.trace", "追溯可见要素或本次授权范围内的查询回执。"),
    "ontology_object_query": ("object.query", "按业务属性从已授权的数据映射读取记录。"),
    "ontology_object_aggregate": ("object.aggregate", "按已授权的业务属性分组汇总，达到扫描上限时注明。"),
    "ontology_rule_check": ("rule.evaluate", "返回四类核对结论。不符表示与规则条件不一致，需回到来源核实。"),
    "ontology_metric": ("metric.evaluate", "按已公布的计算口径在授权数据上试算指标。"),
}
BY_CAPABILITY = {cap: name for name, (cap, _) in NAMES.items()}


@lru_cache(maxsize=1)
def models() -> dict[str, type[ToolInput]]:
    for module in ("read", "semantic", "objects", "graph_view"):
        import_module("backend.capabilities." + module)
    result = {}
    for name, (ident, _) in NAMES.items():
        item = registry.entries[ident]
        if not item.mcp or item.effect not in READ_EFFECTS:
            raise RuntimeError("External tool must map to a registered read capability")
        result[name] = create_model(name, __base__=(ToolInput, item.input))
    return result


def authorize(person: Principal, ident: str) -> None:
    name = BY_CAPABILITY.get(ident)
    if not name or person.identity_kind != "application":
        raise ApiError("PERMISSION_DENIED")
    applications.require_tool(person, name)


def describe_tools() -> dict:
    models()
    return {
        name: {"title": registry.entries[ident].title, "description": description, "version": "v2"}
        for name, (ident, description) in NAMES.items()
    }


def consumed_sources(principal: Principal, data: dict) -> list[Receipt]:
    from backend.kernel import bindings
    from backend.mcp_tools import _receipt

    report = data.get("receipt")
    if not isinstance(report, dict):
        return []
    provenance = {}
    with closing(db.connect()) as conn:
        scope = visibility.scope_for(conn, published_only=True, metadata_only=True)
        for expected in report["bindings"]:
            record = bindings.binding_row(conn, expected["id"])
            if record["source_kind"] != "source_mapping" or record["version"] != expected["version"]:
                raise ToolFailure("STALE_MAPPING", "本次查询的业务绑定已变更。")
            applications.require_mapping(principal, record["source_id"])
            bindings.verify(conn, scope, record)
            source, mapping, _ = bindings.external_mapping(conn, record["source_id"])
            provenance[mapping["id"]] = _receipt(source, mapping)
    return list(provenance.values())


def dispatch(principal: Principal, name: str, body: ToolInput) -> tuple[dict, list[Receipt], list[WarningMessage]]:
    ident = NAMES[name][0]
    values = body.model_dump(exclude={"contract_version", "timeout_ms"}, exclude_unset=True, by_alias=True)
    if name == "ontology_describe" and values.get("include_structure"):
        raise ToolFailure("FORBIDDEN", "外部应用可查看已发布的业务语言卡。")
    result = registry.invoke(ident, CapabilityContext(principal, binding="mcp"), values).model_dump(mode="json")
    data = result["data"] if set(result) == {"data"} else result
    with visibility.application_v2_projection():
        receipts = consumed_sources(principal, data)
    clipped = data.get("truncated") or (data.get("receipt") or {}).get("truncated")
    warnings = [WarningMessage(code="TRUNCATED", message="已达到扫描或展示上限，请缩小范围核对。")] if clipped else []
    return data, receipts, warnings
