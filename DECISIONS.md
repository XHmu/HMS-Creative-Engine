# DECISIONS（已定设计决策简短索引；完整原文见 docs/review/）

- 晋升与映射：仅启用 `character/profession/skill/equipment → 同 entity_type`；其余 kind `missing_kind_mapping` blocked；只接受 confirmed 稳定键精确匹配，禁止模糊匹配/自动新建；aliases/sources/provenance/relations 走 Canon 四表规范（不塞 JSON、不丢弃）。
- 规范化与哈希：每字段显式 normalization/version/输入-目标类型/失败行为；哈希含版本化 registry、规范化字段、original_payload，排除运行/编辑元数据；source_revision 单独作幂等键。
- 审计与执行：`promotion_audits` 属 formal 库、与晋升同事务；当前**未建表、未迁移**；409 冲突不得强推，bump revision 重新预演；备份沿用现有策略+执行前专属备份；Schema 升级仅离线+人工批准。
- 认证/角色/审批（冻结扩展，保留成果）：`principal_id` 为权威身份；`auth_source` 抽象枚举保留（暂不指定提供方）；角色最小职责分离（viewer/reviewer/executor/admin，同审批引用下审核与执行不得同身份）；`canon_status` 五值权威流转图，只校验不自动推进。
- 决策语义：缺证据/不可解析 → `needs_more_evidence`（not_applied、可补证）；系统不变量/合同失败 → `blocked`（修复根因）；聚合 `blocked > revision_conflict > needs_more_evidence > already_applied > ready`。
- 外部审批查询：当前不启用；启用后 fail-closed、不缓存、单次查询、超时拒绝。
- 正式迁移：必须 owner 亲自填写批准单全部字段并书面批准；TRAE/DSH/ChatGPT 不代填；未批准前不建表、不迁移、不写入。
- 工作流（HMS-WORKFLOW-002）：短会话、少读文件、定向测试优先、精简交接、不重复生成报告/审阅包；重活交 TRAE，DSH 只调度/汇总，Codex 暂停。

- HMS-FILESYSTEM-002 收尾：Source 为统一集成入口，Codex/TRAE 为独立工作区，活动 Git common-dir 不再依赖 Historical Version。旧仓库、旧 worktree 和迁移备份保留用于回滚。
- 环境切换身份合同补充 `data_mode`：formal 必须为 shared，temp 必须为 custom。跨端口健康检查允许本机 localhost/127.0.0.1 Origin 并返回可读 JSON，前端不再使用 no-cors 作为就绪判断。
- 正式数据库保持只读，Schema 9、全书导入和 WORK-005 均不在本轮范围内。

- HMS-NIGHT-004 收尾（2027-01-01）：Source `dev/parallel-001-integration` 与 `dev/codebuddy-development` 同步至 9845d7c 并推送 GitHub；正式库保持只读未变。同页成长/副职业配置推进版本后，职业路线保存对该版本冲突取最新 revision 重试一次（语义为以当前编辑的完整路线覆盖路线图，成长/副职业修改由后端保留），不视为修订版本冲突处理规则。
