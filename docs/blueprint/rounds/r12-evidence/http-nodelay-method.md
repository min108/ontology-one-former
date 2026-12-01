# 多进程 HTTP 传输对照

正式测量预定采用 50 个独立签入会话、20 家机构、每家 1,000 条初始对象，合计 10,000 条关系、20 份真实原件。49 个机构会话办理目录、检索、图谱、下载与建档，另 1 个总部会话轮流打开概览、检索及图谱。四个 API 进程共用 4 核、16 GiB 配额，本机 MySQL 8.4.13 使用 1 GiB InnoDB 缓冲池，逐次提交及同步 binlog。10 秒预热后连续测量 90 秒。脚本逐次核对文件摘要、查询范围及总部结果，结束后核对写入数量。

Uvicorn 多进程模式预先绑定的 TCP 监听套接字使用协议号 0。实测接入连接上的 `TCP_NODELAY` 原为 0。试验在创建连接时设置该选项，并让默认 HTTP 解析器继续生成响应。初步测量使用两套双进程服务，共用数据库、原件及同一签入会话。每种请求轮流先访问一个服务，下一轮交换顺序，前四对预热不计时。两个服务分别读取 48,993 字节单次响应原件和 315,000 字节分块原件，核对全部字节与下载响应头；另一会话撤销测量会话后再次请求，目录及原件均返回 401。[交错测量](http-nodelay-interleaved.json)

正式试验先运行候选提交 `abc120f`。90 秒内 6,530 次请求全部返回 200，每秒 71.864 次。普通读取、原件、写入和总部汇总的 P95 分别为 1,615.418、1,002.836、1,924.612、4,392.002 毫秒。总部分端点各有 13 次请求。查询、原件、写入和总部组均超过规定时限，含预热的 1,376 次建档均已落库。API 和 MySQL 分别使用 148.98、151.27 个 CPU 秒，cgroup 使用 397.216 个 CPU 秒，1,016 个采样周期中 883 个受到 CPU 配额限制。[正式压测原始记录](capacity-http-nodelay.json)

在相邻独占时段以原部署提交 `b21ca6c` 发起约定的一次对照。两次均在同一主机重新启动同一个原生 MySQL 分发和配置，沿用签入仓库的压力脚本及门槛，每次新建样本数据库与独立会话。原部署的三个 API 工作进程完成了启动，其中一个已响应健康检查。另一个工作进程检查某个机构工作区时发现待执行迁移，Uvicorn 随后停止父进程，样本准备收到连接拒绝。此时尚未开始计时，没有相邻对照的吞吐量和 P95。此前 `7708a0b` 完成过 7,506 次请求，只作为历史参考。没有数据可以把此次满载差异归因于 TCP 设置。发布默认值沿用原配置。[原部署启动失败原件](capacity-http-stock-adjacent.json) · [服务进程日志摘录](http-stock-startup.txt) · [此前的完整压测](capacity-selective-index.json)

两份正式回执按运行器写出的原字节保存。候选 SHA-256 为 `f81233fae0a3b06829a9dd4252150cf8f6a56944e04e8921ee3b4403a4c15b86`，相邻对照 SHA-256 为 `f3781a06d1027539aaccc8f01efd0abd124aaa2dc55930bfd671002df650d7a6`。

## 复跑

使用提交 `b21ca6cf636f2a09a208be5ad40914d54e75af15` 的完整签出。候选补丁包含部署入口、HTTP 协议设置和交错测量脚本。执行命令前设置本地测试专用 MySQL 的 `MYSQL_HOST`、`MYSQL_PORT`、`MYSQL_USER` 和 `MYSQL_PASSWORD`；账号须可为隔离样本建库、迁移及清理。[完整试验补丁](http-nodelay-trial.patch)

```sh
patch_path="$(realpath docs/blueprint/rounds/r12-evidence/http-nodelay-trial.patch)"
git worktree add --detach ../r12-http-candidate b21ca6cf636f2a09a208be5ad40914d54e75af15
git -C ../r12-http-candidate apply "$patch_path"
cd ../r12-http-candidate
PYTHONPATH=. RUN_JOBS_MYSQL_TESTS=1 python scripts/drills/benchmark_http_transport.py \
  --rounds 40 --output work/http-interleaved.json
```

正式计时另在独占主机上运行。给 `MYSQL_PID` 赋本机测试用 mysqld 的实际进程号，以同时记录数据库 CPU 与常驻内存。候选在上述试验签出执行一次，原部署在干净的 `b21ca6c` 签出用同一命令执行一次，各自保留输出。

```sh
PYTHONPATH=. python scripts/load_test.py --port 8967 --workers 4 \
  --tenants 20 --sessions 50 --entities 1000 --warmup 10 --duration 90 \
  --mysql-pid "$MYSQL_PID" --output work/capacity.json
```
