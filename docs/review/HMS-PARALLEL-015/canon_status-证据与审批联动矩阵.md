# canon_status 流转所需证据与 role / approval_reference 联动矩阵（草案）— HMS-PARALLEL-015（阶段十五）

- 责任 Bot：HMS开发助理-DSH · 工作智能体：应用工程师 TRAE（Codex 继续暂停，本轮 TRAE 唯一主动开发智能体）
- 任务编号：HMS-PARALLEL-015（阶段十五：认证与审批联动决策包；只做合同和沙箱验证，不启动正式写入）
- 分支：`dev/trae-review-workbench`；阶段起点 HEAD：`7c49f66f9e09bed338499746568c93a3ffca1db2`（阶段十四交付，已推送）
- 状态：**草案 / 未生效**。本文档逐条列出 `canon_status` 流转所需证据，并给出与 role / `approval_reference` 的联动矩阵。**联动矩阵为草案，待 ChatGPT / owner 确认**；未确认前不改变既有预演 / dry-run 通过行为，不启用真实鉴权 / 外部查询 / 自动推进。非法或缺证据继续按既定口径（阶段十三 / 十四）`blocked` / `needs_more_evidence`。

> 承接与透明关系：
> - 阶段十三《canon-status 状态机合同》（`docs/review/HMS-PARALLEL-013/canon-status-状态机合同.md`，v1.1.0 定稿）：值集与合法流转图已定稿生效；缺证据 / 非法流转 → 不写入、不自动推进。
> - 阶段十四口径（`docs/review/HMS-PARALLEL-014/needs_more_evidence-vs-blocked-口径定义与合同更新说明.md`）：缺来源证据 / 不可解析 / 证据不足 → `needs_more_evidence`（审查决定、`not_applied`、`status_unchanged`、可补证重演、不写入不晋升）；非法流转 → `blocked`（系统不变量 / 合同失败，须修复根因后重演）。聚合优先级 `blocked > needs_more_evidence`。
> - 阶段十三合同 §5：`CANON_STATUS_TRANSITIONS_REQUIRING_APPROVAL` 现为空占位，本阶段不实现「流转需审批 / 角色」的强制校验。
> - 本文档在上述基础上：(1) 逐条流转列所需证据（按既定口径）；(2) 给出 role / `approval_reference` 联动矩阵（**草案待确认**）；(3) 明确归类与未启用状态。不覆盖既有合同；流转图与口径不变。

---

## 1. 范围与不做

### 1.1 本阶段做什么

1. 逐条合法流转列出所需证据（是否需特定来源类型 / 证据等级 / 来源可解析），按阶段十四既定口径归类。
2. 给出 role / `approval_reference` 联动矩阵（哪些流转需 reviewer / admin 角色、哪些需 approved 的 `approval_reference`、审批状态取值要求）——**草案，待 ChatGPT / owner 确认**。
3. 明确缺失 / 不满足时的归类（`blocked` vs `needs_more_evidence`）——草案提议，待确认。
4. 明确本阶段不启用：`CANON_STATUS_TRANSITIONS_REQUIRING_APPROVAL` 保持空占位，不强制校验，不改变 dry-run / 沙箱预演通过行为。

### 1.2 本阶段不做（保持未授权 / 未启用）

- 不改变 `CANON_STATUS_TRANSITIONS` 权威流转图（阶段十三定稿）。
- 不改变 `needs_more_evidence` / `blocked` 口径与聚合优先级（阶段十四定稿）。
- 不启用真实鉴权 / 角色权限强制校验（见《角色启用前置条件与职责分离复核》）。
- 不启用 `approval_reference` 外部查询（见《approval_reference-外部查询启用条件与异常行为》）。
- 不实现状态机自动推进（校验仅判定候选请求的流转是否合法，合法时写入候选请求值，不自动推进到其它值）。
- 不把草案联动矩阵落为强制校验：`CANON_STATUS_TRANSITIONS_REQUIRING_APPROVAL` 保持空占位；未确认前不改变既有预演 / dry-run 通过行为。
- 不建正式 `promotion_audits` 表、不执行正式迁移 / 写入 / 晋升（正式库只读）。

