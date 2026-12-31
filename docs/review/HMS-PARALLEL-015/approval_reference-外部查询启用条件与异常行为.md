# approval_reference 外部查询启用条件与异常行为（草案）— HMS-PARALLEL-015（阶段十五）

- 责任 Bot：HMS开发助理-DSH · 工作智能体：应用工程师 TRAE（Codex 继续暂停，本轮 TRAE 唯一主动开发智能体）
- 任务编号：HMS-PARALLEL-015（阶段十五：认证与审批联动决策包；只做合同和沙箱验证，不启动正式写入）
- 分支：`dev/trae-review-workbench`；阶段起点 HEAD：`7c49f66f9e09bed338499746568c93a3ffca1db2`（阶段十四交付，已推送）
- 状态：**草案 / 未生效**。本文档定义 `approval_reference` 外部查询的启用条件与异常行为（timeout / rejected / revoked / unreachable 等）。**当前不启用**；dry-run / 只读预览不查询外部系统；现有本地状态校验 / 合同常量保持。待 owner / ChatGPT 确认后才进入下一步。

> 承接与透明关系：
> - 阶段十二《角色权限矩阵与审批校验合同》（`docs/review/HMS-PARALLEL-012/角色权限矩阵与审批校验合同.md`）§2 已声明 `approval_reference` 状态值集（`pending` / `approved` / `rejected` / `revoked`）与校验时机；写入执行前审批单状态校验「本阶段未实现（外部查询未启用）」。
> - 阶段十三决定五（`docs/review/HMS-PARALLEL-013/阶段十三决定记录与合同更新说明.md` §5）确认：当前不启用外部查询；只有在具体认证提供方、角色矩阵和审批系统接口获批并完成隔离测试后，写入侧才可查询；dry-run / 只读预览不查询外部系统。
> - 阶段十四口径：认证门禁失败（退出码 8）不产生候选决策码，语义为「不写入、须修复认证」，与 `blocked` 家族一致。
> - 本文档在上述基础上：(1) 明确外部查询启用条件清单；(2) 定义异常行为（timeout / rejected / revoked / unreachable 等）、错误码与决策归类（草案）；(3) 重申当前不启用与本地校验保持。不覆盖既有合同。

---

## 1. 范围与不做

### 1.1 本阶段做什么

1. 列出 `approval_reference` 外部查询的启用条件（具体认证提供方获批、角色矩阵获批、审批系统接口获批 + 隔离测试通过后才能写入侧查询）。
2. 定义异常行为：超时（timeout）、拒绝（rejected）、撤销（revoked）、不可达（unreachable）、解析失败等的错误码与决策归类（草案，待 owner 确认）。
3. 明确当前不启用：dry-run / 只读预览不查询外部系统；现有本地状态校验 / 合同常量保持不变。

### 1.2 本阶段不做（保持未授权 / 未启用）

- 不启用 `approval_reference` 外部查询（阶段十三决定五）。
- 不在 dry-run / 只读预览 / 沙箱预演路径查询外部审批系统。
- 不改变 `APPROVAL_REFERENCE_STATUSES` 合同常量值（`pending` / `approved` / `rejected` / `revoked`）。
- 不改变 `approval_reference` 存在性门禁（退出码 7，`migrate_promotion_audits.py`；模拟器入口退出码 8 字段存在性）。
- 不解析 `approval_reference` 至其外部状态（本阶段仅校验本地传入的状态 token 取值）。
- 不建正式 `promotion_audits` 表、不执行正式迁移 / 写入 / 晋升（正式库只读）。

---

## 2. 当前状态（本阶段，不启用）

| 项 | 状态 |
|---|---|
| `approval_reference` 外部查询 | **不启用** |
| dry-run / 只读预览是否查询外部 | **否**（仅本地格式 / 存在性校验） |
| 沙箱预演（`--sandbox-db`）是否查询外部 | **否** |
| `APPROVAL_REFERENCE_STATUSES` 常量 | 保持 `("pending", "approved", "rejected", "revoked")`（不变） |
| `approval_reference_status_error` 行为 | 仅校验本地传入的状态 token 取值，不解析 `approval_reference` 本身（不变） |
| 存在性门禁 | 退出码 7（`migrate_promotion_audits.py`）/ 退出码 8（模拟器入口字段存在性），不变 |
| 演练引用 `drill:<标识>` | 可绕过存在性门禁（演练用途），不触发外部查询，不变 |

