# canon_status 状态机合同（U-13）— HMS-PARALLEL-013（定稿）

- 阶段：HMS-PARALLEL-013（阶段十三：合同定稿更新、状态流转测试与沙箱证据）
- 版本：`v1.1.0`（**流转图定稿，生效**；取代阶段十二 `v1.0.0-draft` 草案）
- 裁决依据：ChatGPT 阶段十三决定三（HMS-PARALLEL-013）；阶段十二 `docs/review/HMS-PARALLEL-012/canon-status-状态机合同.md` 的草案流转图已被本定稿版取代
- 生效性质：值集与完整合法流转图均**定稿生效**，在 dry-run / 沙箱预演中按本图校验（非法 → blocked，不自动推进）。

> 阶段十二原文档 `docs/review/HMS-PARALLEL-012/canon-status-状态机合同.md` 保留作为历史草案记录，其流转图以本定稿版为准。
>
> **阶段十四透明更新（v1.1.0 不变，§3.2 口径定稿）**：ChatGPT 阶段十四决定确认——缺来源证据 / 来源暂不可解析 / 证据不足 → `needs_more_evidence`（审查决定、`not_applied`、`status_unchanged`、可补证重演、不写入不晋升），与非法流转 `blocked` 严格区分。权威定义见 `docs/review/HMS-PARALLEL-014/needs_more_evidence-vs-blocked-口径定义与合同更新说明.md`。本合同流转图与值集不变，仅 §3.2 表述定稿。

## 1. canon_status 值集（定稿，版本化）

- 取值：`verified` / `inferred` / `proposed` / `disputed` / `deprecated`。
- 来源依据（标注版本）：
  - `backend/app/main.py` `STATUS = {"verified","inferred","proposed","disputed","deprecated"}`（运行时常量，Schema 9）。
  - `frontend/src/Schema9Catalog.tsx` `CANON_STATUS`、`frontend/src/App.tsx` `statusLabels` 同值集。
- registry 声明：`promotion_mapping_registry.json` → `enums.STATUS`，`version=1.0.0`、`source_ref=main_constants`、`normalization=exact`、`unknown_value_failure_behavior=block`。加载器漂移校验要求声明值集与 `main.STATUS` 完全一致（无隐式扩展）。
- 实体字段：`entities.canon_status`，晋升候选 `canon_status` 经 `enum(STATUS)` 规范化。

## 2. 合法流转图（定稿，生效）

实现位于 `backend/app/services/promotion_canon_status.py` 的 `CANON_STATUS_TRANSITIONS`。

| 当前 \ 目标 | proposed | inferred | verified | disputed | deprecated |
|---|---|---|---|---|---|
| proposed | ✓（恒等） | ✓ | ✓ | ✓ | — |
| inferred | — | ✓（恒等） | ✓ | ✓ | — |
| verified | — | — | ✓（恒等） | ✓ | ✓ |
| disputed | — | — | ✓ | ✓（恒等） | ✓ |
| deprecated | — | — | — | — | ✓（恒等，终态） |

合法边（非恒等）：
- `proposed → inferred` / `verified` / `disputed`
- `inferred → verified` / `disputed`
- `verified → disputed` / `deprecated`
- `disputed → verified` / `deprecated`

非法边（blocked，含但不限于）：
- `proposed → deprecated`、`inferred → deprecated`
- `inferred → proposed`、`verified → proposed`、`verified → inferred`
- `disputed → proposed`、`disputed → inferred`
- `deprecated → proposed / inferred / verified / disputed`（`deprecated` 终态，仅恒等合法）

- 恒等流转（`current == proposed`）始终合法（无状态变化）。
- `deprecated` 为**终态**：除保持 `deprecated` 外不允许任何出边。

## 3. 缺证据 blocked（定稿，生效）

### 3.1 证据定义

「证据」= 候选的 `source` / `provenance` 引用**存在且可解析**，即：
- 候选所在 staging 资产的 `source_refs_json` 非空（存在来源引用），且
- 引用的 `source_id` 在 staging `source_references` 中存在（可解析）。

该定义引用既有结构与证据来源：`tools/promote_staging_to_formal._evaluate_candidate` 的通用来源证据校验（blocker `missing/no_source_evidence` 与 `source_evidence/source_ref_unresolvable`），不新增业务规则。

### 3.2 缺证据行为（阶段十四口径定稿）

