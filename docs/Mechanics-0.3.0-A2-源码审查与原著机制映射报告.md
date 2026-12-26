# HMS Creative Engine 0.3.0 A2 源码审查与原著机制映射报告

**审查日期：** 2026-12-26  
**审查对象：** `HMS-Creative-Engine-0.3.0-A2-source.zip`  
**实际 Git 基线：** `main` @ `a8a4934`  
**前序提交：** `6b4e498`（A2 职业成长配置版本管理）、`f571bf9`（职业资料编辑保留职阶数据）、`7846c57`（0.3.0 职阶与成长编辑器）  
**数据库结构版本：** SQLite `user_version=5`  
**本次操作边界：** 仅在解压副本及临时数据库中检查；未连接或修改 Windows 正式数据库，未修改用户本地工程。

---

## 1. 审查结论

当前最适合继续开发的基线不是最初的 0.3.0 预览 ZIP（`7846c57`），而是包含 A1/A2 提交的完整 A2 源码包，HEAD 为 `a8a4934`。A2 已包含职业成长历史版本、版本冲突保护和前端草稿保护；不能再把这些能力当作尚未实现，也不应从最初 0.3.0 ZIP 覆盖 A2。

本次确认：
- 原始 0.3.0 ZIP SHA-256 与交接文档记录一致：`598CAEEC9DE07B671EC14C9669D7B4CEFD4A2C827D29CAC1AE2CD95AC57B1EB6`。
- A2 ZIP 内含 `.git`，Git HEAD 为 `a8a4934`，保留 `v0.2.0`、`v0.2.1`、`v0.2.2` 标签及其历史。
- A2 数据库结构版本为 5；在版本4的基础上增加职业成长配置状态与历史表。
- A2 后端全套 unittest：21 项通过（Python 3.13.5、临时数据目录）。
- 这不是 Windows Python 3.12 实测，也不是正式环境验收。
- 未执行前端重新构建；解压包不含 `node_modules`。未执行浏览器端到端测试。

**建议：以 A2 `a8a4934` 作为后续开发基线。不要再从 0.3.0 原始 ZIP 开发或覆盖 A2。**

## 2. 代码与数据库现状

### 2.1 已有核心表

基础资料表：
- `entities`
- `entity_aliases`
- `source_references`
- `entity_sources`
- `field_provenance`
- `character_profiles`
- `professions`
- `skills`
- `equipment`
- `attribute_definitions`
- `rule_sets`
- `entity_versions`
- `entity_relations`

职业成长表：
- `profession_stages`
- `profession_stage_growth`
- `profession_stage_transitions`

A2 职业成长版本表：
- `profession_mechanics_state`
- `profession_mechanics_versions`

### 2.2 关键现有字段

`attribute_definitions` 当前已经有：
- `id`、`key`、`name`
- `category`、`data_type`、`unit`
- `default_value`
- `min_value`、`max_value`
- `display_group`、`display_order`
- `is_advanced`

这说明属性定义不是从零开始。但当前 API 只允许创建 `key/name/unit`，前端也只提供这三项。分类、数据类型、范围、默认策略、描述、原著别名、资源 current/max 关系尚未形成完整管理能力。

特别注意：`default_value` 当前 SQL 默认值为文本 `'0'`。这与“未知不能当作零”的原著数据原则存在风险。当前创建 API 显式写入 NULL，但其他写入路径若省略该字段会触发旧默认值。不能把这个字段直接当作人物属性值或可靠默认值使用。

`source_references` 可保存章节、章节标题、位置、引文和备注。`entity_sources`、`field_provenance` 可保存实体级和字段级来源关联。

现有 `evidence_type` 仅为 `explicit / inferred / supplement`，它表示关联/来源类型，**不是研究任务书的 A/B/C/D/E 证据等级**。两者不能混用。

### 2.3 职业成长模型

