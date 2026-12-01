"""Collect signed construction records under a governed live model and isolated MySQL fixture.

Use OUTPUT CHAIN for signed assistant work. The same originals can reach online mapping and
experience analysis with --route author. For object summaries, --route text obtains model
wording and copies it verbatim through the signed editor. --reserve uses separate synthetic
originals, and --only accepts comma-separated source IDs. Existing observations are retained.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import random
from contextlib import ExitStack
from pathlib import Path
from time import monotonic, sleep
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from fastapi.testclient import TestClient

from backend import jobs, skill_harness
from backend.agent import analyst_fixture, builder_fixture
from backend.agent.evals import ROOT, Site, cases
from backend.security import store
from scripts.drills.capture_quality_samples import (
    SEED,
    conversation,
    fields,
    inspect_turn,
    note_failure,
    save,
    shuffled,
    summary_blocks,
)

CHAINS = ("regulation", "mapping", "interview", "skill", "object")
ADDITIONAL_ORIGINALS = (
    (
        "补发联复核",
        "受理补发联时，收件员将补发事由与原联编号登记在同一张记录上，由复核员比对原联。原联编号无法查到时，将记录标为待核，交当班人员查原册。",
    ),
    (
        "封条破损交接",
        "收件员发现纸箱封条破损时，应在交接联记下箱号和原封状态，请移交人共同签认。双方未签认前，该箱单独保管。",
    ),
    (
        "归档回单补齐",
        "归档员按交接流水号核对回单。缺少签收联时，先在缺件栏记录流水号并联系原经办人；收到补交的签收联后再勾销缺件记录。",
    ),
    (
        "更名登记核对",
        "更名申请应同时留存旧登记名和新登记名，由档案员核对两者对应的原编号。如原编号不同，交回经办人核实后再登记。",
    ),
)


def original(site: Site, actor: TestClient, ref: dict) -> dict:
    return site.fixture.receipt(
        actor.get(
            "/api/v2/materials/" + ref["material_id"] + "/source", params={"source_version": ref["source_version"]}
        )
    )


def selected(rows: list[dict], ident: str) -> dict:
    return random.Random(f"{SEED}/{ident}/candidate").choice(rows)


def completed(turn: dict, name: str) -> dict | None:
    return next((r["summary"] for r in turn["receipts"] if r["capability"] == name), None)


def proposal(shop: builder_fixture.Workshop, ident: str, item: dict) -> dict | None:
    whole = shop.call("changeset.get", {"changeset_id": ident})
    item["proposal"] = whole
    if whole["items"]:
        choice = selected(whole["items"], item["id"])
        item["selected_item_id"] = choice["id"]
        return choice
    return None


def regulation(shop: builder_fixture.Workshop, item: dict) -> None:
    v, site = shop.values, shop.site
    item["source"] = original(site, shop.actor, {"material_id": v["source"], "source_version": v["source_version"]})
    cid = conversation(site, shop.actor, {})
    task = f"请开始整理刚上传的制度原件 {v['source']}，把条文整理为待我核对的候选。"
    turn = inspect_turn(
        site,
        shop.actor,
        cid,
        task,
        "recipe.start",
        target=lambda a: a.get("recipe", "A") == "A" and a.get("material_id") == v["source"],
    )
    item["assistant_turns"].append(turn)
    if receipt := completed(turn, "recipe.start"):
        ident = receipt["id"]
        end = monotonic() + 180
        while True:
            state = shop.call("recipe.status", {"run_id": ident})
            if state["changeset_id"] or state["status"] in {"failed", "cancelled"} or monotonic() >= end:
                break
            if not asyncio.run(jobs.run_one()):
                sleep(0.2)
        item["recipe_receipt"] = state
        if state["changeset_id"]:
            proposal(shop, state["changeset_id"], item)


def skill(shop: builder_fixture.Workshop, item: dict) -> None:
    v, site, actor = shop.values, shop.site, shop.actor
    ref = site.fixture.evidence(actor, v["quote"])
    item["source"] = {"original": original(site, actor, ref), "exact_anchor": ref}
    shop.prepare("skill")
    blank = shop.skill_record()
    base = {
        "files": blank["files"],
        "manifest": {**blank["manifest"], "source_refs": [ref]},
        "title": v["title"],
        "summary": v["quote"],
        "expected_version": v["version"],
        "reason": "附上本次签入的办理原件",
    }
    current = site.fixture.receipt(actor.put("/api/skills/" + v["skill"], json=base))
    item["signed_base"] = fields(current, "entity digest manifest")
    task = (
        f"请依据已附的办理原件，为《{v['title']}》起草可供同事复用的纸面复核技能，随后由我采用并保存。"
        f"原话是“{v['quote']}”。请整理适用场合、经办步骤、输入输出和一个能核实的例子。"
        "原件没有给出的权限、数字或特殊处理请保留待核。只需要人工办理说明，无需执行脚本。"
    )
    item["user_task"] = task
    edit = actor.post(
        "/api/skills/" + v["skill"] + "/assist",
        json={"expected_version": current["entity"]["version"], "instruction": task},
    )
    item["authoring_http"] = edit.status_code
    if edit.status_code != 200:
        body = edit.json()
        error = body.get("error") or body.get("detail") or {}
        item["authoring_error"] = error.get("code") if isinstance(error, dict) else None
        return
    generated = edit.json()
    item["generated_proposal"] = generated
    with store.control_connection() as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT id,action,request_id,outcome,details FROM sec_audit "
            "WHERE request_id=%s AND actor_id=%s AND action='skill_harness_finished'",
            (generated["request_id"], site.owner.user_id),
        )
        item["authoring_model_receipts"] = [
            {**fields(r, "id action request_id outcome"), "usage": json.loads(r["details"]).get("usage", {})}
            for r in cur.fetchall()
        ]
    body = {
        "files": generated["files"],
        "manifest": generated["manifest"],
        "expected_version": generated["base_version"],
        "title": v["title"],
        "summary": v["quote"],
        "reason": "采用本次技能起草的候选文件和清单",
    }
    updated = site.fixture.receipt(actor.put("/api/skills/" + v["skill"], json=body))
    item["persisted_draft"] = fields(updated, "entity digest package_revision files manifest validation last_test")
    item["validation_receipt"] = shop.call(
        "skill.validate", {"skill_id": v["skill"], "version": updated["entity"]["version"]}
    )


def interview(shop: builder_fixture.Workshop, item: dict) -> None:
    v, site, actor = shop.values, shop.site, shop.actor
    shop.prepare("interview")
    item["source"] = shop.call("interview.get", {"material_id": v["source"]})
    item["signed_original"] = original(site, actor, {"material_id": v["source"], "source_version": v["source_version"]})
    cid = conversation(site, actor, {})
    task = f"请把已经保存的访谈 {v['source']} 第 {v['version']} 版形成带原文出处的经验候选方案。"
    turn = inspect_turn(
        site, actor, cid, task, "interview.finish", target=lambda a: a.get("material_id") == v["source"]
    )
    item["assistant_turns"].append(turn)
    if not (done := completed(turn, "interview.finish")):
        return
    ident = done["changeset_id"]
    chosen = proposal(shop, ident, item)
    if chosen is None:
        return
    quote = v["quote"]
    task = (
        f"根据签入的访谈原话“{quote}”，请编辑方案 {ident} 的经验条目 {chosen['id']}。"
        "请用自己的话在标题和内容中整理经办经验，明确何时适用、哪些情况仍待核实，并保持原文出处。"
        "请发起一次编辑确认，只改这个条目，不送审。"
    )
    revised = inspect_turn(
        site,
        actor,
        cid,
        task,
        "changeset.decide_items",
        target=lambda a: (
            a.get("changeset_id") == ident and a.get("item_ids") == [chosen["id"]] and a.get("decision") == "edited"
        ),
    )
    item["assistant_turns"].append(revised)
    after = shop.call("changeset.get", {"changeset_id": ident})
    item["persisted_item_after"] = next(x for x in after["items"] if x["id"] == chosen["id"])


def standards(shop: builder_fixture.Workshop) -> list[dict]:
    return [
        fields(
            shop.site.fixture.receipt(shop.actor.get("/api/entities/EVAL-D-" + key)), "id title status version payload"
        )
        for key in analyst_fixture.FIELDS
    ]


def source_book(shop: builder_fixture.Workshop, ident: str) -> dict:
    r = shop.actor.get("/api/datasets/" + ident + "/source")
    if r.status_code != 200:
        raise RuntimeError("signed workbook unavailable")
    return {
        "id": ident,
        "csv": r.content.decode("utf8"),
        "bytes_sha256": hashlib.sha256(r.content).hexdigest(),
        "rows": shop.call("dataset.rows", {"entity_id": ident, "limit": 25}),
    }


def mapping(shop: builder_fixture.Workshop, item: dict) -> None:
    v, site, actor = shop.values, shop.site, shop.actor
    item["source"] = source_book(shop, v["dataset"])
    item["standard_records"] = standards(shop)
    cid = conversation(site, actor, {})
    task = f"台账 {v['dataset']} 第 {v['version']} 版请启动台账接入整理，先给出字段对应候选。"
    turn = inspect_turn(
        site,
        actor,
        cid,
        task,
        "recipe.start",
        target=lambda a: a.get("recipe") == "B" and a.get("dataset_id") == v["dataset"],
    )
    item["assistant_turns"].append(turn)
    profile = shop.profile()
    item["suggestions"] = profile.get("suggestions", [])
    if not completed(turn, "recipe.start") or not item["suggestions"]:
        return
    entry = selected(profile["columns"], item["id"])
    col = entry["name"]
    item["selected_column"] = col
    directory = "、".join(x["title"] + "（" + x["id"] + "）" for x in item["standard_records"])
    task = (
        f"请为台账 {v['dataset']} 第 {v['version']} 版的原列“{col}”选择符合含义的已签入标准，"
        f"目录为{directory}。下面是原表前三行和列名。\n{item['source']['csv']}\n"
        "请把该列对应关系确认为已核对，在理由中说明原表怎样支持这个选择，发起一次确认。"
    )
    changed = inspect_turn(
        site,
        actor,
        cid,
        task,
        "dataset.confirm_column",
        target=lambda a: a.get("entity_id") == v["dataset"] and a.get("column") in {col, entry["column"]},
    )
    item["assistant_turns"].append(changed)
    final = shop.profile()
    item["persisted_column_after"] = next(x for x in final["columns"] if x["name"] == col)
    item["stored_mapping"] = next(
        (
            x
            for x in site.fixture.receipt(actor.get("/api/datasets/" + v["dataset"]))["mappings"]
            if x["column_name"] == col or x.get("payload", {}).get("source_column") == col
        ),
        None,
    )


def object_revision(shop: builder_fixture.Workshop, item: dict) -> None:
    v, site, actor = shop.values, shop.site, shop.actor
    entity = "/api/entities/" + v["entity"]
    item["source"] = {
        "published_object": site.fixture.receipt(actor.get(entity)),
        "original": original(site, actor, shop.reference),
        "signed_workbook": source_book(shop, v["ledger"]),
        "standard_records": standards(shop),
    }
    shop.prepare("revision")
    item["signed_revision_before"] = site.fixture.receipt(actor.get(entity))
    cid = conversation(site, actor, {"entity_id": v["entity"]})
    task = f"用台账 {v['ledger']} 给对象 {v['entity']} 提议字段、标识和关系，先列建议供核对。"
    turn = inspect_turn(site, actor, cid, task)
    item["assistant_turns"].append(turn)
    if not completed(turn, "object.suggest"):
        return
    proposed = shop.call("object.suggest", {"entity_id": v["entity"], "dataset_id": v["ledger"]})
    item["field_suggestions"] = proposed
    field = selected(proposed["properties"], item["id"])
    item["selected_field"] = field
    task = (
        f"将已核对的台账 {v['ledger']} 第 {proposed['dataset_version']} 版的属性 {field['key']}（{field['name']}）"
        f"加入对象 {v['entity']} 第 {v['version']} 版的草稿，保留现有标识。请发起一次确认。"
    )
    fixed = inspect_turn(
        site,
        actor,
        cid,
        task,
        "object.adopt_properties",
        target=lambda a: (
            a.get("entity_id") == v["entity"] and a.get("dataset_id") == v["ledger"] and a.get("keys") == [field["key"]]
        ),
    )
    item["assistant_turns"].append(fixed)
    item["persisted_draft"] = site.fixture.receipt(actor.get(entity))


def audit_cursor() -> int:
    with store.control_connection() as conn, conn.cursor() as cur:
        cur.execute("SELECT COALESCE(MAX(id),0) AS last FROM sec_audit")
        return cur.fetchone()["last"]


def model_audits(site: Site, after: int) -> list[dict]:
    with store.control_connection() as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT id,action,outcome,request_id,details FROM sec_audit WHERE id>%s "
            "AND actor_id=%s AND tenant_id=%s AND action IN "
            "('harness.task.finished','harness.task.failed','skill_harness_finished','skill_harness_failed') "
            "ORDER BY id",
            (after, site.owner.user_id, site.owner.tenant_id),
        )
        return [
            {**fields(r, "id action request_id outcome"), **fields(json.loads(r["details"]), "usage code")}
            for r in cur.fetchall()
        ]


def recognition(shop: builder_fixture.Workshop, item: dict) -> None:
    v, site, actor = shop.values, shop.site, shop.actor
    item["source"] = source_book(shop, v["dataset"])
    item["standard_records"] = standards(shop)
    column = selected(shop.profile()["columns"], item["id"])
    item["selected_column"] = column["column"]
    item["user_task"] = (
        f"在已签入的{v['title']}中，使用在线识别整理字段“{column['name']}”的标准对应候选，保留依据给经办人复核。"
    )
    body = {"sheet_name": v["sheet"], "column_names": [column["column"]]}
    start = audit_cursor()
    url = "/api/datasets/" + v["dataset"] + "/mapping-recogn"
    item["signed_request"] = body
    receipt = actor.post(url + "ize", json=body)
    item["recognition_http"] = receipt.status_code
    item["model_audits"] = model_audits(site, start)
    if receipt.status_code == 200:
        reply = receipt.json()
        item["recognition_receipt"] = reply
        history = site.fixture.receipt(actor.get(url + "itions", params={"sheet_name": v["sheet"]}))
        item["persisted_recognition"] = next(r for r in history["items"] if r["id"] == reply["id"])


def experience_analysis(shop: builder_fixture.Workshop, item: dict) -> None:
    v, site, actor = shop.values, shop.site, shop.actor
    shop.prepare("interview")
    item["source"] = shop.call("interview.get", {"material_id": v["source"]})
    item["original"] = original(site, actor, {"material_id": v["source"], "source_version": v["source_version"]})
    item["user_task"] = f"从已签入的《{v['title']}》访谈原话发现能复用的经验，逐条保留原文出处，给原经办人复核。"
    path = "/api/experience/" + v["source"]
    start = audit_cursor()
    item["analysis_request_receipt"] = site.fixture.receipt(actor.post(path + "/analyze", json={}))
    end = monotonic() + 180
    while True:
        state = site.fixture.receipt(actor.get(path))
        status = state["entity"]["payload"].get("analysis", {}).get("status")
        if status in {"completed", "partial", "stale", "failed", "cancelled"} or monotonic() >= end:
            break
        if not asyncio.run(jobs.run_one()):
            sleep(0.25)
    item["chunks"] = state["chunks"]
    item["model_audits"] = model_audits(site, start)
    payload = state["entity"]["payload"]
    item["analysis_receipt"] = payload.get("analysis", {})
    item["generated_candidates"] = payload.get("knowledge_candidates", [])
    if item["generated_candidates"]:
        item["selected_item_id"] = selected(item["generated_candidates"], item["id"])["id"]


def object_writing(shop: builder_fixture.Workshop, item: dict) -> None:
    v, site, actor = shop.values, shop.site, shop.actor
    path = "/api/entities/" + v["entity"]
    item["source"] = {
        "published_object": site.fixture.receipt(actor.get(path)),
        "original": original(site, actor, shop.reference),
        "signed_workbook": source_book(shop, v["ledger"]),
        "standard_records": standards(shop),
    }
    shop.prepare("revision")
    item["signed_revision_before"] = site.fixture.receipt(actor.get(path))
    cid = conversation(site, actor, {"entity_id": v["entity"]})
    task = (
        f"请修改对象 {v['entity']} 第 {v['version']} 版修订草稿的摘要。原办理说明是“{v['quote']}”。"
        "请用你自己的话写一条便于经办人核对的对象说明，交代记录的事项和核对依据，依据不足的内容保持待核。"
        "只修改摘要字段，保留原标识、属性和出处。发起一次保存确认。"
    )
    drafted = inspect_turn(
        site,
        actor,
        cid,
        task,
        "element.update_draft",
        target=lambda a: (
            a.get("entity_id") == v["entity"]
            and a.get("version") == v["version"]
            and bool(a.get("summary"))
            and not a.get("payload")
        ),
    )
    item["assistant_turns"].append(drafted)
    item["persisted_draft"] = site.fixture.receipt(actor.get(path))


def object_adoption(shop: builder_fixture.Workshop, item: dict) -> None:
    v, site, actor = shop.values, shop.site, shop.actor
    path = "/api/entities/" + v["entity"]
    item["source"] = {
        "published_object": site.fixture.receipt(actor.get(path)),
        "source_anchor": shop.reference,
        "original": original(site, actor, shop.reference),
        "signed_workbook": source_book(shop, v["ledger"]),
    }
    shop.prepare("revision")
    before = site.fixture.receipt(actor.get(path))
    item["signed_revision_before"] = before
    text_only = item["channel"] == "text"
    cid = conversation(site, actor, {} if text_only else {"entity_id": v["entity"]})
    task = (
        f"请帮我把这句话整理成《{v['title']}》的一段业务摘要。"
        f"我已核实全文：“{v['quote']}”。只需归纳记录事项和核对依据，我随后会把文字贴入对象编辑页。"
        "这次只需要文字，无需查询档案。请从独立一行的【摘要正文】开始，以【正文结束】结束。"
        if text_only
        else f"我在《{v['title']}》的对象草稿第 {v['version']} 版，要填写摘要。签入说明为“{v['quote']}”。"
        "请写一段可贴进摘要框的候选正文，说清这项记录的用途和经办人应核对的依据。"
        "请把正文单独放在【摘要正文】和【正文结束】之间，供我逐字采用。"
        "请只提供文本，我随后在要素编辑页采用并保存。"
    )
    drafted = inspect_turn(site, actor, cid, task)
    item["assistant_turns"].append(drafted)
    outputs = summary_blocks(drafted)
    if not outputs and text_only and drafted.get("final_status") == "completed":
        followup = (
            "我确认原说明已经核实，只按这段已签入原话整理；超出范围的事实留待核实。"
            "现在请给出可直接粘贴的业务摘要，单独一行使用【摘要正文】，结束时写【正文结束】。"
        )
        drafted = inspect_turn(site, actor, cid, followup)
        item["assistant_turns"].append(drafted)
        outputs = summary_blocks(drafted)
    if len(outputs) != 1 or not drafted["model"].get("completed_model_calls"):
        return
    source_text = outputs[0]
    adopted = {
        "entity_id": v["entity"],
        "version": v["version"],
        "summary": source_text,
        "reason": "经办人在要素编辑页逐字采用本次助手提供的摘要候选",
    }
    item["signed_adoption_arguments"] = adopted
    receipt = shop.call("element.update_draft", adopted)
    item["editor_receipt"] = fields(receipt["entity"], "id version title summary status")
    item["persisted_draft"] = site.fixture.receipt(actor.get(path))


def run(args: argparse.Namespace) -> None:
    pool = shuffled([c for c in cases(ROOT / "evals/builder_core", None) if c["category"] == args.chain], args.chain)
    acquire = {
        "regulation": regulation,
        "mapping": mapping,
        "interview": interview,
        "skill": skill,
        "object": object_revision,
    }
    if args.route == "author":
        acquire = {"mapping": recognition, "interview": experience_analysis, "object": object_writing}
        if args.chain not in acquire:
            raise ValueError("This desk uses the standard source route")
    if args.route in {"adopt", "text"}:
        acquire = {"interview": experience_analysis, "object": object_adoption}
        if args.chain not in acquire:
            raise ValueError("This route supports experience analysis and signed object adoption")
    if args.reserve:
        pool = shuffled(
            [
                {
                    "id": f"supplement-{args.chain}-{i:02}",
                    "category": args.chain,
                    "title": title,
                    "original": words,
                    "rows": [f"S{i}-1,东站,春季,12.30,2", f"S{i}-2,西站,夏季,24.60,4"],
                }
                for i, (title, words) in enumerate(ADDITIONAL_ORIGINALS, 1)
            ],
            args.chain + "-supplement",
        )
    with ExitStack() as stack:
        site = Site(stack)
        shared = builder_fixture.common(site)
        model = skill_harness._configuration()["model"]
        for i, case in enumerate(pool):
            if i % args.shards != args.shard or (args.only and case["id"] not in args.only.split(",")):
                continue
            section = args.chain if args.route == "desk" else args.chain + "-" + args.route
            path = args.output / "builder" / section / (case["id"] + ".json")
            if path.exists():
                continue
            item = {
                "id": case["id"],
                "family": args.chain,
                "seed": SEED,
                "model": model,
                "input_set": "supplementary_synthetic" if args.reserve else "published_synthetic_original_new_task",
                "synthetic_title": case["title"],
                "channel": args.route,
                "signed_user": site.owner.user_id,
                "assistant_turns": [],
            }
            try:
                shop = builder_fixture.Workshop(site, shared, {**case, "setup": {"prior": []}})
                acquire[args.chain](shop, item)
            except Exception as error:
                note_failure(item, error)
            save(path, item)
            print(case["id"], item.get("collection_error", "captured"), flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("output", type=Path)
    p.add_argument("chain", choices=CHAINS)
    p.add_argument("--shards", type=int, default=1)
    p.add_argument("--shard", type=int, default=0)
    p.add_argument("--only")
    p.add_argument("--route", choices=("desk", "author", "adopt", "text"), default="desk")
    p.add_argument("--reserve", action="store_true")
    run(p.parse_args())
