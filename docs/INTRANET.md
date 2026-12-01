# 知元 2.0 内网部署与运维

## 安装介质

准备一台 Linux x86-64 主机，安装 Docker Engine、Compose v2 和 Python 3.11 或以上版本。首次启动需要能由 Docker 守护进程读写的本地目录。数据库、业务原件、升级备份分别使用持久卷。站点目录单独保存数据库配置与助手加密密钥。先将主机磁盘和这三个卷纳入备份范围。

在与目标主机架构一致的联网构建机运行以下命令。已有相同 Python 和前端依赖锁的已验证包可加 `--reuse-dependencies /path/to/previous-bundle`。准备过程会记录代码提交、版本、镜像标识和每个文件的 SHA-256。

```sh
python ops/offline/prepare.py --deployment --output /srv/releases/ontology-2
sha256sum /srv/releases/ontology-2/manifest.json
```

把整个输出目录传到内网，通过组织认可的独立渠道核对清单摘要。安装器先核对全部文件，再载入固定镜像。镜像已含 Python 运行时、固定 Harness SDK、前端静态文件、中文字体、演示制度与原始台账。包内另附源代码、Python 轮子和 npm 缓存，可在断网环境重新构建。

```sh
cd /srv/releases/ontology-2
python deploy.py install --site /srv/ontology/site --project ontology-prod --username group.admin
python deploy.py status --site /srv/ontology/site
```

安装会提示输入总部初始管理员密码，并等待数据库、后台任务、助手与 API 就绪。访问 `http://127.0.0.1:8765`。同机部署另一个实例时，首次安装须使用其他站点目录、项目名和端口。演练可在首次安装附加 `--isolated`，Docker 网络将只连同项目中的容器。跨机访问使用机构维护的 HTTPS 反向代理，设置站点 `.env` 内的 `ONTOLOGY_TRUSTED_ORIGINS` 为实际入口，并设 `ONTOLOGY_COOKIE_SECURE=1`。

## 初次配置

1. 总部管理员在“管理 → 机构与账号”建立机构及当地管理员，再授予业务角色。每名参与审核的人使用自己的账号。
2. 在“模型服务”填写内网兼容网关地址、快速与深度模型名称和密钥，执行连接验证。未配置时可建设和运行本地规则，材料提炼会标明使用本地候选。模型服务器应由机构审批其可以接收的数据范围。
   机构内搜索使用本地字段、全文索引和可见范围过滤，没有外部嵌入服务依赖。
3. 企业登录在站点 `.env` 配置 `ONTOLOGY_IDP_PROTOCOL=oidc`、`ONTOLOGY_OIDC_ISSUER`、`ONTOLOGY_OIDC_CLIENT_ID`、`ONTOLOGY_OIDC_REDIRECT_URI` 以及提供方要求的 `ONTOLOGY_OIDC_CLIENT_SECRET`。在提供方注册完全相同的 HTTPS 回调地址，路径为 `/api/auth/oidc/callback`。重启相关服务。先用一个工作账号完成企业登录，核对其姓名、机构和最小角色，再导入其余人员。
4. “人员清单”支持 CSV 和 XLSX。使用页面模板的六列表头，先核对预览中的新增、变更和停用，再确认。离职者已有会话立即失效，管理员可在交接清单里把未办事项逐件转给本机构活跃成员。保留原处理人与审核记录。
5. 部署方可设置 `ONTOLOGY_LOCAL_LOGIN=off` 与 `ONTOLOGY_EMERGENCY_ADMIN`。应急账号需要直连运行主机的回环端口，代理转发的请求不能使用应急入口。密钥文件、站点配置和恢复介质由指定运维人员保管。

## 运行与恢复

私有助手会话默认在最后办理或上传后保留 180 天。Linux 部署可在站点 `.env` 设置 `ONTOLOGY_CONVERSATION_RETENTION_DAYS` 为正整数，重新启动服务后生效。后台每日北京时间 02:40 清理，正在办理或等待确认的会话在任务结束后再核对期限。经办人也可在助手中先归档、再确认删除。若收到“私有附件暂时无法清理”，会话已不可见，后台会重试；可在“管理 → 系统运行”查看任务结果。

完成满一年的助手任务清除步骤、工具回执和队列记录。仍在保留期内的对话正文可继续查阅。“应用 → 我的报告”保留经办人已定稿的个人报告及四种文件。混合使用机构台账的报告在下载时重新检查原授权与数据版本。执行站点恢复会还原所用备份时点的数据。

可分别在站点 `.env` 中设置 `ONTOLOGY_SKILL_SCRIPTS=off` 和 `ONTOLOGY_TABLE_ANALYSIS=off`，然后执行 `python deploy.py start --site /srv/ontology/site` 使配置生效。默认值均为 `on`。关闭脚本后，技能建设页和应用技能库会在含脚本的技能上说明原因，仍可查看输入约定、编辑草稿和校验格式。关闭表格计算后，分析工作台可打开原表、下载此前保存的成果，助手工具清单会移除计算能力。恢复某一项时将对应开关改回 `on` 并重新启动。

