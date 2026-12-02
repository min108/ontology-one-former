"""Authenticated composition of replayable reports and versioned, explicitly permitted sharing."""

from __future__ import annotations

from decimal import Decimal
from typing import TYPE_CHECKING
from urllib.parse import parse_qs, quote, urlencode, urlsplit
from uuid import uuid4

from backend import db
from backend.assistant import analysis, answers, figures, receipts, retrieval, store
from backend.capabilities.context import CapabilityContext
from backend.core.errors import ApiError
from backend.domains.artifacts import editions, rule_tables, service
from backend.security import store as identity_store
from backend.security import visibility
from backend.security.context import Principal

if TYPE_CHECKING:
    from backend.capabilities.analysis import BlockContent, Remove, Update, Version


def references(conn: db.Connection, person: Principal, recipe: dict) -> None:
    from backend.kernel import bindings

    with visibility.assistant_publication(True):
        scope = visibility.scope_for(conn, published_only=True)
        for root in analysis.leaves(recipe):
            for ref in root.get("sources", []):
                if ref["kind"] == "binding":
                    current = bindings.binding_row(conn, ref["id"])
                    bindings.verify(conn, scope, current)
                    if current["version"] != ref["version"] or current["source_version"] != ref["source_version"]:
                        raise ApiError("DATA_CHANGED")
                elif ref["kind"] in {"entity", "citation", "passage"}:
                    current = visibility.visible_entity(conn, ref["id"], scope=scope)
                    if current["version"] != ref["version"]:
                        raise ApiError("DATA_CHANGED")
                    if ref["kind"] != "entity":
                        retrieval.excerpt(conn, scope, ref)


def authorize(conn: db.Connection, person: Principal, asset: dict, spec: dict, *, recompute: bool = True) -> None:
    if spec.get("schema") != "report-1":
        # Historical reports retain their exact file bytes; source visibility is checked on each access.
        scope = visibility.scope_for(conn, published_only=True)
        for source in spec.get("citations", {}).values():
            if source.get("entity_id"):
                entity = visibility.visible_entity(conn, source["entity_id"], scope=scope)
                if entity["version"] != source["version"]:
                    raise ApiError("DATA_CHANGED")
        return
    recipe = spec["_recipe"]
    references(conn, person, recipe)
    if recompute:
        value = analysis.materialize(conn, person, asset["conversation_id"], recipe)
        if analysis.digest(value) != spec["_digest"]:
            raise ApiError("DATA_CHANGED")


def can_share_source(spec: dict) -> bool:
    return spec.get("schema") == "report-1" and all(
        source["type"] == "query" for source in analysis.leaves(spec["_recipe"])
    )


def authorize_download(conn: db.Connection, person: Principal, asset: dict, version: int, spec: dict) -> bool:
    """Recheck a signed edition. Return whether its private original conversation has been erased."""
    if (
        spec.get("schema") == "report-1"
        and asset.get("final_version") == version
        and asset["owner_user_id"] == person.user_id
        and asset["visibility"] == "private"
        and asset["status"] in {"final", "archived"}
    ):
        origins = analysis.leaves(spec["_recipe"])
        if any(root["type"] == "attachment" for root in origins):
            conversation = conn.execute(
                "SELECT status FROM ag_conversations WHERE id=?", (asset["conversation_id"],)
            ).fetchone()
            if not conversation or conversation["status"] == "erasing":
                # A private upload can only originate in its owner's general analysis workspace.
                # Any published query mixed with it still requires the current grant and exact result hash.
                store.workspace(person, "analyst", conn=conn)
                references(conn, person, spec["_recipe"])
                for root in origins:
                    if root["type"] == "query":
                        analysis.query_table(person, root)
                    elif root["type"] != "attachment":
                        raise ApiError("EVIDENCE_NOT_FOUND")
                return True
    authorize(conn, person, asset, spec)
    return False


def block(kind: str, title: str, keys: list[str], **fields: object) -> dict:
    return {"id": "B-" + uuid4().hex[:12], "type": kind, "title": title, "text": "", "citations": keys, **fields}


