# Canon 结构规范 v1 — aliases / sources / provenance / relations → formal 关系子表

> **阶段十三更新（HMS-PARALLEL-013，决定四）**：结构投影语义已经阶段十三**确认定稿**——present key 按稳定键 replace；absent key no-op，**不删除未出现在候选中的既有关系**（`sources`/`provenance`/`relations` 同样不得因候选缺键隐式清空）；空白 aliases 过滤，规范化后去重。实现已符合裁决，阶段十三补测试锁定（`tests/test_promotion_simulator.py::test_absent_structure_keys_preserve_existing_rows`）。详见 `docs/review/HMS-PARALLEL-013/阶段十三决定记录与合同更新说明.md` §4。本文档规范内容不变。

- 阶段：HMS-PARALLEL-012（阶段十二：批准前材料补齐）
- 版本：`v1.0.0`（结构规范版本；对应 `promotion_mapping_registry.json` bump 至 `registry_version=1.3.0`）
- 责任 Bot：HMS开发助理-DSH · 工作智能体：应用工程师 TRAE（本轮唯一主动开发智能体；Codex 暂停）
- 裁决依据：`docs/review/HMS-PARALLEL-011/owner-14项裁决记录.md` Q-U01-1（选 A：四类结构沿用现有四张 formal 关系子表）、Q-U01-2（选 B→A：先独立规范再入注册表）、Q-U01-3（选 A：规范落地前历史候选维持 blocked，落地后重新预演）
- 生效性质：本规范为四类结构字段映射的**单一事实来源**；只定义合同/声明/校验规则，**不授权正式库写入、不在线升级 Schema、不启用认证**。落地范围仅限 registry 声明、加载器校验、dry-run/只读预演校验与显式 `--sandbox-db` 临时库投影，绝不触正式库。

## 0. 来源依据（不得发明无依据规则）

| 依据 | 位置 | 用途 |
|---|---|---|
| 锁定 Schema 9 | `backend/schema.sql` | 四张关系子表的列、类型、约束、索引、FK |
| `Entry` 模型 | `backend/app/main.py:116-132` | 四类结构的候选输入形态与字段约束（`list[str]` / `list[SourceLink]` / `list[Provenance]` / `list[Relation]`，含 pydantic `Field` 约束） |
| `apply()` 写入契约 | `backend/app/main.py:150-192` | 规范化、replace 语义、自引用拒绝、空值过滤、metadata JSON 化、UNIQUE 行为 |
| `SourceLink` / `Provenance` / `Relation` 模型 | `backend/app/main.py:98-115` | 子字段类型、默认值、Literal 枚举、范围约束 |
| `SOURCE_TYPES` / `STATUS` 常量 | `backend/app/main.py:41-42` | 已在 registry v1.2.0 声明的枚举 |
| `promotion_normalization.py` 规范化目录 | `backend/app/services/promotion_normalization.py` | 字段级 normalization token 目录（本规范新增结构行级 token 须在此目录显式声明并经加载器校验） |
| 既有裁决 | `docs/review/HMS-PARALLEL-009/未决结构裁决记录.md`、`docs/review/HMS-PARALLEL-011/owner-14项裁决记录.md` | 不新增 JSON 列、不塞 JSON、不猜测、不丢弃 |

> 本规范**不新增表/列/CHECK/索引**，仅把候选中已存在的四类结构键（`aliases`/`sources`/`provenance`/`relations`）映射到 Schema 9 既有四张关系子表。任何 Schema 9 变更均未授权。

## 1. 总体规则

1. 四类结构为 `candidate_json` 的**顶层键**，形态为列表（`aliases: list[str]`，其余 `list[object]`）。
2. 写入语义统一为 **replace**：晋升到目标实体时，先按 `entity_id`（或 `source_entity_id`）删除该实体在目标子表的全部既有行，再插入规范化后的新行 —— 与 `main.apply()` 完全一致（`backend/app/main.py:182-192`）。
3. 规范化失败行为统一为 **block**（`failure_behavior=block`）：类型错误、缺必填字段、枚举越界、范围越界、自引用、引用不存在的来源/目标实体、重复唯一键、JSON 非法 → 候选整体 `blocked`，**不丢弃、不塞 JSON、不猜测、不静默容错**。
4. 仅当四类结构**全部通过校验**时才允许投影写入（dry-run 仅校验不写；沙箱模拟才写 `--sandbox-db` 临时库）。任一结构失败 → 整候选 blocked，零写入。
5. 无规范声明的字段（不在 `shared_entity_fields` / `detail_fields` / `structure_fields` 中的候选键）仍按既有规则 `unmapped_field` blocked（不变）。
6. 四类结构在所有已映射 kind 上通用（universal 表，`Entry` 对所有 entity_type 都携带）；不做 kind 特化。