现有表：
- `profession_stages`：职业定义下的职阶及等级上限；
- `profession_stage_growth`：职阶某等级对某属性的固定数值增量及可选来源；
- `profession_stage_transitions`：职阶间转移、最低等级和互斥组；
- A2 `profession_mechanics_state`：当前配置修订号；
- A2 `profession_mechanics_versions`：不可变 JSON 历史快照。

这已经支持职阶路线和固定成长，不应重建。

当前限制：
- 成长项只有 `amount REAL`，没有效果类型、数值状态、证据等级和有效章节范围；
- 缺少某条成长记录无法区分“未研究/未提供”与“原著明确没有成长”；
- 转职条件主要是最低等级，尚不能表达任务完成、知识、物品、属性门槛等结构化条件；
- 职业阶段是职业定义模板，不是人物实际拥有的职业实例；
- 人物主/副职业实例、职业等级历史和成长事件尚未建模。

### 2.4 其他已有但尚未成为引擎的结构

- `rule_sets` 有规则集名称、父规则集和版本字段，但没有独立规则条目/效果定义表，尚不能执行属性公式。
- `skills` 的前置条件等部分仍以 JSON 字段保存。
- `equipment.attribute_effects_json`、`special_effects_json` 是 JSON 容器，不是统一效果引擎。
- `character_profiles.extra_data` 是通用 JSON，不应继续承载全部人物面板和职业实例。
- `entity_versions` 是实体资料快照，不等于按章节保存的人物面板快照。
- 没有专门的 `character_snapshots`、`snapshot_attribute_values`、`character_professions`、`growth_events` 或 `calculation_runs`。

---

## 3. 原著机制模型到现有工程的映射

| 原著机制概念 | 当前实现 | 审查判断 | 后续处理 |
|---|---|---|---|
| 人物/职业/技能/装备实体 | `entities` + 专属档案表 | 已有基础 | 复用 |
| 原著章节来源 | `source_references` | 基础可用 | 复用并补充字段级证据等级 |
| 字段级来源 | `field_provenance` | 只关联实体字段，证据等级不够 | 增加 A-E `evidence_level`，不要覆盖原 `evidence_type` |
| 七大基础属性定义 | `attribute_definitions` | 有部分字段，缺完整 API/UI | B1 扩展 |
| 衍生/资源/特殊属性 | 同一 `attribute_definitions` | 可以用 `category` 表达，但值实例不存在 | 先完善字典；人物值留到 0.4 |
| 未知/明确零/未提供/推导值 | 无统一数值状态 | 未实现 | 人物快照值模型阶段实现 |
| 人物233章面板快照 | `character_profiles.extra_data` 可塞 JSON，但无结构 | 不适合长期使用 | 0.4 增加快照与快照属性值 |
| 职业定义 | `entities` + `professions` | 已有 | 复用 |
| 职阶及上限 | `profession_stages` | 已有 | 复用 |
| 职业逐级固定成长 | `profession_stage_growth` | 已有基础 | 增加来源/证据/覆盖状态 |
| 分支转职 | `profession_stage_transitions` | 有图结构、最低等级、互斥组 | 逐步扩展条件；不假定所有职业三分支 |
| 职业成长历史 | A2 state/versions | 已实现 | 保留并完善完整性校验 |
| 人物主/副职业 | 无 | 未实现 | 0.4 `character_professions` |
| 人物总等级 | 目前无独立字段 | 未实现 | 快照独立保存，职业合计仅校验 |
| 职业升级/生命升华/种族进化事件 | 无 | 未实现 | 0.4 成长事件模型 |
| 气力资源及阶梯 | 无 | 未实现 | 规则/效果阶段实现 |
| 技能、专长、知识、图纸、装备实例 | 目前只有 skill/equipment 基础表 | 表达不完整 | 先统一效果模型，再按真实数据需要扩展 |
| 固定/百分比/转换/条件效果 | JSON 或无 | 无统一模型 | 规则引擎阶段新增效果模型 |
| 规则集继承 | `rule_sets` | 只有容器，没有规则项 | 后续新增规则条目 |
| 计算来源明细 | 无 | 未实现 | 计算引擎阶段新增 |