---

## 2. 权威流转图（阶段十三定稿，本阶段不变）

| 当前 \ 目标 | proposed | inferred | verified | disputed | deprecated |
|---|---|---|---|---|---|
| proposed | ✓（恒等） | ✓ | ✓ | ✓ | — |
| inferred | — | ✓（恒等） | ✓ | ✓ | — |
| verified | — | — | ✓（恒等） | ✓ | ✓ |
| disputed | — | — | ✓ | ✓（恒等） | ✓ |
| deprecated | — | — | — | — | ✓（恒等，终态） |

合法非恒等边：
- `proposed → inferred` / `verified` / `disputed`
- `inferred → verified` / `disputed`
- `verified → disputed` / `deprecated`
- `disputed → verified` / `deprecated`

非法边 → `blocked`（`canon_status_transition_invalid`），不写入、不自动推进。`deprecated` 终态（仅恒等合法）。恒等流转（`current == proposed`）始终合法（无状态变化）。

---

## 3. 流转所需证据（按阶段十四既定口径）

### 3.1 证据定义（阶段十三 §3.1，不变）

「证据」= 候选的 `source` / `provenance` 引用**存在且可解析**：
- 候选所在 staging 资产的 `source_refs_json` 非空（存在来源引用），且
- 引用的 `source_id` 在 staging `source_references` 中存在（可解析）。

由 `tools/promote_staging_to_formal._evaluate_candidate` 的通用来源证据校验实现（blocker `missing/no_source_evidence` 与 `source_evidence/source_ref_unresolvable` / `source_evidence_unrelatable`），不新增业务规则。

### 3.2 缺证据行为（阶段十四口径定稿，不变）

- 任何请求 `canon_status` 变更的候选，若缺证据（来源引用缺失 / 不可解析 / 无法关联到候选字段）→ decision code **`needs_more_evidence`**，`result=not_applied`、`status_unchanged=true`，**可补证后重新预演**，**不写入、不晋升**。
- 非法流转 → decision code **`blocked`**（`canon_status_transition_invalid`），须修复根因后重演。
- 聚合优先级 `blocked > needs_more_evidence`（同时命中时 `review_decision=blocked`，`decision_codes` 保留两者）。

### 3.3 逐条流转证据要求（通用口径，本阶段不细化特定来源类型）

> 阶段十三合同 §3.3 / 阶段十四 §5 第 3 项已记录未决：是否存在「特定流转需要特定证据」（如 `disputed→verified` 需特定来源类型）的细化规则，既有规范未完全确定。**本阶段采用保守口径：所有请求状态变更的流转均需通用来源证据（存在且可解析）；不细化特定来源类型 / 证据等级**。细化规则待 ChatGPT 明确后再补充（不自行设计）。

| 流转 | 证据要求（本阶段） | 缺证据归类 | 非法流转归类 |
|---|---|---|---|
| 恒等（`current == proposed`，无变更请求） | 不适用（无状态变更）；若候选同时变更其它字段，通用证据校验仍对该候选生效 | — | — |
| `proposed → inferred` | 通用来源证据（存在且可解析） | `needs_more_evidence` | — |
| `proposed → verified` | 通用来源证据 | `needs_more_evidence` | — |
| `proposed → disputed` | 通用来源证据 | `needs_more_evidence` | — |
| `inferred → verified` | 通用来源证据 | `needs_more_evidence` | — |
| `inferred → disputed` | 通用来源证据 | `needs_more_evidence` | — |
| `verified → disputed` | 通用来源证据 | `needs_more_evidence` | — |
| `verified → deprecated` | 通用来源证据 | `needs_more_evidence` | — |
| `disputed → verified` | 通用来源证据 | `needs_more_evidence` | — |
| `disputed → deprecated` | 通用来源证据 | `needs_more_evidence` | — |
| 任何非法边（如 `proposed→deprecated`、`verified→proposed`、`deprecated→非deprecated`） | — | — | `blocked` |

