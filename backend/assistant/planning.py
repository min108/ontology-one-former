"""Resolve optional current-record read parameters before the durable gateway validates the plan."""

import re
from copy import deepcopy

from backend.assistant.models import Plan, ToolRequest
from backend.assistant.store import dump
from backend.capabilities.registry import Capability
from backend.core.errors import ApiError
from backend.kernel.object_values import compile_conditions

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


def bind_scene_directory(rows: list[dict], scene: dict) -> None:
    for row in rows:
        if not row["name"].startswith("scenario."):
            continue
        schema = row["parameters"]
        for key in ("scenario_id", "version"):
            if key in schema.get("properties", {}):
                schema["properties"][key]["default"] = scene[key]
                schema["required"] = [field for field in schema.get("required", []) if field != key]


def spoken_name(value: str) -> str:
    # Spoken department and name may be joined by spaces or 的.
    return re.sub(r"[\s的]", "", value)


def mentions_account(text: str, username: str) -> bool:
    return bool(re.search(r"(?<![a-zA-Z0-9_.@-])" + re.escape(username) + r"(?![a-zA-Z0-9_.@-])", text))


def mentions_member(text: str, member: dict) -> bool:
    return mentions_account(text, member["username"]) or spoken_name(member["display_name"]) in spoken_name(text)


def consultation_recipient(people: list[dict], selected: object, question: str) -> str | None:
    named = [m for m in people if mentions_member(question, m)]
    qualified = [m for m in named if mentions_account(question, m["username"])]
    named = qualified or named
    if len(named) > 1:
        return None
    if selected in (None, ""):
        return named[0]["id"] if named else None
    if not isinstance(selected, str):
        return None
    matches = [
        m
        for m in people
        if selected in (m["id"], m["label"], m["username"]) or spoken_name(selected) == spoken_name(m["display_name"])
    ]
    if named:
        matches = [m for m in matches if m["id"] == named[0]["id"]]
    return matches[0]["id"] if len(matches) == 1 else None


def scope_scene(plan: Plan, tools: list[Capability], scene: dict, question: str = "") -> Plan:
    scoped = {tool.id: tool for tool in tools if tool.id.startswith("scenario.")}
    scoped.update({tool.id.replace(".", "_", 1): tool for tool in scoped.values()})
    steps = []
    for step in plan.steps:
        tool = scoped.get(step.capability)
        if not tool:
            steps.append(step)
            continue
        args = dict(step.arguments)
        for key in ("scenario_id", "version"):
            if key in tool.input.model_fields:
                args.setdefault(key, scene[key])
        if tool.id == "scenario.ask_draft" and args.get("scenario_id") == scene["scenario_id"]:
            member = consultation_recipient(scene.get("consultation_members", []), args.get("assignee_id"), question)
            if not member:
                return Plan(reply="请在“选择业务操作”中选择“草拟成员请教”，从当前场景的受请教成员名单选定要联系的人。")
            args["assignee_id"] = member
        steps.append(step.model_copy(update={"capability": tool.id, "arguments": args}))
    return plan.model_copy(update={"steps": steps})


class PlanIssue(ValueError):
    """A retryable schema issue, with platform-authored feedback only."""


class WorkspaceScopeMismatch(PlanIssue):
    def __init__(self) -> None:
        super().__init__(
            "所填机构与已签入工作区不一致。本机构查询可省略 tenant_id；如需另一机构，请说明应打开其获准的工作区。"
        )


class UnknownWorkspaceRecord(PlanIssue):
    def __init__(self) -> None:
        super().__init__("请使用 matching_records 中实际的档案编号及相应类型。没有所需编号时按原问题检索业务名称。")


def resolve_properties(args: dict, properties: list[dict]) -> dict:
    keys = {item["key"] for item in properties}
    labels: dict[str, set[str]] = {}
    for item in properties:
        if item.get("name"):
            labels.setdefault(item["name"], set()).add(item["key"])

    def resolve(value: object) -> object:
        if not isinstance(value, str) or value in keys:
            return value
        matches = labels.get(value, set())
        if len(matches) == 1:
            return next(iter(matches))
        if len(properties) < 100:
            raise PlanIssue("请从当前档案的 properties 选取唯一的字段 key。分组、筛选或明细列都须有相应属性。")
        return value

    args = deepcopy(args)
    if isinstance(pair := args.get("pair_window"), dict):
        if isinstance(pair.get("same_properties"), list):
            pair["same_properties"] = [resolve(k) for k in pair["same_properties"]]
        if "date_property" in pair:
            pair["date_property"] = resolve(pair["date_property"])
    for field in ("select", "group_by"):
        if isinstance(args.get(field), list):
            args[field] = [resolve(item) for item in args[field]]
    for field in ("where", "measures", "order_by"):
        if isinstance(args.get(field), list):
            for item in args[field]:
                if isinstance(item, dict) and "property" in item:
                    item["property"] = resolve(item["property"])
    return args


