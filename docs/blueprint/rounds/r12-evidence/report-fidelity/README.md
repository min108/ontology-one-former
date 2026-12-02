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

## 格式五的实际分页

在 `ea85a41` 上通过登录接口进入演示分析员工作区，点选与格式四相同的五个问题，逐份复算、定稿并下载。LibreOfficeDev 26.8 将下载的五个 Word 转为 30 页 PDF。逐页查阅后，以 PDF 中的字形位置逐条核对，32 条依据均能在同一页依次读到编号、标题、版本、完整引文、原表位置和完整路径。五段“口径与局限”的标题和正文也都在同页。[五份签入件和页面](pagination.zip) · [各页首尾行、条目页码和摘要](pagination-verification.json)

| 问题 | 正文结论 | 总页数 | 口径与局限所在页 | 末页可核对内容 |
| --- | --- | ---: | ---: | --- |
| 装备付款笔数 | 310 笔 | 1 | 1 | 付款计数回执及台账定位 |
| 装备现行审批材料 | 6 份待核实、2 份不符 | 8 | 5 | 合同原表第 20、21 行的两条依据 |
| 装备 3 月审批门槛 | 10 万元，96 份达到门槛 | 8 | 5 | 合同原表第 20、21 行的两条依据 |
| 装备 11 月审批门槛 | 20 万元，48 份达到门槛 | 8 | 5 | 合同原表第 20、21 行的两条依据 |
| 施工累计付款超限 | 3 份，各超 500.13 元，合计 1,500.39 元 | 5 | 4 | 合同原表第 2、3、4 行的三条依据 |

格式四的三份装备审批报告在第八页只剩一段地址末尾。格式五让可容纳的单条依据随段落换页，段内保留 30 磅固定行距、正文仿宋_GB2312 和完整地址。跨页台账继续重复表头。另用一条超过两千字的引文转换为五页，首页有引文开头，末页含末句、原文定位和下一条短引文。试件 Word 和 PDF 在包内 `checks/oversized/`。这些页码是在上述 Linux Office 及其字体环境下取得的。五问均由分析员明确选择业务能力，商用模型调用数为零。

复算历史字节时，格式一取前次装备合同金额汇总定稿，格式二、三各取一份付款计数定稿，格式四取上表对应的五份定稿。共 32 个旧文件，与原下载件及其签入摘要逐一吻合。格式一、二的渲染输入依据原签入记录、Word、HTML 和 Excel 中实际显示的字段还原。格式三至五以公开的签入规格、查询回执和实际列名生成渲染输入。格式一原件放在本次包内，格式二至四原件沿用前一个归档。对同一份签入规格切换四、五版，五组的 HTML、Excel、Markdown 均逐字节相同。

在仓库根目录执行下列命令，可独立重建 32 个旧文件与 20 个新文件，并复核五份页面中的每条依据。第一条 Python 命令使用项目锁定的依赖，第二条使用已安装 PyMuPDF 的 Python。

```bash
pagination_dir=$(mktemp -d)
unzip -q docs/blueprint/rounds/r12-evidence/report-fidelity/pagination.zip -d "$pagination_dir"
PYTHONPATH=. .venv/bin/python "$pagination_dir/checks/replay.py"
python "$pagination_dir/checks/verify_pages.py"
```