> 特定来源类型 / 证据等级细化（如 `disputed→verified` 是否需 `canon` 级来源、`→deprecated` 是否需 admin 专属证据）为**待 ChatGPT 确认的细化项**，本阶段不自行设计。

---

## 4. role / approval_reference 联动矩阵（草案，待 ChatGPT / owner 确认）

> ⚠️ **本节为 TRAE 起草的草案，仅用于对齐讨论，不视为生效、不强制执行。** 权威矩阵由 ChatGPT 定义并经 owner 确认后发布；发布前代码不执行任何基于 role / `approval_reference` 状态的流转联动判定。`CANON_STATUS_TRANSITIONS_REQUIRING_APPROVAL` 代码常量保持空占位（见 §6）。
>
> **阶段十六已裁决（Q9）**：ChatGPT 已确认本联动矩阵——需要批准的流转保持现有 6 条边（`proposed→verified`、`inferred→verified`、`verified→disputed`、`verified→deprecated`、`disputed→verified`、`disputed→deprecated`）。矩阵**已定稿**作为合同目标（`CANON_STATUS_TRANSITIONS_REQUIRING_APPROVAL_DRAFT` 保持 6 边、注释升级为确认目标），但**当前不启用强制校验**：执行占位 `CANON_STATUS_TRANSITIONS_REQUIRING_APPROVAL` 保持空 `frozenset`，不被任何校验路径读取，既有 dry-run / 沙箱预演通过行为不变。凡涉及启用的部分仍待 owner 另行确认（角色 / 外部查询前置满足后）。原文草案保留供追溯。

### 4.1 草案矩阵（提议，待确认）

| 流转 | 要求 role（草案） | 要求 approval_reference（草案） | 审批状态要求（草案） |
|---|---|---|---|
| 恒等（无变更） | 无（继承写入侧通用门禁） | 继承写入侧通用门禁（存在性） | 继承通用门禁 |
| `proposed → inferred` | `reviewer` / `admin` | 不强制要求 | — |
| `proposed → verified` | `reviewer` / `admin` | **要求 approved** | `approved` |
| `proposed → disputed` | `reviewer` / `admin` | 不强制要求 | — |
| `inferred → verified` | `reviewer` / `admin` | **要求 approved** | `approved` |
| `inferred → disputed` | `reviewer` / `admin` | 不强制要求 | — |
| `verified → disputed` | `reviewer` / `admin` | **要求 approved** | `approved` |
| `verified → deprecated` | `admin` | **要求 approved** | `approved` |
| `disputed → verified` | `reviewer` / `admin` | **要求 approved** | `approved` |
| `disputed → deprecated` | `admin` | **要求 approved** | `approved` |

草案说明（待确认）：
- `→ verified`（含 `disputed→verified` 解决争议）与 `→ deprecated`（终态、破坏性）定为较高敏感操作，草案要求 `approved` 状态的 `approval_reference`。
- `→ inferred` / `→ disputed`（标注推断 / 标注争议）草案暂不强制要求 approval_reference，但仍需通用来源证据（§3）。
- `→ deprecated`（终态）草案要求 `admin` 角色（最小权限：仅 admin 可执行终态破坏性操作）。
- `reviewer` 可提交 / 确认审核决定但不能执行正式迁移（阶段十三矩阵不变）；此处 role 指**执行该次晋升写入的操作人角色**，与「审核人」角色分离（见《角色启用前置条件与职责分离复核》不变量 4）。

### 4.2 缺失 / 不满足时的归类（草案提议，待 ChatGPT / owner 确认）

