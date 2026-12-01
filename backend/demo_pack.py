"""Load the checked-in synthetic baseline using ordinary material, ledger and governance services."""

import asyncio
import csv
import hashlib
import io
import json
from contextlib import closing
from contextvars import ContextVar
from decimal import Decimal
from pathlib import Path

from fastapi import HTTPException, UploadFile

from backend import datasets, db, demo, demo_catalog, materials, storage
from backend import demo_blueprints as spec
from backend.api.v1.core import entity_action_in_transaction
from backend.capabilities.context import CapabilityContext
from backend.capabilities.registry import registry
from backend.domains import reviews
from backend.kernel import bindings, elements, metadata, modules
from backend.security import demo_space, store
from backend.security.context import Principal, require_context, use_context
from backend.security.permissions import permissions_for

PACK = Path(__file__).resolve().parents[1] / "demo" / "packs" / "group-demo"
SETTING = "group_demo_installation"
_PACK_LOCK: ContextVar[tuple[str, str] | None] = ContextVar("demo_pack_lock", default=None)


def package(org: str) -> tuple[dict, dict]:
    if "demo-" + org not in demo_space.MIRRORS:
        raise HTTPException(404, "演示数据包不存在。")
    manifest = json.loads((PACK / "manifest.json").read_text(encoding="utf-8"))
    books = {}
    for name in (path.stem.removeprefix(org + "-") for path in sorted((PACK / "datasets").glob(org + "-*.csv"))):
        for ext in ("csv", "xlsx"):
            rel = "datasets/" + org + "-" + name + "." + ext
            content = (PACK / rel).read_bytes()
            if hashlib.sha256(content).hexdigest() != manifest["files"][rel]["sha256"]:
                raise HTTPException(409, "随安装包提供的演示文件校验失败。")
            if ext == "csv":
                rows = list(csv.DictReader(io.StringIO(content.decode("utf-8"))))
                if len(rows) != manifest["files"][rel]["rows"]:
                    raise HTTPException(409, "演示台账记录数不符。")
                books[name] = rows
    return manifest, books


def installation(conn: db.Connection) -> dict:
    row = conn.execute("SELECT value FROM org_settings WHERE setting_key=?", (SETTING,)).fetchone()
    return bindings.decode(row[0]) if row else {}


def remember(conn: db.Connection, info: dict) -> None:
    conn.execute(
        "INSERT INTO org_settings(setting_key,value,updated_by,updated_at) VALUES(?,?,?,?) "
        "ON DUPLICATE KEY UPDATE value=VALUES(value),updated_by=VALUES(updated_by),updated_at=VALUES(updated_at)",
        (SETTING, bindings.encode(info), require_context().user_id, db.now()),
    )


