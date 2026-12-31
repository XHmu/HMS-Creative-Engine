# auth_source 提供方选择与 principal_id 绑定方案（草案）— HMS-PARALLEL-015（阶段十五）

- 责任 Bot：HMS开发助理-DSH · 工作智能体：应用工程师 TRAE（Codex 继续暂停，本轮 TRAE 唯一主动开发智能体）
- 任务编号：HMS-PARALLEL-015（阶段十五：认证与审批联动决策包；只做合同和沙箱验证，不启动正式写入）
- 分支：`dev/trae-review-workbench`；阶段起点 HEAD：`7c49f66f9e09bed338499746568c93a3ffca1db2`（阶段十四交付，已推送）
- 状态：**草案 / 未生效**。本文档为 TRAE 起草的「认证与审批联动决策包」第一份决策材料，承接阶段十二《身份提供方接口合同》与阶段十三决定一。**不绑定具体提供方、不启用真实认证、不实现外部调用**；dry-run 继续仅格式校验。待 owner / ChatGPT 确认后才进入下一步。

> 承接与透明关系：
> - 阶段十二《身份提供方接口合同》（`docs/review/HMS-PARALLEL-012/身份提供方接口合同.md`）已定稿抽象 `AuthProvider` 接口契约、`principal_id` 草案格式、`AUTH_SOURCE` 抽象枚举与失败行为。
> - 阶段十三决定一（`docs/review/HMS-PARALLEL-013/阶段十三决定记录与合同更新说明.md` §1）确认：`AUTH_SOURCE` 抽象枚举 `oidc/saml/feishu/internal/external` 已定稿保留，**任何取值在正式执行中都不视为已认证**；provider 与绑定方式待 owner 后续确认；dry-run 只做格式校验。
> - 阶段十四（`docs/review/HMS-PARALLEL-014/`）已定稿 `needs_more_evidence` / `blocked` 口径，与认证门禁失败（退出码 8）的关系不变。
> - 本文档在上述基础上，给出提供方候选对比、`principal_id` 绑定方案细化、适配器边界与失败行为，并汇总**待 owner 选择项**。不覆盖、不推翻既有合同；既有合同条款继续有效，本文档为细化与待决项记录。

---

## 1. 范围与不做

### 1.1 本阶段做什么

1. 明确抽象 `AuthProvider` 接口与适配器边界（重申阶段十二契约，补充提供方维度的输入/输出/失败行为）。
2. 给出提供方候选清单与 `auth_source` 取值映射，供 owner 选择（不替 owner 决定权威提供方）。
3. 细化 `principal_id` 的来源、映射、验证流程与 `approval_reference` 的关系（草案，待提供方确认）。
4. 定义适配器失败行为（不连接、不写入、不缓存凭据），并与既有门禁退出码语义对齐。
5. 汇总**待 owner 选择项**（最小问题、选项、推荐、影响范围），交 DSH→ChatGPT→owner。

### 1.2 本阶段不做（保持未授权 / 未启用）

- 不绑定、不启用任何具体提供方（飞书 / 内部账号 / OIDC / SAML 等）。
- 不启用真实认证 / 真实凭据校验。
- 不实现外部调用、不做跨环境请求。
- 不在 dry-run / 只读预览路径校验外部凭据（Q-U11-3 A）。
- 不把任何 `auth_source` 取值在正式执行中视为已认证（阶段十三决定一）。
- 不改变 `promotion_auth.py` 合同常量、`AUTH_SOURCE` 枚举值集与门禁退出码（3/5/7/8）语义。
- 不建正式 `promotion_audits` 表、不执行正式迁移 / 写入 / 晋升（正式库只读）。

---

## 2. 抽象 AuthProvider 接口与适配器边界（重申 + 细化）

### 2.1 接口契约（阶段十二已定稿，本阶段不变）

```python
# backend/app/services/promotion_auth.py（当前仅声明常量/格式校验，不实现此接口）
from typing import Protocol, runtime_checkable

@runtime_checkable
class AuthProvider(Protocol):
    name: str                       # 提供方标识，须 ∈ registry AUTH_SOURCE 枚举
    def authenticate(self, *, credentials: dict) -> "AuthResult": ...
    def resolve_principal(self, principal_id: str) -> "Principal" | None: ...
```

