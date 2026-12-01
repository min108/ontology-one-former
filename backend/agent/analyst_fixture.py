"""Public evaluation ledger. All entries and reference amounts were authored for this exercise."""

from __future__ import annotations

from contextlib import closing
from typing import TYPE_CHECKING

from backend import db
from backend.infra import search_index
from backend.kernel.bindings import encode
from backend.security.context import use_context

if TYPE_CHECKING:
    from backend.agent.evals import Site

OBJECT = "EVAL-OT-INTAKE"
AMOUNT = "EVAL-MT-RECEIVED"
RULE = "EVAL-RU-CHECK"
FIELDS = {
    "code": ("收件号", "string"),
    "office": ("收件站", "string"),
    "period": ("登记期间", "string"),
    "amount": ("签收金额", "decimal"),
    "boxes": ("箱数", "integer"),
}
LEDGER = """收件号,收件站,登记期间,签收金额,箱数
A01,东站,春季,108.21,3
A02,西站,春季,209.33,5
A03,东站,夏季,16.40,2
A04,南站,夏季,0.00,0
A05,西站,夏季,,4
A06,东站,秋季,300.06,6
A07,南站,秋季,65.00,3
A08,西站,秋季,-9.00,1
"""


def install(site: Site) -> dict:
    owner, reviewer = site.clients["owner"], site.clients["reviewer"]
    properties = [
        {"key": key, "name": field, "data_id": "EVAL-D-" + key, "datatype": datatype}
        for key, (field, datatype) in FIELDS.items()
    ]
    definitions = [
        (p["data_id"], "data", p["name"], {"definition": "收件登记表上的" + p["name"]}) for p in properties
    ] + [
        (OBJECT, "object_type", "签收记录", {"identity": {"properties": ["code"]}, "properties": properties}),
        (
            AMOUNT,
            "metric",
            "签收总金额",
            {"object_type": OBJECT, "formula": {"oxl": "amount"}, "default_aggregation": "sum", "unit": "元"},
        ),
        (
            RULE,
            "rule",
            "签收金额核对",
            {
                "judgement": {
                    "applies_to": {"object_type": OBJECT},
                    "condition": {"oxl": "true"},
                    "requirement": {"oxl": "amount <= 200"},
                    "exceptions": [],
                }
            },
        ),
    ]
    stamp = db.now()
    with use_context(site.owner), closing(db.connect()) as conn, conn:
        for ident, kind, title, payload in definitions:
            conn.execute(
                "INSERT INTO entities(id,kind,title,summary,domain,org_id,status,source_kind,payload,created_at,"
                "updated_at,version) VALUES(?,?,?,'','收件',?,'published','demo',?,?,?,1)",
                (ident, kind, title, site.owner.tenant_id, encode(payload), stamp, stamp),
            )
        search_index.rebuild_index(conn)
    check = site.fixture.receipt
    content = LEDGER.encode("utf-8")
    source = check(
        owner.post(
            "/api/datasets/upload",
            data={"org_id": site.owner.tenant_id},
            files={"file": ("收件原表.csv", content, "text/csv")},
        )
    )["entity"]["id"]
    path = "/api/datasets/" + source
    profile = check(owner.get(path))
    original = owner.get(path + "/source")
    if original.status_code != 200 or original.content != content or profile["stats"]["rows"] != 8:
        raise AssertionError("The signed source must contain all eight authored rows")
    sheet = profile["sheets"][0]["name"]
    check(owner.put(path + "/sheets/" + sheet + "/grain", json={"grain": "每行一笔收件", "confirmed": True}))
    standards = {field: "EVAL-D-" + key for key, (field, _) in FIELDS.items()}
    check(
        owner.put(
            path + "/mappings",
            json={
                "mappings": [
                    {
                        "column_name": m["column_name"],
                        "standard_id": standards[m["payload"].get("source_column") or m["column_name"]],
                        "status": "confirmed",
                        "transform": "identity",
                        "payload": {"reason": "已逐列核对收件原表。"},
                    }
                    for m in profile["mappings"]
                ],
                "reason": "收件号及各列均与原表相符",
            },
        )
    )
    check(reviewer.post(path + "/publish", json={"acknowledge_unconfirmed": False}))
    draft = site.invoke(
        "owner",
        "binding.save_draft",
        {"object_type": OBJECT, "source_kind": "dataset", "source_id": source, "sheet_name": sheet},
    )
    base = {"binding_id": draft["id"]}
    checked = site.invoke("owner", "binding.validate", base | {"version": draft["version"]})
    if not checked["validated"]["passed"]:
        raise AssertionError("The ledger binding must pass independent validation")
    delivered = site.invoke(
        "owner", "binding.submit", base | {"version": checked["version"], "reason": "已逐行复核收件登记"}
    )
    signed = site.invoke(
        "reviewer",
        "binding.decide",
        base | {"version": delivered["version"], "decision": "publish", "reason": "财务另行核对并签收"},
    )
    if signed["status"] != "published":
        raise AssertionError("The source binding must have an independent signature")
    return {"source": source, "binding": draft["id"], "object": OBJECT, "metric": AMOUNT, "rule": RULE}