def report_reference(conn: db.Connection, source: dict, cid: str, fields: dict[str, set[tuple[str, str]]]) -> dict:
    from backend.kernel import bindings

    source_id = source["id"]
    label = source["label"]
    kind = source["kind"]
    version = 1
    subject = None
    path = "/apply/analysis?" + urlencode(
        {"conversation": cid, "receipt" if kind == "query" else "attachment": source_id}
    )
    locator = [source["as_of"]]
    if kind == "attachment":
        label = "来自用户附件《" + label + "》"
    else:
        edition = next((ref for ref in source["sources"] if ref["kind"] == "edition"), None)
        subject = edition or next((ref for ref in source["sources"] if ref["kind"] == "entity"), None)
        if subject:
            version = subject["version"]
            if title := subject.get("title"):
                label += " · " + title
            path = subject.get("href") or "/ontology/elements/" + quote(subject["id"], safe="")
        for ref in source["sources"]:
            if ref["kind"] == "binding":
                binding = bindings.binding_row(conn, ref["id"])
                name = binding["sheet_name"] or "外部映射"
                if binding["source_kind"] == "dataset":
                    with visibility.assistant_publication(True):
                        dataset = visibility.visible_entity(
                            conn, binding["source_id"], scope=visibility.scope_for(conn)
                        )
                    name = f"《{dataset['title']}》{name}"
                locator.append(f"{name}（来源第 {ref['source_version']} 版，绑定第 {ref['version']} 版）")
                for mapping in binding["property_map"]:
                    if mapping.get("column"):
                        fields.setdefault(mapping["property"], set()).add((mapping["column"], mapping["datatype"]))
        if edition:
            locator.append("适用日期 " + edition["basis"]["as_of"])
    return {
        "title": label,
        "source_title": label,
        "version": version,
        "locator": " · ".join(locator),
        "path": path,
        "kind": kind,
        "source_ref": source_id,
        **({"entity_id": subject["id"]} if subject else {}),
    }