## 2. aliases → `entity_aliases`

- **目标表**：`entity_aliases`（`backend/schema.sql:5`）：`id INTEGER PRIMARY KEY, entity_id TEXT NOT NULL REFERENCES entities(id) ON DELETE CASCADE, alias TEXT NOT NULL`；索引 `ix_alias_entity`（`schema.sql:18`）。
- **`entity_id` 来源**：注入的已确认目标实体 id（`staging_entity_resolutions` status='confirmed' 单条），不是候选字段。
- **候选输入**：`aliases: list[str]`（`Entry.aliases`，`main.py:127`）。
- **规范化（mirror `main.py:184`）**：
  - 顶层必须为 `list`；非列表 → blocked（`structure_invalid`）。
  - 每个元素必须为 `str`；非 str → blocked。
  - 每个元素 `strip()` 后必须非空；空串按 `apply()` 语义过滤（`filter_blank=true`，不视为错误，与 `main.py:184` `if a.strip()` 一致）。
  - 去重并保持首次出现顺序（`dict.fromkeys`，`main.py:184`）；`dedup_preserve_order=true`。
- **行投影列**：`{entity_id: <target_id>, alias: <stripped>}`。
- **失败行为**：block（仅类型/形态错误；空白过滤不是失败）。

## 3. sources → `entity_sources`

- **目标表**：`entity_sources`（`backend/schema.sql:7`）：`id INTEGER PRIMARY KEY, entity_id TEXT NOT NULL REFERENCES entities(id) ON DELETE CASCADE, source_id TEXT NOT NULL REFERENCES source_references(id) ON DELETE CASCADE, evidence_type TEXT DEFAULT 'explicit', confidence REAL, notes TEXT, UNIQUE(entity_id, source_id)`；索引 `ix_entity_source`（`schema.sql:21`）。
- **候选输入**：`sources: list[SourceLink]`（`Entry.sources`，`main.py:128`；`SourceLink` 模型 `main.py:98-103`）。
- **规范化（mirror `main.py:185` + `SourceLink` 模型）**：
  - 顶层必须为 `list`；非列表 → blocked。
  - 每个元素必须为 `dict`（对象）；非对象 → blocked。
  - `source_id`（必填）：`str`，非空；引用 `source_references(id)` 必须存在，否则 blocked（`fk_ref` 缺失 → `structure_invalid` / 引用不存在来源；与 `apply()` 的 FK 约束一致，`schema.sql:7`）。
  - `evidence_type`（可选，默认 `explicit`）：必须 ∈ `{explicit, inferred, supplement}`（`SourceLink.evidence_type` Literal，`main.py:101`）；越界 → blocked。该值集在 registry `enums` 声明为 `EVIDENCE_TYPES`（见 §7），`normalization=exact`，未知值 block。
  - `confidence`（可选，默认 `null`）：若提供必须为数值且 `0 <= confidence <= 1`（`SourceLink.confidence Field(ge=0,le=1)`，`main.py:102`）；非数值或越界 → blocked。
  - `notes`（可选，默认 `null`）：若提供必须为 `str`；非 str → blocked。
  - 同一候选内 `source_id` 不得重复（`UNIQUE(entity_id, source_id)`，`schema.sql:7`）；重复 → blocked（不依赖 DB 报错，前置校验）。
  - 未声明的额外键 → blocked（与 `Entry` `extra="forbid"` 一致，`main.py:99`）。
- **行投影列**：`{entity_id: <target_id>, source_id, evidence_type, confidence, notes}`，未提供的可选字段写默认值（`evidence_type='explicit'`，`confidence=NULL`，`notes=NULL`），与 `apply()` `model_dump()` 行为一致。
- **失败行为**：block。

