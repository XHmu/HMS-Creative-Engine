# WORK_STATE

- `dev/codebuddy-version-001`（HMS-VERSION-001，基于 `0ee1208`）：新增 `VERSION`(0.7.0-dev)、`CHANGELOG.md`、`BASELINE.json`（权威 `dev/parallel-001-integration`@`f76c756`，候选 `0ee1208` 待授权）；config 读 VERSION/Git 标识；health 返回 source_id/dirty/environment；前端统一显示版本与源码标识；新增 `tools/baseline_check.py`，经 `scripts/check-env.ps1 -ExpectedBaseline` 调用；AGENTS/README 固化规则；重建 dist（`index-DOvHb0cE.js`）。未升级版本、未改业务/Schema/正式库。
- 保全：外部 ChatGPT 修改在 `HMS-Creative-Engine-0.6.0`（linked worktree @`03c7c78`），已备份 `HMS-Temp-Data\HMS-VERSION-001-backups\chatgpt-0.6.0-20270102`（93 文件+全书库+SHA256/MANIFEST）；42,606 库核验一致；0.6.0 测试 24 项通过；正式库 `a68970c4…` 未变。
- 验证：`test_version_baseline` 8 项；`test_api` 6、`test_environment_entries` 29、`test_launcher_ports` 6、`test_work006_catalog_search` 8、`test_prepare_fullbook_temp` 11 全通过；隔离真实服务 health/前端版本显示通过。
- 交付：`HMS-VERSION-001-REPORT.md`、`HMS-VERSION-001-RETENTION.md`、审阅包。待外部审查与 owner 集成；未解决：Source 未集成候选、标准临时库被旧 Schema8 占位拦截、正式 Schema9 目录提示、历史副本清理待确认。