契约数据结构（当前不实例化）：

```
Principal:
  principal_id: str        # 主体唯一标识（见 §3 格式）
  display_name: str | None
  roles: list[str]         # 角色集合（取值见 角色权限矩阵合同，草案待确认）
  auth_source: str         # ∈ AUTH_SOURCE 枚举
  authenticated_at: str    # ISO 8601

AuthResult:
  ok: bool
  principal: Principal | None
  error: str | None        # ok=False 时的原因码/说明
```

### 2.2 适配器边界（本阶段细化，不实现）

每个具体提供方对应一个 `AuthProvider` 适配器（如 `FeishuAuthProvider`、`OidcAuthProvider`、`InternalAuthProvider`），通过依赖注入**仅在写入执行侧**（`dry_run=0`）装配。边界约束：

| 维度 | 约束 |
|---|---|
| 装配时机 | 仅写入执行侧（`dry_run=0` 且提供方已指定并经 owner 批准 + 隔离测试通过） |
| dry-run / 只读预览 | 适配器**不得被调用**（Q-U11-3 A）；仅格式校验 |
| 提供方未指定 | 注入点为空；调用真实认证的路径在本阶段不存在 |
| 副作用 | 适配器只返回声明的 `Principal` 字段；**不修改数据库、不缓存凭据、不写审计**（审计由调用方在写入侧落盘） |
| 失败 | 失败时返回 `ok=False` + `error` 原因码；由调用方按 §5 失败行为处理，**不猜测、不回退默认** |
| 解析方向 | `authenticate` 凭据→主体；`resolve_principal` 主体 id→主体（用于执行时复核主体仍有效） |
| 版本化 | 适配器契约版本与 `auth_source` 枚举 `version` 联动；提供方切换须版本化迁移（见 §4 待决项） |

### 2.3 与 approval_reference 的关系（重申）

- `principal_id` 标识**执行 / 批准人**；`approval_reference` 标识 **owner 书面批准引用**。
- 二者独立记录，均写入审计预览（`build_audit_preview`）。
- 本阶段**不校验二者的外部关联**（如「批准人是否必须等于 principal」）——该关联规则待 owner / ChatGPT 确认（见 §4 待决项 3）。

---

## 3. principal_id 绑定方案（草案，待提供方确认）

### 3.1 当前格式（阶段十二草案，dry-run 仅格式校验）

- 非空字符串，匹配 `^[A-Za-z0-9_.:-]{2,128}$`（见 `promotion_auth.PRINCIPAL_ID_PATTERN`）。
- 允许字母 / 数字 / 下划线 / 点 / 冒号 / 连字符，长度 2–128。
- 该格式为**保守草案**：覆盖常见提供方主体标识形态（如 `oidc:sub:9f…`、`feishu:ou_xxx`、`internal:u123`），但**不是权威格式**。owner 指定提供方后，以提供方契约为准更新（交 DSH→ChatGPT，不自行决定）。

### 3.2 来源 / 映射 / 验证流程（草案）

| 环节 | 草案说明 | 本阶段状态 |
|---|---|---|
| 来源 | `AuthProvider.authenticate()` 返回的 `Principal.principal_id`；不同提供方有不同原生 id（飞书 open_id / OIDC sub / 内部账号 uid 等） | 不实现，仅记录 |
| 映射 | 提供方原生 id → 系统内 `principal_id`；是否做前缀命名空间（如 `feishu:<open_id>`）或统一哈希，待提供方确认 | 不实现 |
| 验证流程（写入执行侧，未来） | 1) 凭据 → `authenticate` → 得 `Principal`；2) 校验 `Principal.principal_id` 格式；3) 校验 `Principal.auth_source ∈ AUTH_SOURCE`；4) `resolve_principal(principal_id)` 复核主体仍有效且角色未被撤销；5) 全部通过才允许写入侧执行 | 不实现，本阶段仅步骤 2 的格式校验（dry-run 非阻塞 / 模拟器退出码 8） |
| 与 approval_reference 关联 | 执行时复核 `approval_reference` 的批准人是否与 `principal_id` 匹配（草案，待确认是否强制、是否允许「批准人 ≠ 执行人」） | 不实现 |

