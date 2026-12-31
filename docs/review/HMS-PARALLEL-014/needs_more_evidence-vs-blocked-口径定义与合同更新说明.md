# needs_more_evidence / blocked 口径定义与合同更新说明 — HMS-PARALLEL-014（阶段十四）

- 责任 Bot：HMS开发助理-DSH · 工作智能体：应用工程师 TRAE（Codex 继续暂停，本轮 TRAE 唯一主动开发智能体）
- 任务编号：HMS-PARALLEL-014（阶段十四：needs_more_evidence / blocked 口径定稿入合同、审计材料与验收测试）
- 工作目录：`D:\Documents\HMS-Creative-Engine\Development-TRAE`
- 分支：`dev/trae-review-workbench`
- 基线 HEAD：`e5e09bb4cb6ee0a4da344a65391d83fcc35d439e`（阶段十三交付，已推送，工作区干净）
- 生效版本：`v1.0.0`（阶段十四口径定稿，透明追加到既有合同；既有 v1.x 合同条款未被覆盖，仅补充定义与边界）
- 裁决来源：ChatGPT 阶段十四决定（接受 TRAE 阶段十三口径并补充定义）；阶段十三进度报告 §5；阶段五 `docs/review/HMS-PARALLEL-005/审计与决策码-合同.md`；PARALLEL-005 U-09 / 裁决；PARALLEL-013 canon-status 合同 §3。

> 本文件为阶段十四口径的权威定义来源。既有合同（PARALLEL-005 decision code 合同、PARALLEL-013 canon-status 合同）与审计材料均**透明追加**本口径，原记录保留可追溯，不覆盖、不删除。

---

## 1. ChatGPT 决定（阶段十四，逐条）

1. **缺来源证据、来源暂不可解析或证据不足** 属于 `needs_more_evidence`：这是**审查决定**，结果为 `not_applied`、`status_unchanged`，可补证后重新预演，**不写入、不晋升**。
2. **`blocked`** 保留给**系统不变量或合同失败**，例如：未知 kind、未映射字段、结构格式非法、零/多匹配、revision/hash 冲突、Schema 不兼容、认证门禁失败等；`blocked` 必须先修复根因后重新预演。
3. **两种结果都不得写入 formal**，差别在于：`needs_more_evidence` 允许补证重试；`blocked` 要求修复数据或系统约束。
4. `no_source_evidence` / `source_ref_unresolvable` 使用 **`needs_more_evidence`** decision code，保持 `status_unchanged=true` 和现有证据测试。
5. **正式 migration 仍保持未批准，Codex 继续暂停。**

---

## 2. 适用 decision code 映射表（阶段十四定稿，与代码 `BLOCKER_TO_DECISION` 一致）

| blocker category | blocker code | decision code | 类别 | 可晋升？ | 重试方式 |
|---|---|---|---|---|---|
| `missing` | `no_source_evidence` | **`needs_more_evidence`** | 审查决定（可补证） | 否 | 补来源证据后重新预演 |
| `source_evidence` | `source_ref_unresolvable` | **`needs_more_evidence`** | 审查决定（可补证） | 否 | 修复/补充可解析 source_id 后重新预演 |
| `source_evidence` | `source_evidence_unrelatable` | **`needs_more_evidence`** | 审查决定（可补证） | 否 | 补可关联到候选字段的证据后重新预演 |
| `review_status` | `disposition_not_accepted` | `blocked` | 不变量失败 | 否 | 修复 review 状态后重新预演 |
| `missing` | `accepted_reason_blank` | `blocked` | 不变量失败 | 否 | 补 accepted reason 后重新预演 |
| `target_entity` | `no_confirmed_target` | `blocked` | 不变量失败 | 否 | 修复实体解析（零匹配）后重新预演 |
| `target_entity` | `multiple_confirmed_targets` | `blocked` | 不变量失败 | 否 | 修复实体解析（多匹配）后重新预演 |
| `mapping` | `missing_kind_mapping` | `blocked` | 不变量失败 | 否 | 修复 kind 映射后重新预演 |
| `mapping` | `unmapped_field` | `blocked` | 不变量失败 | 否 | 移除/映射未声明字段后重新预演 |
| `mapping` | `structure_invalid` | `blocked` | 不变量失败 | 否 | 修复结构格式后重新预演 |
| `mapping` | `normalization_failed` | `blocked` | 不变量失败 | 否 | 修复字段取值后重新预演 |
| `mapping` | `registry_invalid` | `blocked` | 不变量失败 | 否 | 修复 registry 加载后重新预演 |
| `canon_status` | `canon_status_transition_invalid` | `blocked` | 不变量失败 | 否 | 修复为合法流转后重新预演 |
| `schema_incompatible` | `formal_target_not_ready` / `staging_unavailable` / `formal_table_missing` | `blocked` | 不变量失败 | 否 | 修复 Schema 兼容性后重新预演 |
| `conflict` | `revision_conflict` | `revision_conflict`（blocked 家族） | 冲突 | 否 | 重新读取 revision 后重新预演 |
| （门禁层）认证字段缺失/格式非法 | — | （`run_simulation` 返回退出码 8 `EXIT_AUTH_REJECTED`，无候选决策） | 不变量失败（门禁） | 否 | 修复认证字段后重新预演 |