Linux 站点默认由一个助手服务接收兼容会话并办理持久任务。需要同时办理 12 个任务时，可在站点 `.env` 设置 `ONTOLOGY_AGENT_EXTRA_WORKERS=2`，用 `deploy.py start` 启动另两个只领取持久任务的进程。每个进程默认有 4 个办理位置和 2 个模型调用位置。若希望 12 个调用同时进入内网模型，可在网关容量允许时设置 `ONTOLOGY_HARNESS_MAX_CONCURRENT=4`。运行 `deploy.py status` 核对一个助手服务和两个额外进程。额外进程与站点一起停止、备份及升级。

从源码部署时，普通后台任务运行 `python scripts/run_worker.py`，额外的助手进程运行 `python scripts/run_worker.py --agent-only`。如将三个助手进程全部独立部署，在接收兼容会话的服务设置 `ONTOLOGY_AGENT_WORKER_ENABLED=0`，并启动三个专门领取持久任务的进程。进程须使用同一站点的数据库、原件目录和模型密钥文件。

Windows 便携包从启动账号的环境变量读取同名开关。停止站点，在该账号中设置开关后重新打开启动器。应用进程按新配置运行，建库进程仍使用自己的配置。

`GET /api/health` 返回版本和服务存活信息。`GET /api/ready` 只返回就绪状态，故障时返回 HTTP 503。管理员在“管理 → 系统运行”查看数据库、迁移、文件读写、队列、运行时和后台心跳，可按状态查本机构最近任务，支持重试的失败任务有重试按钮。排查保留任务编号、步骤和时间即可。共享诊断前应移除身份凭据、会话、业务正文及系统私有路径。

```sh
python deploy.py backup --site /srv/ontology/site
python deploy.py stop --site /srv/ontology/site
python deploy.py start --site /srv/ontology/site
```

备份在独占维护锁中完成，包含控制库、各机构的可恢复数据和业务原件，并复读校验摘要。将站点目录、加密密钥与已验证备份分别保管。为每日业务低峰设置该备份命令，并由值班人员核对退出码和最近一次成功时间。按轮换策略将需要长期保存的备份另行归档。

升级前先备份，保存旧程序包、站点配置与加密密钥。进入新版发行包目录后运行 `python deploy.py upgrade --site /srv/ontology/site`。迁移遇错时保持服务停止。维护人员核对所属部署和恢复点后，可执行下面的恢复命令。恢复将覆盖该部署的对应数据库与原件，应先保留故障现场。回到备份对应的旧程序与配置后复核健康、实名登录、历史版本、审核记录、原件及出具的报告。

```sh
python deploy.py restore --site /srv/ontology/site --checkpoint upgrade-实际备份名称
```

Windows x64 便携包请解压到本地磁盘。首次运行双击“启动平台”，设置总部账号密码。升级时先关闭旧实例，在全新目标目录双击“升级平台”并选择已关闭的旧版目录。程序核对已支持的版本及固定 MySQL 运行时，完成冷复制后启动目标版本。保留旧目录作为恢复点。仅当新包核验通过、完成正常业务和备份复查后再切换用户入口。

## 在两个部署之间迁移配置

在源站点使用自己的正式总部管理员账户导出。文件包含正式机构目录、领域名称、普通人员角色及显式授权、各机构快慢模型名称和五项业务设置。模型服务地址、密钥、口令、会话、业务记录及演示工作区由各站点独立保管。导出文件中有人员账号和授权，应按内部资料保管。

```sh
python deploy.py export-config --site /srv/ontology/site --config /srv/exchange/group-settings.json
```

目标站点先备份，在人员清单中开通与来源相同的普通账号，然后停止应用服务。配置工具使用总部账号重新登录，并按当前职责核对每项操作。可从全部五类中指定本次范围。预览列出变更前后值、未满足的条件和摘要。

```sh
python deploy.py backup --site /srv/ontology/site
python deploy.py stop --site /srv/ontology/site
python deploy.py import-config --site /srv/ontology/site --config /srv/exchange/group-settings.json --sections organizations domains settings models roles
```

同一名管理员核对预览，原样重跑最后一条命令并附加 `--apply 完整的预览摘要`。变更领域需要已获集团治理职责的总部管理员。环境集中指定模型名称时需先在目标主机配置相应档位。导入按差异新增或更新目录中的机构，按具名账号同步角色授权。目标独有机构和账号保留。跨机构建库是分步操作，如遇中断，先预览实际剩余差异，再决定继续应用或恢复备份。完成后再次预览应无差异，运行 `python deploy.py start --site /srv/ontology/site`，复核实名登录和目标机构访问范围。

跨版本升级使用已安装镜像创建并登记旧版恢复点，随后执行迁移。若升级中断，站点凭据文件夹内的 `site.json` 记录目标提交和恢复点编号。可使用同一目标包重试，或通过该文件所示的当前版本包执行恢复，再用恢复点对应的原包启动。恢复时各应用服务保持停止，数据库和业务原件均校验完毕后再切换入口。
