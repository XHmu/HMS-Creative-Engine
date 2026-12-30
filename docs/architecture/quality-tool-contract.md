# 质量工具报告契约

所有只读质量工具输出 JSON。报告至少包含 `read_only`、`findings`、`summary` 和输入定位字段。每个 finding 保留 `code`、`status`，并尽量保留 `entity_id`、`record_id`、`event_id`、`source_id`、`chapter`、`batch` 或 `field_path`。

状态语义如下：

- `failed` / `blocker` 表示结构或数据安全问题，需要先处理。
- `missing` 表示所需证据或关联不存在。
- `pending_review` 表示等待人工审核，不能自动视为通过。
- `unknown` 表示当前资料不足，不能推断事实或填零。
- `not_provided` 表示交付包没有提供该信息。
- `blocked` 表示当前规则不足以安全执行。

质量工具只报告问题，不修复数据，不执行正式导入，不修改 Schema，不覆盖 RAW。`integrity_check` 为 `ok` 且外键冲突为 0 只代表 SQLite 物理和外键状态正常，不代表资料审核通过。
