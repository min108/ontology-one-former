# 付款计数正文与规则核对定稿

旧付款报告的局限段在 DOCX 中有 28 个字符。在此环境打开，页面上只显示句号。新版同一查询仍得出 310 条，两套独立的 LibreOffice 配置均渲染出完整局限段。可并排打开两份单页 PDF，或查看标题及紧接正文的局部图。[修前 PDF](payment-before.pdf) · [修后 PDF](payment-after.pdf) · [修前局部图](payment-before-detail.png) · [修后局部图](payment-after-detail.png)

压缩包收录五份由已登录分析员点选业务能力生成的演示定稿。每个 `layout4/<题号>/` 目录有签入回执、公开报告规格、实际下载的 Word、Excel、HTML、Markdown 和 Word 页面 PDF。付款计数另有第二套独立配置的 PDF。原件地址、可复算的单元格、核对结果、分项摘要和本次验证范围列在核验记录中。[签入文件](signed-reports.zip) · [核验记录](verification.json)

## 重查页面

在已安装 LibreOffice 和 Poppler 的 Linux 环境中，从仓库根目录运行以下命令。依次转换的两个文件各用一个新配置。控制台最后显示每份报告的局限段，渲染出的 PDF 保留在打印出的临时目录。此例验证指定 Office 环境的渲染，不同字体配置的结果可单独记录。

```bash
report_check_dir=$(mktemp -d)
unzip -q docs/blueprint/rounds/r12-evidence/report-fidelity/signed-reports.zip -d "$report_check_dir"
for edition in history/layout2 layout4/payment
do
  source_dir="$report_check_dir/$edition"
  mkdir "$source_dir/new-pdf"
  soffice "-env:UserInstallation=file://$source_dir/new-profile" --headless --convert-to pdf \
    --outdir "$source_dir/new-pdf" "$source_dir/report.docx"
  pdftotext -layout "$source_dir/new-pdf/report.pdf" - | sed -n '/口径与局限/,/依据清单/p'
done
echo "$report_check_dir"
```

## 重算业务数字

- 装备付款表 A2:A311 的 310 个付款编号均非空且互不重复。计数定稿的 Excel 工作表“查询明细”A2 为数值 310。[装备付款原表](../../../../../demo/packs/group-demo/datasets/eqp-payments.xlsx)
- 装备合同表 D2:D121 为元。按 2026 年 3 月 1 日的 10 万元门槛有 96 份适用，按 11 月 1 日的 20 万元门槛有 48 份。两期适用行中，E 列均有 6 格为空、2 格为“否”。[装备合同原表](../../../../../demo/packs/group-demo/datasets/eqp-contracts.xlsx)
- 施工合同表第 2 至 4 行分别对应付款表第 2 至 4 行、第 5 至 7 行、第 8 至 10 行。按合同编号累计 D 列后减合同 D 列，两表原单位均为万元。换算为元，三个差额各为 500.13 元，合计 1,500.39 元。[施工合同原表](../../../../../demo/packs/group-demo/datasets/con-contracts.xlsx) · [施工付款原表](../../../../../demo/packs/group-demo/datasets/con-payments.xlsx)

原商用模型抽样和本次人工点选各自保留原回执。五份新成稿专门复核排版、已发布条件和台账证据。审批题三份共用同一套装备合同，其中两份采用同一十一月门槛。