### 3.3 绑定验证的失败归类（草案，与阶段十四口径对齐）

| 失败 | 写入执行侧（未来）归类 | dry-run（本阶段） | 模拟器（本阶段，`--sandbox-db`） |
|---|---|---|---|
| `principal_id` 缺失 / 格式非法 | 拒绝执行（认证门禁失败，不写入） | 报告 `auth.validation_errors`（非阻塞） | 退出码 8，拒绝（不连接、不写入） |
| `auth_source` 缺失 / 未知值 | 拒绝执行（枚举漂移，不写入） | 报告 `auth.validation_errors` | 退出码 8，拒绝 |
| `authenticate` 返回 `ok=False`（凭据无效） | 拒绝执行（不写入） | 不执行 | 不执行 |
| `resolve_principal` 返回 None（主体不存在 / 已撤销） | 拒绝执行（不写入） | 不执行 | 不执行 |
| 角色缺失 / 取值非法 | 拒绝执行（角色门禁，见《角色启用前置条件与职责分离复核》） | 报告 `auth.validation_errors` | 退出码 8（仅存在性校验，取值/权限不强制） |

> 注意：认证门禁失败在 `_evaluate_candidate` 之前的门禁层拦截（退出码 8），不产生候选决策码；其语义为「不写入、须修复认证」，与 `blocked` 家族一致（阶段十四口径 §2 表注）。本阶段不改变该语义。

---

## 4. 提供方候选与待 owner 选择项（核心：不自行决定）

### 4.1 提供方候选对比（草案，仅供 owner 选择参考）

`AUTH_SOURCE` 抽象枚举已定稿保留 `oidc / saml / feishu / internal / external`（阶段十三决定一）。下表为各候选的典型形态，**不构成 TRAE 的推荐绑定**：

| 候选 auth_source | 典型 principal_id 形态 | 适配器职责（草案） | 适用场景（草案） | 本阶段 |
|---|---|---|---|---|
| `feishu` | 飞书 open_id / user_id（如 `ou_xxx`） | 调用飞书身份接口验证凭据、解析主体与角色 | 现有飞书生态集成 | 不启用 |
| `internal` | 内部账号 uid（如 `u123`） | 对接内部账号系统验证 | 内部账号体系 | 不启用 |
| `oidc` | OIDC `sub`（可加前缀 `oidc:<sub>`） | 标准 OIDC 令牌验证 / userinfo | 标准企业 SSO | 不启用 |
| `saml` | SAML NameID | SAML 断言解析 | 传统企业 SSO | 不启用 |
| `external` | 外部系统自定义 id | 对接外部提供方契约 | 第三方委托身份 | 不启用 |

### 4.2 待 owner 选择项（最小问题、选项、推荐、影响范围）

> 以下为待 owner / ChatGPT 确认的最小决策问题。TRAE **不自行决定权威提供方**。每项给出选项与「推荐（仅供参考）」，最终由 owner 裁决。

> **阶段十六已裁决（Q1–Q5，ChatGPT 最终裁决，已定稿但相关强制能力未启用）**：
> - 选择项 A → **A5**（Q1）：暂不指定权威认证提供方，继续抽象接口与格式校验。
> - 选择项 B → **B2**（Q2）：`principal_id` 使用 `auth_source` 前缀命名空间 `{auth_source}:{native_id}`；决定已定稿，落地待提供方确定，当前不改变 `PRINCIPAL_ID_PATTERN` / 校验行为 / 退出码 8。
> - 选择项 C → **C**（Q3）：按角色区分批准人与执行人，允许不同主体，admin 授权 executor；同一 `approval_reference` 下审核人与执行人 `principal_id` 不得相同。
> - 选择项 D → **D3**（Q4）：适配器内不重试，透传提供方策略。
> - 选择项 E → **E1**（Q5）：维持 `oidc / saml / feishu / internal / external`，暂不收敛或增加别名。
> 以上裁决已定稿，但真实认证 / 适配器实现 / 角色强制鉴权均未启用，凡涉及启用的部分仍待 owner 另行确认。原文选项保留供追溯。