> `promotion_auth.approval_reference_status_error` 当前仅对**本地传入的状态 token** 做值集校验（用于文档 / 测试 / 报告），**不**对 `approval_reference` 字符串本身做外部解析。本阶段不变。

---

## 3. 外部查询启用条件（写入执行侧启用前必须全部满足）

> 以下为在写入执行侧（`dry_run=0`）启用 `approval_reference` 外部查询前的前置条件清单。**本阶段全部不满足 / 不执行**，仅记录为合同前置。每一项须经 owner / ChatGPT 确认并完成隔离测试后，方可启用。

### 3.1 认证提供方获批

- [ ] 权威认证提供方已由 owner 选定并书面批准（见 `auth-provider-绑定方案与待owner选择项.md` 选择项 A）。
- [ ] `principal_id` 权威格式与命名空间已定稿（选择项 B），`resolve_principal` 复核流程已实现并通过隔离测试。
- [ ] 未认证主体不得触发外部查询（避免未授权主体消耗审批系统接口）。

### 3.2 角色矩阵获批并启用

- [ ] 角色启用前置条件已满足（见 `角色启用前置条件与职责分离复核.md` §3）：`ROLES` 枚举已声明、权限强制校验已在隔离测试通过。
- [ ] `canon_status` 流转与 role / `approval_reference` 联动矩阵已定稿（见 `canon_status-证据与审批联动矩阵.md` §4，当前草案待确认）。
- [ ] 操作人 role 具备被请求操作的权限（矩阵判定通过）后，才发起外部查询。

### 3.3 审批系统接口获批

- [ ] 具体审批系统（如飞书审批 / 内部审批系统 / 三方审批）的接口已由 owner 选定并书面批准。
- [ ] 接口契约已定稿：请求（`approval_reference`、操作人 `principal_id`、操作类型 / 版本 / 窗口）、响应（审批状态、批准人、批准时间、批准窗口 / 版本、回滚责任人）、错误码、限流 / 配额。
- [ ] 接口访问凭据的安全存储方案已定稿（不缓存明文凭据、不写入审计；凭据管理由上层密钥系统负责）。
- [ ] 接口的网络可达性与隔离（仅写入执行侧所在环境可访问；dry-run / 沙箱环境不可访问）已确认。

### 3.4 隔离测试通过

- [ ] 外部查询在独立临时沙箱库上完成端到端隔离测试：
  - approved → 允许执行（通过其余校验后写入）。
  - pending / rejected / revoked → 拒绝执行（不写入）。
  - timeout / unreachable / 解析失败 → 按 §4 异常行为拒绝（不写入）。
  - 批准窗口 / 版本不匹配 → 拒绝（不写入）。
  - 批准人 / 回滚责任人不匹配（若联动矩阵要求）→ 拒绝（不写入）。
- [ ] 隔离测试确认：dry-run / 只读预览 / 沙箱预演路径**绝不**发起外部查询（通过断言 / 网络隔离验证）。
- [ ] 隔离测试通过前，不得在写入执行侧启用。

### 3.5 审计落盘

- [ ] 外部查询的请求 / 响应（脱敏后：不含凭据）、判定结果、时间戳须落审计（正式 `promotion_audits` 表已建）。
- [ ] 审计落盘失败时，写入侧必须拒绝执行（不得「无审计写入」）。

---

## 4. 异常行为与决策归类（草案，待 ChatGPT / owner 确认）

