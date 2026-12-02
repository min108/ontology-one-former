# 给实施模型的工作守则

## 1 项目与轮次

建设期按 `docs/blueprint/BUILD-FIRST-PLAN.md` 的八轮路线推进，范围为 `SCOPE-TIERS.md` 的基础项，界面以 `docs/design/UI-BASELINE.md` 为准。R11 已完成建设期，R12 的范围见 `docs/blueprint/rounds/R12-KICKOFF.md`。原 `EXECUTION-RULES.md` 的深度核验在打磨期恢复。2026-11-30 起，项目负责人授权同一实施方承担规划、实施和核验。产品内的独立审核继续由具有相应权限的不同账号办理。

知元（英文名 Ontology One）是集团本体管理平台。R3（1.2.0）经 R3.1 修复后由 Claude 复验通过（`R3-ACCEPTANCE.md` 第 6 节）。R2（1.1.0）已验收，交接见 `docs/blueprint/rounds/R2-REPORT.md`；CI结论按报告列出的各实际受验提交分别核对；R3原交付两次完整层均失败，修复后按执行守则D1定向补验，不称原交付完整层全绿。R1（1.0.0）已通过独立验收；交付情况见 [STATUS](docs/blueprint/STATUS.md)、[R1 报告](docs/blueprint/rounds/R1-REPORT.md) 与 `docs/blueprint/rounds/R1-PLAN.md` 第 11 节；报告中的规范验证代码提交与最终文档交付提交分别记录。进入任何 worktree 先读 VERSION 并核对起点；默认 main 是旧 demo，不能作为开发基线。