> `revision_conflict` 归入 blocked 家族但使用独立 code，不与 `blocked` 或 `needs_more_evidence` 互换（继承阶段五合同 §4.2）。认证门禁失败在 `_evaluate_candidate` 之前的门禁层拦截，退出码 8，不产生候选决策码；其语义为「不写入、须修复认证」，与 blocked 家族一致。

---

## 3. 结果 / 写入 / 重试差异（核心不变量）

| 维度 | `needs_more_evidence` | `blocked`（含 `revision_conflict`） |
|---|---|---|
| 性质 | 审查决定：证据可补 | 系统不变量 / 合同失败：须修复根因 |
| decision code | `needs_more_evidence` | `blocked` / `revision_conflict` |
| `result` | `not_applied` | `not_applied` |
| `status_unchanged` | **`true`**（目标实体状态保持不变） | **`true`**（目标实体状态保持不变） |
| 写入 formal | **不写入**（零晋升写入） | **不写入**（零晋升写入） |
| 写入沙箱 | 仅临时沙箱库可写，但本情形下 `not_applied` → 零晋升写入、零审计行 | 同左 |
| 原 payload | 不变 | 不变 |
| 重试 | **补证后重新预演**（来源引用存在且可解析 → 可晋升） | **修复数据/映射/Schema/认证根因后重新预演**；根因未修复前保持 blocked |
| 晋升 | 补证并通过其余校验后方可晋升（待批准） | 根因修复并通过校验后方可晋升（待批准） |

---

## 4. 聚合优先级（单候选 `review_decision`，锁定）

一个候选可能同时命中多个 code。`review_decision` 取**最高优先级**单一 code，优先级从高到低（阶段五合同 §4.4，阶段十四确认不变）：

`blocked` > `revision_conflict` > `needs_more_evidence` > `already_applied` > `ready`

- `blocked` 优先于 `needs_more_evidence`：当候选同时缺证据 **且** 存在不变量失败（如未知 kind），`review_decision` = `blocked`；`decision_codes` 列表同时包含两者，便于审计追溯。
- `needs_more_evidence` 不会被误升为 `blocked`，也不会被误降为 `ready`。
- 同时输出 `decision_codes`（去重后的命中 code 列表，按优先级排序）。

---

## 5. 来源引用与追溯

