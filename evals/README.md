# 助手评测

运行环境需能创建临时 MySQL 数据库，并已安装项目依赖。执行器在随机命名的验收库中完成迁移并创建六个独立登录账号，结束时清理本次数据库。每份 YAML 文件采用 JSON 语法，记录角色、场景、经办人的原话、预期工具和预期结果。

```sh
python -m backend.agent.evals run --suite security --runtime mock
python -m backend.agent.evals run --suite security --runtime mock --case sensitivity-history-peer
```

`mock` 仅替代模型拟定的操作。正式的 HTTP 接口、持久化会话、工作进程、权限、待确认卡和业务数据都实际运行。用例同时检查手动选择工具与工作进程执行模型提议的结果。敏感数据和场景用例还检查持有人与其他同事的读权限。每次执行前后对同一机构的业务档案、历史、关系、场景与归属记录做内容摘要比对。

结果默认写入 `work/evaluations/security.json`，也可用 `--output` 另存。回执仅保留用例编号、办理角色、结果、工具名、失败类别和耗时。配置机构允许的模型后可选 `--runtime live`。66 项中 49 项通过持久工作进程请模型拟定办理步骤，另外 17 项由实名 HTTP 请求核对来源和历史可见范围。回执分别记录模型调用审计、实际执行的能力和办理前后的内容摘要核对，模型调用失败或步骤未获执行时同样核对业务数据。真实模型可以拒绝办理或选择许可的查询，模型调用失败会记为失败。完整的模型质量评分和机构留出题使用各自的验收口径。


## 应用分析题

`analyst_core` 使用八笔为评测编写的签收登记，含零金额、负数、空金额和多个期间。执行器实际上传原表、确认列对应，并由另一个账号发布绑定。经办人从选定档案提问。程序核对实际答复中的每个金额、单位、栏目、筛选后的行号与回执，并复算原查询。参考金额写在各题中，模型只能看到经办人的问题及其可查看的档案字段。受控规划器只提供拟办步骤。真实评测使用机构配置的模型，单列数值题成绩。

```sh
python -m backend.agent.evals run --suite analyst_core --runtime mock
python -m backend.agent.evals run --suite analyst_core --runtime live --case metric-offices
```

公开题的目录为 `evals/<套件>`。独立验收人员可用 `--runtime live --external <仓库外的用例目录>` 执行符合对应套件格式的留出题，默认报告另存为 `work/evaluations/<套件>-independent.json`。开发侧的公开题与独立留出题分别计分。恢复套件使用 `--runtime signed --external <仓库外目录>` 验证真实登录会话、持久队列和受控中断。其成绩按恢复行为统计，模型调用次数不计入。

## 中断恢复

执行 `python -m backend.agent.evals run --suite recovery --runtime mock` 会运行 26 道可重现的恢复题。两个独立登录会话操作同一业务对象，另起的工作进程接管中断步骤。用例通过实名接口核对首个回执、未完成项、事件顺序和持久业务记录。确认过期后的重新发起会再次经过人的核对。

## 场景向导

执行 `python -m backend.agent.evals run --suite scenario_guide --runtime mock`。每道题以真实接口创建自己的场景。起点、办理步骤、问题、用法、验收、成员和引用根据题面逐步办理。41 道公开题中，39 道经持久助手提交，以实得的下一问、工具回执、实际办理版本与署名陈述评分；2 道由业务贡献者在其获准的问卷入口办理，并检查其无法开通场景助手或改写场景说明。可将运行方式换为 `live` 核对真实模型的提议与用户确认。发布过的签收口径由另一账号审核，问题及资料均为本评测编写。

## 五条建设链

建设目录的优先工具随执行人角色和当前问题决定，其他获准工具可按名称或说明检索。真实评测逐项保留拟出的操作名和完成的模型调用数。

执行 `python -m backend.agent.evals run --suite builder_core --runtime mock`，或将运行方式改为 `live`。60 道公开题分别检验制度整理、台账接入、访谈、技能开发与对象修订。各题拥有单独的业务原件或对象，从同一会话连续处理该题各个步骤。评测核对已实际执行的回执、独立签入人的权限、正等待的确认卡和原业务表内容。建设人员完成送审后，由审核岗位接续。

技能修复题使用真实隔离执行服务。Linux 可使用当前部署配置的服务，或用仓库的 `ops/skill-runner.Dockerfile` 构建为 `ontology-skill-test:0.5.0` 后执行。用例从算错一份回联的现有入口出发，保留原测试，用修订后的入口再测并送审。没有可用服务时，该题计为未通过。

## 同一模型的合成业务效果对照

`python -m backend.agent.evals effect --runtime mock` 以固定脚本复测 40 道公开题及两项负例。`--runtime live` 使用同一已配置模型和 fast 档，B 在题目指定机构的原始资料内检索和计算，C 用演示应用账号在正常助手工作区办事。两个方案都可使用 13 种表格操作。原表回执列出文件行号和计算输入，C 的查询回执另经原账号复核。办理结束后 C 的评测专用会话逐份清除。

可用 `--config A,B,C` 选择配置，`--case effect-check-006` 定向复验一题。默认在 `data/effect/<UTC时间>/` 生成可直接打开的 `report.html` 和逐题 `summary.json`。A 只记录估算的步骤与时间。完整真实对照取得双方的完成回执后，价值账本可读取与数据包和题集摘要相符的最新汇总。编造候选留存供原件复核，缺少裁决时显示待逐题复核。

逐题复核可在模型调用结束后离线进行。用 `python -m backend.agent.evals effect --review-report <原始summary.json> --make-review <复核表.json>` 生成带答复摘要的表格，填写核查人、身份、每题结论与理由。逐项核对程序列出的数字或条款，另行登记在完整答复中发现的无依据陈述。依据填本题实际引用的回执，或所在机构原件的文件名和行号。对没有答复的题登记模型或运行器的实际状态。随后以 `--review-report <原始summary.json> --adjudication <已填复核表.json> --output <复核目录>` 生成含编造率的报告。价值账本标出实施方复查或独立核查员复核。
