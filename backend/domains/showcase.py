"""Live, aggregate-only leadership view of the currently authorized synthetic publications."""

from collections import Counter
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from backend import db
from backend.capabilities.context import CapabilityContext
from backend.core.errors import ApiError
from backend.domains.federation import catalog
from backend.domains.federation.common import control, digest
from backend.kernel import bindings
from backend.security import demo_space, store

AS_OF = "2026-11-01"


def source(part: dict, key: str, columns: list[str]) -> list | None:
    asset = next((e for e in part["elements"] if e["kind"] == "object_type" and e["element_key"] == key), None)
    if not asset or part["data_level"] < 2:
        return None
    rows, clipped = catalog.read_data(part, asset, {k: k for k in columns})
    if clipped:
        raise ApiError("PRECONDITION_FAILED", "来源台账已截断，无法核定总体数量。")
    return rows


def overlap(parts: list[dict]) -> dict:
    totals = {}
    participants = {}
    for part in parts:
        if part["module_id"] != "MOD-DEFAULT" or part["data_level"] < 2:
            continue
        org = part["tenant_id"]
        if org in {"demo-eqp", "demo-con"}:
            suppliers = source(part, "supplier", ["supplier_no", "credit_code"])
            contracts = source(part, "contract", ["supplier_no", "contract_amount"])
            if suppliers is None or contracts is None:
                continue
            codes = {r["supplier_no"]: r["credit_code"] for r in suppliers}
            totals[org] = Counter()
            for r in contracts:
                code = codes.get(r["supplier_no"])
                if not code or r["contract_amount"] is None:
                    raise ApiError("DATA_CHANGED", "合同缺少可核对的主体或金额。")
                totals[org][code] += Decimal(str(r["contract_amount"]))
            participants[org] = set(codes.values())
        if org == "demo-fns":
            financing = source(part, "financing", ["credit_code"])
            if financing is not None:
                participants[org] = {r["credit_code"] for r in financing}
    if not {"demo-eqp", "demo-con"} <= totals.keys():
        return {"concentration": None, "financing_overlap": None}
    counters = [totals[k] for k in ("demo-eqp", "demo-con")]
    concentrated = [{k for k, v in row.items() if v > sum(row.values()) / 10} for row in counters]
    common = participants["demo-eqp"] & participants["demo-con"]
    return {
        "concentration": len(concentrated[0] & concentrated[1]),
        "financing_overlap": len(common & participants["demo-fns"]) if "demo-fns" in participants else None,
    }


def read(ctx: CapabilityContext) -> dict:
    p = ctx.principal
    if not p.session_id.startswith("DMS-") or p.home_tenant_id != p.tenant_id or p.tenant_id not in demo_space.MIRRORS:
        return {"active": False}
    month = (datetime.now(UTC) - timedelta(days=30)).isoformat()
    with control(p) as conn:
        parts, _ = catalog.publications(conn, p, "authorized")
        group = catalog.core(conn, p)
        batches = sorted({v["active_batch"] for v in parts})
        conflicts = []
        if batches:
            marks = ",".join("?" for _ in batches)
            conflicts = [
                dict(r)
                for r in conn.execute(
                    "SELECT type AS kind,status,COUNT(*) n FROM fed_conflicts WHERE batch_id IN ("
                    + marks
                    + ") GROUP BY type,status ORDER BY type,status",
                    batches,
                )
            ]
    chapters = []
    questions = []
    uses = reused = 0
    for part in parts:
        if part["part_type"] != "scenario":
            continue
        with db.tenant_connection(part["tenant_id"]) as conn:
            scene = conn.execute(
                "SELECT id,title,current_step,process_id,lifecycle FROM scn_scenarios "
                "WHERE module_id=? AND origin='demo_seed' AND lifecycle='online'",
                (part["module_id"],),
            ).fetchone()
            if not scene:
                continue
            card = {
                "tenant": part["tenant_id"],
                "institution": part["institution"],
                "title": scene["title"],
                "id": scene["id"],
                "steps": scene["current_step"],
                "release": part["release_version"],
                "domain": part["domain"],
            }
            if part["data_level"] >= 2:
                card["problems"] = conn.execute(
                    "SELECT COUNT(*) FROM scn_problems WHERE scenario_id=? AND status='active'", (scene["id"],)
                ).fetchone()[0]
                card["usages"] = conn.execute(
                    "SELECT COUNT(*) FROM scn_usages WHERE scenario_id=? AND status='active'", (scene["id"],)
                ).fetchone()[0]
                card["acceptances"] = conn.execute(
                    "SELECT COUNT(*) FROM scn_acceptances WHERE scenario_id=? AND status='passed'", (scene["id"],)
                ).fetchone()[0]
                reused += conn.execute(
                    "SELECT COUNT(*) FROM scn_requirements WHERE scenario_id=? AND status='reuse'", (scene["id"],)
                ).fetchone()[0]
                uses += conn.execute(
                    "SELECT COUNT(*) FROM cq_runs r JOIN competency_questions q ON q.id=r.cq_id "
                    "WHERE q.module_id=? AND r.run_at>=?",
                    (part["module_id"], month),
                ).fetchone()[0]
                approved = {v["entity_id"] for v in part["elements"]}
                for row in conn.execute(
                    "SELECT q.question,q.kind,q.check_spec,r.result,r.actual,r.run_at FROM competency_questions q "
                    "JOIN cq_runs r ON r.id=(SELECT MAX(c.id) FROM cq_runs c WHERE c.cq_id=q.id) "
                    "WHERE q.module_id=? AND q.status='active' ORDER BY q.id",
                    (part["module_id"],),
                ):
                    spec = bindings.decode(row["check_spec"])
                    if spec.get("entity_id") in approved and spec["as_of"] == AS_OF and row["kind"] == "rule":
                        questions.append(
                            {
                                "question": row["question"],
                                "actual": bindings.decode(row["actual"]).get("value"),
                                "as_of": spec["as_of"],
                                "entity": spec["entity_id"],
                                "outcome": spec["outcome"],
                                "tenant": part["tenant_id"],
                                "result": row["result"],
                                "at": row["run_at"],
                            }
                        )
            chapters.append(card)
    stats = overlap(parts)

    def signature(values: list[dict]) -> str:
        return digest(
            [
                (v["id"], v["active_batch"], v["data_level"], [(e["entity_id"], e["version"]) for e in v["elements"]])
                for v in values
            ]
        )

    with control(p) as conn:
        live, _ = catalog.publications(conn, p, "authorized")
        if signature(live) != signature(parts) or catalog.core(conn, p) != group:
            raise ApiError("DATA_CHANGED")
    store.assert_principal_current(p)
    from backend.domains import showcase_effect

    return {
        "active": True,
        "institution": demo_space.MIRRORS[p.tenant_id],
        "as_of": AS_OF,
        "organizations": [{"id": k, "name": demo_space.MIRRORS[k]} for k in sorted({x["tenant_id"] for x in parts})],
        "published": len(group) + len({(v["tenant_id"], e["entity_id"]) for v in parts for e in v["elements"]}),
        "core": len(group),
        "uses": uses,
        "scenes": chapters,
        "questions": questions,
        "conflicts": conflicts,
        "domains": len({v["domain"] for v in parts}),
        "reused": reused,
        "effect": showcase_effect.read(),
        **stats,
    }
