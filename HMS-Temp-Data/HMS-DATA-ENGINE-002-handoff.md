# HMS-DATA-ENGINE-002 handoff

- 第一轮 A/B/C 已完成，当前分支提交将包含 Schema 9 预演与全书映射审计修复。
- B 使用 `schema.sql`、`schema_extension.sql`、`seed_contract.sql`、`staging_schema.sql`，验证临时库 62 表、`user_version=9`、完整性与外键，并拒绝覆盖已有目标，失败清理 `.partial` 产物。
- C 保留 raw_record 为原始数据保留，legacy 证据/投影为来源证据，映射仅引用实际 Schema 9 表名并输出 asset_id 可追溯分类与外部决策项。
- 定向测试 `tests.test_preview_canon_assets_schema002` 通过，真实 42,606 条审计运行完成。D→E→F→G 留待第二轮。
