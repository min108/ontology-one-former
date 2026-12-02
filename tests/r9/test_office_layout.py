"""Frozen and current office exports of a server-verified reporting specimen."""

import hashlib
import io
import unittest

from docx import Document
from openpyxl import load_workbook
from openpyxl.worksheet.worksheet import Worksheet

from backend.domains.artifacts import editions


def specimen() -> dict:
    columns = ["book_no", "settled", "exact_value", "memo"]
    rows = [[f"{i:06}", "21371316.20" if i == 0 else "0.12", "1234567890123456.78", "=1+1"] for i in range(53)]
    blocks = [
        {
            "type": "chart",
            "title": "合同核对结论分布",
            "columns": ["核对结论", "数量"],
            "rows": [["符合", 40], ["待核实", 13]],
        },
        {"type": "table", "title": "合同结算清单", "columns": columns, "rows": rows},
        {"type": "limitations", "title": "口径与局限", "text": "按已签收台账核对。"},
        {"type": "evidence_list", "title": "依据清单"},
    ]
    return {
        "schema": "report-1",
        "spec": "report/1",
        "title": "合同结算复核",
        "template": "check_report",
        "source_label": "已核对的业务执行结果",
        "created_at": "2026-11-18T12:00:00Z",
        "meta": {
            "org": "结算部",
            "scope_note": "本机构已签收资料",
            "as_of": "2026-11-18",
            "classification": "内部",
            "toc": False,
            "formats": list(editions.FORMATS),
        },
        "blocks": [{"id": f"B-{n}", "text": "", "citations": ["c1"], **block} for n, block in enumerate(blocks, 1)],
        "citations": {
            "c1": {
                "kind": "query",
                "title": "结算回执",
                "source_ref": "Q-frozen",
                "version": 2,
                "quote": "按确认台账核对。",
                "locator": "结算台账",
                "path": "/apply/artifacts",
            }
        },
        "formats": list(editions.FORMATS),
        "_recipe": {
            "type": "query",
            "capability": "object.aggregate",
            "arguments": {
                "group_by": ["book_no"],
                "measures": [
                    {"as": "settled", "agg": "sum", "property": "amount"},
                    {"as": "exact_value", "agg": "avg", "property": "unit_price"},
                ],
            },
        },
    }


def current() -> dict:
    return specimen() | {
        "_office_layout": 2,
        "_column_labels": {
            "book_no": "合同编号",
            "settled": "结算金额（元）",
            "exact_value": "核定单价（元）",
            "memo": "备注",
        },
    }


