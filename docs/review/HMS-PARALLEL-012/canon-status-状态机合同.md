# canon_status 状态机合同（U-13）— HMS-PARALLEL-012

> **阶段十三更新（HMS-PARALLEL-013）**：本文档 §2 的流转图为阶段十二**草案**，已被阶段十三定稿版取代。权威流转图、证据定义、终态与不自动推进规则以 `docs/review/HMS-PARALLEL-013/canon-status-状态机合同.md`（v1.1.0）为准。值集（§1）与校验机制不变。本文档保留作为历史草案记录。

- 阶段：HMS-PARALLEL-012（阶段十二：批准前材料补齐）
- 版本：`v1.0.0-draft`（**流转图为草案，待 ChatGPT/owner 确认，不视为生效**；值集与校验机制生效）
- 裁决依据：`docs/review/HMS-PARALLEL-011/owner-14项裁决记录.md` Q-U13-1（选 A：未来状态机初始只覆盖 `canon_status`）、Q-U13-2（选 A：只做合法流转校验，非法 blocked，不自动推进；状态值与流转图待 U-11 后发布）
- 生效性质：值集（`STATUS` 枚举）已在 registry 声明并校验；流转校验函数已实现并在 dry-run/沙箱预演中执行（非法 → blocked，不自动推进）。**流转图本身为草案**，权威图待 ChatGPT 定义（在 U-11 角色矩阵批准后发布），发布前以草案运行并在未决问题中记录。

## 1. canon_status 值集（已生效，版本化）

- 取值：`verified` / `inferred` / `proposed` / `disputed` / `deprecated`。
- 来源依据（标注版本）：
  - `backend/app/main.py:42` `STATUS = {"verified","inferred","proposed","disputed","deprecated"}`（运行时常量，Schema 9）。
  - `frontend/src/Schema9Catalog.tsx:25` `CANON_STATUS = {verified:'已核实', inferred:'推导', proposed:'待确认', disputed:'有争议', deprecated:'已废弃'}`。
  - `frontend/src/App.tsx:16` `statusLabels` 同值集。
- registry 声明：`promotion_mapping_registry.json` → `enums.STATUS`，`version=1.0.0`、`source_ref=main_constants`、`normalization=exact`、`unknown_value_failure_behavior=block`。加载器漂移校验要求声明值集与 `main.STATUS` 完全一致（无隐式扩展）。
- 实体字段：`entities.canon_status`（`backend/schema.sql:2`），晋升候选 `canon_status` 经 `enum(STATUS)` 规范化（registry `shared_entity_fields`）。

## 2. 合法流转图（草案，待确认）

> 以下为 TRAE 起草的**最小草案**，仅用于落地校验机制，**不视为权威生效图**。权威图由 ChatGPT 在 U-11 角色矩阵批准后发布（Q-U13-1/Q-U13-2）。实现位于 `backend/app/services/promotion_canon_status.py` 的 `CANON_STATUS_TRANSITIONS`，替换该常量即可更新。

| 当前 \ 目标 | proposed | inferred | verified | disputed | deprecated |
|---|---|---|---|---|---|
| proposed | ✓ | ✓ | ✓ | ✓ | ✓ |
| inferred | ✓ | ✓ | ✓ | ✓ | ✓ |
| verified | — | ✓ | ✓ | ✓ | ✓ |
| disputed | ✓ | ✓ | ✓ | ✓ | ✓ |
| deprecated | ✓ | — | — | — | ✓ |

- 恒等流转（current == proposed）始终合法（无状态变化）。
- `deprecated` 仅允许回退到 `proposed`（重新激活）或保持 `deprecated`，不允许直接跳到 `verified`/`inferred`（草案）。
- `verified` 不允许回退到 `proposed`（须经 `inferred`/`disputed`）—— 草案，待确认。

## 3. 非法流转 blocked 规则（已生效，不自动推进）

- 校验函数：`promotion_canon_status.is_legal_canon_status_transition(current, proposed)` / `canon_status_transition_error(...)`。
- 校验时机：`_evaluate_candidate` 中，当候选显式提供 `canon_status` 且目标实体当前 `canon_status` 可读（`--formal-db` 或沙箱只读连接）时执行。
- 失败行为：非法流转 → blocker `category=canon_status, code=canon_status_transition_invalid` → `review_decision=blocked` → 零写入、零审计行。
- 未知值（current 或 proposed 不在 `STATUS` 值集）→ blocked（枚举漂移拒绝，由 registry 加载器 + `enum(STATUS)` 规范化双重保证）。
- **不自动推进**：校验仅判定候选请求的流转是否合法；合法时由既有写入路径把 `canon_status` 设为候选值，**不会**自动把状态推进到任何其它值；不合法时直接 blocked，不变更状态。
- 无目标库连接（纯 dry-run 无 `--formal-db`）时无法读取 current → 降级为「仅校验 proposed 取值合法性，流转存在性未验证」（不猜测），与 U-01 FK 降级语义一致。

## 4. 与 U-11 角色矩阵 / 审批校验的关系

- 部分流转未来可能要求特定 role 的批准（如 `disputed → verified` 须 `promotion_approver`，`verified → deprecated` 须 owner）。该关联在 U-11 角色矩阵生效后另行定义（见 `角色权限矩阵与审批校验合同.md`）。
- 本阶段**不实现**「流转需审批/角色」的强制校验（`CANON_STATUS_TRANSITIONS_REQUIRING_APPROVAL` 为空占位，待 U-11 后填充）。
- 流转校验与 `approval_reference` 状态校验独立：流转合法 ≠ 审批有效；未来写入执行侧须二者皆通过。

## 5. 测试承接

- 合法流转通过（含恒等）、非法流转 blocked、不自动改状态（沙箱中目标 `canon_status` 不变）。
- 枚举漂移/未知值拒绝（registry 加载器 + `enum(STATUS)` 规范化已有测试覆盖）。
- 草案图更新时须同步更新 `promotion_canon_status.CANON_STATUS_TRANSITIONS` 与对应测试。

## 6. 未决问题（交 DSH→ChatGPT，不自行决定）

1. 权威 `canon_status` 合法流转图（本草案是否成立，尤其 `verified → proposed` 禁止、`deprecated` 出边）。
2. 哪些流转需要审批 / 哪种 role（与 U-11 矩阵联合定义）。
3. 是否需要「提议状态」与「实际生效状态」分离（本阶段候选 `canon_status` 即目标值，不分离）。
4. 流转是否需要记录历史原因 / 审批引用到 `entity_versions`（本阶段不实现）。
5. 无目标库连接时的降级处置是否应改为 blocked（当前降级为仅取值校验）。
