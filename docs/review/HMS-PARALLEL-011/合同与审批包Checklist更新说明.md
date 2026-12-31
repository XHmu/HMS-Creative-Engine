# 合同 / 审批包 / Checklist 更新说明（阶段十一）— HMS-PARALLEL-011

- 责任 Bot：HMS开发助理-DSH · 工作智能体：应用工程师 TRAE
- 任务编号：HMS-PARALLEL-011
- 依据：owner 对 14 个最小决策问题的书面裁决，见 `docs/review/HMS-PARALLEL-011/owner-14项裁决记录.md`（单一事实来源）。
- 生效版本：阶段十一（基线提交 `2d39092` 之后）。所有相关旧文档已在文首或相关段落注明「阶段十一依据 owner 裁决更新」，并指向本说明与裁决记录；**不原地修改已冻结的 v1 表结构语义**，不改锁定 Schema 9 / CHECK / 业务规则。

> 本说明是裁决入合同/审批包/Checklist 的**更新版说明**：列出每项裁决写入到哪份文档的哪个段落、新增/修订的前置条件与证据文本。旧文档仅做透明标注，完整的新增条件以本说明为准。

---

## 1. 更新总览

| 裁决 | 写入文档 | 段落/位置 | 性质 |
|---|---|---|---|
| Q-U01-1/2/3 | `docs/review/HMS-PARALLEL-010/正式执行前Checklist.md` §U-01 相关 + 本说明 | 确认存储形态 A、规范流程 B→A、历史候选 blocked A | 仅记录（现状已满足，不实现） |
| Q-U06-1 | `docs/review/HMS-PARALLEL-010/正式执行前Checklist.md` §1.2 | 同结构演练证据待补 → **已补齐**（见 `同结构迁移演练报告.md`），正式迁移仍待 owner 单独批准 | 证据状态更新 |
| Q-U06-2 | `docs/review/HMS-PARALLEL-007/执行前批准包-迁移审批合同.md` §5 + Checklist §1.1 | 新增前置：owner 书面指定执行窗口 + 执行人 + 回滚责任人 | 新增前置条件 |
| Q-U10-1 | Checklist §1.2 / §U-10 | 备份证据拆分为 24h 自动备份 + 手动专属备份（文件名/SHA256/离线位置/恢复演练） | 新增证据要求 |
| Q-U10-2 | `docs/review/HMS-PARALLEL-007/执行前批准包-迁移审批合同.md` + Checklist | 确认不引入 pruning（现状已满足） | 仅记录 |
| Q-U11-1 | `docs/review/HMS-PARALLEL-008/认证字段合同-阶段八.md` 追加段 + 本说明 §3 | 抽象认证接口与适配器合同（不绑定提供方，不启用真实认证） | 新增合同段（接口设计，不实现） |
| Q-U11-2 | 认证合同 + Checklist §2 | 角色→权限矩阵与 approval_reference 状态校验由 ChatGPT 定义，TRAE 后续实现 | 仅记录前置 |
| Q-U11-3 | 认证合同边界段 + Checklist §2 | 真实认证仅写入侧；dry-run/只读预览不校验外部凭据 | 合同边界明确 |
| Q-U12-1 | `docs/review/HMS-PARALLEL-007/执行前批准包-迁移审批合同.md` + Checklist §5 | 确认在线升级不开放（现状已满足） | 仅记录 |
| Q-U12-2 | `tools/migrate_promotion_audits.py` + 测试 + `docs/review/HMS-PARALLEL-006/promotion_audits-表与迁移合同.md` 追加段 + Checklist §1.1/§5 | 工具记录并校验 approval_reference，缺则拒绝（退出码 + 中文信息）；演练引用语义合同明确；不开放正式写入 | **本阶段实现工具门禁 + 测试** |
| Q-U13-1/2 | Checklist §6 + 本说明 §4 | 状态机范围仅 canon_status、仅校验不自动推进；未来在 U-11 后发布 | 仅记录（不实现） |

---

## 2. Q-U06 / U-10 / U-12：迁移审批合同与 Checklist 新增前置与证据

### 2.1 批准包 §5 检查清单新增项（`执行前批准包-迁移审批合同.md`，透明追加，不删改原红线）