## 4. provenance → `field_provenance`

- **目标表**：`field_provenance`（`backend/schema.sql:8`）：`id INTEGER PRIMARY KEY, entity_id TEXT NOT NULL REFERENCES entities(id) ON DELETE CASCADE, field_path TEXT NOT NULL, source_id TEXT NOT NULL REFERENCES source_references(id) ON DELETE CASCADE, evidence_type TEXT DEFAULT 'explicit', notes TEXT`；索引 `ix_field_provenance_entity`（`schema.sql:22`）。
- **候选输入**：`provenance: list[Provenance]`（`Entry.provenance`，`main.py:129`；`Provenance` 模型 `main.py:104-109`）。
- **规范化（mirror `main.py:186-188` + `Provenance` 模型）**：
  - 顶层必须为 `list`；非列表 → blocked。
  - 每个元素必须为 `dict`；非对象 → blocked。
  - `field_path`（必填）：`str`，`strip()` 后非空（`apply()` 显式校验，`main.py:187`），长度 `1..200`（`Provenance.field_path Field(min_length=1,max_length=200)`，`main.py:106`）；空/超界 → blocked。
  - `source_id`（必填）：`str`，非空；引用 `source_references(id)` 必须存在，否则 blocked。
  - `evidence_type`（可选，默认 `explicit`）：∈ `EVIDENCE_TYPES`；越界 → blocked。
  - `notes`（可选，默认 `null`）：`str` 或 null；非 str → blocked。
  - 未声明额外键 → blocked（`extra="forbid"`，`main.py:105`）。
  - `field_provenance` 无 UNIQUE 约束（schema.sql:8），允许同 `(entity_id, field_path, source_id)` 重复行 —— 与 `apply()` 行为一致，不做去重。
- **行投影列**：`{entity_id: <target_id>, field_path, source_id, evidence_type, notes}`。
- **失败行为**：block。

## 5. relations → `entity_relations`

- **目标表**：`entity_relations`（`backend/schema.sql:16`）：`id INTEGER PRIMARY KEY, source_entity_id TEXT NOT NULL REFERENCES entities(id) ON DELETE CASCADE, target_entity_id TEXT NOT NULL REFERENCES entities(id) ON DELETE CASCADE, relation_type TEXT NOT NULL, direction TEXT DEFAULT 'directed', metadata TEXT DEFAULT '{}'`；索引 `ix_relation_source` / `ix_relation_target`（`schema.sql:19-20`）。
- **`source_entity_id` 来源**：注入的目标实体 id（不是候选字段）。
- **候选输入**：`relations: list[Relation]`（`Entry.relations`，`main.py:130`；`Relation` 模型 `main.py:110-115`）。
- **规范化（mirror `main.py:189-192` + `Relation` 模型）**：
  - 顶层必须为 `list`；非列表 → blocked。
  - 每个元素必须为 `dict`；非对象 → blocked。
  - `target_entity_id`（必填）：`str`，非空；必须 ≠ 目标实体自身 id（`apply()` 自引用拒绝，`main.py:190` `r.target_entity_id==eid` → fail）；引用 `entities(id)` 必须存在，否则 blocked。
  - `relation_type`（必填）：`str`，`strip()` 后非空（`apply()` 校验，`main.py:190`），长度 `1..60`（`Relation.relation_type Field(min_length=1,max_length=60)`，`main.py:113`）；空/超界 → blocked。
  - `direction`（可选，默认 `directed`）：∈ `{directed, bidirectional}`（`Relation.direction` Literal，`main.py:114`）；越界 → blocked。值集在 registry `enums` 声明为 `RELATION_DIRECTIONS`（见 §7）。
  - `metadata`（可选，默认 `"{}"`）：经 `json_field` 规范化（必须为对象或数组的 JSON 字符串或对象，禁止 NaN/Infinity，`main.py:143-149,191`）；非法 → blocked。规范化后存 JSON 字符串。
  - 未声明额外键 → blocked（`extra="forbid"`，`main.py:111`）。