---

## 4. 本次测试

执行命令：

```bash
HMS_DATA_DIR=<临时绝对路径> python -m unittest discover -s tests -v
```

运行环境：Python 3.13.5。

结果：**21 tests passed**。

覆盖：
- Foundation API 工作流；
- 职业职阶与成长路线；
- A2 职业成长历史版本与恢复；
- 过期配置提交拒绝；
- 0.3.0 schema 4 → 5 迁移；
- 备份、失败迁移和候选库发布保护；
- 导入/恢复安全；
- 共享数据目录及重启持久化。

注意：
- 有若干 `ResourceWarning` 提示测试连接关闭不够干净，但测试结果通过；后续可清理。
- `test_browser.py` 未纳入本轮21项结果，未执行浏览器 E2E。
- 未在 Python 3.12 / Windows 环境复测。
- 未执行 npm 前端构建。
- 没有触碰正式数据库。

---

## 5. A2 代码中需要注意的缺口

### 5.1 职业成长历史完整性校验存在边界缺口

`mechanics.validate_database()` 检查了 state revision 大于0时最新历史版本是否一致，但以下情况未被明确拒绝：
- state revision 为0，却存在历史版本；
- 存在历史版本，却没有对应 state 记录。

建议在下一次职业安全补丁中补齐双向一致性校验，并增加针对性测试。

### 5.2 成长缺失提示的语义不够精确

当前 `preview()` 只把某个等级“完全没有任何成长记录”列为 `levels_without_growth_data`。如果某级只有力量记录，没有敏捷/耐力记录，系统不会提示其他属性是否缺失。

这不能直接判定为 bug，因为目前系统没有每个等级/属性的研究覆盖状态。后续必须明确：
- 已知数值（包括明确0）；
- 未研究/未提供；
- 原著明确没有成长；
- 不适用。

不能通过简单补零解决。

### 5.3 属性定义管理尚未达到可正式录入原著资料的程度

当前创建属性仅接收名称、key、单位；无法编辑类别、类型、范围、显示分组、说明、原文别名及默认策略。缺少归档/引用保护。

---

## 6. 最小迁移方案建议：Schema 5 → 6（B1 属性字典）

本轮只提出设计，不自动修改数据库。

### 6.1 目标

把现有 `attribute_definitions` 从“可供职业成长选择的简单属性列表”升级为可管理、可溯源的属性字典。暂不实现人物属性值、完整效果引擎或公式。

### 6.2 推荐变更

**A. 对 `attribute_definitions` 增加非破坏性字段：**
- `description TEXT`：有证据支持的定义说明；
- `original_labels_json TEXT NOT NULL DEFAULT '[]'`：原著别名/不同表述，保留原词；
- `default_policy TEXT NOT NULL DEFAULT 'no_default'`：`no_default / explicit_zero / configured_default`；
- `visibility_group TEXT NOT NULL DEFAULT 'basic'`：`basic / advanced / hidden / debug`；
- `is_resource INTEGER NOT NULL DEFAULT 0`：是否资源属性；
- `has_current_max INTEGER NOT NULL DEFAULT 0`：是否需要 current/max 配对；
- `status TEXT NOT NULL DEFAULT 'active'`：`active / archived`，引用过的属性不物理删除。

兼容处理：
- 保留现有 `category`、`data_type`、`unit`、`default_value`、`min_value`、`max_value`、`display_group`、`display_order`、`is_advanced`，不重命名、不删除。
- `default_value` 作为兼容字段保留；新逻辑必须仅在 `default_policy='configured_default'` 时读取它。
- 迁移不得把旧 `default_value='0'` 自动认定为用户明确指定零；所有旧记录默认 `default_policy='no_default'`。