> 以下归类为草案提议，**待 ChatGPT / owner 确认**。确认前不生效，不改变既有 dry-run / 沙箱预演行为。
>
> **阶段十六已裁决（Q10）**：ChatGPT 已确认本归类口径——缺失或 pending `approval_reference` → `needs_more_evidence`；rejected / revoked、权限不足、同身份审核执行 → `blocked`。归类已定稿作为合同目标（锁定为 contract-only 常量 `APPROVAL_REFERENCE_CLASSIFICATION`），但**当前不在执行侧强制**（外部查询与角色强制鉴权未启用，不产生这些 blocker；不新增 blocker code 落入 `BLOCKER_TO_DECISION`，不改既有 dry-run / 沙箱结果）。原文草案表保留供追溯。

| 缺失 / 不满足情形 | 草案归类 | 理由（草案） | 重试方式（草案） |
|---|---|---|---|
| 缺来源证据 / 不可解析 / 证据不足 | **`needs_more_evidence`**（已定稿，phase 14） | 审查决定，证据可补 | 补证后重新预演 |
| 非法流转 | **`blocked`**（已定稿，phase 13/14） | 系统不变量 / 合同失败 | 修复为合法流转后重演 |
| 流转要求 approval_reference，但缺失 | 草案：**`needs_more_evidence`** | 可补批准后重试（与缺证据同属「可补正」） | 补 owner 书面批准后重新预演 |
| 流转要求 approved，但状态非 approved（pending / rejected / revoked） | 草案：**`needs_more_evidence`**（若 pending）/ **`blocked`**（若 rejected / revoked） | pending 可待批准后重试；rejected / revoked 须重新申请批准（根因） | pending：待批准；rejected/revoked：重新申请 |
| 流转要求 role，但操作人 role 缺失 / 取值非法 | 草案：**`blocked`**（门禁层退出码 8） | 认证 / 权限不变量，须由 admin 授权角色（根因） | 修复认证字段 / 由 admin 授权后重演 |
| 流转要求 role，但操作人 role 不具备该流转权限（取值合法但权限不足） | 草案：**`blocked`** | 权限不变量，须由 admin 调整角色（根因） | 由 admin 调整角色后重演 |
| `admin` 同一身份在同一 approval_reference 下既审核又执行 | 草案：**`blocked`** | 职责分离不变量（见角色启用文档不变量 4） | 分离审核人与执行人后重演 |
| 外部审批查询异常（timeout / unreachable） | 见 `approval_reference-外部查询启用条件与异常行为.md` | 草案归类待确认 | — |

> 聚合优先级（阶段十四定稿）：`blocked > revision_conflict > needs_more_evidence > already_applied > ready`。上述草案归类不改变该优先级。

### 4.3 待确认问题（交 DSH→ChatGPT→owner，不自行决定）

1. §4.1 矩阵的 role 要求是否准确（哪些流转需 reviewer、哪些需 admin、是否允许 executor 在持批准引用时执行任何合法流转）。
2. §4.1 哪些流转必须要求 `approved` 状态的 `approval_reference`（当前草案：所有 `→ verified` / `→ deprecated`）。
3. §4.2 缺失 / 不满足 approval_reference 时归 `needs_more_evidence` 还是 `blocked`（当前草案：缺失 / pending → `needs_more_evidence`；rejected / revoked → `blocked`）。
4. §4.2 role 不满足时归 `blocked` 还是 `needs_more_evidence`（当前草案：`blocked`）。
5. 是否需要「特定流转需特定来源类型 / 证据等级」（如 `disputed→verified` 需 `canon` 级来源）——本阶段不细化，待 ChatGPT 明确。**阶段十六已裁决（Q11 选 A）**：暂不按流转细化来源类型或证据等级，维持通用证据口径；本项关闭，不自行设计。
6. `approval_reference` 状态值集是否仅 `pending/approved/rejected/revoked`，是否需 `expired` / `cancelled` 等（阶段十二未决项 2，延续至本阶段）。**阶段十六已裁决（Q12 选 A）**：暂不扩充 `approval_reference` 状态值集，保持 `pending / approved / rejected / revoked`；`APPROVAL_REFERENCE_STATUSES` 不变，本项关闭。

---

## 5. 不自动推进（重申，不变）