class OfficeLayout(unittest.TestCase):
    def test_unversioned_and_layout_one_reproduce_all_four_file_hashes(self) -> None:
        expected = {
            "html": "997867eb6a6d2b2aaf3eff828d3667d18b254d8ac945e7edccbcf8c4fc7664ca",
            "docx": "d249e2606143532d3bb5263fc64aa794ab0b4407cc777ab0608dd7b86eeff39e",
            "xlsx": "f109647c45eb8e7c7be62f363c2ca12c7bdd3649ecd4a2d0e026e14ebf873d01",
            "md": "aecad5e6e1d5a6b815e2ed38a5c8614e217d113b2c119ffd9b1e67087f049774",
        }
        for source in (specimen(), specimen() | {"_office_layout": 1}):
            with self.subTest(layout=source.get("_office_layout")):
                self.assertEqual(
                    {f: hashlib.sha256(editions.produce(source, f)).hexdigest() for f in expected}, expected
                )

    def test_layout_two_through_four_reproduce_all_four_file_hashes(self) -> None:
        # Frozen by a4ffabc (layouts 2 and 3) and af20279 (layout 4).
        expected = {
            "html": "0b62e7c0a7df7dd3c47ae59ce10208c3311b7369218970826a454e0deea28a8e",
            "docx": "15b55539452a196a16d44c67da0ef2c73907cc5c0e2121c55602e62e4e448bb5",
            "xlsx": "c84d33308ee5501cec0afb9898fbf1360ffd883357d9a265c8e28fc8e426467a",
            "md": "6303b5de17ae58d40138f6439ec745946d432ac6851e4e0128be054c4162506c",
        }
        for layout, hashes in (
            (2, expected),
            (3, expected | {"docx": "b72ff7b44f27ce42457e32b8721396cba056d1366de5cf8e48223a56be40c4f1"}),
            (4, expected | {"docx": "b13fa309394164a3a3a4aae6368c84cbfc14ea8e89d010e63a940b4412a722e4"}),
        ):
            with self.subTest(layout=layout):
                source = current() | {"_office_layout": layout}
                self.assertEqual({f: hashlib.sha256(editions.produce(source, f)).hexdigest() for f in hashes}, hashes)

    def test_layout_three_marks_chinese_runs(self) -> None:
        document = Document(io.BytesIO(editions.produce(current() | {"_office_layout": 3}, "docx")))
        for part in (document.element, document.sections[0].footer._element):
            runs = part.xpath(".//w:rPr[w:rFonts/@w:eastAsia]")
            self.assertTrue(runs)
            self.assertTrue(all(run.xpath('./w:lang[@w:eastAsia="zh-CN"]') for run in runs))

    def test_layout_four_retains_text_and_marks_punctuation_without_changing_the_official_font(self) -> None:
        source = current() | {"_office_layout": 4}
        value = "仅覆盖当前身份可读取的来源，统计范围固定在本次查询时点。"
        source["blocks"][2]["text"] = value
        word = Document(io.BytesIO(editions.produce(source, "docx")))
        paragraph = next(p for p in word.paragraphs if p.text == value)
        self.assertEqual(
            [r.text for r in paragraph.runs], ["仅覆盖当前身份可读取的来源", "，", "统计范围固定在本次查询时点", "。"]
        )
        for run in paragraph.runs[1::2]:
            self.assertTrue(run._element.xpath('./w:rPr/w:lang[@w:val="zh-CN" and @w:eastAsia="zh-CN"]'))
            self.assertTrue(run._element.xpath('./w:rPr/w:rFonts[@w:eastAsia="仿宋_GB2312"]'))

    def test_layout_five_keeps_each_source_and_the_scope_body_with_its_heading(self) -> None:
        source = current() | {"_office_layout": 5}
        source["citations"]["c2"] = source["citations"]["c1"] | {"quote": "另一次核对。"}
        word = Document(io.BytesIO(editions.produce(source, "docx")))
        self.assertTrue(word.settings._element.xpath("w:compat/w:doNotExpandShiftReturn"))
        heading = next(p for p in word.paragraphs if p.text == "口径与局限")
        body = next(p for p in word.paragraphs if p.text == "按已签收台账核对。")
        self.assertTrue(heading.paragraph_format.keep_with_next)
        self.assertTrue(body.paragraph_format.keep_together)
        for ref, item in source["citations"].items():
            p = next(p for p in word.paragraphs if p.text.startswith(f"[{ref}]结算回执"))
            self.assertIn(item["quote"] + "\n" + item["locator"] + " · " + item["path"], p.text)
            self.assertTrue(p.paragraph_format.keep_together)
            self.assertFalse(p.paragraph_format.keep_with_next)
            self.assertEqual(p.paragraph_format.line_spacing.pt, 30)
            self.assertTrue(p._p.xpath(f'w:bookmarkStart[@w:name="{ref}"]'))

    def test_page_sized_sources_stay_together_and_oversized_sources_can_break(self) -> None:
        source = current() | {"_office_layout": 5}
        for quote, kept in (("核对" * 150, True), ("核对" * 800, False), ("核对\n" * 24, False)):
            with self.subTest(length=len(quote)):
                source["citations"]["c1"]["quote"] = quote
                word = Document(io.BytesIO(editions.produce(source, "docx")))
                entry = next(p for p in word.paragraphs if p.text.startswith("[c1]结算回执"))
                self.assertIs(entry.paragraph_format.keep_together, kept)

    def test_office_rows_have_same_version_appendix_and_figure_labels(self) -> None:
        source = current()
        raw = editions.produce(source, "docx")
        self.assertEqual(raw, editions.produce(source, "docx"))
        doc = Document(io.BytesIO(raw))
        titles = [p.text for p in doc.paragraphs]
        self.assertEqual(titles.count("依据清单"), 1)
        pic = doc.inline_shapes[0]
        self.assertEqual(pic._inline.docPr.get("descr"), "符合 40，待核实 13")
        self.assertTrue(any(p.style.name == "Caption" and p.text == "图 1 合同核对结论分布" for p in doc.paragraphs))
        self.assertTrue(any("前 50 条" in t and "Excel 数据附表收录全部 53 条" in t for t in titles))
        self.assertTrue(all(t.rows[0]._tr.xpath("./w:trPr/w:tblHeader") for t in doc.tables))
        self.assertEqual(doc.tables[1].rows[0].cells[1].text, "结算金额（元）")
        self.assertEqual(len(doc.tables[1].rows), 51)
        full = load_workbook(io.BytesIO(editions.produce(source, "xlsx")))["合同结算清单"]
        self.assertEqual(full["A54"].value, "000052")
        for fmt in ("html", "md"):
            self.assertIn("结算金额（元）", editions.produce(source, fmt).decode())
        source["formats"] = ["docx"]
        word_only = Document(io.BytesIO(editions.produce(source, "docx")))
        self.assertEqual(word_only.tables[-1].rows[-1].cells[0].text, "000052")
        self.assertTrue(word_only.tables[-1].rows[0]._tr.xpath("./w:trPr/w:tblHeader"))

    def test_amounts_require_a_declared_direct_measure_and_excel_precision(self) -> None:
        source = current()

        def result(spec: dict) -> Worksheet:
            return load_workbook(io.BytesIO(editions.produce(spec, "xlsx")))["合同结算清单"]

        sheet = result(source)
        self.assertEqual((sheet["B2"].value, sheet["B2"].data_type), (21371316.2, "n"))
        self.assertEqual(sheet["B2"].number_format, "#,##0.00")
        self.assertEqual((sheet["C2"].value, sheet["C2"].data_type), ("1234567890123456.78", "s"))
        self.assertEqual((sheet["A2"].value, sheet["A2"].data_type), ("000000", "s"))
        self.assertEqual((sheet["D2"].value, sheet["D2"].data_type, sheet["D2"].quotePrefix), ("=1+1", "s", True))
        self.assertEqual(sheet["B55"].value, "=SUBTOTAL(109,B2:B54)")
        for value in ("0.000000000000000123456789012345678", "1e-320", "000872", "9e+500", "=2+3"):
            with self.subTest(value=value):
                self.assertEqual(editions.excel_measure(value), value)
        self.assertEqual(editions.excel_measure(9123456789123456789), "9123456789123456789")
        for typ in ("compute", "attachment"):
            self.assertEqual(result(source | {"_recipe": {"type": typ}})["B2"].data_type, "s")
        recipe = {
            "type": "query",
            "capability": "object.aggregate",
            "arguments": {"measures": [{"agg": "min", "as": "settled", "property": "code"}]},
        }
        self.assertEqual(result(source | {"_recipe": recipe})["B2"].data_type, "s")
        self.assertEqual(result(source | {"_recipe": recipe, "_numeric_measures": ["settled"]})["B2"].data_type, "n")
        source["blocks"][1]["columns"][1] = "value"
        self.assertEqual(
            result(source | {"_recipe": {"type": "query", "capability": "metric.evaluate"}})["B2"].data_type, "n"
        )

    def test_png_contains_separate_category_and_value_pixels_at_200_dpi(self) -> None:
        import struct
        import zlib

        raw, description, legend = editions.labelled_chart([["待核实", 13], ["不适用", 72]])
        self.assertEqual(description, "待核实 13，不适用 72")
        self.assertEqual(legend, [])
        self.assertEqual(editions.labelled_chart([["𠀀地块", 2]])[2], ["第1类　𠀀地块"])
        self.assertIn(b"pHYs" + struct.pack(">IIB", 7874, 7874, 1), raw)
        start = raw.index(b"IDAT")
        size = struct.unpack(">I", raw[start - 4 : start])[0]
        pixels = zlib.decompress(raw[start + 4 : start + 4 + size])
        width, height = struct.unpack(">II", raw[16:24])
        lines = [pixels[y * (width + 1) + 1 : (y + 1) * (width + 1)] for y in range(height)]
        for offset in (0, 60):
            band = lines[offset + 10 : offset + 46]
            self.assertTrue(any(any(row[8:280]) for row in band))
            self.assertTrue(any(16 in row[305:862] for row in band))
            self.assertTrue(any(any(row[886:1090]) for row in band))