_ONE_RECORD = re.compile(
    r"(?:只|仅)(?:对|看|查|核对|计算|检查|评估|统计)\s*"
    r"(?:(?:编号|单号|合同号|登记号)(?:为|是)?[：:]?\s*)?"
    r"(?P<record>[A-Za-z][A-Za-z0-9_-]*\d[A-Za-z0-9_-]*)\s*(?:这|那)(?:一)?(?:张|笔|份|条|行|单)"
)


class RequestedScopeMissing(PlanIssue):
    """A read would present a wider result than the user explicitly requested."""


def check_requested_scope(steps: list[ToolRequest], question: str) -> None:
    requests = [s for s in steps if s.capability in {"object.query", "object.aggregate", *DEFINITION_READS}]
    if not requests:
        return
    single = _ONE_RECORD.search(question)
    if single and not re.search(r"对比|比较|同时|另(?:外|查)|全表", question):
        ident = single["record"]
        for step in requests:
            if not any(
                (clause.get("op") == "eq" and clause.get("value") == ident)
                or (clause.get("op") == "in" and clause.get("value") == [ident])
                for clause in step.arguments.get("where", [])
            ):
                raise RequestedScopeMissing("用户只要求核对指定的单据，请用实际业务字段和所给编号限定 where。")
    if re.search(r"原(?:始)?行|明细行", question) and re.search(r"在.{1,48}(?:中查|内查)|只(?:对|查|看)", question):
        reads = [s for s in requests if s.capability == "object.query"]
        if not reads or not all(s.arguments.get("where") or s.arguments.get("position") for s in reads):
            raise RequestedScopeMissing(
                "用户要查指定范围的原行。请用 object.query 按原问的站点、期间或编号填写 where。"
                "多选同一字段时用 in；该回执同时给出匹配总数和原行位置。"
            )


def validate_reads(
    plan: Plan,
    tools: list[Capability],
    defaults: dict[str, tuple[str, str]],
    record: dict | None = None,
    *,
    question: str = "",
) -> Plan:
    directory = {tool.id: tool for tool in tools}
    if not plan.steps and not plan.reply.strip():
        raise PlanIssue("请为用户提交一个有内容的答复或实际可办理的步骤。")
    # Direct SDK tools use an underscore where the capability gateway uses its namespace separator.
    aliases = {tool.id.replace(".", "_", 1): tool for tool in tools}
    seen: set[tuple[str, str]] = set()
    steps = []
    for step in plan.steps:
        tool = directory.get(step.capability) or aliases.get(step.capability)
        if not tool or tool.confirm != "L0":
            # A write separates the observably different read states. The gateway
            # retains sole responsibility for authorization and human confirmation.
            seen.clear()
            if tool:
                # Validate the proposal without materializing omitted optional fields.
                # Recipe-specific validators distinguish omitted fields from supplied defaults.
                tool.input.model_validate(step.arguments)
                step = step.model_copy(update={"capability": tool.id})
            steps.append(step)
            continue
        args = dict(step.arguments)
        default = defaults.get(tool.id)
        props = []
        if default:
            field, ident = default
            args.setdefault(field, ident)
            if (
                args[field] == ident
                and not args.get("as_of")
                and tool.id in {"object.query", "object.aggregate", *DEFINITION_READS}
            ):
                props = ((record or {}).get("object") or {}).get("properties", [])
                if props:
                    args = resolve_properties(args, props)
        parsed = tool.input.model_validate(args)
        if props and len(props) < 100:
            try:
                compile_conditions(parsed.where, {item["key"]: item for item in props})
            except ApiError as error:
                raise PlanIssue("请核对 where 中的字段类型、操作与区间上下限。") from error
        values = parsed.model_dump(by_alias=True, mode="json")
        if isinstance(values.get("where"), list):
            # Conditions form a conjunction. Presentation and sort order remain part of the request.
            values["where"] = sorted(values["where"], key=dump)
        signature = (tool.id, dump(values))
        repeatable = tool.id in OBJECT_READS or tool.id in DEFINITION_READS or tool.id == "semantic.describe"
        if not repeatable or signature not in seen:
            steps.append(ToolRequest(capability=tool.id, arguments=args))
        if repeatable:
            seen.add(signature)
    if record and question:
        check_requested_scope(steps, question)
    operations = {step.capability for step in steps}
    if (
        (record or {}).get("kind") == "object_type"
        and "object.aggregate" in directory
        and "object.query" in operations
        and operations <= {"object.query", "semantic.schema", "semantic.describe"}
        and re.search(r"合计|求和|平均值|平均金额|最大值|最小值", question)
        and not re.search(
            r"明细|逐笔|逐行|原行|行号|编号|清单|列[出举]|哪(?:些|几|笔|份)|[高低]于平均|超过平均|重复", question
        )
    ):
        raise PlanIssue("这项统计需要 object.aggregate 和所问的 measures。请保留筛选条件和指定的分组。")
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