- 流转校验仅判定候选请求的流转是否合法；合法时由既有写入路径把 `canon_status` 设为**候选请求值**，**不会**自动把状态推进到任何其它值。
- 不合法 → blocked；缺证据 → `needs_more_evidence`（`status_unchanged=true`）。
- 无目标库连接（纯 dry-run 无 `--formal-db`）时无法读取 current → 降级为「仅校验 proposed 取值合法性，流转存在性未验证」（不猜测），与 U-01 FK 降级语义一致。

---

## 6. 实现层占位（不强制校验，不改变既有行为）

- `backend/app/services/promotion_canon_status.py` 中 `CANON_STATUS_TRANSITIONS_REQUIRING_APPROVAL` 为 **空 `frozenset` 占位**（contract-only）。
- 本阶段**不填充**该常量、不新增任何读取该常量的强制校验路径，确保既有 dry-run / 沙箱预演通过行为不变。
- 待 ChatGPT / owner 确认 §4 草案矩阵后，方可：
  1. 把确认后的矩阵落为该常量（或新合同常量），并在 registry 声明对应元数据；
  2. 在写入执行侧（`dry_run=0`，且角色启用 / 外部查询启用前置条件满足后）增加联动校验；
  3. 补充验收测试锁定归类（`blocked` / `needs_more_evidence`）与不写入不变量。
- 本阶段新增测试（见 §7）锁定：该占位常量为空、未被任何强制校验路径引用，既得预演行为不变。

---

## 7. 沙箱验证（本阶段，只读 / 预演，不启用联动）

- 重跑 / 新增阶段十五证据：在独立临时沙箱库上确认——
  - 非法流转 → `blocked`、不写入、不自动推进（既有测试保持通过）。
  - 缺证据请求合法流转 → `needs_more_evidence`、`status_unchanged=true`、不写入（既有测试保持通过）。
  - 合法流转 + 证据充足 → 写入候选请求值、不自动推进到其它值（既有测试保持通过）。
  - `CANON_STATUS_TRANSITIONS_REQUIRING_APPROVAL` 为空占位，未改变上述任何行为。
- 正式库仅只读指纹，前后不变（见进度报告数据安全章节）。

---

## 8. 与既有合同 / 门禁的关系（不变）

- `CANON_STATUS_TRANSITIONS` 权威流转图不变（阶段十三定稿）。
- `needs_more_evidence` / `blocked` 口径与聚合优先级不变（阶段十四定稿）。
- 门禁退出码语义不变：5（受保护路径）/ 7（`approval_reference` 缺失，`migrate_promotion_audits`）/ 8（认证字段缺失 / 格式非法）。
- `ROLES` / `ROLE_PERMISSION_MATRIX` 合同常量不变，不强制校验（见角色启用文档）。
- `approval_reference` 外部查询不启用（见 approval_reference 外部查询文档）。
- `canon_status` 不自动推进（不变）。

---

## 9. 未决问题（汇总交 DSH→ChatGPT→owner，不自行决定）

> **阶段十六已裁决**：第 1 项（Q9 矩阵定稿，6 条需批准边，当前不强制）、第 2 项（Q10 归类定稿）、第 3 项（Q11 选 A，维持通用证据口径）、第 4 项（Q12 选 A，不扩充状态值集）均已由 ChatGPT 最终裁决；详见 `docs/review/HMS-PARALLEL-016/阶段十五 15 项决策落地记录与合同更新说明.md` §1。第 5 项（启用时机）仍待 owner 另行确认 + 角色 / 外部查询前置条件满足后推进，当前不启用强制校验。原文保留供追溯。

1. §4.1 联动矩阵的 role / approval_reference 要求定稿。
2. §4.2 缺失 / 不满足时的归类定稿（`blocked` vs `needs_more_evidence`）。
3. §4.3 第 5 项：特定流转是否需特定来源类型 / 证据等级。
4. §4.3 第 6 项：`approval_reference` 状态值集是否扩充。
5. 确认后矩阵落为合同常量 + 写入执行侧联动校验 + 验收测试的实现时机（须角色启用 / 外部查询启用前置条件满足后）。
