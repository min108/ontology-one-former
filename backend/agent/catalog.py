"""Role-specific core tools and the authorized capability directory for a planning turn."""

from backend.capabilities.registry import Capability

COMMON = {
    "semantic.search",
    "semantic.resolve",
    "semantic.describe",
    "semantic.schema",
    "semantic.neighbors",
    "evidence.trace",
}
BUILDER = COMMON | {
    "impact.analyze",
    "quality.check_gates",
    "source.list",
    "source.read_text",
    "dataset.profile",
    "recipe.start",
    "recipe.status",
    "changeset.get",
    "changeset.add_items",
    "changeset.update_item",
    "changeset.decide_items",
    "changeset.validate",
    "changeset.apply",
    "changeset.apply_and_submit",
    "element.submit_draft",
    "workflow.next_actions",
    "skill.test",
    "skill.submit",
    "element.start_revision",
    "interview.record",
    "interview.finish",
    "binding.submit",
    "feedback.list",
}
ANALYST = COMMON | {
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
}
SCENARIO = {
    "scenario.get",
    "scenario.guide",
    "scenario.save",
    "scenario.panorama_update",
    "scenario.problem_save",
    "scenario.usage_save",
    "scenario.open_item_save",
    "scenario.advance",
    "scenario.ask_draft",
    "scenario.gap_analyze",
    "scenario.requirement_update",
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
}


def planning_catalog(tools: list[Capability], assistant: str, *, scenario: bool, group: bool) -> list[dict]:
    core = SCENARIO if scenario else BUILDER if assistant == "builder" else ANALYST
    return [
        {
            "name": tool.id,
            "title": tool.title,
            "description": tool.summary,
            "level": tool.confirm,
            "parameters": tool.input.model_json_schema(),
            "core": tool.id in core and (tool.id != "federation.query" or group),
        }
        for tool in tools
    ]