- **阶段十三进度报告 §5**：`docs/review/HMS-PARALLEL-013/进度报告.md` §5 第 3 项「`canon_status` 流转的证据细化（是否特定流转需特定证据；本阶段保守按通用证据 blocked）」——本阶段十四由 ChatGPT 定稿：缺通用证据归 `needs_more_evidence`（可补证），非法流转归 `blocked`。
- **阶段十三 canon-status 合同 §3**：`docs/review/HMS-PARALLEL-013/canon-status-状态机合同.md` §3.2 已声明「缺证据对应决策 `needs_more_evidence`（可补充证据后重试），net 效果为 blocked from applying；非法流转对应 `blocked`」——本阶段十四透明更新为定稿口径。
- **阶段五 decision code 合同**：`docs/review/HMS-PARALLEL-005/审计与决策码-合同.md` §4.1 / §4.2 / §4.3 / §4.4 已锁定枚举、边界、映射表与聚合优先级——本阶段十四透明追加补充定义，不改变锁定值集。
- **PARALLEL-005 U-09 / 裁决**：来源证据校验（`no_source_evidence` / `source_ref_unresolvable` / `source_evidence_unrelatable`）的既有定义与裁决，本阶段十四沿用并明确其 decision code 归 `needs_more_evidence`。
- **代码现状**：`backend/app/services/promotion_decisions.py` 的 `BLOCKER_TO_DECISION` / `_CATEGORY_FALLBACK` / `_PRECEDENCE` 已与本口径一致；`tools/promote_staging_to_formal.py` `_evaluate_candidate` 生成上述 blocker，`_simulate_one` 对 `blocked` / `needs_more_evidence` / `revision_conflict` 均返回 `not_applied` 且零写入。阶段十四**未改动**决策语义，仅新增验收测试锁定。
- **证据**：`C:\Users\XHmu\orca\runtime\hms-trae-schema9\phase13_canon_status_evidence.log` 已记录 `[missing_evidence] status_unchanged=True no_source_evidence=True result=not_applied`；阶段十四新增证据日志见本目录《审计材料补充》。

---

## 6. 落地位置清单

| 交付物 | 路径 | 动作 |
|---|---|---|
| 本口径定义说明 | `docs/review/HMS-PARALLEL-014/needs_more_evidence-vs-blocked-口径定义与合同更新说明.md` | 新建（权威定义） |
| 审计材料补充 | `docs/review/HMS-PARALLEL-014/审计材料补充.md` | 新建（口径核对 + 阶段十四证据） |
| 进度报告 | `docs/review/HMS-PARALLEL-014/进度报告.md` | 新建 |
| canon-status 合同 | `docs/review/HMS-PARALLEL-013/canon-status-状态机合同.md` | 透明更新 §3.2（标注阶段十四定稿） |
| decision code 合同 | `docs/review/HMS-PARALLEL-005/审计与决策码-合同.md` | 透明追加阶段十四补充定义（§4.5） |
| 审计材料 | `docs/review/HMS-PARALLEL-013/沙箱证据记录.md` / `docs/review/HMS-PARALLEL-009/沙箱证据与审计材料.md` | 透明加注：阶段十四口径补充见 PARALLEL-014（原文保留） |
| 验收测试 | `tests/test_decision_code_semantics.py` | 新建（锁定映射、不写入、补证重试、聚合优先级） |
| 证据脚本/日志 | `C:\Users\XHmu\orca\runtime\hms-trae-schema9\` | 阶段十四证据日志（可选重跑，记录路径与 SHA256） |

---

## 7. 不变量（阶段十四锁定，验收测试断言）

1. `no_source_evidence` / `source_ref_unresolvable` / `source_evidence_unrelatable` → decision code `needs_more_evidence`；`result=not_applied`；`status_unchanged=true`；沙箱与 formal 均无晋升写入；原 payload 不变。
2. `missing_kind_mapping` / `unmapped_field` / `structure_invalid` / `no_confirmed_target` / `multiple_confirmed_targets` / `canon_status_transition_invalid` / `schema_incompatible.*` / `registry_invalid` / `normalization_failed` → decision code `blocked`；`result=not_applied`；不写入。
3. `conflict/revision_conflict` → decision code `revision_conflict`（blocked 家族）；`result=not_applied`；不写入。
4. 认证门禁失败（`principal_id` 等缺失 / 格式非法）→ `run_simulation` 返回退出码 8，无候选处理，沙箱无写入。
5. `needs_more_evidence` 情形补证后重新预演 → 通过/可晋升；`blocked` 情形根因未修复前保持 blocked。
6. 两种结果均不写入 formal：正式库指纹/表不变（仅只读指纹）；沙箱仅临时库。
7. 聚合优先级 `blocked > revision_conflict > needs_more_evidence > already_applied > ready`。
8. 既有证据测试保持通过（`status_unchanged=true` 等）。
