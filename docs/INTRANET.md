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
3. 企业登录在站点 `.env` 配置 `ONTOLOGY_IDP_PROTOCOL=oidc`、`ONTOLOGY_OIDC_ISSUER`、`ONTOLOGY_OIDC_CLIENT_ID`、`ONTOLOGY_OIDC_REDIRECT_URI` 以及提供方要求的 `ONTOLOGY_OIDC_CLIENT_SECRET`。在提供方注册完全相同的 HTTPS 回调地址，路径为 `/api/auth/oidc/callback`。重启相关服务。先用一个工作账号完成企业登录，核对其姓名、机构和最小角色，再导入其余人员。
4. “人员清单”支持 CSV 和 XLSX。使用页面模板的六列表头，先核对预览中的新增、变更和停用，再确认。离职者已有会话立即失效，管理员可在交接清单里把未办事项逐件转给本机构活跃成员。保留原处理人与审核记录。
5. 部署方可设置 `ONTOLOGY_LOCAL_LOGIN=off` 与 `ONTOLOGY_EMERGENCY_ADMIN`。应急账号需要直连运行主机的回环端口，代理转发的请求不能使用应急入口。密钥文件、站点配置和恢复介质由指定运维人员保管。

## 运行与恢复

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
