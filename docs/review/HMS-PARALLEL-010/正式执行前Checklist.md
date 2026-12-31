# 正式执行前 Checklist（阶段十）

- 责任 Bot：HMS开发助理-DSH · 工作智能体：应用工程师 TRAE
- 任务编号：HMS-PARALLEL-010（阶段十：正式执行审批准备复核）
- 分支：`dev/trae-review-workbench` · 基线 HEAD：`6b10431889281fb883f6ba1354e14d7097de9c65`
- 性质：本 Checklist 覆盖正式执行前六项关键操作的**前置批准、所需证据、回滚证据要求与当前状态**。**所有六项当前均「不批准、未实现 / 未启用」**；在 owner 明确批准并满足全部前置项前，不得执行。TRAE 不自行批准、不自行执行。

> **阶段十一更新（依据 owner 裁决）**：14 项 owner 裁决已写入本 Checklist 的前置条件与证据要求，逐项见 `docs/review/HMS-PARALLEL-011/owner-14项裁决记录.md`；合同/审批包更新汇总见 `docs/review/HMS-PARALLEL-011/合同与审批包Checklist更新说明.md`。裁决不授权本阶段创建正式表/正式晋升/在线升级/认证启用/状态机实现；本阶段已完成「同结构演练证据」与 `approval_reference` 工具门禁（见 §1.2 / §1.1）。

---

## 总览

| # | 操作项 | 当前状态 | 前置批准方 | 关键前置项 |
|---|---|---|---|---|
| 1 | `promotion_audits` 正式建表与迁移 | **不批准、未建表**（pending） | DSH→ChatGPT Schema 迁移书面批准（v1） | U-10 备份就绪 + U-12 离线窗口 |
| 2 | 认证启用（外部认证主体/角色权限） | **不批准、未启用**（仅格式校验） | owner + ChatGPT 认证/审批模型批准 | 身份提供方确认 + 角色权限矩阵定义 |
| 3 | 正式写入（单候选单事务晋升） | **不批准、未实现**（非 dry-run 非沙箱 → 退出码 3） | owner 正式写入批准 | #1 建表完成 + #2 认证启用 + U-09 409 规则 + 备份 |
| 4 | temp→formal 实际晋升 | **不批准、未实现**（演练仅沙箱） | owner 晋升执行批准 | #3 正式写入选样预演通过 + 备份 + 回滚预案 |
| 5 | 在线 Schema 升级 | **不开放、未实现**（维持离线） | owner（若评估开放） | 全新在线迁移框架 + 审批 + 回滚能力（当前不选） |
| 6 | 角色状态机 | **不批准、未定义** | owner + ChatGPT（依赖 U-11） | #2 认证/审批模型批准后定义 |

---

## 1. `promotion_audits` 建表（formal 物理建表与迁移）

### 1.1 前置批准（谁 / 什么条件 / 须满足的前置项）

- **批准方**：DSH→ChatGPT 出具 Schema 迁移书面批准，明确批准版本 `v1`、执行窗口、执行人、回滚责任人。
- **条件**：
  - [ ] **Q-U06-2 A**：owner 书面指定本次迁移的停服执行窗口、执行人、回滚责任人（书面记录留存）；未指定前不得执行。
  - [ ] **Q-U12-2 A**：执行命令提供有效 `approval_reference`（指向 owner 书面批准，含批准版本 v1 / 执行窗口 / 回滚责任人）；迁移工具在连接前校验，缺少即拒绝（退出码 + 中文信息，见 `tools/migrate_promotion_audits.py`）。dry-run/只读预览不强制；临时库演练使用明确演练引用标识，不构成正式批准。
  - [ ] 批准包 `docs/review/HMS-PARALLEL-007/执行前批准包-迁移审批合同.md` §5 检查清单**全部勾选**。
  - [ ] 前置 U-10：最近可用备份已确认（见 #1.2 备份证据）。
  - [ ] 前置 U-12：确认本次为离线停服窗口执行，不在线升级。
  - [ ] `promotion_audits_v1.sql` 未被原地修改（与合同 §2.1 逐列一致）；若表结构需变更必须新增 v2 并重新审批。
  - [ ] 执行窗口内无其他 HMS 进程持有数据目录锁（`storage.data_lock`）。

### 1.2 所需证据（合同 / 测试 / 演练 / 备份 / 指纹 / 证据文件）

