"""Prepare signed, case-local stages in the five public construction workbenches."""

from __future__ import annotations

import asyncio
import os
import tempfile
import threading
from contextlib import ExitStack, closing
from pathlib import Path
from time import monotonic, sleep
from typing import TYPE_CHECKING
from unittest.mock import patch

from backend import db, jobs
from backend.agent import analyst_fixture
from backend.agent.scoring import require
from backend.security.context import use_context

if TYPE_CHECKING:
    from backend.agent.evals import Site


def isolated_runner(stack: ExitStack) -> None:
    """Use the configured service, or serve the installed test image through a private local socket."""
    from backend.skill_execution import runner_status

    if runner_status()["available"] or os.name != "posix" or os.getenv("ONTOLOGY_SKILL_RUNNER_SOCKET"):
        return
    from ops.skill_runner import DockerRunner, RunnerServer

    directory = Path(stack.enter_context(tempfile.TemporaryDirectory(prefix="builder-eval-")))
    socket = str(directory / "runner.sock")
    runner = DockerRunner(socket, namespace="construction-eval")
    if not runner.image_id:
        return
    stack.callback(runner.reconcile)
    stack.callback(runner.stop.set)
    server = stack.enter_context(RunnerServer(socket, runner))
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
    thread.start()
    stack.callback(thread.join)
    stack.callback(server.shutdown)
    stack.enter_context(patch.dict(os.environ, {"ONTOLOGY_SKILL_RUNNER_SOCKET": socket}))


def common(site: Site) -> dict:
    ledger = analyst_fixture.install(site)
    evidence = site.fixture.evidence(site.clients["owner"], "登记时以双方签字的交接联核对原件，一联随办理记录留存。")
    return {**ledger, "evidence": evidence}


