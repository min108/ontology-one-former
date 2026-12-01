"""The two file-only tools for the synthetic original-material arm of the effect comparison."""

import hashlib
import re
from pathlib import Path

from backend.demo_blueprints import RETAINED_MATERIALS
from backend.domains.analysis_comparisons import formula_fields
from backend.domains.analysis_tables import Operation, compute, table_file


class RawSources:
    def __init__(self, pack: Path, organization: str) -> None:
        if not re.fullmatch(r"demo-[a-z]+", organization):
            raise ValueError("未知演示机构")
        self.pack = pack
        files = sorted((pack / "materials" / organization).glob("*.md"))
        org = organization.removeprefix("demo-")
        retained = RETAINED_MATERIALS.get(org)
        if retained:
            files.append(pack / retained[1])
        files += sorted((pack / "datasets").glob(organization.removeprefix("demo-") + "-*.csv"))
        self.files = {
            str(p.relative_to(pack).as_posix()): p for p in files if p.resolve().is_relative_to(pack.resolve())
        }
        self.receipts: dict[str, dict] = {}
        self.tables: dict[str, tuple[dict, dict]] = {}
        self.sources: dict[str, dict] = {}
        for name, path in self.files.items():
            content = path.read_bytes()
            self.sources[name] = {"sha256": hashlib.sha256(content).hexdigest()}
            if retained and name == retained[1]:
                if self.sources[name]["sha256"] != retained[2]:
                    raise ValueError("历史演示原件校验失败")
                self.sources[name]["title"] = "【演示】" + retained[0]
                continue
            if path.suffix == ".csv":
                table = table_file(path.name, content)[0]
                positions = list(range(2, len(table["rows"]) + 2))
                # The checked-in synthetic books have one record per physical line.
                if (
                    len(content.decode("utf-8-sig").splitlines()) != len(positions) + 1
                    or "原文件行号" in table["columns"]
                ):
                    raise ValueError("原表行号与交付清单不一致")
                table["columns"].append("原文件行号")
                for row, line in zip(table["rows"], positions, strict=True):
                    row["原文件行号"] = line
                self.tables[name] = table, {name: positions}
                self.sources[name].update(columns=table["columns"], formula_fields=formula_fields(table["columns"]))
            else:
                self.sources[name]["title"] = content.decode("utf-8").splitlines()[0]

    def record(self, origins: dict, sample: object) -> str:
        ident = "RAW-" + str(len(self.receipts) + 1)
        self.receipts[ident] = {"files": origins, "sample": sample}
        return ident

    def search(self, query: str, file: str | None = None) -> dict:
        if not isinstance(query, str) or not query.strip() or len(query) > 160:
            raise ValueError("请输入一个原文关键词或材料名称")
        if file is not None and (file not in self.files or not file.endswith(".md")):
            raise ValueError("只能检索清单中的材料")
        parts = re.findall(r"[\w]+", query.casefold())
        grams = {w[i : i + 2] for w in parts for i in range(len(w) - 1)}
        matches = []
        for name, path in self.files.items():
            if path.suffix != ".md" or (file and file != name):
                continue
            lines = path.read_text(encoding="utf-8").splitlines()
            for line_no, line in enumerate(lines, 1):
                if not line.strip():
                    continue
                text = line.casefold()
                score = 20 * sum(w in text for w in parts) + sum(g in text for g in grams)
                if score:
                    matches.append((-score, name, line_no, line))
        hits = []
        for _, name, line_no, line in sorted(matches)[:8]:
            identity = self.record({name: [line_no]}, line)
            hits.append({"receipt": identity, "file": name, "line": line_no, "text": line})
        return {"hits": hits}

    def table(self, source: str, operations: list[dict]) -> dict:
        if source not in self.tables or not isinstance(operations, list) or len(operations) > 8:
            raise ValueError("请选择当次可用的原表或结果，单次最多八步")
        current, sources = self.tables[source]
        sources = dict(sources)
        for specification in operations:
            if not isinstance(specification, dict):
                raise ValueError("表格操作应为对象")
            arguments = dict(specification)
            other = arguments.pop("right_source", None)
            operation = Operation.model_validate(arguments)
            right = None
            if operation.op == "join":
                if other not in self.tables:
                    raise ValueError("请选择可用的第二张表")
                right, refs = self.tables[other]
                for path, rows in refs.items():
                    sources[path] = sorted(set(sources.get(path, [])) | set(rows))
            elif other is not None:
                raise ValueError("只有连接操作需要第二张表")
            current = compute(current, operation, right)
        rows = current["rows"]
        receipt = self.record(sources, {"rows": rows[:20], "row_count": len(rows)})
        self.tables[receipt] = (current, sources)
        return {
            "receipt": receipt,
            "columns": current["columns"],
            "formula_fields": formula_fields(current["columns"]),
            "rows": rows[:20],
            "row_count": len(rows),
            "truncated": current["truncated"],
            "input_lines": {
                name: {"first": ids[0], "last": ids[-1], "count": len(ids)} for name, ids in sources.items() if ids
            },
        }