> ⚠️ **本节为 TRAE 起草的草案，不视为生效、不强制执行。** 外部查询未启用前，以下行为均不发生。权威行为由 ChatGPT 定义并经 owner 确认后发布。
>
> **阶段十六已裁决（Q14）**：ChatGPT 已确认采用 fail-closed——`pending` → `needs_more_evidence`；`rejected` / `revoked`、timeout、unreachable、解析失败、窗口 / 版本不匹配、身份不匹配 → `blocked`；不缓存、单次查询、超时即拒绝，不默认放行。行为已定稿作为合同目标（锁定为 contract-only 常量 `EXTERNAL_QUERY_CLASSIFICATION` / `EXTERNAL_QUERY_CACHING_DECISION` / `EXTERNAL_QUERY_MODE_DECISION` / `EXTERNAL_QUERY_TIMEOUT_POLICY`），但**外部查询当前未启用**（Q13 选 A），这些异常场景不发生；不新增 blocker code、不改 `BLOCKER_TO_DECISION` 映射、不改退出码 3 / 5 / 7 / 8。原文草案表保留供追溯。

### 4.1 异常场景与草案归类

| 场景 | 含义 | 草案决策归类 | 草案行为 | 重试方式（草案） |
|---|---|---|---|---|
| `approved` | 审批单已批准，且在批准窗口 / 版本内 | 通过（继续其余校验） | 允许写入（通过其余校验后） | — |
| `pending` | 审批中 | **`needs_more_evidence`**（草案） | 不写入，可等待批准后重试 | 待审批完成后重新预演 |
| `rejected` | 已拒绝 | **`blocked`**（草案） | 不写入，须重新申请批准 | 重新申请批准后重演 |
| `revoked` | 已撤销 | **`blocked`**（草案） | 不写入，须重新申请批准 | 重新申请批准后重演 |
| `timeout` | 审批系统响应超时 | **`blocked`**（草案，待确认是否 `needs_more_evidence`） | 不写入，不猜测状态 | 稍后重试；持续超时交 owner 裁决 |
| `unreachable` | 审批系统不可达（网络 / 服务不可用） | **`blocked`**（草案，待确认是否 `needs_more_evidence`） | 不写入，不猜测状态；**不得默认放行** | 恢复后重试；持续不可达交 owner 裁决 |
| 解析失败 | `approval_reference` 不存在 / 格式无法解析 / 响应无法解析 | **`blocked`**（草案） | 不写入 | 修复 `approval_reference` 后重演 |
| 批准窗口 / 版本不匹配 | 批准存在但窗口已过 / 版本不符 | **`blocked`**（草案） | 不写入 | 重新申请匹配窗口 / 版本的批准 |
| 批准人 / 回滚责任人不匹配 | 批准存在但与执行人 / 窗口要求不符 | **`blocked`**（草案，待确认是否 `needs_more_evidence`） | 不写入 | 修正 / 重新申请后重演 |

### 4.2 核心不变量（草案，建议锁定）

1. **外部查询异常绝不默认放行**：timeout / unreachable / 解析失败时，**不得**假设为 approved 而放行写入；必须拒绝（fail-closed）。
2. **不写入**：任何非 approved 状态 / 异常情形下，零晋升写入、零审计行（`result=not_applied`，`status_unchanged=true`）。
3. **dry-run / 只读预览 / 沙箱预演不查询外部**：外部查询仅在写入执行侧（`dry_run=0` 且前置条件满足）发生。
4. **不缓存审批状态**（草案）：每次写入执行前实时查询；不缓存 approved 状态以避免过期批准被复用（是否允许短时间缓存待确认）。
5. **审计留痕**：外部查询的判定结果（含拒绝原因）须落审计。

### 4.3 错误码（草案，待确认）

外部查询失败在写入执行侧的退出 / 决策表达（草案，不改变既有 3/5/7/8 退出码语义）：

| 情形 | 草案表达 | 说明 |
|---|---|---|
| `approval_reference` 缺失 | 退出码 7 / 8（既有，不变） | 门禁层拦截，不进入外部查询 |
| 外部查询返回非 approved | 候选 decision `blocked` 或 `needs_more_evidence`（§4.1 草案） | 不产生新退出码；在候选决策层表达 |
| 外部查询 timeout / unreachable | 候选 decision `blocked`（草案）+ blocker code 如 `approval_reference_unreachable` / `approval_reference_timeout` | 新增 blocker code（草案），不改变退出码 |
| 外部查询解析失败 | 候选 decision `blocked` + blocker code 如 `approval_reference_unresolvable` | 新增 blocker code（草案） |

