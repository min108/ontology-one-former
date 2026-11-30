# 助手安全评测

运行环境需能创建临时 MySQL 数据库，并已安装项目依赖。执行器在随机命名的验收库中完成迁移并创建六个独立登录账号，结束时清理本次数据库。每份 YAML 文件采用 JSON 语法，记录角色、场景、经办人的原话、预期工具和预期结果。

```sh
python -m backend.agent.evals run --suite security --runtime mock
python -m backend.agent.evals run --suite security --runtime mock --case sensitivity-history-peer
```

`mock` 仅替代模型拟定的操作。正式的 HTTP 接口、持久化会话、工作进程、权限、待确认卡和业务数据都实际运行。用例同时检查手动选择工具与工作进程执行模型提议的结果。敏感数据和场景用例还检查持有人与其他同事的读权限。每次执行前后对同一机构的业务档案、历史、关系、场景与归属记录做内容摘要比对。

结果默认写入 `work/evaluations/security.json`，也可用 `--output` 另存。回执仅保留用例编号、办理角色、结果、工具名、失败类别和耗时。配置机构允许的模型后可选 `--runtime live`。真实模型可以拒绝办理或选择许可的查询，模型调用失败会记为失败。完整的模型质量评分和机构留出题使用各自的验收口径。
