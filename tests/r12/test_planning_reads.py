"""A signed context may supply read identifiers, while explicit targets and write boundaries survive."""

import asyncio
import json
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from fastapi import HTTPException

from backend import skill_harness
from backend.assistant import discovery, planning, runtime
from backend.assistant.models import Plan, ToolRequest
from backend.capabilities.object_models import Condition, ObjectAggregate, ObjectQuery
from backend.capabilities.semantic import DescribeInput
from backend.core.errors import ApiError
from backend.kernel.object_values import compile_conditions, matches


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

    def test_a_requested_record_or_filtered_source_rows_cannot_use_full_table_totals(self) -> None:
        def request(name: str, **args: object) -> list[ToolRequest]:
            return Plan.model_validate({"steps": [{"capability": name, "arguments": args}]}).steps

        question = "只对 AP-307 这张单据核对本次规则。"
        for where in ([], [{"property": "receipt", "op": "in", "value": ["AP-307", "AP-308"]}]):
            with self.assertRaises(planning.RequestedScopeMissing):
                planning.check_requested_scope(request("rule.evaluate", where=where), question)
        verified = [{"property": "receipt", "op": "eq", "value": "AP-307"}]
        planning.check_requested_scope(request("rule.evaluate", where=verified), question)
        planning.check_requested_scope(request("rule.evaluate"), "请对全部单据核对规则。")
        original = "在南北两个仓库中查冬季的入库原行，有几笔？"
        for name in ("object.aggregate", "object.query"):
            with self.assertRaises(planning.RequestedScopeMissing):
                planning.check_requested_scope(request(name), original)
        planning.check_requested_scope(
            request(
                "object.query",
                where=[
                    {"property": "仓库", "op": "in", "value": ["南仓", "北仓"]},
                    {"property": "期间", "op": "eq", "value": "冬季"},
                ],
            ),
            original,
        )
        planning.check_requested_scope(request("object.aggregate"), "汇总整份原表有几笔入库。")

    def test_amount_summary_needs_a_measure_but_source_line_requests_still_allow_query(self) -> None:
        read = SimpleNamespace(id="object.query", confirm="L0", input=ObjectQuery)
        plan = Plan.model_validate(
            {"steps": [{"capability": "object_query", "arguments": {"object_type": "RECORD-1"}}]}
        )
        for question in ("含税价合计多少钱？", "请计算上一期间的平均金额。"):
            with self.assertRaises(planning.PlanIssue):
                planning.validate_reads(plan, [read, self.obj], {}, self.record, question=question)
        for question in ("列出收货明细以便核对合计。", "哪几笔超过平均金额？", "经办的有几份？"):
            checked = planning.validate_reads(plan, [read, self.obj], {}, self.record, question=question)
            self.assertEqual(checked.steps[0].capability, "object.query")

    def test_scene_sdk_name_is_bound_before_schema_validation_and_preserves_explicit_targets(self) -> None:
        from backend.capabilities.guidance import Narrative

        write = SimpleNamespace(id="scenario.guide_record", input=Narrative, confirm="L1", title="原话", summary="原话")
        scene = {"scenario_id": "SCN-1", "version": 6}
        rows = runtime.planning_catalog([write], "builder", scenario=True, group=False)
        self.assertTrue(rows[0]["core"])
        for extra in ({}, {"scenario_id": "ANOTHER", "version": 2}):
            plan = Plan.model_validate(
                {"steps": [{"capability": "scenario_guide_record", "arguments": {"text": "收件后登记", **extra}}]}
            )
            bound = planning.scope_scene(plan, [write], scene)
            actual = planning.validate_reads(bound, [write], {}).steps[0]
            self.assertEqual(actual.capability, write.id)
            self.assertEqual(actual.arguments, {"text": "收件后登记", **scene, **extra})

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

    def test_read_deduplication_spans_metadata_and_canonical_sdk_names(self) -> None:
        filters = [{"property": "n", "op": "gt", "value": 0}, {"property": "n", "op": "lt", "value": 12}]
        steps = [
            {"capability": "object_aggregate", "arguments": {**self.args, "where": filters}},
            {"capability": "semantic.describe", "arguments": {}},
            {"capability": "object.aggregate", "arguments": {**self.args, "where": filters[::-1]}},
        ]
        defaults = {"object.aggregate": ("object_type", "CURRENT"), "semantic.describe": ("entity_id", "CURRENT")}
        outcome = planning.validate_reads(Plan.model_validate({"steps": steps}), self.tools, defaults)
        self.assertEqual([s.capability for s in outcome.steps], ["object.aggregate", "semantic.describe"])
        self.assertEqual(outcome.steps[0].arguments["where"], filters)
        with self.assertRaises(planning.PlanIssue):
            planning.validate_reads(Plan(reply=" "), self.tools, defaults)

    def test_named_source_replaces_only_lookup_steps_and_preserves_historical_or_specialized_reads(self) -> None:
        trace = SimpleNamespace(id="evidence.trace")
        tools = [*self.tools, trace, SimpleNamespace(id="semantic.search")]
        record = {"kind": "knowledge", "id": "DOC-7", "title": "【演示】货物签收办法"}
        search = Plan.model_validate({"steps": [{"capability": "semantic.search", "arguments": {"q": "货物"}}]})
        question = "货物签收办法规定谁签收？"
        got = discovery.reference_plan(question, search, [record], tools)
        self.assertEqual([(s.capability, s.arguments) for s in got.steps], [("evidence.trace", {"entity_id": "DOC-7"})])
        for different in ["检索货物签收办法", "回看货物签收办法，旧版怎样签收？", "另一份规范由谁签收？"]:
            self.assertEqual(discovery.reference_plan(different, search, [record], tools), search)
        historical = Plan.model_validate(
            {"steps": [{"capability": "semantic.describe", "arguments": {"entity_id": "DOC-7", "as_of": "2020-01-01"}}]}
        )
        self.assertEqual(discovery.reference_plan(question, historical, [record], tools), historical)
        calc = Plan.model_validate({"steps": [{"capability": "object.aggregate", "arguments": self.args}]})
        self.assertEqual(discovery.reference_plan(question, calc, [record], tools), calc)

    def test_trace_parameters_keep_requested_original_pages_and_explicit_tenant_limits(self) -> None:
        record = {"kind": "knowledge", "id": "D"}
        local = {"entity_id": "D", "source_page": {"offset": 0}}
        self.assertEqual(discovery.scoped_reference(local, record, "本处规定怎么办？", "org-1"), {"entity_id": "D"})
        self.assertEqual(discovery.scoped_reference(local, record, "请查第 1 页", "org-1"), local)
        with self.assertRaises(planning.WorkspaceScopeMismatch):
            discovery.scoped_reference({**local, "tenant_id": "other"}, record, "请查其他机构", "org-1")
        pinned = {"entity_id": "M", "tenant_id": "org-1", "source_page": {"offset": 40}}
        self.assertEqual(discovery.scoped_reference(pinned, {"kind": "material"}, "查原文", "org-1"), pinned)

    def test_only_unique_current_field_labels_are_resolved(self) -> None:
        properties = [
            {"key": "items", "name": "件数", "datatype": "integer"},
            {"key": "gross", "name": "金额", "datatype": "decimal"},
            {"key": "net", "name": "金额", "datatype": "decimal"},
        ]
        args = {"measures": [{"as": "n", "agg": "sum", "property": "件数"}]}
        record = {**self.record, "object": {**self.record["object"], "properties": properties}}
        defaults = {self.obj.id: ("object_type", record["id"])}

        def plan(args: dict) -> Plan:
            return Plan.model_validate({"steps": [{"capability": self.obj.id, "arguments": args}]})

        step = planning.validate_reads(plan(args), self.tools, defaults, record).steps[0]
        self.assertEqual(step.arguments["measures"][0]["property"], "items")
        self.assertEqual(args["measures"][0]["property"], "件数")
        for key in ["金额", "unknown"]:
            with self.assertRaises(planning.PlanIssue):
                planning.validate_reads(plan({**args, "group_by": [key]}), self.tools, defaults, record)
        other = {**self.args, "object_type": "OTHER", "group_by": ["unrelated_key"]}
        self.assertEqual(planning.validate_reads(plan(other), self.tools, defaults, record).steps[0].arguments, other)

    def test_date_ranges_have_two_ordered_typed_ends(self) -> None:
        props = {"day": {"datatype": "date"}}

        def interval(bounds: list) -> list:
            return compile_conditions([Condition(property="day", op="between", value=bounds)], props)

        compiled = interval(["2026-02-28", "2026-03-01"])
        self.assertEqual(
            [matches({"day": v}, compiled) for v in ["2026-02-27", "2026-02-28", "2026-03-01", None]],
            [False, True, True, False],
        )
        for bounds in [["2026-03-02", "2026-03-01"], ["2026-03-02"], ["2026-02-31", "2026-03-01"], [None, 2]]:
            with self.subTest(bounds=bounds), self.assertRaises(ApiError):
                interval(bounds)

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