在原 §5 检查清单基础上，阶段十一新增/明确以下勾选项（正式执行前必须全部满足）：

- [ ] **Q-U06-2 A**：owner 书面指定本次迁移的**停服执行窗口**、**执行人**、**回滚责任人**，并留存书面记录（邮件/审批单/文档均可）；未指定前工具拒绝执行。
- [ ] **Q-U10-1 C**：执行前 24 小时内存在一份 `integrity_check=ok` 的自动备份（`hms-auto-*.db`）；并额外手动触发一份**专属备份**，记录：备份文件名、SHA256、离线存放位置、恢复演练结果（恢复后结构/数据指纹与备份前一致）。
- [ ] **Q-U10-2 A**：确认本次执行**不引入自动 pruning**，旧备份继续人工管理（无需操作，仅确认策略不变）。
- [ ] **Q-U12-2 A**：执行命令提供有效 `approval_reference`（指向 owner 书面批准记录，含批准版本 v1、执行窗口、回滚责任人）；工具在连接前校验，缺少或为空则拒绝执行并输出中文错误（退出码见 §3.2）。
- [ ] **Q-U12-1 A**：确认本次为**离线停服窗口**执行，不在线/in-place 升级。

### 2.2 Checklist §1（promotion_audits 建表）更新

- §1.1 前置批准条件新增：owner 书面指定执行窗口 + 执行人 + 回滚责任人（Q-U06-2 A）；工具须校验 `approval_reference`（Q-U12-2 A）。
- §1.2 所需证据「待补证据」中：
  - 「与正式库同版本结构的临时库端到端迁移演练证据」→ **已补齐**（阶段十一完成，证据见 `同结构迁移演练报告.md`，运行目录 `C:\Users\XHmu\orca\runtime\hms-trae-schema9\`）；但**正式库 v1 迁移仍待 owner 单独批准**（Q-U06-1 C→A 的「再批准」尚未发生）。
  - 新增「执行前备份」拆分为：24h 内自动备份 `integrity_check=ok` + 手动专属备份（文件名/SHA256/离线位置/恢复演练结果）。
- §1.4 当前状态更新：同结构演练证据已补齐；其余待补项（正式批准记录、执行前备份证据）仍待补。

### 2.3 Checklist §5（在线 Schema 升级）更新

- 明确裁决 Q-U12-1 A：维持不开放；§5.4 待批准项标记「已裁决维持 A，无需 owner 再决策」。

---

## 3. Q-U11：抽象认证接口与适配器合同（仅合同/接口设计，不启用真实认证）

依据 Q-U11-1 C / Q-U11-2 A / Q-U11-3 A，在 `docs/review/HMS-PARALLEL-008/认证字段合同-阶段八.md` 透明追加以下合同段（当前**不实现**，仅冻结接口契约，待 owner 指定提供方并批准后由 TRAE 实现）：

### 3.1 抽象认证接口契约

```
AuthProvider（抽象，不绑定提供方）：
  authenticate(principal_id: str, auth_source: str, credentials: Credentials) -> AuthResult
  verify_role(principal_id: str, required_role: str) -> bool          # Q-U11-2：角色矩阵校验
  verify_approval(approval_reference: str) -> ApprovalStatus          # Q-U11-2：审批状态校验

AuthResult = { authenticated: bool, principal_id: str, role: str | None,
               auth_source: str, authenticated_at: str, reason: str | None }