- **行投影列**：`{source_entity_id: <target_id>, target_entity_id, relation_type, direction, metadata}`。
- **失败行为**：block。

## 6. 校验时机与失败行为汇总

| 校验维度 | 时机 | 失败码 | 失败行为 |
|---|---|---|---|
| 顶层不是 list | dry-run / 沙箱预演 | `structure_invalid` | block |
| 行元素类型错误（非 str / 非 dict） | 同上 | `structure_invalid` | block |
| 必填字段缺失 / 空值 | 同上 | `structure_invalid` | block |
| 枚举越界（evidence_type / direction） | 同上 | `structure_invalid` | block |
| 数值范围越界（confidence / 长度） | 同上 | `structure_invalid` | block |
| JSON 非法（metadata） | 同上 | `structure_invalid` | block |
| 引用不存在来源（source_id） | 同上（需连接目标库只读） | `structure_invalid` | block |
| 引用不存在目标实体（target_entity_id） | 同上 | `structure_invalid` | block |
| 自引用关系（target == self） | 同上 | `structure_invalid` | block |
| 唯一键重复（entity_sources UNIQUE） | 同上 | `structure_invalid` | block |
| 未声明额外键 | 同上 | `structure_invalid` | block |

- 任一失败 → 候选 `review_decision=blocked`，零审计行、零写入（与 `tools/promote_staging_to_formal.py` 既有 blocked 路径一致）。
- dry-run（`build_report`）：只读校验，不写；`--sandbox-db` 模拟：校验通过后才投影写入临时沙箱库。
- 引用存在性校验依赖目标库只读连接：dry-run 用 `--formal-db`（或沙箱只读连接），沙箱模拟用沙箱库只读连接；无目标库连接时无法做 FK 存在性校验 → 该维度降级为「仅格式校验，引用存在性未验证」，但仍 blocked 其它维度错误（记录在报告 `normalization_errors`/blockers，不猜测）。

## 7. registry 承接（v1.3.0）

在 `backend/app/services/promotion_mapping_registry.json`：

1. `registry_version` 由 `1.2.0` bump 至 `1.3.0`；`schema_version` 保持 `9`（不改 Schema）。
2. 新增顶层 `structure_fields` 对象，键为 `aliases`/`sources`/`provenance`/`relations`，每个声明：`target_table`、`entity_ref_column`、`cardinality`、`row_shape`（`scalar_list`/`object_list`）、`write_semantics`（`replace`）、`normalization_version`、`failure_behavior`、`source`、`fields`（行内字段声明：`target_column`/`type`/`nullable`/`normalization`/`normalization_version`/`input_type`/`target_type`/`failure_behavior`/`source`/`required`/`default`/`max_length`/`fk_ref`/`reject_self_ref`）、以及 `dedup_preserve_order`/`filter_blank`/`unique`/`scalar_field`（按结构需要）。
3. `enums` 新增 `EVIDENCE_TYPES`（`explicit`/`inferred`/`supplement`）与 `RELATION_DIRECTIONS`（`directed`/`bidirectional`）：`version=1.0.0`、`source_ref=main_apply`、`normalization=exact`、`unknown_value_failure_behavior=block`。二者无对应 `main` 顶层常量（来源为 `SourceLink`/`Provenance`/`Relation` 的 Literal），故漂移校验只校验声明完整性，不与运行时常量比对（加载器对无 `main` 属性的枚举跳过漂移比对，与既有 `test_new_enum_must_be_declared_before_use` 一致）。
4. 加载器 `promotion_mapping._validate` 新增 `structure_fields` 完整性校验：target_table/entity_ref_column/行内字段 target_column 必须存在于 `schema.sql`；`normalization` token 必须在 `promotion_normalization.SUPPORTED_NORMALIZATIONS`（含新增的结构行级 token）；`input_type`/`target_type` 与 token 目录一致；引用的枚举必须已声明；`fk_ref.table/column` 必须存在于 schema；`failure_behavior=block`；`source` 必须在 `sources`。
5. `promotion_normalization` 新增行级 normalization token 并在目录声明：
   - `str_nonempty`（`strip` 后非空）—— `field_path` / `relation_type`；input/target = `str`/`str`。
   - `real_unit_range`（`0<=v<=1` 的数值，`bool` 排除）—— `confidence`；input/target = `number`/`number`。
   - 既有 `strip`/`str`/`json_field`/`enum(...)` 复用。