class Workshop:
    def __init__(self, site: Site, shared: dict, case: dict) -> None:
        self.site = site
        self.actor = site.clients["owner"]
        self.reference = shared["evidence"]
        self.case = case
        self.chain = case["category"]
        self.values = {
            "title": case["title"],
            "quote": case["original"],
            "ledger": shared["source"],
            "standard_object": shared["object"],
        }
        if self.chain == "regulation":
            ref = site.fixture.evidence(self.actor, case["original"])
            self.values.update(source=ref["material_id"], anchor=ref["anchor_id"], source_version=ref["source_version"])
        elif self.chain == "mapping":
            raw = ("收件号,收件站,登记期间,签收金额,箱数\n" + "\n".join(case["rows"]) + "\n").encode()
            result = site.fixture.receipt(
                self.actor.post(
                    "/api/datasets/upload",
                    data={"org_id": site.owner.tenant_id},
                    files={"file": (case["title"] + ".csv", raw, "text/csv")},
                )
            )
            ident = result["entity"]["id"]
            recovered = self.actor.get("/api/datasets/" + ident + "/source")
            require(recovered.status_code == 200 and recovered.content == raw, "workbook original changed")
            self.values["dataset"] = ident
            self.profile()
        elif self.chain == "object":
            payload = {
                "schema": "object_type/1",
                "definition": case["original"],
                "identity": {"properties": ["code"]},
                "properties": [{"key": "code", "name": "收件号", "datatype": "string", "data_id": "EVAL-D-code"}],
                "source_refs": [self.reference],
            }
            draft = self.call(
                "element.create_draft",
                {"kind": "object_type", "title": case["title"], "summary": case["original"], "payload": payload},
            )["entity"]
            signed = site.fixture.publish_asset(self.actor, site.clients["reviewer"], draft)
            self.values.update(entity=signed["id"], version=signed["version"])
            proposal = self.call("object.suggest", {"entity_id": signed["id"], "dataset_id": shared["source"]})
            candidate = next(c for c in proposal["properties"] if c["name"] == case.get("column", "收件站"))
            self.values.update(property=candidate["key"], dataset_version=proposal["dataset_version"])
        for stage in case["setup"].get("prior", []):
            self.prepare(stage)

    def call(self, name: str, args: dict, actor: str = "owner") -> dict:
        response = self.site.fixture.business(self.site.clients[actor], name, args)
        return response.get("data", response)

    def profile(self) -> dict:
        profile = self.call("dataset.profile", {"entity_id": self.values["dataset"]})
        self.values.update(sheet=profile["sheet"], version=profile["version"])
        return profile

    def prepare(self, stage: str) -> None:
        v = self.values
        if stage == "proposal":
            run = self.call("recipe.start", {"material_id": v["source"], "recipe": "A"})
            self.await_material(run["id"])
        elif stage == "mapped":
            path = "/api/datasets/" + v["dataset"]
            self.call(
                "dataset.confirm_grain", {"entity_id": v["dataset"], "version": v["version"], "grain": "每行一笔收件"}
            )
            profile = self.profile()
            standards = {label: "EVAL-D-" + key for key, (label, _) in analyst_fixture.FIELDS.items()}
            self.site.fixture.receipt(
                self.actor.put(
                    path + "/mappings",
                    json={
                        "mappings": [
                            {
                                "column_name": column["column"],
                                "standard_id": standards[column["name"]],
                                "status": "confirmed",
                                "transform": "identity",
                                "payload": {"reason": "逐列对照原表含义、经办主体、单位和一笔收件的粒度。"},
                            }
                            for column in profile["columns"]
                        ],
                        "reason": "已按本次签收原表核对各列",
                    },
                )
            )
            self.site.fixture.receipt(
                self.site.clients["reviewer"].post(path + "/publish", json={"acknowledge_unconfirmed": False})
            )
            self.profile()
        elif stage == "binding":
            current = self.call("binding.save_draft", self.binding_spec())
            v.update(binding=current["id"], binding_version=current["version"])
        elif stage == "validated":
            current = self.call("binding.validate", {"binding_id": v["binding"], "version": v["binding_version"]})
            require(current["validated"]["passed"], "fixture binding fails validation")
            v["binding_version"] = current["version"]
        elif stage == "interview":
            saved = self.call("interview.record", {"mode": "interview", "title": v["title"], "text": v["quote"]})
            v.update(source=saved["id"], version=saved["version"], source_version=saved["source_version"])
        elif stage == "experience":
            current = self.call("interview.finish", {"material_id": v["source"], "version": v["version"]})
            self.proposal(current["changeset_id"])
        elif stage == "knowledge_ready":
            self.qualify_knowledge()
        elif stage == "skill":
            current = self.call("skill.draft", {"title": v["title"], "summary": v["quote"]})
            v.update(skill=current["id"], version=current["version"])
        elif stage == "specified":
            current = self.skill_record()
            manifest = {
                **current["manifest"],
                "applicability": v["quote"],
                "inputs": {"type": "object"},
                "outputs": {"type": "object"},
                "steps": [{"title": "逐份检查", "instruction": v["quote"]}],
                "test_cases": [{"name": "原联可读", "input": {"copies": 2}, "expected_output": {"recorded": True}}],
                "source_refs": [self.reference],
                "dependency_note": "仅使用经办人明确提交的记录副本。",
            }
            edit = {
                "title": v["title"],
                "summary": v["quote"],
                "files": current["files"],
                "manifest": manifest,
                "expected_version": v["version"],
                "reason": "根据原联补齐办理方法、输入输出和用例",
            }
            updated = self.call("skill.repair", {"skill_id": v["skill"], "edit": edit})
            v["version"] = updated["version"]
        elif stage == "failed_script":
            current = self.skill_record()

            def integer(name: str) -> dict:
                return {
                    "type": "object",
                    "properties": {name: {"type": "integer"}},
                    "required": [name],
                    "additionalProperties": False,
                }

            manifest = {
                **current["manifest"],
                "inputs": integer("copies"),
                "outputs": integer("total"),
                "entrypoint": "scripts/check.py",
                "test_cases": [{"name": "两份加一份回联", "input": {"copies": 2}, "expected_output": {"total": 3}}],
            }
            script = (
                'import json, sys\nitem = json.load(sys.stdin)\njson.dump({"total": item["copies"] + 2}, sys.stdout)\n'
            )
            changed = self.call(
                "skill.repair",
                {
                    "skill_id": v["skill"],
                    "edit": {
                        "expected_version": v["version"],
                        "title": v["title"],
                        "summary": v["quote"],
                        "manifest": manifest,
                        "files": {**current["files"], "scripts/check.py": script},
                        "reason": "录入待核对的纸质回联计数方法",
                    },
                },
            )
            v["version"] = changed["version"]
            proof = self.call("skill.test", {"skill_id": v["skill"], "version": v["version"]})
            require(
                proof["outcome"] == "failed" and proof["report"]["cases"][0]["code"] == "ASSERTION_FAILED",
                "arithmetic example requires an actual isolated failed assertion",
            )
            v["failed_digest"] = proof["digest"]
            v["failed_manifest"] = manifest
        elif stage == "proved":
            receipt = self.call("skill.test", {"skill_id": v["skill"], "version": v["version"]})
            require(receipt["outcome"] == "passed", "fixture skill lacks a current passing proof")
        elif stage == "revision":
            args = {
                "entity_id": v["entity"],
                "version": v["version"],
                "reason": "已在工作台读过关联和原版本，增补来源字段",
            }
            self.call("impact.analyze", {"entity_id": v["entity"]})
            updated = self.call("element.start_revision", args)
            v["version"] = updated["entity"]["version"]
        elif stage == "adopted":
            changed = self.call("object.adopt_properties", self.adopt_spec())
            v["version"] = changed["version"]
        else:
            raise ValueError("Unknown fixture stage")

    def await_material(self, run_id: str) -> None:
        state = self.call("recipe.status", {"run_id": run_id})
        deadline = monotonic() + 120
        while not state["changeset_id"] and state["status"] not in {"failed", "cancelled"} and monotonic() < deadline:
            if not asyncio.run(jobs.run_one()):
                sleep(0.2)
            state = self.call("recipe.status", {"run_id": run_id})
        require(state["status"] in {"partial", "completed"} and state["changeset_id"], "regulation has no proposal")
        self.values["recipe"] = run_id
        self.proposal(state["changeset_id"])

    def proposal(self, ident: str) -> dict:
        current = self.call("changeset.get", {"changeset_id": ident})
        item = next((x for x in current["items"] if any(r.get("quote") for r in x["evidence"])), None)
        require(item is not None, "proposal does not contain an anchored item")
        self.values.update(proposal=ident, item=item["id"])
        return current

    def qualify_knowledge(self) -> None:
        v = self.values
        current = self.proposal(v["proposal"])
        item = next(i for i in current["items"] if i["id"] == v["item"])
        args = {
            "changeset_id": v["proposal"],
            "item_ids": [v["item"]],
            "decision": "edited",
            "edit": {
                "kind": "knowledge",
                "title": v["title"] + "的办理经验",
                "content": v["quote"],
                "definition": v["quote"],
                "conditions": ["经办人持有双方签交的原联"],
                "boundary": "适用于纸质交接，缺页时须向签交人另行核实。",
            },
        }
        require(item["target_kind"] == "knowledge", "unexpected proposal kind")
        self.call("changeset.decide_items", args)

    def binding_spec(self) -> dict:
        v = self.values
        return {
            "object_type": v["standard_object"],
            "source_kind": "dataset",
            "source_id": v["dataset"],
            "sheet_name": v["sheet"],
        }

    def adopt_spec(self) -> dict:
        v = self.values
        return {
            "entity_id": v["entity"],
            "version": v["version"],
            "dataset_id": v["ledger"],
            "dataset_version": v["dataset_version"],
            "keys": [v["property"]],
        }

    def skill_record(self) -> dict:
        return self.site.fixture.receipt(self.actor.get("/api/skills/" + self.values["skill"]))

    def binding_record(self) -> dict:
        from backend.kernel.bindings import binding_row

        with use_context(self.site.owner), closing(db.connect()) as conn:
            return binding_row(conn, self.values["binding"])