ApprovalStatus ∈ { approved, pending, rejected, not_found }
```

- **适配器注入**：`auth_source` 到具体 `AuthProvider` 实现的映射由配置/注册表注入；当前不内置飞书/内部实现，不绑定枚举值（`auth_source` 取值待 owner 批准提供方时确定）。
- **不启用真实认证**：本阶段 `_validate_auth_fields` 仍为格式校验；抽象接口仅存在于合同，无生产调用路径。
- **启用条件（Q-U11-2 A + owner 批准）**：ChatGPT 输出角色→权限矩阵与 `approval_reference` 状态校验合同 → owner 指定提供方并批准 `auth_source` → TRAE 实现适配器 + 测试 + 全量回归 → 写入侧启用。

### 3.2 认证边界（Q-U11-3 A）

- 真实认证（调用 `AuthProvider.authenticate/verify_role/verify_approval`）**仅作用于实际写入执行侧**（`dry_run=0` 的晋升写入路径）。
- **dry-run / 只读预览不校验外部凭据**：`build_report`（dry-run）与 HTTP 预览路由仅展示认证字段，不调用外部认证；缺字段不阻断预览（与现有合同一致）。
- 当前阶段写入侧也未启用真实认证（正式写入路径仍被退出码 3 拒绝），故边界仅为合同声明，无代码行为变化。

### 3.3 Q-U12-2 approval_reference 工具门禁与退出码（本阶段已实现）

`tools/migrate_promotion_audits.py` 的迁移/演练入口（`migrate` / `backup_and_drill` 的 CLI 包装，以及库调用入口）增加 `approval_reference` 校验：

- **正式迁移/执行语义路径**：必须提供非空 `approval_reference`（指向 owner 书面批准，含批准版本/窗口/回滚责任人）；缺少时**拒绝执行**，输出中文错误，返回退出码 `EXIT_APPROVAL`（定义见工具模块）。
- **临时库演练路径**：允许使用明确的**演练引用标识**（如 `drill:<标识>` 或以 `drill` 前缀标识），演练引用**不构成正式批准**，仅记录演练用途；合同中明确区分演练引用与正式批准引用。
- **dry-run / 只读预览**：不强制 `approval_reference`（与 Q-U11-3 A 一致，只读不校验）。
- **优先级**：受保护路径安全拒绝（`EXIT_SAFETY`）优先于批准引用校验——目标库落在正式/共享数据目录时仍先拒绝，不触正式库。
- 不因此开放任何正式库写入路径；门禁仅作用于迁移/演练调用入口。

---

## 4. Q-U13：角色状态机范围与原则声明（不实现）

依据 Q-U13-1 A / Q-U13-2 A，在 Checklist §6 与本说明记录（**当前不实现**，未来在 U-11 角色矩阵批准后另行发布）：

- **覆盖范围**：未来状态机初始**只覆盖 `canon_status`**，其他状态字段（如 `status`）不自动纳入（Q-U13-1 A）。
- **强制力**：**只做合法流转校验**，非法流转返回 `blocked`，**不自动推进业务状态**（Q-U13-2 A）。
- **发布前置**：具体状态值全集与合法流转图须在 U-11 角色→权限矩阵（Q-U11-2 A）批准后，由 ChatGPT 另行发布状态机合同；TRAE 不自行设计。
- 当前 `canon_status`/`status` 仍按普通规范化字段写入（现状不变，无流转校验）。

---

## 5. 透明更新的旧文档清单（均注明「阶段十一依据 owner 裁决更新」）

| 文档 | 更新内容 |
|---|---|
| `docs/review/HMS-PARALLEL-010/正式执行审批材料汇总.md` | 文首透明说明 + 14 问标题标注裁决 + §7 汇总表「裁决」列 |
| `docs/review/HMS-PARALLEL-010/正式执行前Checklist.md` | 文首透明说明 + §1/§2/§5/§6 按裁决更新前置条件与证据（同结构演练证据在演练完成后勾选） |
| `docs/review/HMS-PARALLEL-007/执行前批准包-迁移审批合同.md` | 文首透明说明 + §5 检查清单追加 Q-U06-2/Q-U10-1/Q-U10-2/Q-U12-1/Q-U12-2 项（原红线不变） |
| `docs/review/HMS-PARALLEL-008/认证字段合同-阶段八.md` | 文首透明说明 + 追加抽象认证接口与适配器合同段（§3.1/3.2，不启用真实认证） |
| `docs/review/HMS-PARALLEL-006/promotion_audits-表与迁移合同.md` | 文首透明说明 + 追加 Q-U12-2 approval_reference 工具门禁说明（不开放正式写入） |
| `docs/review/HMS-PARALLEL-009/未决结构裁决记录.md` | 文首透明说明：U-01/U-06/U-10/U-11/U-12/U-13 的 14 项 owner 决策已在阶段十一裁决（原阶段九裁决不变） |