2.0.0 的各岗位入口、同源商业评测、历次逐项复核与四核容量口径汇总在[R12 总验收](docs/blueprint/rounds/R12-REPORT.md#200-内网交付候选)。签入账号明确选出的报告、模型自行定稿和说明型技能测试各按原回执计数。

## 2 硬规则摘要

R12 的表格计算和实名建设助手核验见 [R12 报告](docs/blueprint/rounds/R12-REPORT.md#从原始台账计算两期差额和疑似重复付款)。`backend/domains/analysis_tables.py` 与 `analysis_comparisons.py` 处理 13 种声明式计算；`backend/agent/catalog.py` 为当前问题安排优先工具，完整目录、确认与权限由原业务层执行。

完整定义见 `docs/blueprint/BLUEPRINT.md` 0.3；本轮已确认裁决见 R1-PLAN §3。

- G1：保留会话、CSRF、默认拒绝策略、机构隔离、审计触发器、原文锚点、技能隔离、外部源边界与 MCP。
- G2：保留数据、编号、历史和关联；entities 保持 12 列，relations 保持 7 列。
- G3：权限与只读边界在服务端强制，提示词不承担安全职责。
- G4：页面、助手与 MCP 共用同一业务能力实现。
- G5：模型输出需校验与采纳，发布需独立审核。
- G6：数字和结论可回溯；演示、模拟与真实执行明确区分。
- G7：新界面只用设计令牌，正文至少 14px，所有文字至少 12px。
- G8：名称、状态、动作来自词表；用平实业务语言。
- G9：运行期无公网 CDN、字体或遥测依赖；离线构建必须验证。
- G10：默认流程简单，新增必填项和跳转需说明理由。
- G11：每轮更新本文件、STATUS、计划、报告和 ADR。

规则的适用数来自已核对的台账回执。改动答复内容须同时复跑应用助手整组受控题及实名普通工作区。场景内新建要素的所属组成部分取自当前签入场景。从缺口新建时连同原用法、场景版本一起核对。真实效果对照须包含签入资料包的历史原件，冻结答复供新会话独立盲核。两份等价制度条文的判据在 `demo/packs/group-demo/effect/retained-basis.json`。独立留出集由取样会话保管，仓库中的聚合用题集与逐题输出的摘要标明轮次。

正式报告必须从所选回执或已计算表生成。聚合表的一行需要呈现所算的金额或数量，报告共享与导出仍核对来源授权。应用人员交原件的办理记录在 `backend/domains/material_submissions.py`。首走失败和修后复验分别记录。

## 3 代码地图

- 工作区中的应用问答在 `backend/assistant/discovery.py` 从本人可见的正式目录选取档案。回答中的原文在 `retrieval.py` 按已发布条目、原件版本和准确锚点核对。效果对照的逐题事实复核在 `backend/agent/effect_review.py`，导入须与当次答复摘要吻合。

- 场景下一问按现行五步档案选择，规则在 `backend/domains/guide_questions.py`。问卷原话与本人明确填入的草稿字段在 `scenario_guidance.py` 留痕，撤回沿用请教陈述服务。41 道公开题和真实签入的执行器见 `evals/scenario_guide`、`backend/agent/guide_eval.py`。

- 机构会话与助手办理的留存在 `backend/assistant/retention.py`，用户删除与后台到期任务使用同一清理过程。个人定稿的读取在 `backend/domains/artifacts/workshop.py` 核对当前账号和来源。区间输入在 `features/ontology/objects/InstanceFilter`，具体日期及金额按已发布字段类型解释。

- 分析助手的汇总数值、分组和签收行位置在 `backend/assistant/figures.py`、`receipts.py` 和 `answers.py`。按给定位置读取须在已授权的已发布绑定上同时核对绑定与台账版本。公开数值题在 `evals/analyst_core`，复算方法见 `evals/README.md`。

- 旧定稿复算的规则回执兼容在 `backend/assistant/receipts.py`。内网介质的持久助手扩容、停机及恢复由 `scripts/drills/offline_worker_scale.py` 实测，保留站点原账号及四种原报告的摘要。
- 助手的常用能力和扩展目录在 `backend/agent/catalog.py`。隔离运行器按需展示工具、暂存拟办步骤，持久网关在获得模型结果后重新检查实际授权和确认。真实模型的安全评测用 `backend.agent.evals`，每题另行核对业务表和模型完成审计。

- 持久助手工作进程由 `scripts/run_worker.py --agent-only` 启动。原兼容会话仍由一个服务保管。队列领取和租约在 `backend/jobs.py`，隔离 SDK 容量在 `backend/skill_harness.py`。三个进程、十二个实名任务的复核见 `scripts/benchmark_agent_workers.py`。

- 已确认字段的实例图由 `features/ontology/graph/InstanceGraphPage` 使用 G6 绘制。原图谱书签保留单位、台账、来源和视口，样例链接打开同一批次的完整原行。字段目录、行页与实例图共用前序批次的授权投影。

- 数据档案和专栏的归属设置由 `features/ontology/AssetVisibility` 承接。外部源元数据在 `SourceLineage`，原表实例及行级字段在 `AssetRecords`。本地原表的历史批次编号在目录、行回执和批次历史都按当前授权投影。

- 台账可见性和字段标准可见性单独判断。原始行保持可读，字段对应、版本说明、标准化导出和识别回执共用 `backend/datasets.py` 的投影；助手恢复识别结果时复核同一回执。

- 台账目录和接续报送在 `features/build/datasets`。原目录与原详情共用接收表单。上传标识在机构数据库同一事务内领取，重试按原表当前权限取回同一张回执。列表、分面、原件、批次和上下文采用相同可见范围。

- 原件目录和批量接收在 `features/build/materials`。原件目录、分面、下载及重试回执遵守同一材料的当前权限。已确认阅读分段的目录计数取对应原件版本，旧原文仍使用既有段落读取逻辑。

- 变更复核从 `features/govern/impact`、`work.impact_assign` 和原书签进入。办理快照同时保留来源版本、所经关系及引用原件。历史任务读取复核所有相关原件的当前授权。

- `features/build/projects` 承接普通共建专题目录与个人工作台，保留 `/projects`、`/work` 的历史筛选和选中任务。原专题继续在同一记录上分解任务；专项进入六步工作台。目录和档案使用同一场景成员和审核权限。

- 专项工作台在 `frontend/src/features/build/specials`。原书签与 `special.*` 共用 `backend/domains/work/records.py`、`candidates.py` 和 `proposals.py`。已核验的原文与台账行列写入同一建设方案。后台队列仍使用 `special_refinement`。
- 原项目按 `project_mode` 打开专项或普通共建工作区。台账行列和重复引文由 `SourcePositionPicker.tsx` 从真实原件读取。通用工作目录、专项详情和交付下载都需复核来源的当前可读权限。
- 集成应用在 `frontend/src/features/admin/integrations`。旧管理书签保留查询与锚点，写操作由 `integration.manage` 调用原控制库服务。近七天调用统计按机构、应用和请求号从 MCP 审计生成。

- 业务汇报旧书签由 `features/showcase/BriefingBookmark` 打开本机构成果或已签入的七章导览。管理区的小样本加载、原件下载、归档和恢复在 `features/admin/demo/SampleWorkspace`。专项交付版本的 Word 生成和历史权限复核在 `backend/domains/work/special_delivery.py`。

- R12 的安全评测从 `python -m backend.agent.evals run --suite security --runtime mock` 启动，按 `evals/security` 的业务问题逐一登录、调用服务并比较持久数据。资产目录、业务档案和专栏由 `frontend/src/features/ontology` 下的 AssetLibraryPage、AssetRecordPage 与 CollectionsPage 承接，原书签和来源实例继续可用。

- R12 的企业登录和实名人员迁移在 `backend/security/idp`、`backend/security/idp/roster.py`。站点配置交换由 `backend/infra/deployment_config.py` 和两项命令行入口实现。隔离部署、源码与镜像校验在 `ops/offline`，实物验证在 `scripts/drills/offline_site.py`。控制库迁移 0009 对应恢复定义 v17。实际路径与受验范围见 [R12 记录](docs/blueprint/rounds/R12-REPORT.md)。

- R11 的演示世界在 `backend/demo_world.py`，原始资料与独立核算在 `demo/packs/group-demo`。实时导览从 `domains/showcase.py` 按签入身份读取批准的发布版本和源台账，页面在 `features/showcase`。清理、恢复与正式机构隔离有 MySQL、浏览器与实物文件覆盖。

- R10 的集团目录、分级查询、对齐和独立审核在 `backend/domains/federation`，界面在 `frontend/src/features/federation`。源机构申请撤回即暂停读取，集团独立确认后保留撤回记录。控制库 0008、业务库 0013 对应恢复定义 v16。

- R9 的回执复算和个人表格句柄由 `backend/assistant/analysis.py` 管理，常用算子在 `backend/domains/analysis_tables.py`。成果规格、数值核对、版本、共享和四种渲染由 `backend/domains/artifacts` 实现。反馈与事件簿位于 `backend/domains/feedback.py`，页面在 `frontend/src/features/analysis` 和 `features/artifacts`。机构迁移 0012 对应可信恢复 v15。

- R8 的访谈原话、场景请教、工作日提醒和并入在 `backend/domains/{interviews,consultations,scenario_guidance}.py`。工作台共用 `backend/capabilities/{guidance,workbenches}.py`。技能沿用隔离运行器，权责草稿沿用正式画布。页内任务在 `backend/assistant/inline.py` 认领与续查，原生任务列表、访谈及向导分别位于 `frontend/src/features/assistant` 与 `frontend/src/features/build`。租户迁移 0011 对应可信恢复 v14。

- R7 的持久会话、受控计划、确认和回执在 `backend/assistant`。私有会话 REST 在 `backend/api/v2/agent.py`，业务能力统一从登记网关执行。独立助手进程认领 `agent_run`，浏览器按事件序号续接。两处工作区与停靠栏均使用 `frontend/src/features/assistant`。租户迁移 0010、可信恢复定义 v13 和备份分类须同步更新。

- R6 人工五步、成员、任务、原专题和逐版验收采用 `backend/domains/scenarios.py` 与 `backend/capabilities/scenarios.py`。素材、台账和审核收件箱在 `construction.py`、`review_work.py` 及 `frontend/src/features/build/{scenarios,sources}`。任务型 JSON 经 `backend/domains/task_json.py`；暂停、续跑复用持久作业队列。机构迁移 0009 的九张场景表对应恢复定义 v12。

- R5 的数据绑定、对象查询、穿透、规则与指标试算共用 `backend/kernel/bindings.py`、`objects.py`、`object_values.py` 和 `instance_evaluation.py`。页面在 `frontend/src/features/ontology/objects` 与 `graph`。图谱和必答问题走能力登记，外部只读调用由 `backend/mcp_v2.py` 对接同一入口并复核委托授权。合成数据源、独立复算与装载分别在 `demo/packs/group-demo`、`backend/demo_pack.py`，身份关联及隔离在 `backend/security/demo_space.py`。原始备份使用生成它的可信恢复定义，新增表见 v11。

- R4-B 下的目录与要素页由 `frontend/src/features/ontology` 承接。目录、要素及专栏在 `backend/capabilities/elements.py`、`collections.py` 读取，编辑走 `element.update_draft`。专栏复用 `backend/asset_catalog.py` 的收录理由与历史版本。普通编辑由 `ElementEditor.tsx`、`DraftField.tsx` 与 `RuleDraftFields.tsx` 承接，历史、还原和归档见 `ElementGovernance.tsx`。发布版本界面为 `InstitutionPage.tsx`。租户迁移 0007 和可信恢复定义 v10 同步维护。
- 查阅工作台为 `frontend/src/features/home/ReaderHome.tsx`。敏感级别判定见 `backend/security/visibility.py`。已发布要素只开放与该要素实际绑定、经不可变原件核对的引用，进入整份材料仍经材料自己的授权。浏览器主路径见 `e2e/r4b-catalog-library.spec.mjs`。

- R4-B1 的机构归属、提升与依赖由 `backend/kernel/modules.py` 管理。`releases.py` 调用 `release_snapshots.py` 生成差异和冻结条目，独立审核通过后在同一事务更新当前版本。后台批准保存在 `backend/infra/release_snapshot.py`。机构库 0005 对应可信恢复定义 v8。 [办理与恢复实测](docs/blueprint/rounds/R4-B-UPPER-EVIDENCE.md#b1-动作反例和恢复)
- R4-B2 的可见范围由 `backend/security/visibility.py` 判定。顶部搜索、旧搜索与工具共用 `backend/kernel/search.py`。要素及原文片段在业务事务提交时写入机构自己的检索索引。重建任务与 0006 迁移都使用 `backend/infra/search_index.py`。可信恢复定义 v9 从原始业务数据重建索引。查阅人员的材料页通过同一项 `evidence.trace` 读取分页正文，历史引文按可见引用主体复核。 [检索与语义服务演练](docs/blueprint/rounds/R4-DEMO.md#从原制度检索)

- 上半段的历史实现按 D20 分别授权规则和原文材料。下半段引用阅读遵循 D28。卡片、关联、门禁字段和依据追溯按同一权限范围读取，两份材料只公开一份时只能展示那一份的引文。专题和项目从搜索结果归集原件使用材料编号，直接阅读时则使用片段编号和版本。

- R4-A.2 用 `domains/reviews.py` 统一累计上次发布以来的编辑与提交人。核对、旧页、Excel 和经验修订对已存在的内容调用相同的工作面守卫。`domains/build_source_facts.py` 维护系统识别与模型原句的归属，`domains/build_sources.py` 按方案当时的阅读版列出未成条段落。新增写入口的角色、机构、独立审核及专用工作面反例见 [上半段核验附录](docs/blueprint/rounds/R4-B-UPPER-EVIDENCE.md)。

- R4-A：`kernel/kinds/metadata/elements/relations/cards/oxl/rules/gates` 统一种类、侧表、写入、派生关系、卡片、表达式与五项检查；新能力与 v1 共用内核。岗位/外部主体的检查适用性独立于业务资产分类。配方 A 在 `domains/build.py` 提出适用关系并从明确原文补条件，有外部编辑时必须显式版本确认；豁免只由独立审核人记录。`e2e/run_r4.py` 复用隔离生命周期，完整动作包含原 R3 用例；AA2 的 200 条中合成扩充与原始夹具必须区分。

- R4-A.1 按 D11–D16 办理。出处、条件各自允许申请、审核人员须逐项决定；口径、关系、版本缺项继续拦截。核对页保留普通制度原句、核对人填值及批量确认来源，分列本次送审、留存草稿、待核对数。旧资产与要素页共用草稿，权责规范、技能包仍从专用入口核验和发布。本次修订的编辑人及提交人均需其他审核人员办理，升级前已待审的历史件沿用原独立性规则。回归证据由真实上传、定位和公开业务操作取得。受验材料、运行渠道和复验进度见 [R4 演练](docs/blueprint/rounds/R4-DEMO.md) 与 [R4 报告](docs/blueprint/rounds/R4-REPORT.md)。
- R2：`domains/build.py`复用原材料分段/提炼/采纳；`domains/reviews.py`保护新提案的独立审核；`domains/artifacts`从已完成会话生成私有版本化报告。`kernel/cards.py`生成确定性业务卡，`capabilities/elements.py`复用本地与联邦检索；`features/ontology`提供本体目录与统一要素页。`features/build`与`features/artifacts`为新主线页面，旧页继续保留。`DEEPSEEK_API_KEY`仅运行环境读取，设置与测试操作不得将环境密钥写入文件。

- R3 集成应用使用 `features/admin/integrations` 展示适配器提供共享骨架，仍复用旧业务体及原请求/授权/一次性令牌清理；旧路由和文件未退役。只在专业技术详情显示内部标识，普通视图按业务名称展示。

- `backend/main.py`：薄 API 装配；原内联路由已原样移到 api/v1/core.py。v2 入口在 api/v2，业务能力在 capabilities，配置/错误/编号/日志在 core。
- `backend/security/`：store、policy、middleware、context、applications、directory、preferences，承载身份、目录治理、会话、审计、应用授权和用户偏好。duties随会话读取并参与捕获身份/提交复核，仅存储不开放授予。
- R1-8 管理包：`features/admin` 与 `capabilities/model`、`capabilities/backup` 承接设置；`api/v2/system.py` 提供安全元数据和二进制绑定。浏览器15项后退役Settings/HarnessConfiguration及其专属CSS，DemoWorkspace继续保留。离线恢复仅可信offline绑定且持独占锁；模型新入口保持16KiB和严格拒重复JSON。主干完整回归与CI43832921234已通过，见R1-8-REPORT。
- R1-6 `features/home`：工作台使用真实同源统计、任务与近期运行；HomeIntake只在内存转交文件，RecentRecorder按身份/机构/scope记录有限本机元数据。`app/guardedNavigation.ts`沿用旧Authority未保存确认。O-01–06实际对照后退役Overview与41条专属CSS；旧素材/台账接收器保持人工确认上传；R2制度文件默认经零必填对话框进入配方A，文件仍只在内存转交，未保存确认先于上传。
- `backend/infra/`：版本化迁移、完整升级备份、可信恢复结构校验；`migrations/control`当前0001–0006，`migrations/tenant`当前0001–0004；恢复定义v1–v7按各库连续可信迁移历史精确选择，未知历史/部分结构拒绝。R4 只加侧表，旧四表行哈希保持不变。启动只校验、不自动升级。
- `backend/db.py`：MySQL 适配、连接池、机构初始化；`jobs.py`：任务队列；`maintenance.py`：维护锁。
- `backend/provenance.py`、`materials.py`：原文版本与出处；datasets、sources、skills、federation 等旧模块按所属轮次迁移。
- `backend/skill_harness*.py`、`backend/agent_*.py`、`backend/harness_plugin/`：受控 Harness 与现有应用执行。
- `frontend/src/`：design/ui/i18n 已包含令牌、18组件和生成词表；features/dev/gallery 仅开发构建开放。app 包已承载新六工作区外壳、路由、状态与请求层；原82文件整体移入legacy，旧App/main通过90项浏览器对照后退役，R1-8退役Settings、HarnessConfiguration与专属CSS，R1-6退役Overview，R1-7退役Security、Administration、auth.css后剩73；legacy/auth.tsx只留会话兼容桥。旧样式构建期加作用域，门户使用独立legacy-root。
- `frontend/src/features/{auth,account,admin,identity}`：新登录、账号安全、账号与授权、机构目录与审计；`state/preferences.ts`串行保存本人视图偏好，阻止迟到读取覆盖用户选择。12项真实操作对照后退役旧身份UI，原会话桥及共享CSS保留。
- `ops/`：Compose 开通、固定运行依赖、Windows 启停升级与技能运行器；`scripts/`：迁移、备份恢复、验收与打包。
- `e2e/run.py`：隔离装载真实0.7夹具、迁移、启停双服务及清理；check_results.py保留R1的210次历史汇总规格，R3各runner/results与最终CI逐项记录当前执行数和清理。R3由review_r3_baselines.py校验单汇总构件的63图及逐图审查，visual_baselines.py保留R1历史提取与共享校验；流程见e2e/CANONICAL-CAPTURE.md，像素差仅诊断。`ops/offline/`：准备依赖和可迁移镜像，在断网容器安装/构建/启动；`scripts/build_evidence.py`：显式收集并校验摘要，拒绝认证状态与符号链接。
- `tests/`：既有 unittest；`.github/scripts/`：独立的 16 个流水线脚本测试。
- `docs/blueprint/`：蓝图、进度、轮次记录与 ADR；`work/`：不入库的日志、临时数据与证据。
- e2e 已保留三角色 × 25 条旧路由基线；scripts/gen_api_types.py 从已登记能力生成 OpenAPI/TypeScript。terms/zh-CN.json 是品牌与文案维护源，scripts/gen_terms.py 同步前后端；R1 首页、身份和管理域已集成；最终浏览器、视觉及离线证据按报告所列的精确提交核对，历史包级通过不替代最终组合验收。

## 4 常用命令

使用 Python 3.12、Node 22、MySQL 8.4；前端单元测试环境的 Node 22 至少为 22.22.2，以满足已锁定的 jsdom/Vitest 要求（见 ADR-0001）。Windows 原生流程仍按受保护 workflow 的固定工具链独立验收，不据此修改其版本。先设置数据库环境变量，验收只连一次性测试实例，需有建库建用户及触发器权限。以下从仓库根目录执行，Python 命令显式使用已安装锁定依赖的虚拟环境，无须依赖当前 shell 是否激活。

安装依赖并准备开发实例：

```bash
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt -r requirements-dev.txt
npm --prefix frontend ci
.venv/bin/python scripts/migrate.py --provision-all
.venv/bin/python scripts/bootstrap_admin.py --username group.admin
```

开发服务分别在两个终端启动；两条命令均持续运行，不要把它们串在后续检查脚本前。终端一：

```bash
.venv/bin/python -m uvicorn backend.main:app --host 127.0.0.1 --port 8765
```

终端二：

```bash
npm --prefix frontend run dev
```

验收检查在独立终端、一次性测试数据库中执行，环境前提见下方回归说明；构建后再检查产物的公网依赖：

```bash
RUN_HARNESS_SDK_TESTS=1 RUN_FEDERATION_MYSQL_TESTS=1 RUN_JOBS_MYSQL_TESTS=1 .venv/bin/python -m unittest discover -s tests -v
.venv/bin/python -m unittest discover -s .github/scripts -p 'test_*.py'
.venv/bin/ruff format --check backend scripts ops tests migrations .github/scripts e2e
.venv/bin/ruff check backend scripts ops tests migrations .github/scripts e2e
npm --prefix frontend run lint
npm --prefix frontend run format:check
npm --prefix frontend run lint:styles
npm --prefix frontend test -- --run
npm --prefix frontend run test:isolation
node --test e2e/*.test.mjs
.venv/bin/python scripts/checks/check_legacy_shrink.py
.venv/bin/python scripts/gen_terms.py --check
.venv/bin/python scripts/gen_api_types.py --check
.venv/bin/python scripts/checks/check_migrations.py
.venv/bin/python scripts/checks/check_policy_coverage.py
npm --prefix frontend run build
.venv/bin/python scripts/checks/check_offline.py --require-dist
```

8 个回归脚本及环境前提见 R1-PLAN §1.2 与 `r1-baseline/run_baseline.sh`；该历史脚本的退出码不聚合失败，必须逐项查 summary.tsv。真实 SDK 使用本地合成模型服务，需可写的 tmpfs；Linux 沙箱需明确允许写 `/dev/shm`，不得放宽代码检查或退回磁盘。完整结果要关联可能分行的用例名与状态，不能仅按单行正则计数。

## 5 实施约定

建设期（`BUILD-FIRST-PLAN.md`）：每个新页面或新能力写一条主路径用例即可，不要求反例、独立审查与完整层作门；快速层每次推送必须全绿，不删除既有用例。以下约定中与此冲突的在建设期暂停。先写契约与测试，再实现。新增结构走迁移，接口同时登记默认拒绝策略，能力共用业务函数；新 INSERT 必须列出列名。新代码遵循类型、词表和令牌规范。旧 Python 告警按精确文件豁免，不运行 ruff check --fix；旧前端不重格式化。自 R2 起按 `EXECUTION-RULES.md`（R3 起为 v3）使用快速CI与最多2次完整CI，不重复本地全量；R3.1 仅一次完整层，失败按 D1 定向补验。任何代码推送均保留完整快速层，提交标记只能追加验收；新增结构/动作断言须用反例证明会失败。提交说明用对应轮次与包编号。并行最多 5 个子代理，不用最高推理档，各用显式起点的独立 worktree，格式化提交必须先合入。

## 6 易错点

- VERSION 是纯 X.Y.Z；同次提交同步 frontend package/lock、Compose 镜像默认值，以及 windows_upgrade 的 TO_VERSION/FROM_VERSIONS；保留已有升级来源。
- 本轮不改 requirements.txt（包括注释）；Windows 轮子锁验证其摘要。
- 不修改 windows-native.yml 和 publish-accepted-0.7.0.yml；不向 qa/publish-accepted-0.7.0 推送，不打任何标签，不建 PR。
- 主分支 main 不是基线。首次起点为规划提交 6e5a02c，代码基线为 1359118。
- 备份恢复有表白名单、原件绑定和可信结构版本；新增结构必须同步分类和对应恢复定义，保留旧版，不能放宽成列集合并集。服务启动不迁移；已有部署失败必须停止共享实例后离线完整恢复。
- 新机构开通失败为provision_failed，保留目录、审计和库；不自动DROP/启用/重试部分库。运行门例外只限新org-目录明确的provisioning/provision_failed状态，不能跳过active旧库。离线处置须先停止共享实例。
- 目录org_id可以为null（真实HQ旧数据），业务根按tenant id定位；版本快照两owner字段均为目标tenant id，不能沿用发起请求的工作区或混用业务org_id。目录/root/audit在同一跨库事务提交。
- H.2取消的是must_change_password的授权效力，兼容字段保留；会话/CSRF/只读/角色/机构/取消与实时duties检查不能随之删除。偏好不承载安全授权，审计不存偏好JSON。
- 两个打包脚本会排除名为 runtime/data/work/uploads 的目录；R5 的新 runtime 包需先调整规则。
- 产品中文显示名变更不影响仓库、包、Cookie、环境变量、库名前缀、Compose 项目名、MCP 或 Windows 文件等技术标识。
- 新Shell懒加载保留旧组件期间，所有异步URL写入必须校验固定路由所有权；NavigationProvider补via前校验真实浏览器完整URL。会话请求使用专用AbortController，旧401/409不能先触发全局副作用。
- Linux 的 39 个 Windows 原生跳过不能称为原生验收完成；真实模型密钥只从 DEEPSEEK_API_KEY 读取，不进入文件、日志、提交或截图。
- 视觉capture仅是生成，不能作为验收通过；先逐图打开审查，再将基线与compare模式同提交。真实125%使用官方完整Chromium的原生profile偏好，不能以headless-shell、pinch或模拟DPR替代。跨机离线包必须带images.tar，联网prepare使用--export-images。

- 助手检索片段的授权主体是所属原件。重开历史会话时按当前账号核对原件、版本和锚点，再从原文按位置取摘录。商用模型成绩按整组原始回执与受控规划器成绩分别记录。

- 历史规则、指标与定义共用已发布版本选择。对照旧定稿指纹时须核对原签入要素和版本，替代版本即使算出同一数字也不能视作原回执。

- 助手确认有效期和单步重办在 `backend/assistant/expiry.py`。变更恢复、版本核对或租户队列时，运行 `python -m backend.agent.evals run --suite recovery --runtime mock`。

- 建设助手的五条链使用 `python -m backend.agent.evals run --suite builder_core --runtime mock`。技能修复需要已安装的隔离运行器。对象修订还须核对待确认期间新增依赖的情况。

## 7 禁止事项

见蓝图 0.3。不得通过删测试、缩小断言、放宽授权、跳过审核来过关。只有附录 H.2 明确取消行为的断言可按新规则改写，并逐条列入报告。不得删除尚未通过操作对照清单的旧页面。不得用模拟结果冒充真实模型或原生运行结果。

## 8 未规定事项

按蓝图硬规则、规范正文、任务书、已有受测行为的顺序裁决；仍无定义时采用权限更少、持久化更少、自动化更少且与现有命名一致的做法，并登记自行裁决。基线不绿、仓库不可达或无法推送时先报告，不绕过。负责人已经授权本次 tmpfs 环境修复；修复后完整基线已通过，详见 R1-PREFLIGHT。
