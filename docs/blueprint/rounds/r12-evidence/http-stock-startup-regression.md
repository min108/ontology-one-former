# 四进程启动与首个机构会话

首个健康响应允许用户登录，此时同一部署的其他 API 进程可能仍在检查迁移。既有目录中的总部和分支机构即使状态为 `active`，在首次登录前也可以没有业务库。登录进程对空库逐个提交迁移。晚启动的进程此前会在中途读到已创建的表及尚未写齐的迁移记录，从而报「机构工作区需要升级」。在真实 MySQL 上，两进程在这个读写顺序下复现了原异常。产品修复提交为 `dd9f9c5b21ab010943791913ac085e8f1143ad5b`，版本为 2.0.0。

## 原始记录

原部署 `b21ca6c` 与本次起点 `c413a11` 的登录、迁移、压测和沙箱脚本字节相同。原运行的 `scripts/check_security.py` 在启动服务前仅执行 `run_migrations()`，收到首个健康响应后引导管理员账号。随后 `scripts/load_test.py` 首先经 HTTP 登录总部，成功后才创建第一家分支的用户。完整服务日志与 binlog 的时间均换算为 2026-12-01 UTC。

| UTC | 观测 |
| --- | --- |
| 11:16:01.454559 | 两个进程已完成启动，首个健康请求返回 200。随后进程 2430475 开始启动。 |
| 11:16:02 至 11:16:04 | 总部样本库开始建表。按 `schema_migrations` 的 TABLE_MAP 事件计，13 次迁移记录写入集中在 11:16:03 至 11:16:04。 |
| 首次 POST 返回前 | 进程 2430475 在 `validate_runtime` 第 214 行抛出迁移异常。随后首个 POST 在 11:16:04.612693 返回 200。该异常没有记录机构名。根据请求顺序和首次建表时间，窗口对应总部的首次登录。 |
| 11:16:04 至 11:16:10 | `sub-01`、`sub-02` 依次开始建表，两库分别有 13 次迁移历史写入。父进程因子进程启动失败而停止。 |
| 11:16:12 至 11:16:13 | 该批样本库首次出现 DROP DATABASE，晚于启动异常和样本写入。 |

原完整服务日志为专用签出的 `work/evidence/r12/capacity-native-db-tcp.server.log`，SHA-256 为 `d9edda423a702d7947b4acce399e752407a9e9833c866e4b934b88921c03a2f9`。原生库的 `/tmp/ontology-r12-host-database/data/binlog.000005` 有 4,601,696 字节，SHA-256 为 `87fc0619f4140e58acdeb2254fb74c21e8ee143af9d44aa812b4679881e2e0fe`。对该文件只读提取 QUERY 事件的秒级时间、数据库名与 DDL 类型，以及 TABLE_MAP 事件的表名和数量。以 `backend/security/store.py` 的目录命名规则核对三家机构。[归档的服务日志摘录](http-stock-startup.txt) · [原相邻试验及完整压测范围](http-nodelay-method.md)

## 两个进程对同一机构库的回归

使用独立 MySQL 8.4.13、Python 3.12.14 和一次性目录。开通进程真实调用 `provision_tenant("hq")`。在迁移历史表的 DDL 已完成时用管道暂停它；另一个进程执行生产入口 `validate_runtime()`，查到实际的表和待执行迁移后才放行开通进程。两个用例分别让开通进程完成或在该处抛出异常。管道控制相对时机，两边均使用 MySQL 的实际表、迁移历史及命名锁。

| 场景 | 修复前 | 修复后 |
| --- | --- | --- |
| 首次开通最终成功 | 启动误报「机构工作区需要升级」 | 启动通过，机构迁移已写齐 |
| 首次开通在首个 DDL 后中断 | 启动拒绝 | 启动拒绝，仍有待执行迁移 |
| 0.7.0 旧机构库保留，仅升级控制库 | 本次未单独测量 | 目录仍为 active，启动拒绝，检查前后各库表数据摘要一致 |

启动门仅在看到有表且有待执行迁移时才取得开通所用的同一个机构库命名锁，然后重新读取迁移历史。与写入者共用原 30 秒取锁上限，超时仍报错。成功开通才会读到完整历史。对于显式处于 `provisioning` 或 `provision_failed` 的新 `org-` 目录，继续使用原有规则。

修复前两个并发用例执行 8.905 秒，成功开通例报错，中断例通过。修复后六项 MySQL 定向测试均通过，耗时 73.368 秒，覆盖两种并发结果、已迁移库的只读启动、空库延迟开通、已有部分表的 active 库和新机构开通失败。另跑旧库用例、两项并发用例和全部框架用例，21 项全部通过，耗时 27.527 秒。变更文件的 Ruff 检查、格式检查及迁移登记检查通过。

在具备建库权限的一次性 MySQL 上设置连接环境变量后，可运行以下定向回归。

```sh
RUN_JOBS_MYSQL_TESTS=1 python -m unittest -v \
  tests.migrations.test_integration.MigrationMySQL.test_startup_waits_for_lazy_provision \
  tests.migrations.test_integration.MigrationMySQL.test_startup_rejects_interrupted_lazy_provision \
  tests.migrations.test_integration.MigrationMySQL.test_existing_legacy_tenant_cannot_upgrade_online
```

## 四进程 HTTP 小演练

在同一个隔离 MySQL 上另建一次性样本，使用原 `scripts/check_security.py` 的 `Sandbox(workers=4)` 启动原版 Uvicorn。首个健康响应时日志仅有一条启动完成记录。按原样本顺序实际登录总部、由总部创建 `sub-01` 的建模账号并登录，再经 HTTP 读取两人的会话，并查询两库持久化迁移历史。四个子进程均报告完成启动，父进程在检查时仍运行。演练没有注入进程延时；确定读写重叠的证据来自上面的两进程回归。

```text
MySQL 8.4.13
hq session HTTP 200 tenant migration count 13
sub-01 session HTTP 200 tenant migration count 13
Uvicorn child PIDs ['16870', '16869', '16871', '16868'] startup complete 4 startup failed 0
```

小演练服务日志 SHA-256 为 `c0a4fd1a0d1b817605cb8cf2a16661e186a2b8b7e7dfd10ef276ec975eaf5b18`。本次未测 50 会话吞吐量、P95 或 TCP 选项差异，也未测超过 30 秒的取锁等待。原相邻满载样本仍在计时前失败。