def build(
    conn: db.Connection,
    person: Principal,
    cid: str,
    handle: str,
    title: str,
    template: str,
    columns: list[str],
    large: bool,
) -> dict:
    recipe, table = analysis.read_handle(conn, person, cid, handle)
    if not table["columns"]:
        raise ApiError("PRECONDITION_FAILED", "本次查询没有可展示的字段，请核对来源。")
    selected = columns or table["columns"][:12]
    if len(set(selected)) != len(selected) or set(selected) - set(table["columns"]):
        raise ApiError("VALIDATION_FAILED", "请选择本次结果中已有的字段。")
    now = db.now()
    all_sources = analysis.provenance(recipe)
    fields: dict[str, set[tuple[str, str]]] = {}
    refs = {"c" + str(i): report_reference(conn, src, cid, fields) for i, src in enumerate(all_sources, 1)}
    keys = list(refs)
    limit = 10000 if template == "ledger_export" else 2000
    if len(table["rows"]) > 2000 and limit > 2000 and not large:
        raise ApiError("CONFIRMATION_REQUIRED", "清单超过两千行，请先确认允许写入的明细范围。")
    rows = [[r[c] for c in selected] for r in table["rows"][:limit]]
    clipped = table["truncated"] or len(rows) < len(table["rows"])
    limitations = "仅覆盖当前身份可读取的来源，统计范围固定在本次查询时点。"
    if clipped:
        limitations += " 本成果已截断，统计和清单不能代表来源的全部记录。"
    if any(s["kind"] == "attachment" for s in all_sources):
        limitations += " 含本人提交的附件，需对照原件复核。"
    counts = {}
    if "核对结论" in selected:
        for row in table["rows"]:
            outcome = row["核对结论"]
            counts[outcome] = counts.get(outcome, 0) + 1
    conclusion = (
        "，".join(f"{k} {v} 条" for k, v in counts.items()) + "。"
        if counts
        else f"本次结果包括 {len(table['rows'])} 条记录。"
    )
    # A transformed or column-restricted report describes only what its author selected.
    labels = {k: next(iter(names))[0] for k, names in fields.items() if k in selected and len(names) == 1}
    numeric_measures = []
    scope = {}
    rule_proof = {}
    bound_text = ""
    positions = []
    direct = recipe["type"] == "query" and set(selected) == set(table["columns"])
    if direct and recipe["capability"] in figures.CAPABILITIES | {"rule.evaluate"}:
        saved = analysis.receipt_row(conn, person, cid, recipe["receipt_id"])
        checked = receipts.inspect(conn, person, "analyst", saved)
        if checked["result_hash"] != recipe["result_hash"]:
            raise ApiError("DATA_CHANGED")
        summary = checked["summary"]
        positions = [r for r in summary.get("row_locations", []) if r.get("outcome") in {"violate", "needs_review"}]
        aggregate = summary.get("aggregation") or {}
        measures = recipe["arguments"].get("measures") or [{"as": "value"}]
        for measure, fact in zip(measures, aggregate.get("facts", []), strict=False):
            alias = measure["as"]
            if alias in selected:
                types = {kind for _, kind in fields.get(measure.get("property"), ())}
                if types and types <= {"integer", "decimal"}:
                    numeric_measures.append(alias)
                label = fact["label"].rsplit(" / ", 1)[-1]
                unit = fact.get("unit") or ("条" if measure.get("agg") == "count" else "")
                labels[alias] = label + ("（" + unit + "）" if unit else "")
        scope = summary.get("rule_scope") or {}
        rule_proof = summary.get("rule_evidence") or {}
        if threshold := rule_proof.get("threshold"):
            bound_text = (
                f"当期门槛为{threshold['label']}{threshold['operator']}{threshold['bound']}{threshold['unit']}。"
            )

        if scope.get("condition") and scope["condition"] != "是":
            when = (summary.get("edition") or {}).get("as_of")
            label = f"适用日期 {when}，" if when else ""
            limitations += " " + label + "回执所列适用条件为“" + scope["condition"] + "”。"
        if aggregate or scope:
            answer = answers.for_run(
                [checked],
                include_rule_scope=answers.asks_for_scope({"text": title}),
                money_unit=answers.requested_money_unit({"text": title}),
            )
            conclusion = answer["conclusion"]
            if bound_text:
                conclusion += " " + bound_text
            excess = rule_proof.get("excess")
            if excess and not checked["truncated"] and len(excess["rows"]) == summary["counts"]["violate"]:
                total = sum((Decimal(row["excess"]) for row in excess["rows"]), Decimal(0)).normalize()
                conclusion += f" 超出上限合计 {total:f}{excess['unit']}。"
            if recipe["arguments"].get("group_by"):
                conclusion += " 各分组数值见查询明细。"
    for ref in refs.values():
        ref["quote"] = f"本次可复算结果共 {len(table['rows'])} 条。 " + conclusion
    if direct and recipe["capability"] == "rule.evaluate" and scope.get("condition"):
        refs[keys[0]]["quote"] += " 适用条件：" + scope["condition"]
    for pos in positions:
        key = "c" + str(len(refs) + 1)
        binding_ids = parse_qs(urlsplit(pos["href"]).query).get("binding", [])
        source = next((r for r in recipe["sources"] if r["kind"] == "binding" and r["id"] in binding_ids), None)
        if source is None:
            continue
        locator = f"{pos['sheet']} · 原表第 {pos['source_row']} 行"
        refs[key] = {
            **refs[keys[0]],
            "version": source["source_version"],
            "title": "核对原行",
            "source_title": "核对原行",
            "locator": locator,
            "path": pos["href"],
            "quote": locator + "的核对结论为" + analysis.OUTCOMES[pos["outcome"]] + "。",
        }
    blocks = [block("key_findings", "核对结论" if counts else "主要发现", keys, text=conclusion)]
    if direct and counts:
        exceptions = [r for r in table["rows"] if r["核对结论"] in {"不符", "待核实"}]
        if exceptions:
            blocks.append(
                block(
                    "checklist",
                    "需办理的记录",
                    list(refs),
                    columns=selected,
                    rows=[[r[c] for c in selected] for r in exceptions[:20]],
                    text="列出前 20 条，全部记录见核对结果清单。" if len(exceptions) > 20 else "",
                )
            )
        for table_evidence in rule_tables.tables(rule_proof):
            blocks.append(
                block(
                    "table",
                    table_evidence["title"],
                    keys,
                    columns=table_evidence["columns"],
                    rows=table_evidence["rows"],
                )
            )
        if rule_proof.get("source_values") or rule_proof.get("excess"):
            limitations += " 原行明细展示本次回执列出的异常记录，金额及材料字段按签入绑定解释。"

        if rule_proof.get("excess"):
            limitations += " 关联累计值计入该对象的全部匹配记录，原行清单可能仅展示其中一部分。"
    if counts:
        blocks.append(
            block("chart", "核对结论分布", keys, columns=["核对结论", "数量"], rows=[[k, v] for k, v in counts.items()])
        )
    blocks.append(
        block(
            "ledger" if template == "ledger_export" else "table",
            "核对结果清单" if counts else "查询明细",
            keys,
            columns=selected,
            rows=rows,
        )
    )
    blocks.extend(
        [block("limitations", "口径与局限", keys, text=limitations), block("evidence_list", "依据清单", list(refs))]
    )
    ident = "ART-" + uuid4().hex[:16]
    spec = {
        "schema": "report-1",
        "spec": "report/1",
        "meta": {
            "org": identity_store.get_tenant(person.tenant_id)["name"],
            "scope_note": limitations,
            "as_of": min(s["as_of"] for s in all_sources),
            "classification": "个人" if any(s["kind"] == "attachment" for s in all_sources) else "内部",
            "toc": True,
            "formats": list(editions.FORMATS),
        },
        "_office_layout": editions.CURRENT_OFFICE_LAYOUT,
        "_numeric_measures": numeric_measures,
        "_column_labels": labels if recipe["type"] == "query" else {},
        "_handle": handle,
        "_facts": {
            "rows": len(table["rows"]),
            "total": len(table["rows"]),
            **{k: counts.get(v, 0) for k, v in analysis.OUTCOMES.items() if counts},
        },
        "title": title.strip(),
        "template": template,
        "created_at": now,
        "source_label": "已核对的业务执行结果",
        "blocks": blocks,
        "citations": refs,
        "formats": list(editions.FORMATS),
        "_recipe": recipe,
        "_digest": analysis.digest(table),
        "truncated": clipped,
        "large_detail_confirmed": large and len(rows) > 2000,
    }
    spec["_templates"] = {}
    if "{{v:" in spec["title"]:
        spec["_templates"]["title"] = {"title": spec["title"]}
        spec["title"] = editions.resolve_values(spec, spec["title"], "title")
    editions.check(spec)
    conn.execute(
        "INSERT INTO artifacts(id,title,template,owner_user_id,conversation_id,source_kind,created_at,updated_at) "
        "VALUES(?,?,?,?,?,'analysis',?,?)",
        (ident, spec["title"], template, person.user_id, cid, now, now),
    )
    service._save_version(conn, ident, 1, spec, all_sources[0]["id"], "从已核对的计算结果形成草稿")
    from backend.domains import feedback

    feedback.event(conn, person, "artifact", spec["title"], {"artifact_id": ident, "version": 1})
    return {"id": ident, "version": 1, "title": title, "status": "draft", "href": "/apply/artifacts/" + ident}