def _reference(org: str, document: str | None = None, *, preserve: bool = False) -> tuple[str, dict]:
    if document is None and org in spec.RETAINED_MATERIALS:
        title, file, digest = spec.RETAINED_MATERIALS[org]
        raw = (PACK / file).read_bytes()
        if hashlib.sha256(raw).hexdigest() != digest:
            raise HTTPException(409, "历史演示原件与装载清单不一致。")
        text = raw.decode("utf-8")
    else:
        document = document or demo_catalog.PRIMARY[org]
        path = PACK / "materials" / ("demo-" + org) / (document + ".md")
        raw = path.read_bytes()
        manifest = json.loads((PACK / "manifest.json").read_text(encoding="utf-8"))
        if hashlib.sha256(raw).hexdigest() != manifest["files"][path.relative_to(PACK).as_posix()]["sha256"]:
            raise HTTPException(409, "演示材料与装载清单不一致。")
        text = raw.decode("utf-8")
        title = text.splitlines()[0].removeprefix("【演示】")
    token = "ONTOLOGY-DEMO14-SOURCE-" + org + ("-" + document if document else "")
    ident = "material_" + hashlib.sha256(token.encode()).hexdigest()[:24]
    with closing(db.connect()) as conn:
        existing = conn.execute("SELECT kind FROM entities WHERE id=?", (ident,)).fetchone()
    if existing and existing[0] != "material":
        raise HTTPException(409, "演示材料编号已有其他用途。")
    keep = bool(existing and preserve)
    if not keep:
        saved = asyncio.run(
            materials.upload_material(
                UploadFile(file=io.BytesIO(text.encode()), filename="【演示】" + title + ".md"),
                org_id="",
                domain="招标采购" if org == "eqp" else "财务资金",
                project_id="",
                task_id="",
                matter_id="",
                upload_token=token,
            )
        )
        ident = saved["id"]
    if not keep and not materials.get_chunks(ident)["items"]:
        preview = asyncio.run(materials.segment_preview(ident, materials.SegmentRequest(mode="default")))
        materials.segment_confirm(ident, materials.SegmentConfirm(preview_id=preview["id"]))
    with closing(db.connect()) as conn, conn:
        material = materials.material(conn, ident)
        if not keep and material["status"] == "archived":
            material = elements.transition(conn, material, "draft", "恢复演示制度原件。")
        kind = (
            "interview"
            if document and document.startswith("interview-")
            else "workpaper"
            if document and document.endswith("-paper")
            else "report"
            if document in {"inspection-report", "rectification", "group-minutes"}
            else "regulation"
        )
        if not keep and (metadata.get_meta(conn, ident) or {}).get("subtype") != kind:
            metadata.sync_meta(conn, material, {"subtype": kind})
    chunks = materials.get_chunks(ident)["items"]
    refs = [materials.get_source(ident, chunk_id=c["id"])["focus"] for c in chunks]
    if not refs:
        raise HTTPException(409, "演示材料尚无可定位的原文片段，已保留当前阅读版。")
    return ident, {
        "all": refs,
        "overpaid": next((r for r in refs if "累计付款" in r["quote"]), refs[0]),
        "approval": next((r for r in refs if "审批门槛" in r["quote"]), refs[0]),
        "refund": next((r for r in refs if "应退日" in r["quote"]), refs[0]),
    }


def _asset(
    body: dict,
    builder: Principal,
    reviewer: Principal,
    module_id: str | None = None,
    *,
    preserve: bool = False,
    upgrade: bool = False,
) -> dict:
    with use_context(builder), closing(db.connect()) as conn, conn:
        row = conn.execute("SELECT * FROM entities WHERE id=? FOR UPDATE", (body["id"],)).fetchone()
        entity = db.entity_json(row) if row else elements.create_draft(conn, body, module_id=module_id)
        if row and preserve and not upgrade:
            return entity
        if entity["source_kind"] != "demo" or entity["title"] != body["title"]:
            raise HTTPException(409, "演示编号已被其他内容占用。")
        if entity["status"] == "published":
            meta = metadata.get_meta(conn, entity["id"]) or {}
            if not upgrade or meta.get("element_key") == body["meta"]["element_key"]:
                return entity
            entity = entity_action_in_transaction(
                conn,
                entity["id"],
                {
                    "action": "revise",
                    "expected_version": entity["version"],
                    "reason": "升级演示基线的跨机构业务标识。",
                },
            )
            entity = elements.update_draft(
                conn,
                entity,
                {
                    "expected_version": entity["version"],
                    "meta": {"element_key": body["meta"]["element_key"]},
                    "reason": "登记演示数据包中的稳定业务标识。",
                },
            )
        if entity["status"] == "archived":
            entity = elements.transition(conn, entity, "draft", "恢复演示基线，重新提交。")
        if entity["status"] == "draft":
            entity_action_in_transaction(
                conn,
                entity["id"],
                {"action": "submit", "reason": "演示基线预置", "expected_version": entity["version"]},
            )
            entity = db.entity_json(conn.execute("SELECT * FROM entities WHERE id=?", (entity["id"],)).fetchone())
        if entity["status"] != "review":
            raise HTTPException(409, "演示内容的状态已由其他操作变更。")
    with use_context(reviewer):
        return reviews.decide(
            entity["id"], "approve_publish", entity["version"], "演示基线预置：已核对原始台账与条款。"
        )["entity"]