#### 选择项 A：权威认证提供方（auth_source 取值绑定）

- **最小问题**：正式执行时，认证主体的权威提供方是哪一个（或哪几个）？是否允许多提供方并存？
- **选项**：
  - A1：单一提供方 `feishu`（飞书 open_id 为权威 `principal_id`）。
  - A2：单一提供方 `internal`（内部账号 uid 为权威）。
  - A3：标准 `oidc`（OIDC sub 为权威，可对接企业 SSO）。
  - A4：多提供方并存（`auth_source` 区分来源，`principal_id` 加来源前缀命名空间避免冲突）。
  - A5：暂不指定（继续仅格式校验，延后到正式执行前再定）。
- **推荐（仅供参考）**：A5（本阶段继续不指定，与阶段十三决定一一致；在正式迁移批准单 owner 书面批准前，无需绑定提供方）。若需提前对齐，建议 A4 的命名空间方案为后续多提供方留出空间。
- **影响范围**：
  - 决定 `principal_id` 权威格式 → 需更新 `PRINCIPAL_ID_PATTERN` 与合同（版本化）。
  - 决定是否需要 `principal_id` 前缀命名空间 → 影响审计字段与历史数据迁移。
  - 决定适配器实现优先级与隔离测试范围。
  - 不影响本阶段 dry-run / 沙箱预演行为（格式校验不变）。

#### 选择项 B：principal_id 格式与命名空间

- **最小问题**：`principal_id` 是否需要来源前缀命名空间（如 `feishu:ou_xxx`），还是直接使用提供方原生 id？
- **选项**：
  - B1：直接使用原生 id（依赖 `auth_source` 字段区分，无命名空间）。
  - B2：强制来源前缀 `{auth_source}:{native_id}`（多提供方并存时避免冲突）。
  - B3：统一哈希 / 映射表（系统内分配稳定 id，与原生 id 解耦）。
- **推荐（仅供参考）**：取决于选择项 A；若 A4 多提供方并存，推荐 B2；若单一提供方，B1 更简单。
- **影响范围**：`PRINCIPAL_ID_PATTERN`、审计预览字段、`principal_id` 与 `approval_reference` 关联校验规则、历史数据兼容。

#### 选择项 C：principal_id 与 approval_reference 的关联校验

- **最小问题**：写入执行侧是否强制校验「`approval_reference` 的批准人 == 执行 `principal_id`」？是否允许批准人与执行人不同？
- **选项**：
  - C1：强制相等（批准人必须亲自执行）。
  - C2：允许不同（批准人授权执行人执行，需在批准单中记录执行人）。
  - C3：按角色区分（admin 可授权 executor 执行，reviewer 不可执行）。
- **推荐（仅供参考）**：C2 或 C3（与职责分离矩阵一致：执行人持已有批准引用执行，批准人与执行人可不同）。
- **影响范围**：写入执行侧校验逻辑、`approval_reference` 外部查询返回字段、审计留痕。本阶段不实现。

#### 选择项 D：认证失败的重试 / 锁定策略

- **最小问题**：认证失败（凭据无效 / 主体撤销）时是否需要重试次数限制、锁定窗口、告警？
- **选项**：
  - D1：单次失败即拒绝，无重试（最简单）。
  - D2：有限重试（如 N 次后锁定 M 分钟）。
  - D3：交由提供方自身策略（适配器不重试，透传提供方结果）。
- **推荐（仅供参考）**：D3（适配器不内置重试/锁定，由提供方或上层处理，避免与提供方策略冲突）。
- **影响范围**：适配器失败行为、写入执行侧错误处理。本阶段不实现。

#### 选择项 E：AUTH_SOURCE 枚举值集是否需要调整 / 版本化

- **最小问题**：当前 `AUTH_SOURCE = [oidc, saml, feishu, internal, external]` 是否为最终值集？是否需要别名 / 新增 / 版本化迁移规则？
- **选项**：
  - E1：保持当前值集不变（`version=1.0.0`）。
  - E2：提供方确定后，收敛值集到实际启用的子集（升级 `version`）。
  - E3：增加别名映射（如 `feishu` ↔ `lark`）。