def current(ctx: CapabilityContext, ident: str, version: int, *, allow_frozen: bool = False) -> tuple:
    conn = ctx.require_transaction()
    asset = service._owned(conn, ident, lock=True)
    if asset["current_version"] != version:
        raise ApiError("VERSION_CONFLICT")
    row = conn.execute(
        "SELECT spec,run_id FROM artifact_versions WHERE artifact_id=? AND version=?", (ident, version)
    ).fetchone()
    spec = store.unpack(row["spec"])
    if spec.get("schema") != "report-1":
        raise ApiError("PRECONDITION_FAILED", "请从应用助手的已核对结果创建可编辑成果。")
    if allow_frozen:
        authorize_download(conn, ctx.principal, asset, version, spec)
    else:
        authorize(conn, ctx.principal, asset, spec)
    return conn, asset, spec, row["run_id"]


def edit(ctx: CapabilityContext, body: BlockContent | Update | Remove, mode: str) -> dict:
    conn, asset, spec, rid = current(ctx, body.artifact_id, body.expected_version)
    if asset["status"] != "draft":
        raise ApiError("PRECONDITION_FAILED", "请在草稿版本中修改内容。")
    blocks = spec["blocks"]
    if mode != "add":
        original = next((b for b in blocks if b["id"] == body.block_id), None)
        if not original:
            raise ApiError("NOT_FOUND")
    if mode == "remove":
        blocks.remove(original)
        spec["_templates"].pop(body.block_id, None)
    else:
        if set(body.citations) - spec["citations"].keys():
            raise ApiError("EVIDENCE_NOT_FOUND")
        if mode == "add":
            original = block(body.kind, body.title, body.citations, text=body.text)
            blocks.insert(max(0, len(blocks) - 1), original)
        else:
            original.update({"text": body.text, "title": body.title, "citations": body.citations})
        spec["_templates"][original["id"]] = {k: original[k] for k in ("title", "text") if "{{v:" in original[k]}
        for key, template in spec["_templates"][original["id"]].items():
            original[key] = editions.resolve_values(spec, template, original["id"])
    editions.check(spec)
    return new_version(conn, asset, spec, rid, "按现有依据修改成果区块")


