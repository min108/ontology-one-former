"""Blueprint §13.2 signed local search on 10,000 elements and 50,000 confirmed source passages."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import platform
import subprocess
from contextlib import closing
from pathlib import Path
from time import perf_counter

import pymysql
from pymysql.cursors import DictCursor

from backend import db
from backend.infra.search_index import rebuild_index
from scripts.check_security import Sandbox, Session
from scripts.drills.benchmark_r4b_search import fixture_document

MATERIALS = 100
PASSAGES = 500
ELEMENTS = 10_000
LIMIT_MS = 800
QUOTE = "函证回邮核对采用当日签收登记簿。"
ALIAS = "入库复验记录簿"


def prepare_material(actor: Session, cursor: DictCursor, number: int, stamp: str) -> str:
    lines = [f"经办记录第{number + 1}册第{i + 1}项。办理人员应逐项核对原始凭证和登记日期。" for i in range(PASSAGES)]
    if number == 7:
        lines[223] += QUOTE
    text = "\n".join(lines)
    name = f"内网资料收件复核第{number + 1:02d}册.txt"
    item = actor.ok(
        "POST",
        "/materials/upload",
        data={"org_id": actor.workspace},
        files={"file": (name, text.encode(), "text/plain")},
    ).json()["id"]
    cursor.execute(
        "SELECT id,text,sha256 FROM source_versions WHERE material_id=%s ORDER BY version DESC LIMIT 1", (item,)
    )
    source = cursor.fetchone()
    if source["text"] != text or source["sha256"] != hashlib.sha256(text.encode()).hexdigest():
        raise AssertionError("The uploaded original must match the source text before indexing")
    chunks, anchors, links, refs = [], [], [], []
    start = 0
    for i, line in enumerate(lines):
        point = f"{number:03}-{i:03}"
        chunk, anchor = "CAP-SEG-" + point, "CAP-ANCHOR-" + point
        end = start + len(line)
        locator = f"第{i + 1}项"
        chunks.append((chunk, item, i + 1, locator, line, locator, "confirmed"))
        anchors.append(
            (anchor, item, source["id"], start, end, hashlib.sha256(line.encode()).hexdigest(), locator, stamp)
        )
        links.append((chunk, anchor))
        refs.append(
            {
                "chunk_id": chunk,
                "material_id": item,
                "source_version": source["id"],
                "anchor_id": anchor,
                "start": start,
                "end": end,
                "locator": locator,
            }
        )
        start = end + 1
    cursor.executemany(
        "INSERT INTO chunks(id,material_id,position,heading,content,locator,status) VALUES(%s,%s,%s,%s,%s,%s,%s)",
        chunks,
    )
    cursor.executemany(
        "INSERT INTO source_anchors(id,material_id,source_version,`start`,`end`,quote_sha256,locator,created_at) "
        "VALUES(%s,%s,%s,%s,%s,%s,%s,%s)",
        anchors,
    )
    cursor.executemany("INSERT INTO chunk_anchors(chunk_id,anchor_id) VALUES(%s,%s)", links)
    cursor.execute(
        "INSERT INTO reading_versions(id,material_id,source_version,version,segments,reason,created_at) "
        "VALUES(%s,%s,%s,1,%s,%s,%s)",
        (
            "CAP-READ-" + str(number),
            item,
            source["id"],
            json.dumps(refs, ensure_ascii=False),
            "容量用合成原件逐段确认",
            stamp,
        ),
    )
    return item


def prepare(box: Sandbox, actor: Session) -> tuple[dict[str, int], str, str]:
    database = box.tenant_db(actor.workspace)
    stamp = db.now()
    with closing(pymysql.connect(**box.settings, database=database, charset="utf8mb4", cursorclass=DictCursor)) as raw:
        with raw.cursor() as cursor:
            materials = []
            for number in range(MATERIALS):
                materials.append(prepare_material(actor, cursor, number, stamp))
                raw.commit()
            cursor.execute("SELECT COUNT(*) AS n FROM search_index WHERE doc_type='element'")
            additional = ELEMENTS - cursor.fetchone()["n"]
            if additional <= 100:
                raise AssertionError("Expected a fresh, private institution")
            for offset in range(0, additional, 250):
                records = []
                for i in range(offset, min(offset + 250, additional)):
                    doc = fixture_document(i)
                    if i == 31:
                        doc["payload"]["aliases"] = [ALIAS]
                    records.append(
                        (
                            f"CAP-EL-{i:05}",
                            doc["kind"],
                            doc["title"],
                            doc["summary"],
                            "采购核对",
                            actor.workspace,
                            "published",
                            "user",
                            json.dumps(doc["payload"], ensure_ascii=False),
                            stamp,
                            stamp,
                            1,
                        )
                    )
                cursor.executemany(
                    "INSERT INTO entities(id,kind,title,summary,domain,org_id,status,source_kind,payload,"
                    "created_at,updated_at,version) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                    records,
                )
            raw.commit()
        # Use exactly the same immutable-anchor validation and index as normal migrations.
        conn = db.Connection(raw)
        with conn:
            counts = rebuild_index(conn)
        if counts != {"element_count": ELEMENTS, "chunk_count": MATERIALS * PASSAGES}:
            raise AssertionError(f"Unexpected indexed corpus: {counts}")
        with raw.cursor() as cursor:
            cursor.execute("SELECT VERSION() AS v")
            mysql = cursor.fetchone()["v"]
    return counts, materials[7], mysql


def measure(actor: Session, source_id: str, per_query: int) -> dict:
    cases = {
        "identifier": ("CAP-EL-00017", "CAP-EL-00017"),
        "alias": (ALIAS, "CAP-EL-00031"),
        "passage": (QUOTE[:-1], "CAP-SEG-007-223"),
        "common_title": ("合同台账", None),
    }
    samples = {key: [] for key in cases}
    observed = {}
    for _ in range(per_query):
        for key, (query, target) in cases.items():
            start = perf_counter()
            response = actor.ok("POST", "/v2/capabilities/semantic.search:invoke", json={"q": query, "page_size": 25})
            elapsed = (perf_counter() - start) * 1000
            data = response.json()
            hits = data["items"]
            if target:
                found = next((h for h in hits[:5] if h["id"] == target), None)
                if not found:
                    raise AssertionError(f"{key} must return the known source within the first five")
                if key == "passage" and (
                    found.get("entity_id") != source_id or QUOTE[:-1] not in found.get("highlight", "")
                ):
                    raise AssertionError("The passage must point back to its uploaded original and quote")
            elif data["total"] < 50 or not any(query in h["title"] for h in hits):
                raise AssertionError("The broadly matching title must return multiple original records")
            samples[key].append(elapsed)
            observed[key] = {"query": query, "hits": data["total"], "expected_id": target}
    for key, series in samples.items():
        ordered = sorted(series)
        p95 = ordered[math.ceil(len(ordered) * 0.95) - 1]
        observed[key].update(
            requests=len(series),
            p50_ms=round(ordered[math.ceil(len(ordered) * 0.5) - 1], 3),
            p95_ms=round(p95, 3),
            max_ms=round(ordered[-1], 3),
            passed=p95 <= LIMIT_MS,
            samples_ms=[round(v, 3) for v in series],
        )
    return observed


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8894)
    parser.add_argument("--queries-per-case", type=int, default=50)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.queries_per_case < 1:
        parser.error("each query must be measured")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    report = {
        "status": "preparing",
        "source_commit": subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
        "started_at": db.now(),
        "platform": platform.platform(),
        "python": platform.python_version(),
        "fixture": (
            "100 uploaded synthetic originals with 500 independently addressed passages each. "
            "Bulk element and anchor fixtures are indexed using the production rebuild."
        ),
        "identity": "one signed modeler session, application HTTP",
        "p95_limit_ms": LIMIT_MS,
    }
    try:
        with Sandbox(port=args.port, output=args.output) as box:
            admin = Session(box, box.admin_name, box.admin_password)
            admin.login()
            actor = box.user(admin, "sub-01", "modeler", "search-capacity")
            report["corpus"], source, report["mysql"] = prepare(box, actor)
            report["queries"] = measure(actor, source, args.queries_per_case)
            report["status"] = "passed" if all(case["passed"] for case in report["queries"].values()) else "failed"
    finally:
        report["finished_at"] = db.now()
        args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    return int(report["status"] != "passed")


if __name__ == "__main__":
    raise SystemExit(main())