def _book(org: str, name: str, rows: list[dict]) -> str:
    ident = spec.ident(org, "dataset", name)
    sheet = spec.SHEETS[name]
    with closing(db.connect()) as conn, conn:
        prior = conn.execute("SELECT * FROM entities WHERE id=? FOR UPDATE", (ident,)).fetchone()
        if prior and prior["source_kind"] != "demo":
            raise HTTPException(409, "演示台账编号已被其他数据占用。")
        if not prior:
            original = storage.upload_path("DEMO14-" + org + "-" + name + ".xlsx", "datasets", create_parent=True)
            content = (PACK / "datasets" / (org + "-" + name + ".xlsx")).read_bytes()
            if original.exists():
                if storage.read_bytes(original) != content:
                    raise HTTPException(409, "演示台账原件已变更。")
            else:
                storage.write_bytes(original, content, overwrite=False)
            sheets = datasets.parse_source(original, name + ".xlsx")
            prepared = datasets.prepare_sheet(sheets[0], header_start=1, header_rows=1)
            prepared["grain"] = "一笔" + sheet + "记录"
            prepared["grain_confirmed"] = True
            doc = elements.create_draft(
                conn,
                {
                    "id": ident,
                    "kind": "dataset",
                    "title": "【演示】" + sheet + "台账",
                    "summary": "演示原表共 " + str(len(rows)) + " 行。",
                    "source_kind": "demo",
                    "payload": {
                        "dataset_kind": "ledger",
                        "origin": "group-demo",
                        "source_path": storage.stored_path(original),
                        "original_name": "【演示】" + sheet + "台账.xlsx",
                        "sha256": hashlib.sha256(content).hexdigest(),
                        "file_size": len(content),
                        "reporting_org_id": "demo-" + org,
                        "mapping_version": 0,
                        "grain": prepared["grain"],
                        "sheet_names": [sheet],
                        "rows": len(rows),
                        "row_count": len(rows),
                        "published_for_analysis": False,
                    },
                },
            )
            datasets.insert_sheet(conn, ident, prepared, 1, 0, doc["org_id"])
        elif prior["status"] == "published":
            return ident
        elif prior["status"] == "archived":
            elements.transition(conn, db.entity_json(prior), "draft", "恢复演示台账。")
    items = [
        datasets.MappingItem(
            column_name=sheet + "::" + col,
            payload={
                "reason": "按"
                + sheet
                + "台账原列"
                + col
                + "核对，同一行对应一笔记录，计算单位为"
                + spec.FIELDS[col][2]
                + "。"
            },
            standard_id=spec.ident(org, "data", spec.FIELDS[col][0]),
            transform="scale10000" if "万元" in col else "identity",
        )
        for col in rows[0]
    ]
    datasets.save_mappings(
        ident, datasets.MappingsBody(mappings=items, reason="演示基线预置：核对表头、标准数据项与单位。")
    )
    datasets.publish_dataset(ident, datasets.PublishBody())
    return ident


def invoke(person: Principal, cap: str, body: dict) -> dict:
    with use_context(person):
        ctx = CapabilityContext(person, permissions=frozenset(permissions_for(person)))
        result = registry.invoke(cap, ctx, body).model_dump(mode="json")
        return result.get("data", result)


