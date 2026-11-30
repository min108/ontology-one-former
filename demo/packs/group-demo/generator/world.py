"""Reproducible synthetic evidence for the seven institutions and the four semantic disputes."""

import csv
import hashlib
import json
from datetime import datetime
from io import BytesIO
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from docx import Document

# The subject, operating rule and review evidence vary with the document; all names and cases are invented.
DOCUMENTS = [
    (
        "hq",
        "procurement-v1",
        "采购管理办法第一版",
        "采购审批",
        "2026年1月1日起，采购合同达到10万元应提交集体审议材料。",
        "合同清单、审议纪要与签订日期",
    ),
    (
        "hq",
        "procurement-v2",
        "采购管理办法第二版",
        "采购审批",
        "2026年7月1日起，在本版范围内将审批门槛调整为20万元。已获准的框架协议内订单须引用原审批编号并单列。",
        "审批单、框架协议与授权记录",
    ),
    (
        "hq",
        "metric-handbook",
        "经营指标口径手册",
        "新签合同额",
        "集团按期间统计新签合同的不含税金额，以元列示。缺少税额时保留差异，不直接把含税值计入。",
        "不含税合同额、税额与签订期间",
    ),
    (
        "fin",
        "payment-authority",
        "付款审批权限表",
        "付款审批权限",
        "经办人登记付款账户，出纳复核本单位付款银行账户，授权审批人在限额内批准；不得由同一人兼办。",
        "授权限额、付款账户与审批回执",
    ),
    (
        "risk",
        "contract-review",
        "合同管理指引",
        "合同审查",
        "审查人核对签约主体、授权期限、担保条款和争议解决约定，缺少授权证据时退回补充。",
        "授权书、合同版本与审查意见",
    ),
    (
        "audit",
        "rectification",
        "审计整改通报",
        "整改验收",
        "每个问题线索登记整改责任人、原始证据和到期日，整改完成须交由独立复核人签署验收。",
        "问题登记单、整改措施与复核意见",
    ),
    (
        "eqp",
        "procurement",
        "采购实施细则",
        "合同付款核对",
        "累计付款不得超过已签合同金额。审批门槛自2026年7月1日由10万元调整至20万元。材料空缺列待核实，明确未具备列不符。",
        "采购合同号、支付金额与审批凭据",
    ),
    (
        "con",
        "subcontract",
        "分包与采购管理规定",
        "分包采购",
        "本地条款仍规定10万元审批门槛；对集团20万元条款应列出差异、适用范围和复核人。当地所称往来单位含供应商。",
        "签约金额、往来单位与分包审批单",
    ),
    (
        "con",
        "deposits",
        "保证金管理细则",
        "保证金退还",
        "投标保证金在签订后5日内退还，履约保证金在验收后30日内退还。应退日超过30日仍未退列为异常，缺合同状态先核实。",
        "合同编号、起算日期、应退日期与实退日期",
    ),
    (
        "eqp",
        "supplier-admission",
        "供应商准入与评价规范",
        "供应商准入",
        "按合成统一社会信用代码识别主体，核对登记、评价及履约证据。历史记录沿用原主体编号。",
        "主体编号、信用代码与准入决定",
    ),
    (
        "eqp",
        "operating-statistics",
        "经营统计说明",
        "新签合同额",
        "本机构以含税万元统计新签合同额，单位转换后仍须单独核对税额；付款账户在本地核查表指收款方账户。",
        "含税签约金额、收款方账户与统计日期",
    ),
    (
        "fin",
        "interview-pay",
        "付款复核访谈记录",
        "付款复核",
        "受访出纳先按合同编号查凭证，再确认付款账户归属，最后登记复核意见。",
        "经办陈述、付款回单与凭证编号",
    ),
    (
        "eqp",
        "interview-bid",
        "供应商比选访谈记录",
        "供应商比选",
        "受访经办人说明同名单位按信用代码区分，报价偏离须同时保留比选依据和书面反馈。",
        "比选表、报价原件与选定意见",
    ),
    (
        "con",
        "interview-refund",
        "保证金核查访谈记录",
        "保证金核查",
        "受访经办人逐笔核查起算依据；实退日期或合同状态缺失时先联系责任岗，不能直接定性。",
        "银行回单、验收日期与合同状态",
    ),
    (
        "audit",
        "inspection-report",
        "采购专项检查工作报告",
        "专项检查",
        "复核人以抽查清单逐项核实原件，报告分别列出已确认问题和待核实事项。",
        "抽查范围、事项编号与复核签章",
    ),
    (
        "audit",
        "audit-paper",
        "整改复核工作底稿",
        "整改跟踪",
        "复核岗对照原问题与整改佐证，逐项写明核验结果并留存签收时间。",
        "问题底稿、整改附件与签收记录",
    ),
    (
        "fns",
        "funding-paper",
        "产业链金融核查工作底稿",
        "融资风险监测",
        "以合成信用代码匹配融资客户与供应商。对集团只共享统计，对实业子公司设信息隔离墙。",
        "融资余额、主体代码与统计授权",
    ),
    (
        "hq",
        "group-minutes",
        "跨机构口径协调会议纪要",
        "集团标准协调",
        "各机构保留本地语义，以共同接口登记异名同义、同名异义、单位和适用范围差异。",
        "本地版本号、对齐建议与集团复核决定",
    ),
]