**B. 新增 `attribute_definition_sources`：**
- `attribute_id` FK → `attribute_definitions.id`；
- `source_id` FK → `source_references.id`；
- `evidence_level`：A/B/C/D/E；
- `evidence_type`：explicit/inferred/supplement（保留现有语义）；
- `confidence`、`notes`；
- 唯一约束防止同一属性重复关联同一来源。

这样属性定义也能追溯原著，不需要把属性虚构成普通人物实体。

**C. 在现有来源表增加独立证据等级字段：**
- `entity_sources.evidence_level TEXT`；
- `field_provenance.evidence_level TEXT`；
- 允许值 A/B/C/D/E 或 NULL（旧资料未评级）。
- 不修改现有 `evidence_type` 的语义。

### 6.3 本轮明确不加入

以下概念虽在机制模型中出现，但不应挤入 B1 Schema 6：
- `character_snapshots`、`snapshot_attribute_values`：放到 0.4 人物引擎；
- `character_professions`、`growth_events`：放到 0.4；
- 完整 `effect_definitions` / `effect_instances`：先完成规则条目设计再加；
- 气力阈值表：待确定阈值与奖励来源/时点后作为规则数据导入；
- 生命/体力公式：证据不充分，不能写成硬编码公式。

---

## 7. B1 实施顺序

1. 先为 Schema 6 写迁移设计和 SQL，保留 Schema 5 兼容路径。
2. 更新 `storage.SCHEMA_VERSION`、版本支持集合、旧版本预期表集合及 JSON 导入/导出版本兼容（当前交换格式版本4；新格式应升级到5，并兼容2/3/4）。
3. 为属性定义建立完整 Pydantic 模型与 CRUD API：
   - 创建；
   - 修改；
   - 归档；
   - 查询/过滤；
   - 被职业成长或规则引用时禁止物理删除。
4. 前端增加属性管理页面或在现有属性管理区扩展完整字段。
5. 新增属性来源关联和 A-E 证据等级显示。
6. 添加验证：key 唯一、类型合法、范围合法、单位长度、默认策略一致性、current/max 配对约束、引用保护。
7. 用临时数据库验证 Schema 5 → 6、旧 JSON 2/3/4 导入、导出往返、已有职业成长和 A2 历史不丢失。
8. 在完成前端构建后交付完整源码 ZIP 和升级说明；正式库仍不动。

---

## 8. 下一阶段路线建议

### 当前立即做：B1 属性字典

这是最小且有实际价值的下一步。先让原著属性可以被准确录入、分类、描述、溯源和维护。

### 随后做：B2 数值状态与人物快照

新增按章节保存的韩萧233快照，明确 `known / explicit_zero / unknown / not_provided / derived / temporary_unavailable / not_applicable` 等状态。不要把人物数值直接塞入 `extra_data`。

### 再做：C1 规则与效果

先定义规则条目和效果结构，再录入气力阶梯、职业成长和专长效果。计算引擎只执行证据足够且顺序明确的规则。

### 0.4：人物职业实例与成长事件

主/副职业、职业当前等级、历史等级、进阶任务、生命层次升华、种族进化分别建模。

---

## 9. 最终状态

| 项目 | 状态 |
|---|---|
| 完整 A2 源码包可读取 | 是 |
| Git 基线确认 | 是，`a8a4934` |
| Schema 5 结构审查 | 是 |
| A2 后端自动化测试 | 21/21 通过 |
| Windows Python 3.12 验证 | 未做 |
| 前端重新构建 | 未做 |
| 浏览器 E2E | 未做 |
| 正式数据库操作 | 未做 |
| 原著机制与现有代码映射 | 已完成 |
| Schema 6 迁移方案 | 已提出，尚未实施 |
| B1 代码开发 | 尚未开始 |

**结论：下一次代码迭代应从 A2 `a8a4934` 开始，实施 B1 属性字典 Schema 6。最初的 `7846c57` 版本只保留为历史提交，不得覆盖 A2。**
