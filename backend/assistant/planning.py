"""Resolve optional current-record read parameters before the durable gateway validates the plan."""

from backend.assistant.models import Plan, ToolRequest
from backend.assistant.store import dump
from backend.capabilities.registry import Capability

OBJECT_READS = {"object.query", "object.aggregate", "semantic.schema"}
DEFINITION_READS = {"metric.evaluate": "metric", "rule.evaluate": "rule"}


def bind_directory(rows: list[dict], record: dict) -> dict[str, tuple[str, str]]:
    defaults = {}
    for row in rows:
        name = row["name"]
        if name in OBJECT_READS and record.get("object"):
            field, ident = "object_type", record["object"]["id"]
        elif name == "semantic.describe" or (name in DEFINITION_READS and record.get("kind") == DEFINITION_READS[name]):
            field, ident = "entity_id", record["id"]
        else:
            continue
        schema = row["parameters"]
        if row["level"] != "L0" or field not in schema.get("properties", {}):
            continue
        schema["properties"][field].update(
            default=ident, description="省略时使用本次打开的已发布档案。另查档案需使用已核实的编号。"
        )
        schema["required"] = [key for key in schema.get("required", []) if key != field]
        defaults[name] = (field, ident)
    return defaults


def validate_reads(plan: Plan, tools: list[Capability], defaults: dict[str, tuple[str, str]]) -> Plan:
    directory = {tool.id: tool for tool in tools}
    previous = None
    steps = []
    for step in plan.steps:
        tool = directory.get(step.capability)
        if not tool or tool.confirm != "L0":
            # A write separates the observably different read states. The gateway
            # retains sole responsibility for authorization and human confirmation.
            previous = None
            steps.append(step)
            continue
        args = dict(step.arguments)
        if default := defaults.get(tool.id):
            args.setdefault(*default)
        parsed = tool.input.model_validate(args)
        signature = (tool.id, dump(parsed.model_dump(by_alias=True, mode="json")))
        repeatable = tool.id in OBJECT_READS or tool.id in DEFINITION_READS or tool.id == "semantic.describe"
        if not repeatable or signature != previous:
            steps.append(ToolRequest(capability=tool.id, arguments=args))
        previous = signature if repeatable else None
    return plan.model_copy(update={"steps": steps})


def usage(attempts: list[dict]) -> dict:
    if len(attempts) == 1:
        return attempts[0]
    keys = ("model_responses", "input_tokens", "output_tokens", "cache_read_tokens", "cache_write_tokens")
    return {
        **{
            key: sum(item[key] for item in attempts) if all(type(item.get(key)) is int for item in attempts) else None
            for key in keys
        },
        "complete": all(item.get("complete") for item in attempts),
    }