def new_version(conn: db.Connection, asset: dict, spec: dict, rid: str, note: str) -> dict:
    version = asset["current_version"] + 1
    service._save_version(conn, asset["id"], version, spec, rid, note)
    return {"id": asset["id"], "version": version, "status": asset["status"], "title": asset["title"]}


def decision(ctx: CapabilityContext, body: Version, action: str) -> dict:
    conn, asset, spec, _ = current(ctx, body.artifact_id, body.expected_version, allow_frozen=action == "archive")
    if action == "share":
        if asset["status"] != "final" or asset["final_version"] != body.expected_version:
            raise ApiError("PRECONDITION_FAILED", "请先定稿再共享。")
        if not can_share_source(spec):
            raise ApiError("PERMISSION_DENIED", "该成果引用了私有附件，仅本人可查看。")
        conn.execute("UPDATE artifacts SET visibility='org',updated_at=? WHERE id=?", (db.now(), asset["id"]))
        status = "final"
    elif action == "finalize":
        if asset["status"] != "draft":
            raise ApiError("PRECONDITION_FAILED")
        editions.check(spec, final=True)
        conn.execute(
            "UPDATE artifacts SET status='final',final_version=current_version,updated_at=? WHERE id=?",
            (db.now(), asset["id"]),
        )
        status = "final"
    else:
        conn.execute(
            "UPDATE artifacts SET status='archived',visibility='private',updated_at=? WHERE id=?",
            (db.now(), asset["id"]),
        )
        status = "archived"
    conn.execute(
        "INSERT INTO artifact_access_log(artifact_id,version,user_id,action,at) VALUES(?,?,?,?,?)",
        (asset["id"], body.expected_version, ctx.principal.user_id, action, db.now()),
    )
    from backend.domains import feedback

    feedback.event(
        conn,
        ctx.principal,
        "artifact",
        asset["title"],
        {"artifact_id": asset["id"], "version": body.expected_version},
        public=action == "share",
    )
    return {
        "id": asset["id"],
        "status": status,
        "version": body.expected_version,
        "visibility": "org" if action == "share" else "private",
    }