def _binding(org: str, name: str, dataset: str, builder: Principal, reviewer: Principal) -> str:
    ot = spec.ident(org, "object_type", name)
    target = {"object_type": ot, "source_kind": "dataset", "source_id": dataset, "sheet_name": spec.SHEETS[name]}
    with use_context(builder), closing(db.connect()) as conn:
        row = conn.execute(
            "SELECT id,version,status FROM ont_bindings WHERE object_type_id=? AND source_id=?", (ot, dataset)
        ).fetchone()
        if row and row["status"] == "published":
            return row["id"]
    if not row or row["status"] != "review":
        draft = invoke(builder, "binding.save_draft", {**target, **({"version": row["version"]} if row else {})})
        check = invoke(builder, "binding.validate", {"binding_id": draft["id"], "version": draft["version"]})
        submitted = invoke(
            builder,
            "binding.submit",
            {"binding_id": draft["id"], "version": check["version"], "reason": "演示基线预置"},
        )
    else:
        submitted = dict(row)
    invoke(
        reviewer,
        "binding.decide",
        {
            "binding_id": submitted["id"],
            "version": submitted["version"],
            "decision": "publish",
            "reason": "演示基线预置：已核对源列、主键与数量。",
        },
    )
    return submitted["id"]


def _fingerprint(
    conn: db.Connection, ids: list[str], binding_ids: list[str], questions: list[str], *, historical: bool = False
) -> str:
    marks = ",".join("?" for _ in ids)
    selects = [
        ("entities", "id"),
        ("versions", "entity_id"),
        ("entity_meta", "entity_id"),
        ("dataset_rows", "dataset_id"),
        ("dataset_sheets", "dataset_id"),
        ("dataset_row_sources", "dataset_id"),
        ("mappings", "dataset_id"),
        ("source_versions", "material_id"),
    ]
    digest = hashlib.sha256()

    def collect(sql: str, args: list, *, old_meta: bool = False) -> None:
        values = []
        for record in conn.execute(sql, args):
            row = dict(record)
            # Migration 0013 added this default. An actual sharing decision is a
            # human change and must still invalidate the previous fingerprint.
            if old_meta and row.get("group_share") == "pending":
                del row["group_share"]
            values.append(json.dumps(row, sort_keys=True, ensure_ascii=False, default=str))
        digest.update(json.dumps(sorted(values), ensure_ascii=False).encode())

    for table, column in selects:
        collect(
            "SELECT * FROM " + table + " WHERE " + column + " IN (" + marks + ")",
            ids,
            old_meta=historical and table == "entity_meta",
        )
    collect("SELECT * FROM relations WHERE source IN (" + marks + ") OR target IN (" + marks + ")", ids + ids)
    if binding_ids:
        collect("SELECT * FROM ont_bindings WHERE id IN (" + ",".join("?" for _ in binding_ids) + ")", binding_ids)
    if questions:
        collect(
            "SELECT id,module_id,question,kind,check_spec,expected,blocking,status,"
            "updated_at FROM competency_questions "
            "WHERE id IN (" + ",".join("?" for _ in questions) + ")",
            questions,
        )
    return digest.hexdigest()


def matches_installation(conn: db.Connection, old: dict) -> bool:
    args = (conn, old["entities"], old["bindings"], old.get("questions", []))
    return _fingerprint(*args) == old["fingerprint"] or (
        old["version"] == "1.4.0" and _fingerprint(*args, historical=True) == old["fingerprint"]
    )


def _scenarios(org: str, builder: Principal, *, preserve: bool = False) -> dict:
    scenes = demo_catalog.SCENES[org]
    with closing(db.connect()) as conn, conn:
        for key, (title, domain) in scenes.items():
            ident = spec.ident(org, "module", key)
            existing = conn.execute("SELECT name,created_by FROM ont_modules WHERE id=?", (ident,)).fetchone()
            if not existing:
                modules.create_scenario(conn, builder, ident, key.lower(), "【演示】" + title, domain)
            elif not preserve and (existing["name"] != "【演示】" + title or existing["created_by"] != builder.user_id):
                raise HTTPException(409, "已存在其他来源的同名场景。")
            from backend.domains import scenarios as studio

            if not conn.execute("SELECT id FROM scn_scenarios WHERE module_id=?", (ident,)).fetchone():
                info = studio.create(
                    CapabilityContext(builder, transaction=conn),
                    "【演示】" + title,
                    "对照本机构已发布的规则、台账与必答问题，核对" + title + "。",
                    domain,
                    module={"id": ident},
                )
                conn.execute("UPDATE scn_scenarios SET origin='demo_seed' WHERE id=?", (info["scenario_id"],))
    return {key: spec.ident(org, "module", key) for key in scenes}


