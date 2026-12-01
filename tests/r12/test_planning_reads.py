"""A signed context may supply read identifiers, while explicit targets and write boundaries survive."""

import asyncio
import json
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from fastapi import HTTPException

from backend import skill_harness
from backend.assistant import planning, runtime
from backend.assistant.models import Plan
from backend.capabilities.object_models import ObjectAggregate
from backend.capabilities.semantic import DescribeInput


class AnalyticalPlan(unittest.TestCase):
    def setUp(self) -> None:
        self.obj = SimpleNamespace(
            id="object.aggregate", confirm="L0", input=ObjectAggregate, summary="汇总", title="汇总"
        )
        self.card = SimpleNamespace(
            id="semantic.describe", confirm="L0", input=DescribeInput, summary="查定义", title="查定义"
        )
        self.tools = [self.obj, self.card]
        self.record = {"kind": "object_type", "id": "RECORD-1", "object": {"id": "RECORD-1", "properties": []}}
        self.args = {"measures": [{"agg": "count", "as": "n"}]}

    def test_current_defaults_coalesce_equivalent_reads_and_preserve_explicit_other_targets(self) -> None:
        directory = runtime.planning_catalog(self.tools, "analyst", scenario=False, group=False)
        defaults = planning.bind_directory(directory, self.record)
        self.assertEqual(defaults["object.aggregate"], ("object_type", "RECORD-1"))
        schema = next(row["parameters"] for row in directory if row["name"] == self.obj.id)
        self.assertEqual(schema["required"], ["measures"])
        write = {"capability": "changeset.apply", "arguments": {"changeset_id": "another"}}
        plan = Plan.model_validate(
            {
                "steps": [
                    {"capability": self.obj.id, "arguments": self.args},
                    {"capability": self.obj.id, "arguments": {**self.args, "object_type": "RECORD-1", "limit": 100}},
                    write,
                    {"capability": self.obj.id, "arguments": {**self.args, "object_type": "RECORD-2"}},
                ]
            }
        )
        checked = planning.validate_reads(plan, self.tools, defaults)
        self.assertEqual(
            [step.capability for step in checked.steps], ["object.aggregate", "changeset.apply", "object.aggregate"]
        )
        self.assertEqual([step.arguments.get("object_type") for step in checked.steps], ["RECORD-1", None, "RECORD-2"])
        self.assertNotIn("object_type", plan.steps[0].arguments)

    def test_one_schema_repair_has_no_untrusted_values_and_does_not_retry_a_provider_denial(self) -> None:
        actor = SimpleNamespace(tenant_id="org")
        args = (actor, "analyst", {"text": "计算笔数"}, {"entity_id": "RECORD-1"}, [], self.tools, "fast")
        good = {
            "text": json.dumps({"steps": [{"capability": "object.aggregate", "arguments": self.args}]}),
            "usage": {"input_tokens": 2},
        }
        bad = {
            "text": json.dumps(
                {
                    "steps": [
                        {
                            "capability": "object.aggregate",
                            "arguments": {"measures": [{"agg": "do-not-repeat-this", "as": "n"}]},
                        }
                    ]
                }
            ),
            "usage": {"input_tokens": 3},
        }
        with (
            patch.object(runtime, "selected_record", return_value=self.record),
            patch("backend.agent_tasks.execute_controlled", new=AsyncMock(side_effect=[bad, good])) as task,
        ):
            plan, origin, usage = asyncio.run(runtime.HarnessRuntime().plan(*args))
            self.assertEqual(origin, "harness")
            self.assertEqual(usage["input_tokens"], 5)
            self.assertEqual(plan.steps[0].arguments["object_type"], "RECORD-1")
            self.assertEqual(task.await_count, 2)
            feedback = task.await_args.kwargs["metadata"]["messages"][-1]["content"]
            self.assertIn("measures", feedback)
            self.assertNotIn("do-not-repeat-this", feedback)
        with (
            patch.object(runtime, "selected_record", return_value=self.record),
            patch(
                "backend.agent_tasks.execute_controlled",
                new=AsyncMock(side_effect=skill_harness._error("HARNESS_PROVIDER_AUTH")),
            ) as task,
            self.assertRaises(HTTPException),
        ):
            asyncio.run(runtime.HarnessRuntime().plan(*args))
        self.assertEqual(task.await_count, 1)