6. `classify_candidate_fields` 把四类结构键视为「已映射」（不再落入 `unmapped_field`）；结构合法性由 `promotion_normalization.normalize_structures` 单独校验并产出 `structure_invalid` blockers。
7. `get_kind_mapping` 不合并结构字段到 `field_mapping`（保持标量字段映射不变，避免影响既有 diff / 投影逻辑）；结构映射通过 `pm.get_structure_fields()` 单独暴露。

## 8. 沙箱模拟器投影（Q-U08 承接，仅 `--sandbox-db`）

- 在 `tools/promote_staging_to_formal._write_promotion` 中，标量字段写入成功后，对校验通过的四类结构按 replace 语义投影：`DELETE FROM <table> WHERE <entity_ref_column>=?` 再批量 `INSERT`。
- 仅写入显式 `--sandbox-db` 临时库；**绝不触正式库**；受保护路径门禁（退出码 5）与 approval_reference 门禁（退出码 7）优先级不变。
- 投影前已在 `_evaluate_candidate` 完成全部结构校验（含 FK 存在性，用沙箱只读连接）；校验未通过的候选不会进入 `_write_promotion`（decision=blocked → not_applied）。
- 保留既有不变量：`no_op`（同幂等键同内容）、`conflict_409`（同键不同内容）、注入失败 `ROLLBACK` 无半态、备份恢复、门禁 5/8/3 测试全部通过回归。
- 若投影实现遇到本规范未明确的规则，记录为未决问题（§10），只实现规范明确部分，不自行扩展。

## 9. 测试承接

- registry 加载器：`structure_fields` 完整性、漂移、未知 token、引用未声明枚举/不存在 schema 列/不存在 fk_ref 表 → `RegistryError`。
- `normalize_structures`：四类结构合法通过；非法（非列表/非 str/非 dict/缺必填/枚举越界/范围越界/JSON 非法/自引用/重复唯一键/额外键）→ 对应错误；空白 alias 过滤不报错。
- `classify_candidate_fields`：四类结构键不再出现在 unmapped；无规范字段仍 unmapped。
- 模拟器（`--sandbox-db`）：合法结构投影到四张子表并可查询验证；非法结构 blocked、零写入、零审计行；既有 no_op/409/ROLLBACK/备份恢复/门禁回归不变。
- dry-run（`build_report`）：结构错误进入 blockers；不写。

## 10. 未决问题（交 DSH→ChatGPT，不自行决定）

1. **空白 alias 处置**：本规范按 `main.apply()` 语义过滤空白 alias（不报错）。是否应改为「空白 alias 也 blocked」以强化「不丢弃」？需 owner/ChatGPT 裁决；当前实现 mirror apply（过滤）。
2. **`entity_sources` 同候选重复 `source_id`**：本规范按 schema `UNIQUE(entity_id, source_id)` 前置 blocked。是否允许「后者覆盖前者」的静默去重？需裁决；当前 blocked。
3. **`field_provenance` 是否应去重**：schema 无 UNIQUE，本规范允许重复行（mirror apply）。是否应加候选内去重？需裁决；当前不去重。
4. **FK 引用存在性在无目标库连接（纯 dry-run 无 `--formal-db`）时的处置**：本规范降级为「仅格式校验，引用存在性未验证」并在报告标注。是否应改为「无目标库即 blocked」？需裁决；当前降级标注。
5. **`metadata` 规范化后是否要求必须是对象（`{}`）而非数组**：`json_field` 允许对象或数组（`main.py:147`）。`Relation.metadata` 语义上应为对象。是否收紧为仅对象？需裁决；当前允许对象或数组（mirror `json_field`）。
6. **四类结构是否需要 kind 级特化**（如某些 entity_type 不允许 relations）：当前规范对所有 kind 通用。需裁决；当前不特化。

> 以上未决问题不阻塞 v1.0.0 规范落地（均取 mirror `apply()`/Schema 的保守值），但落地实现以「仅规范明确部分」为准，未决项不在本阶段实现。