def _questions(
    org: str, scenes: dict, books: dict, builder: Principal, *, preserve: bool, upgrade_ids: set[str]
) -> list[str]:
    def save(body: dict) -> dict:
        with closing(db.connect()) as conn:
            existing = conn.execute(
                "SELECT id,updated_at FROM competency_questions WHERE module_id=? AND question=? "
                "AND JSON_UNQUOTE(JSON_EXTRACT(check_spec,'$.entity_id'))=?",
                (body["module_id"], body["question"], body["entity_id"]),
            ).fetchone()
        if existing:
            if preserve and existing["id"] not in upgrade_ids:
                return {"id": existing["id"]}
            body["previous_update"] = existing["updated_at"]
        return invoke(builder, "cq.save", body)

    facts = json.loads((PACK / "expected" / "ledger-facts.json").read_text(encoding="utf-8"))
    questions = []
    if org in {"eqp", "con"}:
        questions = [
            (
                "M1" if org == "eqp" else "M2",
                "object_type",
                "contracts",
                "台账中登记了多少份合同？",
                "pass",
                len(books["contracts"]),
            ),
            (
                "M1" if org == "eqp" else "M2",
                "object_type",
                "payments",
                "有多少笔付款记录？",
                "pass",
                len(books["payments"]),
            ),
            (
                "M1" if org == "eqp" else "M2",
                "rule",
                "overpaid",
                "累计付款超过合同金额的合同有几份？",
                "violate",
                len(facts["PF01" if org == "eqp" else "PF02"]),
            ),
        ]
        if org == "eqp":
            questions.extend(
                [
                    ("M1", "rule", "approval", "大额合同中明确缺少审批材料的有几份？", "violate", len(facts["PF06"])),
                    (
                        "M1",
                        "rule",
                        "approval",
                        "大额合同中审批材料待核实的有几份？",
                        "needs_review",
                        len(facts["PF05"]),
                    ),
                ]
            )
        else:
            questions.extend(
                [
                    ("M3", "object_type", "deposits", "保证金台账共有几笔？", "pass", len(books["deposits"])),
                    ("M3", "rule", "refund", "逾期未退的履约保证金有几笔？", "violate", len(facts["PF08"])),
                    (
                        "M3",
                        "rule",
                        "refund",
                        "因合同状态缺失需进一步核实的有几笔？",
                        "needs_review",
                        len(facts["PF09"]),
                    ),
                    ("M3", "rule", "deposit_amount", "保证金金额不大于零的有几笔？", "violate", 0),
                    ("M3", "rule", "deposit_amount", "保证金金额为正的有几笔？", "pass", len(books["deposits"])),
                ]
            )
        if org == "con":
            for book, column, key, title in (
                ("contracts", "签约金额（万元）", "contract_total", "按元计算的施工合同总额是多少？"),
                ("payments", "支付金额（万元）", "paid_total", "按元计算的施工支付总额是多少？"),
            ):
                questions.append(
                    ("M2", "metric", key, title, "pass", sum(Decimal(r[column]) for r in books[book]) * 10000)
                )
    if org == "fns":
        questions.append(
            ("M7", "object_type", "financing", "观察日登记了多少笔融资余额？", "pass", len(books["financing"]))
        )
    output = []
    for scene, kind, key, title, outcome, expected in questions:
        saved = save(
            {
                "question": title,
                "module_id": scenes[scene],
                "entity_id": spec.ident(org, kind, key),
                "outcome": outcome,
                "as_of": "2026-11-01",
                "expected": str(expected),
                "blocking": True,
            },
        )
        output.append(saved["id"])
    for key, _, _, question, fragment in demo_catalog.CONCEPTS.get(org, []):
        saved = save(
            {
                "module_id": next(iter(scenes.values())),
                "entity_id": spec.ident(org, "term", key),
                "question": question,
                "definition_includes": fragment,
                "outcome": "pass",
                "as_of": "2026-11-01",
                "expected": "1",
                "blocking": True,
            },
        )
        output.append(saved["id"])
    return output