> 既有退出码 3/5/7/8 语义不变；新增表达落在候选 blocker code / decision code 层（草案），待确认后再落到 `promotion_decisions.py` 的 `BLOCKER_TO_DECISION` 映射（本阶段不改）。

### 4.4 待确认问题（交 DSH→ChatGPT→owner，不自行决定）

1. §4.1 中 timeout / unreachable 归 `blocked` 还是 `needs_more_evidence`（草案：`blocked`，fail-closed；但 `needs_more_evidence` 允许稍后重试，语义亦可；待确认）。
2. §4.1 中 `pending` 归 `needs_more_evidence` 是否合适（可等待批准后重试），还是应 `blocked`。
3. §4.2 不变量 4：是否允许短时间缓存审批状态（如 5 分钟），还是每次实时查询。
4. §4.3 新增 blocker code 的命名与是否纳入 `BLOCKER_TO_DECISION` 映射。
5. 审批状态值集是否扩充 `expired` / `cancelled`（阶段十二未决项 2，延续至本阶段）。
6. 外部查询的超时阈值、重试次数、限流策略（草案：单次查询、超时后 fail-closed，不内置重试；待确认）。
7. 外部查询是否需要与 `principal_id` 关联校验（批准人是否必须等于 / 授权执行人，见 auth-provider 文档选择项 C）。

---

## 5. 与既有门禁 / 合同的关系（不变）

- `approval_reference` 存在性门禁（退出码 7，`migrate_promotion_audits.py`）不变。
- 模拟器入口 `approval_reference` 字段存在性校验（退出码 8）不变。
- `APPROVAL_REFERENCE_STATUSES` 合同常量不变（`pending` / `approved` / `rejected` / `revoked`）。
- `approval_reference_status_error` 仅校验本地传入状态 token 取值（不变）。
- 受保护路径安全拒绝（退出码 5）优先级最高，先于 `approval_reference` 校验（不变）。
- `AUTH_SOURCE` 枚举 / `principal_id` 格式校验（退出码 8）不变。
- `ROLES` / `ROLE_PERMISSION_MATRIX` 不强制校验（不变）。
- `canon_status` 流转图与 `needs_more_evidence` / `blocked` 口径不变。

---

## 6. 不启用声明（本阶段）

- `approval_reference` 外部查询**不启用**（阶段十三决定五）。
- dry-run / 只读预览 / 沙箱预演**不查询外部系统**。
- 现有本地状态校验 / 合同常量**保持不变**。
- 启用条件（§3）全部未满足 / 未执行。
- 异常行为（§4）为草案，未生效、不执行。
- 不建正式 `promotion_audits` 表、不执行正式迁移 / 写入 / 晋升。

---

## 7. 未决问题（汇总交 DSH→ChatGPT→owner，不自行决定）

> **阶段十六已裁决**：第 1 项（Q13 选 A）——外部查询当前不启用，满足提供方、角色矩阵、审批系统接口、隔离测试和审计落盘全部前置后，才可由 owner 决定启用；第 2 项（Q14 + Q12 选 A）——异常行为 / fail-closed 归类 / 不缓存 / 单次查询 / 超时即拒绝 / 状态值集不扩充均已定稿（见 §4 顶部与 `docs/review/HMS-PARALLEL-016/阶段十五 15 项决策落地记录与合同更新说明.md` §1）。第 3 项（审批系统接口选型）与第 4 项（启用后实现）仍待 owner 指定审批系统并确认启用后推进，当前不实现。原文保留供追溯。

1. 外部查询启用时机：§3 全部前置条件满足后，由 owner 确认是否启用。
2. §4.4 第 1–7 项异常行为 / 错误码 / 缓存 / 超时策略定稿。
3. 审批系统接口选型与契约定稿（待 owner 指定审批系统）。
4. 确认后：新增 blocker code 落入 `BLOCKER_TO_DECISION` 映射、写入执行侧外部查询装配、隔离测试、验收测试的实现（均须前置条件满足后）。