可复用的现有证据（已就绪）：
- 合同：`docs/review/HMS-PARALLEL-006/promotion_audits-表与迁移合同.md`（v1 表结构）、`docs/review/HMS-PARALLEL-007/执行前批准包-迁移审批合同.md`（审批包 + §5 清单）。
- 迁移资产：`backend/migrations/promotion_audits_v1.sql`（pending 标注，27 列 + 3 索引 + UNIQUE，已与合同/`EXPECTED_COLUMNS` 核对一致，见《文档级交叉核对》§2.2）。
- 测试：`tests/test_promotion_audits_migration.py`（建表/幂等/失败回滚/源库与正式库未触碰/受保护路径拒绝/清理 6 项）、`tests/test_migration_safety_boundaries.py`（3 项）、`tests/test_schema9_temp_migration.py`、`tests/test_safety.py::test_migration_versions_and_idempotence`。
- 演练证据（临时库，阶段十重跑）：`[migration-drill] status=restored post_tables_added=['promotion_audit_migrations','promotion_audits'] restored_tables_match=True data_fp_match=True`（`phase7_acceptance_evidence.log`，SHA256 `2231D55B...`）。

**待补证据**（执行前必须新增，当前不足）：
- [x] **Q-U06-1 C→A 已补齐**：与正式库同版本结构的临时库端到端迁移演练证据（临时库为正式库只读副本，user_version 8 / 28 表 / schema_signature 与正式库一致；演练备份→应用 v1→校验→恢复→校验一致性通过，正式库全程只读不变）。证据见 `docs/review/HMS-PARALLEL-011/同结构迁移演练报告.md`（运行目录 `C:\Users\XHmu\orca\runtime\hms-trae-schema9\`，`phase11_same_structure_drill_evidence.json` SHA256 `9FE83119…`）。**正式库 v1 迁移仍待 owner 单独书面批准**（Q-U06-2/Q-U12-2）。
- [ ] **Q-U10-1 C**：执行前 24h 内存在一份 `integrity_check=ok` 的自动备份（`hms-auto-*.db`）；并额外手动触发一份**专属备份**，记录文件名、SHA256、离线存放位置、恢复演练结果（恢复后结构/数据指纹与备份前一致）。
- [ ] Schema 迁移书面批准记录（DSH→ChatGPT，含版本 v1）。

### 1.3 回滚证据要求

- [ ] 迁移以单事务执行；任一步失败 → `ROLLBACK`，正式库回到迁移前状态（演练已验证失败注入后无半成品）。
- [ ] 迁移前备份已离线存放；ROLLBACK 失败时可用备份恢复（演练已验证 `storage.copy_database` 备份→目标恢复后结构与数据指纹一致）。
- [ ] 迁移后正式库既有表数据逐字节不变（行数、关键数据指纹与迁移前一致）——演练已验证 `data_fp_match=True`。
- [ ] 回滚后记录「未应用」到审计材料，不残留 `promotion_audit_migrations` 版本行。

### 1.4 当前状态（未满足 / 待批准项）

- **不批准、未建表**：正式库 28 表，无 `promotion_audits` / `promotion_audit_migrations`（阶段十一只读复核确认，指纹不变）。
- **同结构演练证据已补齐**（Q-U06-1 C→A，见 §1.2 与 `docs/review/HMS-PARALLEL-011/同结构迁移演练报告.md`）；**正式库 v1 迁移仍待 owner 单独书面批准**。
- 待批准：Schema 迁移 v1 书面批准 + owner 书面指定执行窗口/执行人/回滚责任人（Q-U06-2 A）+ 工具 `approval_reference`（Q-U12-2 A）。
- 待补：执行前备份证据（Q-U10-1 C：24h 自动备份 + 手动专属备份）+ 正式批准记录。

---

## 2. 认证启用（外部认证主体 / 角色权限验证）

### 2.1 前置批准（谁 / 什么条件 / 须满足的前置项）

- **批准方**：owner 确认身份提供方 + ChatGPT 批准认证/审批模型（角色权限矩阵、审批状态校验规则）。
- **条件**：
  - [ ] 身份提供方已确认（见 Q-U11-1：飞书 / 内部 / 抽象接口）。
  - [ ] 角色→权限矩阵已定义（哪些 role 可批准/执行晋升）（见 Q-U11-2）。
  - [ ] `approval_reference` 审批状态校验规则已定义（审批单须为「已批准」等）。
  - [ ] 认证启用范围已确认（见 Q-U11-3：仅写入侧 / 含预览）。
  - [ ] `principal_id` 真伪、`role` 权限、`auth_source` 对接、`approval_reference` 状态验证的实现与测试已就绪并经全量回归。

### 2.2 所需证据

可复用的现有证据（仅覆盖格式校验，非真实认证）：
- 合同：`docs/review/HMS-PARALLEL-008/认证字段合同-阶段八.md`（字段语义、格式校验、门禁退出码 8）。
- 实现：`tools/promote_staging_to_formal.py` `_validate_auth_fields`（L137–159，仅格式）、`run_simulation` 门禁（L605–610，退出码 8）。
- 测试：`test_auth_missing_rejected_before_connect`、`test_auth_format_invalid_rejected`、`test_operator_optional_passes_auth_gate`。
- 证据：`[gates] auth_missing_exit=8`（`phase7_acceptance_evidence.log`）。

**待补证据**（启用前必须新增，当前不足）：
- [ ] 外部认证系统对接实现 + 测试（`principal_id` 真伪校验 mock 与真实联调）。
- [ ] 角色权限矩阵实现 + 测试（越权拒绝）。
- [ ] `approval_reference` 审批状态查询 + 测试。
- [ ] 认证/审批模型批准记录（ChatGPT）。
- [ ] 全量回归通过（含新增认证测试）。

### 2.3 回滚证据要求

- [ ] 认证启用为配置/代码开关，可回退至「仅格式校验」模式（dry-run 不受影响）。
- [ ] 回退后模拟器门禁回到「缺字段退出码 8」基线行为，不残留真实认证调用。
- [ ] 回滚证据：回退前后全量回归通过 + 门禁退出码 3/5/8 不变。

### 2.4 当前状态（未满足 / 待批准项）

- **不批准、未启用**：`_validate_auth_fields` 仅字符串存在 + ISO 时间校验，无外部认证调用；HTTP 预览路由无认证字段引用（grep 无 `principal_id`/`auth_source`）。
- **裁决已明确方向**（Q-U11-1 C / Q-U11-2 A / Q-U11-3 A）：先定义抽象认证接口与适配器（不绑定提供方，合同已立，见 `合同与审批包Checklist更新说明.md` §3），角色→权限矩阵与 `approval_reference` 审批状态校验由 ChatGPT 定义，真实认证仅写入侧、dry-run/预览不校验外部凭据。
- 待批准：owner 指定身份提供方并批准 `auth_source` + ChatGPT 输出角色权限矩阵与审批校验合同。
- 待补：适配器实现 + 角色权限测试 + 审批状态测试 + 启用批准记录。

---

## 3. 正式写入（单候选单事务晋升写入）

### 3.1 前置批准（谁 / 什么条件 / 须满足的前置项）

- **批准方**：owner 正式写入批准（在 #1 建表 + #2 认证启用 + 备份就绪后）。
- **条件**：
  - [ ] #1 `promotion_audits` 已在正式库建表（审计写入与晋升写入同事务的物理前提）。
  - [ ] #2 认证已启用（写入须绑定外部认证主体与角色权限）。
  - [ ] U-09 规则生效：409 不得强制覆盖，须 bump `source_revision` 重新预演（已锁定，无 force/overwrite 路径）。
  - [ ] U-01 状态确认：若候选含 aliases/sources/provenance/relations 四类结构，须先完成 U-01 规范批准（否则 blocked，无法晋升）。
  - [ ] 单候选单事务、幂等/去重、失败回滚、审计落库的实现已从沙箱扩展至 formal 目标并经测试（当前仅沙箱实现）。
  - [ ] 最近可用备份就绪（U-10）。
  - [ ] 无绕过门禁对正式库写入的路径（grep 确认 + 测试锁定）。

### 3.2 所需证据

可复用的现有证据（仅沙箱验证，非 formal）：
- 合同：`docs/review/HMS-PARALLEL-007/受保护执行模拟器-合同.md`（单候选单事务、幂等、409、ROLLBACK、认证门禁、快照）。
- 实现：`tools/promote_staging_to_formal.py` `run_simulation`（L590–693，仅 `--sandbox-db`；非 dry-run 非沙箱 → 退出码 3）。
- 测试：`tests/test_promotion_simulator.py`（事务/幂等/409/ROLLBACK/门禁/快照全量）、`test_promotion_gate_e2e.py`、`test_phase9_decision_consistency.py::test_u09_no_force_overwrite_cli_flags`。
- 证据：`[simulator] result=applied rows_written=2 audit_rows=1 staging_unchanged=True` + `[simulator-repeat] result=no_op` + `[gates] formal_write_rejected_exit=3`（`phase7_sandbox_simulation.json` SHA256 `32208F07...` / `phase7_acceptance_evidence.log`）。

**待补证据**（执行前必须新增，当前不足）：
- [ ] formal 目标写入路径的实现与测试（当前 `run_simulation` 仅沙箱；formal 写入路径被退出码 3 拒绝）。
- [ ] 单候选单事务在 formal 库的端到端验证（含晋升写入 + 审计写入同 commit/rollback）。
- [ ] 409 冲突在 formal 库的回滚验证（不强制覆盖）。
- [ ] 失败注入 → ROLLBACK → 正式库无半成品的验证（当前仅沙箱）。
- [ ] 正式写入批准记录（owner）。
- [ ] 备份保留引用现有策略的确认（U-10）。

### 3.3 回滚证据要求

- [ ] 晋升写入 + 审计写入同事务：失败 → ROLLBACK，两者皆不残留（沙箱已验证 `_inject_failure` 后无半成品）。
- [ ] 409 冲突 → ROLLBACK，不写入、不强制覆盖（须 bump source_revision 重新预演）。
- [ ] 回滚后正式库数据逐字节不变（行数、关键数据指纹与执行前一致）。
- [ ] 回滚兜底：执行前备份可恢复至执行前状态（`storage.copy_database` 恢复）。
- [ ] 审计行记录 `result='rolled_back'`（若写入侧实现该状态）。

### 3.4 当前状态（未满足 / 待批准项）

- **不批准、未实现**：非 dry-run 且无 `--sandbox-db` → 退出码 3 拒绝（`main()` L725–727）；仓库无 formal 写入路径。
- 待批准：owner 正式写入批准（前置 #1/#2）。
- 待补：formal 写入实现 + 测试 + 端到端验证 + 批准记录。

---

## 4. temp→formal 实际晋升（选样 / 预演 / 批准 / 执行 / 回滚）

### 4.1 前置批准（谁 / 什么条件 / 须满足的前置项）

- **批准方**：owner 晋升执行批准（在 #3 正式写入就绪后，按选样批次执行）。
- **条件**：
  - [ ] #3 正式写入路径已批准并验证通过。
  - [ ] 选样方案已批准（选哪些候选、顺序、单批数量）。
  - [ ] 每批候选 dry-run 预演通过（`decision=ready`，无 blockers）。
  - [ ] 备份就绪；回滚预案已指定执行人。
  - [ ] 执行窗口无其他进程持有数据目录锁。

### 4.2 所需证据

可复用的现有证据（仅 dry-run + 沙箱，非真实 temp→formal）：
- dry-run 预演证据：`[dry-run] exit=0 decision=ready write_path_available=False`（`phase7_dry_run_report.json`，SHA256 `9BD518E2...`）。
- 沙箱模拟证据：`applied` / `no_op`（`phase7_sandbox_simulation.json`）。

**待补证据**（执行前必须新增，当前不足）：
- [ ] 选样清单（owner 批准）。
- [ ] 每批候选 dry-run 预演报告（`decision=ready` 无 blockers）。
- [ ] 真实 temp→formal 晋升的执行证据（当前不存在，仅沙箱）。
- [ ] 晋升执行批准记录（owner）。
- [ ] 执行前后正式库指纹对比（size/mtime/SHA256 变化符合预期写入，无异常漂移）。

### 4.3 回滚证据要求

- [ ] 每批独立事务，单批失败不影响其他候选。
- [ ] 失败回滚至批前状态（备份兜底）。
- [ ] 回滚后审计行记录 `rolled_back`，正式库数据恢复。
- [ ] 回滚证据：回滚前后正式库指纹对比 + `integrity_check=ok`。

### 4.4 当前状态（未满足 / 待批准项）

- **不批准、未实现**：仅沙箱模拟；真实 temp→formal 路径被门禁拒绝（受保护路径退出码 5 + 正式写入退出码 3）。
- 待批准：owner 晋升执行批准（前置 #3）。
- 待补：选样 + 预演 + 真实执行证据 + 批准记录。

---

## 5. 在线 Schema 升级

### 5.1 前置批准（谁 / 什么条件 / 须满足的前置项）

- **当前裁决**：不开放，继续离线工具 + 人工批准（U-12）。
- **若 owner 评估开放**（当前不选）：
  - [ ] 全新在线迁移框架实现 + 审批 + 回滚能力。
  - [ ] ChatGPT 批准在线升级架构与风险评估。
  - [ ] 不停服迁移的并发/锁/一致性方案。

### 5.2 所需证据

可复用的现有证据（证明离线能力存在、在线能力不存在）：
- 合同：`docs/review/HMS-PARALLEL-007/执行前批准包-迁移审批合同.md`（离线窗口要求）。
- 工具：`tools/migrate_schema9_temp.py`（拒绝正式目录目标 L35–41、拒绝覆盖 L49–50）、`tools/migrate_promotion_audits.py`（仅临时库）。
- 测试：`tests/test_migration_safety_boundaries.py`（3 项）、`test_schema9_temp_migration.py`。
- grep 核对：后端无 online/in-place 正式 schema 迁移代码路径。

**待补证据**（若选开放，当前全部不足；若维持不开放则无需）：
- [ ] 在线迁移框架实现 + 测试。
- [ ] 在线升级批准记录（ChatGPT）。

### 5.3 回滚证据要求

- [ ] 若开放：在线迁移失败 → 自动 ROLLBACK 或回退至迁移前 schema + 数据一致。
- [ ] 当前（不开放）：回滚由离线备份恢复兜底。

### 5.4 当前状态（未满足 / 待批准项）

- **不开放、未实现**：维持裁决（**Q-U12-1 A 已裁决**），所有 schema 变更走离线窗口。
- owner 已裁决维持不开放（A），无需再决策；若未来评估开放（B）：待补全新框架 + 批准 + 风险评估（超出当前阶段范围）。
- **Q-U12-2 A**：离线执行每次须 owner 书面批准，工具记录并校验 `approval_reference`，缺少即拒绝（本阶段已实现工具门禁，不开放正式写入）。

---

## 6. 角色状态机（依赖 U-11 / U-13 决策）

### 6.1 前置批准（谁 / 什么条件 / 须满足的前置项）

- **批准方**：ChatGPT（依赖 #2 认证/审批模型批准后定义）。
- **条件**：
  - [ ] #2 认证/审批模型已批准（U-11）。
  - [x] **Q-U13-1 A 已裁决**：未来状态机初始只覆盖 `canon_status`，其他状态字段不自动纳入（范围已定，实现待 U-11 后）。
  - [x] **Q-U13-2 A 已裁决**：只做合法流转校验，非法流转返回 blocked，不自动推进业务状态（原则已定，实现待 U-11 后）。
  - [ ] 状态枚举全集与合法流转矩阵已定义（**待 U-11 角色矩阵批准后由 ChatGPT 另行发布**，TRAE 不自行设计）。

### 6.2 所需证据

可复用的现有证据（仅间接覆盖值集，非流转）：
- 实现：`tools/promote_staging_to_formal.py` `_write_promotion`（L211–251）将 `canon_status`/`status` 按 `enum(STATUS)`/`str` 普通字段写入，无流转校验。
- 测试：`tests/test_promotion_normalization.py`（`enum(STATUS)` 值集规范化，间接覆盖）。
- grep 核对：后端无 `state_machine`/`allowed_transitions`/`status_transition` 实现。

**待补证据**（定义后必须新增，当前全部不足）：
- [ ] 状态机合同文档（字段 + 枚举 + 合法流转 + 触发条件 + 非法流转拒绝行为）。
- [ ] 注册表 `transition` 约束声明（若采用注册表声明）。
- [ ] 流转校验实现 + 测试（合法通过 / 非法 blocked）。
- [ ] 状态机批准记录（ChatGPT，依赖 U-11）。
- [ ] 全量回归通过。

### 6.3 回滚证据要求

- [ ] 状态机为门禁层校验：非法流转 → blocked 不写入，回滚天然（无写入）。
- [ ] 若含自动推进：失败 → ROLLBACK，状态不变；回滚证据 = 状态值与执行前一致。
- [ ] 回滚后全量回归通过。

### 6.4 当前状态（未满足 / 待批准项）

- **不批准、未定义**：后端无状态机实现；状态值作普通字段写入。
- **范围与原则已裁决**（Q-U13-1 A / Q-U13-2 A）：仅覆盖 `canon_status`、仅校验不自动推进；具体状态值与流转图待 U-11 角色矩阵批准后由 ChatGPT 另行发布。
- 待补：状态机合同 + 实现 + 测试 + 批准记录（均待 U-11 后）。

---

## 附：全局数据安全红线（所有六项执行前必须满足，持续不变）

- [ ] 正式库 `D:\Documents\HMS-Creative-Engine\data\hms.db` 在批准前全程只读；size/mtime/SHA256 不变（阶段十基线：303104 / 2026-12-26T22:18:08.200706 / `A68970C4...` / 28 表）。
- [ ] 锁定 Schema 9 / `staging_schema.sql` / `schema.sql` / `schema_extension.sql` / `seed_contract.sql` / CHECK / 业务规则 / 实体分类不变。
- [ ] 不强推、不合并 main、不打标签/发布；不执行正式数据导入。
- [ ] 不改 Codex 工作区与 main worktree `HMS-Creative-Engine-0.6.0`。
- [ ] 无绕过门禁对正式库写入的路径（grep + 测试锁定）。