def run(origin: Principal, tenant: str, action: str) -> dict:
    store.require_admin(origin, superadmin=True)
    scope = (origin.session_id, store._config()["database"])
    if _PACK_LOCK.get() == scope:
        return _run(origin, tenant, action)
    name = "demo-world-" + hashlib.sha256(scope[1].encode()).hexdigest()[:32]
    with store.control_connection() as guard, guard.cursor() as cur:
        cur.execute("SELECT GET_LOCK(%s,5) AS acquired", (name,))
        if cur.fetchone()["acquired"] != 1:
            raise HTTPException(409, "另一个演示资料操作正在进行。")
        token = _PACK_LOCK.set(scope)
        try:
            return _run(origin, tenant, action)
        finally:
            _PACK_LOCK.reset(token)
            cur.execute("SELECT RELEASE_LOCK(%s)", (name,))


def _run(origin: Principal, tenant: str, action: str) -> dict:
    if tenant == "world":
        from backend.demo_world import manage_world

        return manage_world(origin, action)
    if action not in {"load", "restore", "clear"}:
        raise HTTPException(422, "请选择装载或清理。")
    if action in {"load", "restore"}:
        demo_space.provision(origin, tenant)
    org = tenant.removeprefix("demo-")
    manifest, books = package(org)
    with (
        demo_space.baseline_actor(origin, tenant, "modeler") as builder,
        demo_space.baseline_actor(origin, tenant, "reviewer") as reviewer,
        use_context(builder),
        closing(db.connect()) as conn,
        demo._locked(conn),
    ):
        old = installation(conn)
        ready = old.get("status") == "ready"
        upgrade = ready and old["version"] != manifest["version"]
        if (ready and action == "load" and not upgrade) or (old.get("status") == "archived" and action == "clear"):
            if action == "load":
                _scenarios(org, builder, preserve=True)
            return {k: old[k] for k in ("status", "version", "rows")}
        changed = ready and not matches_installation(conn, old)
        trusted_upgrade = upgrade and not changed and not old.get("retained_edits")
        existing_assets = set(old.get("entities", []))
        if action == "clear":
            if not old:
                return {"status": "empty", "rows": {}}
            with conn:
                ids = old["entities"]
                for ident in sorted(ids):
                    conn.execute("SELECT id FROM entities WHERE id=? FOR UPDATE", (ident,)).fetchone()
                if (
                    old.get("retained_edits")
                    or not matches_installation(conn, old)
                    or demo._external_references(conn, ids)
                ):
                    raise HTTPException(409, "演示内容已被修改或被其他内容引用，保留所有资料。")
                for ident in ids:
                    row = conn.execute("SELECT * FROM entities WHERE id=?", (ident,)).fetchone()
                    elements.transition(conn, db.entity_json(row), "archived", "清理演示基线，保留编号、原件和历史。")
                for bid in old["bindings"]:
                    conn.execute(
                        "UPDATE ont_bindings SET status='invalid',version=version+1,updated_at=? WHERE id=?",
                        (db.now(), bid),
                    )
                for ident in old.get("questions", []):
                    conn.execute("UPDATE competency_questions SET status='archived' WHERE id=?", (ident,))
                conn.execute("UPDATE scn_scenarios SET lifecycle='suspended' WHERE origin='demo_seed'")
                old.update(
                    status="archived",
                    fingerprint=_fingerprint(conn, ids, old["bindings"], old.get("questions", [])),
                )
                remember(conn, old)
            store.append_audit(origin, "demo_clear", tenant, "success", {"version": old["version"]})
            return {k: old[k] for k in ("status", "version", "rows")}
        if old.get("status") == "archived" and not matches_installation(conn, old):
            raise HTTPException(409, "归档后的演示内容已发生变化。")
        scenes = _scenarios(org, builder, preserve=ready)
        if old.get("status") == "archived":
            with conn:
                conn.execute(
                    "UPDATE scn_scenarios SET lifecycle='drafting' WHERE origin='demo_seed' AND lifecycle='suspended'"
                )
        material, refs = _reference(org, preserve=ready)
        ids = [material]
        for body in spec.definitions(org, books):
            key = body["id"].rsplit("-", 1)[-1]
            module_id = None
            if body["kind"] in {"rule", "metric"}:
                scene = "M1" if org == "eqp" else "M3" if key in {"refund", "deposit_amount", "deposit_total"} else "M2"
                module_id = scenes[scene]
            body["payload"]["source_refs"] = [refs.get(key, refs["all"][0])]
            _asset(
                body,
                builder,
                reviewer,
                module_id,
                preserve=ready,
                upgrade=trusted_upgrade and body["id"] in existing_assets,
            )
            ids.append(body["id"])
        for key, title, definition, _, _ in demo_catalog.CONCEPTS.get(org, []):
            body = spec.asset(org, "term", key, title, {"definition": definition, "source_refs": [refs["all"][0]]})
            _asset(body, builder, reviewer, next(iter(scenes.values())), preserve=ready)
            ids.append(body["id"])
        if org == "hq":
            body = spec.asset(
                org,
                "term",
                "standard",
                "集团共享口径",
                {
                    "definition": "在各机构保留原始数据的前提下，以发布版本确定集团共同采用的业务定义。",
                    "source_refs": [refs["all"][0]],
                },
            )
            _asset(body, builder, reviewer, preserve=ready)
            ids.append(body["id"])
        bound = []
        for name, rows in books.items():
            dataset = spec.ident(org, "dataset", name)
            existing = conn.execute("SELECT id FROM entities WHERE id=?", (dataset,)).fetchone() if ready else None
            if not existing:
                dataset = _book(org, name, rows)
            ids.append(dataset)
            current = (
                conn.execute(
                    "SELECT id FROM ont_bindings WHERE object_type_id=? AND source_id=?",
                    (spec.ident(org, "object_type", name), dataset),
                ).fetchone()
                if ready
                else None
            )
            bound.append(current[0] if current else _binding(org, name, dataset, builder, reviewer))
        questions = _questions(
            org, scenes, books, builder, preserve=ready, upgrade_ids=set(old["questions"]) if trusted_upgrade else set()
        )
        if old.get("status") == "archived":
            with conn:
                for question in questions:
                    conn.execute("UPDATE competency_questions SET status='active' WHERE id=?", (question,))
        # Release the old read snapshot before calculating the installed fingerprint.
        conn.commit()
        with conn:
            result = {
                "status": "ready",
                "version": manifest["version"],
                "rows": {k: len(v) for k, v in books.items()},
                "entities": ids,
                "questions": questions,
                "modules": list(scenes.values()),
                "bindings": bound,
                "fingerprint": _fingerprint(conn, ids, bound, questions),
                "retained_edits": bool(changed or old.get("retained_edits")),
            }
            remember(conn, result)
        store.append_audit(
            origin, "demo_load", tenant, "success", {"version": manifest["version"], "counts": result["rows"]}
        )
        return {k: result[k] for k in ("status", "version", "rows")}