DISPUTES = [
    (
        "PF12",
        "eqp",
        "operating-statistics",
        "新签合同额",
        "含税万元",
        "hq",
        "metric-handbook",
        "新签合同额",
        "不含税元",
    ),
    ("PF13", "con", "subcontract", "审批门槛", "10万元", "hq", "procurement-v2", "审批门槛", "20万元"),
    ("PF14", "con", "subcontract", "往来单位", "供应主体", "eqp", "supplier-admission", "供应商", "供应主体"),
    (
        "PF15",
        "fin",
        "payment-authority",
        "付款账户",
        "本单位付款银行账户",
        "eqp",
        "operating-statistics",
        "付款账户",
        "收款方账户",
    ),
]


def document_text(title, topic, rule, evidence):
    return [
        "【演示】" + title,
        "本文为模拟资料，不具有制度效力。机构、人物、交易与引用均为合成资料，观察日为2026年11月1日。",
        f"第一条　适用范围。本件供本机构办理{topic}使用。经办人须先核实事项属于本部门的职责和有效期间，再按所列资料逐项办理。跨机构引用须记明来源机构、适用时间和具体条款，不得将其他单位的本地口径直接套用。",
        f"第二条　办理口径。{rule} 经办记录应把业务发生时间和复核时间分开填写；金额、日期、责任岗位及判断依据分别列项。遇到与上级制度并行的地方约定，应报告两者覆盖的范围和版本，不得擅自省略差异。",
        f"第三条　原始依据。本事项以{evidence}为核对依据。每笔登记应能返回具体条款或原始台账行，保留原件编号、页码或表名及行号。扫描件和更新后的文件并存时，在复核单上标明本次采用的版本。",
        f"第四条　受理。收到{topic}申请后，经办人登记唯一事项编号、受理时间与交接人员。一次提交多份凭证的，应按同一事项逐一挂接，不得把不同凭证内容拼接成无法定位的综合描述。",
        f"第五条　复核。复核岗独立比对{evidence}，分别记录相符、不符和待核实。材料未提供与材料明确记载不符合要求分别处理，空值保留原状；不得用零、否或推测值补齐。补件完成后保留原判断并增加复核说明。",
        "第六条　例外。有明确书面授权且授权覆盖当前事项与办理期间的，登记授权编号、批准人和截止日；其他情形提交业务负责人判断。期限届满、主体变更或授权依据撤销后，应重新核实，不沿用历史例外。",
        f"第七条　独立判断。提出、修改{topic}办理意见的人员应回避最终复核。复核人可退回补件，注明无法核实的事实、所需凭据及联系岗位。对结论有异议时保留双方依据，由业务负责人登记后续处理结果。",
        "第八条　信息使用。经办岗位仅在授权机构范围查看原始明细。对外提供汇总结果时列出统计主体、样本期间和使用目的。对受到信息隔离限制的机构，以获准的范围返回结果，不转存对方的明细清单。",
        "第九条　留存与复查。办结后把结论、来源与复核意见一并归档。发生制度修订、登记纠错或范围调整时，从原事项编号重新追溯，注明旧记录、纠正依据和变更日期。任何读者应可按上述编号复算本次结论。",
    ]


def add_world(root: Path, files: dict, workbook) -> None:
    def register(path, **counts):
        files[path.relative_to(root).as_posix()] = {"sha256": hashlib.sha256(path.read_bytes()).hexdigest(), **counts}

    rows = []
    for i in range(1, 41):
        code = f"SYN-SH-{i:03}" if i <= 6 else f"SYN-FNS-{i:03}"
        rows.append(
            {
                "融资编号": f"FNS-{i:03}",
                "合成统一社会信用代码": code,
                "单位名称": "【演示】融资客户 " + code,
                "融资余额（元）": str(37500 + 1740 * i),
                "观察日期": "2026-11-01",
            }
        )
    stem = root / "datasets" / "fns-financing"
    with stem.with_suffix(".csv").open("w", encoding="utf-8", newline="") as stream:
        out = csv.DictWriter(stream, fieldnames=list(rows[0]), lineterminator="\n")
        out.writeheader()
        out.writerows(rows)
    workbook(stem.with_suffix(".xlsx"), rows, "融资")
    for ext in (".csv", ".xlsx"):
        register(stem.with_suffix(ext), rows=len(rows))
    for org, key, title, topic, rule, evidence in DOCUMENTS:
        folder = root / "materials" / ("demo-" + org)
        folder.mkdir(parents=True, exist_ok=True)
        lines = document_text(title, topic, rule, evidence)
        md = folder / (key + ".md")
        md.write_text("\n\n".join(lines) + "\n", encoding="utf-8")
        if not 800 <= len("".join(lines)) <= 3000:
            raise ValueError(title)
        register(md, characters=len("".join(lines)))
        doc = Document()
        doc.core_properties.title = lines[0]
        doc.core_properties.author = "知元演示资料编制组"
        doc.core_properties.created = doc.core_properties.modified = datetime(2026, 11, 1)
        doc.add_heading(lines[0], 0)
        for line in lines[1:]:
            doc.add_paragraph(line)
        buffer = BytesIO()
        doc.save(buffer)
        word = md.with_suffix(".docx")
        with ZipFile(buffer) as source, ZipFile(word, "w") as target:
            for name in sorted(source.namelist()):
                entry = ZipInfo(name, (2026, 11, 1, 0, 0, 0))
                entry.compress_type = ZIP_DEFLATED
                target.writestr(entry, source.read(name))
        register(word, characters=len("".join(lines)))
    path = root / "semantic-baseline.json"
    path.write_text(
        json.dumps(
            [
                {
                    "fact": i,
                    "local": {"org": a, "source": b, "term": c, "meaning": d},
                    "standard": {"org": e, "source": f, "term": g, "meaning": h},
                }
                for i, a, b, c, d, e, f, g, h in DISPUTES
            ],
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    register(path, rows=len(DISPUTES))