- **推荐（仅供参考）**：E1（本阶段保持不变，与阶段十三决定一一致；值集收敛在提供方获批后再做）。
- **影响范围**：registry `enums.AUTH_SOURCE` 声明、加载器漂移校验、`unknown_value_failure_behavior=block`。本阶段不变。

---

## 5. 失败行为汇总（本阶段，与阶段十二 §5 一致 + 细化）

| 场景 | dry-run | 模拟器（`--sandbox-db`） | 写入执行侧（未来，未启用） |
|---|---|---|---|
| `principal_id` 缺失 | 报告 `validation_errors`（非阻塞） | 退出码 8，拒绝 | 拒绝执行（不写入） |
| `principal_id` 格式非法 | 报告 `validation_errors` | 退出码 8，拒绝 | 拒绝执行（不写入） |
| `auth_source` 缺失 | 报告 `validation_errors` | 退出码 8，拒绝 | 拒绝执行（不写入） |
| `auth_source` 未知值 | 报告 `validation_errors` | 退出码 8，拒绝 | 拒绝执行（不写入） |
| `role` 缺失 | 报告 `validation_errors` | 退出码 8，拒绝（仅存在性） | 拒绝执行（角色门禁，见角色启用文档） |
| `approval_reference` 缺失 | 报告 `validation_errors` | 退出码 8，拒绝 | 退出码 7（`migrate_promotion_audits`）/ 拒绝（晋升模拟器） |
| 真实凭据校验 | **不执行** | **不执行**（提供方未定，未启用） | 由适配器执行（未启用） |
| 外部审批查询 | **不执行** | **不执行** | 未启用（见 approval_reference 外部查询文档） |

> 受保护路径安全拒绝（退出码 5）优先级最高，先于认证 / 批准引用校验，绝不连接正式 / 共享库（不变）。

---

## 6. 与既有门禁 / 合同的关系（不变）

- `approval_reference` 工具门禁（退出码 7，`tools/migrate_promotion_audits.py`）不变。
- `auth_source` / `principal_id` 格式校验（退出码 8）作用于晋升模拟器入口，与退出码 7 独立。
- 受保护路径安全拒绝（退出码 5）优先级最高（不变）。
- `AUTH_SOURCE` 枚举 `version=1.0.0`、`unknown_value_failure_behavior=block` 不变（registry 声明完整性校验不变）。
- `ROLES` / `ROLE_PERMISSION_MATRIX` 合同常量不变（见《角色启用前置条件与职责分离复核》）。
- `canon_status` 流转图与 `needs_more_evidence` / `blocked` 口径不变（见阶段十三 / 十四合同）。

---

## 7. 未决问题（记录交 DSH→ChatGPT→owner，不自行决定）

> **阶段十六已裁决**：第 1–5 项对应 Q1–Q5，已由 ChatGPT 最终裁决（见 §4.2 顶部与 `docs/review/HMS-PARALLEL-016/阶段十五 15 项决策落地记录与合同更新说明.md` §1）；第 6 项（适配器实现与隔离测试）仍待提供方确定后推进，当前不实现。原文保留供追溯。

1. **权威认证提供方**（选择项 A）：`auth_source` 绑定哪个 / 哪些提供方，是否多提供方并存。
2. **`principal_id` 权威格式与命名空间**（选择项 B）：是否前缀命名空间、是否统一哈希映射。
3. **`principal_id` 与 `approval_reference` 的关联校验**（选择项 C）：是否强制批准人 == 执行人。
4. **认证失败的重试 / 锁定策略**（选择项 D）。
5. **`AUTH_SOURCE` 枚举值集是否调整 / 版本化**（选择项 E）。
6. **适配器实现与隔离测试**：提供方确定后，适配器实现、依赖注入装配、隔离测试通过后方可在写入执行侧启用（本阶段不实现）。

> 以上未决项在 owner 确认前，TRAE 不自行设计、不启用真实认证、不改变 dry-run / 沙箱预演 / 门禁退出码行为。