- 任何请求 `canon_status` 变更的候选，若缺证据（来源引用缺失 / 不可解析 / 无法关联到候选字段）→ **不写入、不自动推进**，状态保持不变。
- **阶段十四定稿口径**：缺来源证据 / 来源暂不可解析 / 证据不足对应 decision code **`needs_more_evidence`**（审查决定），结果 `not_applied`、`status_unchanged=true`，**可补证后重新预演**，**不写入、不晋升**；非法流转对应 decision code **`blocked`**（系统不变量 / 合同失败，须修复根因后重演）。二者均导致零晋升写入、零审计行。
- 二者严格不可互换：`needs_more_evidence` 允许补证重试；`blocked` 要求修复数据或系统约束。聚合优先级 `blocked > needs_more_evidence`（同时命中时 `review_decision=blocked`，`decision_codes` 保留两者）。
- 证据校验与流转校验独立但都在 `_evaluate_candidate` 中执行：缺证据 + 非法流转时均不写入，`review_decision` 取高优先级 `blocked`。
- `no_source_evidence` / `source_ref_unresolvable` → `needs_more_evidence`（保持 `status_unchanged=true`，与既有证据测试一致）；`canon_status_transition_invalid` → `blocked`。

### 3.3 未决（交 DSH→ChatGPT，不自行设计）

- 是否存在「特定流转需要特定证据」（如 `disputed→verified` 需特定来源类型）的细化规则，既有规范未完全确定。本阶段采用**保守 blocked**（缺通用证据即不写入），待 ChatGPT 明确后再细化（记录于 `阶段十三决定记录与合同更新说明.md` §8.3）。

## 4. 非法流转 blocked 与不自动推进（定稿，生效）

- 校验函数：`promotion_canon_status.is_legal_canon_status_transition(current, proposed)` / `canon_status_transition_error(...)`。
- 校验时机：`_evaluate_candidate` 中，当候选显式提供 `canon_status` 且目标实体当前 `canon_status` 可读（`--formal-db` 或沙箱只读连接）时执行。
- 失败行为：非法流转 → blocker `category=canon_status, code=canon_status_transition_invalid` → 不写入、零审计行、状态不变。
- 未知值（current 或 proposed 不在 `STATUS` 值集）→ blocked（枚举漂移拒绝，由 registry 加载器 + `enum(STATUS)` 规范化双重保证）。
- **不自动推进**：校验仅判定候选请求的流转是否合法；合法时由既有写入路径把 `canon_status` 设为候选请求值，**不会**自动把状态推进到任何其它值；不合法时直接 blocked。
- 无目标库连接（纯 dry-run 无 `--formal-db`）时无法读取 current → 降级为「仅校验 proposed 取值合法性，流转存在性未验证」（不猜测），与 U-01 FK 降级语义一致。

## 5. 与 U-11 角色矩阵 / 审批校验的关系

- 部分流转未来可能要求特定 role 的批准（如 `disputed → verified`）。该关联在 U-11 角色矩阵启用后另行定义；`promotion_canon_status.CANON_STATUS_TRANSITIONS_REQUIRING_APPROVAL` 现为空占位，**本阶段不实现**「流转需审批/角色」的强制校验。
- 流转校验与 `approval_reference` 状态校验独立：流转合法 ≠ 审批有效；未来写入执行侧须二者皆通过。`approval_reference` 外部查询本阶段不启用（阶段十三决定五）。

## 6. 测试承接

- `tests/test_promotion_canon_status.py`：
  - `CanonStatusAuthoritativeGraphTests`：图常量与合同一致、无枚举漂移、全矩阵合法通过 / 非法 blocked、`deprecated` 终态、恒等与无变更合法。
  - `CanonStatusSimulationTests`：非法流转 blocked 且不写入/不自动推进；合法流转写入候选请求值（不自动推进到其它值）；缺证据时请求合法流转也不写入、状态不变。
- 枚举漂移/未知值拒绝：`tests/test_promotion_mapping_registry.py` 覆盖 registry 加载器校验。
- 图更新时须同步更新 `promotion_canon_status.CANON_STATUS_TRANSITIONS`、本合同 §2 与对应测试。

## 7. 未决问题（交 DSH→ChatGPT）

见 `阶段十三决定记录与合同更新说明.md` §8.3 / §8.4：流转证据细化规则、流转与 role/审批的联动。
