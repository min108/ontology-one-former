"""Role-specific core tools and the authorized capability directory for a planning turn."""

from backend.capabilities.registry import Capability

# The isolated SDK worker accepts at most 24 directly registered business tools.
# The rest of the authorized directory remains available through tool_search.
MAX_DIRECT_TOOLS = 24
COMMON = (
    "semantic.search",
    "semantic.resolve",
    "semantic.describe",
    "semantic.schema",
    "semantic.neighbors",
    "evidence.trace",
)
BUILDER = (
    "impact.analyze",
    "quality.check_gates",
    "source.read_text",
    "dataset.profile",
    "recipe.start",
    "recipe.status",
    "changeset.get",
    "changeset.decide_items",
    "changeset.apply",
    "changeset.apply_and_submit",
    "element.submit_draft",
    "skill.test",
    "skill.submit",
    "element.start_revision",
    "interview.record",
    "interview.finish",
    "binding.submit",
    *COMMON,
    "source.list",
    "changeset.validate",
    "changeset.update_item",
    "changeset.add_items",
    "workflow.next_actions",
    "feedback.list",
)
ANALYST = (
    *COMMON,
    "semantic.paths",
    "object.query",
    "object.aggregate",
    "object.traverse",
    "object.requery",
    "rule.evaluate",
    "metric.evaluate",
    "analysis.compute",
    "skill.list",
    "skill.execute",
    "federation.query",
    "artifact.compose",
    "artifact.add_blocks",
    "artifact.update_block",
    "artifact.get",
    "artifact.finalize",
    "feedback.report_gap",
)
SCENARIO = (
    "scenario.get",
    "scenario.guide",
    "scenario.guide_record",
    "scenario.save",
    "scenario.panorama_update",
    "scenario.problem_save",
    "scenario.usage_save",
    "scenario.open_item_save",
    "scenario.advance",
    "scenario.ask_draft",
    "scenario.gap_analyze",
    "scenario.requirement_update",
    "scenario.create_draft",
    "scenario.fill",
    "scenario.merge_check",
    "semantic.search",
    "source.read_text",
    "dataset.profile",
    "recipe.start",
    "changeset.get",
    "changeset.update_item",
    "changeset.apply",
    "element.submit_draft",
    "cq.run",
)


BUILD_TOPICS = (
    (
        ("技能", "隔离测试", "用例"),
        (
            "skill.workbench",
            "skill.draft",
            "skill.validate",
            "skill.test",
            "skill.explain_failure",
            "skill.repair",
            "skill.submit",
        ),
    ),
    (
        ("对象", "标识属性"),
        (
            "object.suggest",
            "object.adopt_properties",
            "impact.analyze",
            "element.start_revision",
            "element.submit_draft",
            "evidence.trace",
        ),
    ),
    (
        ("台账", "工作表", "绑定", "一行含义"),
        (
            "dataset.profile",
            "dataset.rows",
            "dataset.confirm_grain",
            "dataset.confirm_column",
            "recipe.start",
            "binding.save_draft",
            "binding.validate",
            "binding.submit",
        ),
    ),
    (("访谈", "受访", "原话"), ("interview.record", "interview.get", "interview.finish", "changeset.decide_items")),
    (
        ("制度", "条文", "方案", "条目", "原件"),
        (
            "source.read_text",
            "recipe.start",
            "recipe.status",
            "changeset.get",
            "changeset.decide_items",
            "changeset.apply",
            "changeset.apply_and_submit",
        ),
    ),
)


def planning_catalog(
    tools: list[Capability], assistant: str, *, scenario: bool, group: bool, question: str = ""
) -> list[dict]:
    priority = SCENARIO if scenario else BUILDER if assistant == "builder" else ANALYST
    if assistant == "builder" and not scenario and question:
        topical = [name for words, names in BUILD_TOPICS if any(w in question for w in words) for name in names]
        priority = tuple(dict.fromkeys((*topical, *priority)))
    visible = {tool.id for tool in tools}
    eligible = [name for name in priority if name in visible and (name != "federation.query" or group)]
    core = set(eligible[:MAX_DIRECT_TOOLS])
    return [
        {
            "name": tool.id,
            "title": tool.title,
            "description": tool.summary,
            "level": tool.confirm,
            "parameters": tool.input.model_json_schema(),
            "core": tool.id in core,
        }
        for tool in tools
    ]
