# P0 当前架构审查

审查对象为本地 `HMS-Creative-Engine-0.6.0` 工作树。当前 HEAD 为 `8eb9cfffa95da7de7f3c5686a50397a259cf83a4`，分支为 `feature/0.6.0-profession-routes`。本轮只读检查源码、Schema、迁移实现、测试和文档，未连接正式数据库、未复制数据库、未执行迁移。

## 工程概况

后端版本常量和前端包版本仍显示 `0.5.0-dev`。项目使用 FastAPI 0.141.1、Uvicorn 0.52.1、Pydantic 2.13.4、React 19.1.0、TypeScript 5.8.3、Vite 6.4.6。当前树已包含 0.6.0 A-I、0.7.0 A-E 的提交和交付文档。工作区在审查开始时干净。由于本地网络不可用，本轮没有重新验证 GitHub 远端。

## 数据库结构

源码声明 SQLite Schema 8。`backend/app/main.py` 的 `TABLES` 汇总 31 张业务表。核心表包括 `entities`、`character_profiles`、`professions`、`skills`、`equipment`、`attribute_definitions`、`rule_sets`、`entity_versions` 和 `entity_relations`。来源追踪使用 `source_references`、`entity_sources`、`field_provenance`。职业成长使用 `profession_stages`、`profession_stage_growth`、`profession_stage_transitions`、`profession_mechanics_state`、`profession_mechanics_versions`。人物历史使用 `character_snapshots`、`snapshot_attribute_values`、`character_snapshot_context`、`growth_events`、`character_professions`、`character_profession_stages`、`character_skill_instances`、`character_equipment_instances`。

主键以各表的 `id` 或复合键为主。外键集中连接实体目录、来源、职业职阶、人物实例、快照和属性。索引覆盖实体类型和名称、关系两端、来源关系、快照章节和职业历史版本。JSON 扩展字段存在于实体 metadata、人物扩展、职业成长规则、技能前置条件、装备效果、历史快照和 `plan_json`。路线 `route_graph` 与副职业 `secondary_profile` 存放在职业版本 JSON 中，未新增表。

`storage.py` 使用临时 candidate 库升级，验证完整性和外键后用 SQLite backup 发布。升级前保存备份，`prepare_upgrade.py` 复制到新目录，不在原地迁移。正式数据库未读取。

```mermaid
erDiagram
  ENTITIES ||--o| CHARACTER_PROFILES : has
  ENTITIES ||--o| PROFESSIONS : has
  ENTITIES ||--o| SKILLS : has
  ENTITIES ||--o| EQUIPMENT : has
  ENTITIES ||--o{ ENTITY_VERSIONS : versions
  ENTITIES ||--o{ ENTITY_RELATIONS : relates
  ENTITIES ||--o{ ENTITY_SOURCES : cited_by
  SOURCE_REFERENCES ||--o{ ENTITY_SOURCES : cites
  SOURCE_REFERENCES ||--o{ FIELD_PROVENANCE : supports
  PROFESSIONS ||--o{ PROFESSION_STAGES : stages
  PROFESSION_STAGES ||--o{ PROFESSION_STAGE_GROWTH : grows
  CHARACTER_PROFILES ||--o{ CHARACTER_SNAPSHOTS : snapshots
  CHARACTER_SNAPSHOTS ||--o{ SNAPSHOT_ATTRIBUTE_VALUES : values
  CHARACTER_PROFILES ||--o{ GROWTH_EVENTS : events
  CHARACTER_PROFILES ||--o{ CHARACTER_SKILL_INSTANCES : skills
  CHARACTER_PROFILES ||--o{ CHARACTER_EQUIPMENT_INSTANCES : equipment
  CHARACTER_SNAPSHOTS ||--o| CHARACTER_SNAPSHOT_CONTEXT : context
```

## 模块和功能

`main.py` 集中提供实体 CRUD、来源、快照、成长、批量导入和章节状态接口。`character_snapshots.py` 校验快照与属性状态。`character_growth.py` 保存职业、技能、专长、装备实例和成长事件。`character_state.py` 提供按章节读取的统一状态，但完整事件重放仍有限。`character_calculation.py` 执行声明式计算和来源追踪。`mechanics.py` 管理职阶 DAG、成长、版本和恢复。`profession_routes.py` 管理可视化路线设计。`secondary_professions.py`、`ability_import.py`、`growth_import.py` 提供 JSON/CSV 批量模型和事务预览。`canon_import.py` 管理原著候选、证据等级和核验状态。`storage.py` 管理 Schema 8 升级、备份、恢复和完整性。

前端由 `App.tsx` 统一导航。`CharacterEngine.tsx` 提供人物快照、职业、能力、成长时间线和计算。`Mechanics.tsx` 编辑普通职业成长。`ProfessionRoutes.tsx` 提供路线画布。`SecondaryProfessions.tsx` 提供副职业编辑。`AbilityImport.tsx` 提供能力定义和批量导入。`CanonImport.tsx` 和 `CanonEvidence.tsx` 提供原著候选及来源证据界面。

真正可用的功能包括实体 CRUD、路线保存刷新、副职业批次、能力批次、成长事件、快照和临时数据库回归。复杂技能效果、装备联动、完整副职业路线、任意章节精确重放和外部原著来源核验仍未完成。

## 长期方向差距

| 方向 | 状态 | 依据 |
|---|---|---|
| 原著与原创统一模型 | 部分实现 | entities 的 entity_type、source_type、canon_status |
| UNKNOWN 四态 | 部分实现 | 属性有多种未知状态，但没有产品级统一枚举 |
| CANON/INFERENCE/SIMULATION | 部分实现 | 来源、证据等级和计算资格已有，统一领域类型未形成 |
| 原著与同人管理 | 部分实现 | source_type 支持，审核流程有限 |
| 同人认可和版本 | 部分实现 | canon_status、entity_versions 存在，缺少专门审核流程 |
| Continuity/Timeline/World State | 部分实现 | growth_events、snapshots、state_at 已有，连续性冲突模型缺失 |
| 人物完整度 L0-L4 | 未实现 | 未发现对应字段或服务 |
| 完整度与模拟能力独立评估 | 未实现 | 未发现双评分模型 |
| 统一人物状态模型 | 部分实现 | character_state.py 已返回章节状态，复杂重放有限 |
| 规则继承和覆盖 | 部分实现 | rule_sets、职业历史和 JSON 扩展存在，统一解析未完成 |
| 完整成长模拟 | 部分实现 | 职业、事件、快照和计算追踪存在，复杂联动缺失 |

## 架构风险

1. 实体专属表、实例表和 JSON detail 形成多层能力定义，字段规范尚未统一。
2. 属性在属性字典、快照、计算输入和 JSON 效果中有多种表示。
3. 当前状态和历史快照由不同服务提供，完整重放未覆盖所有职业、能力失效和装备替换。
4. 来源级和字段级证据存在，但模拟、推导和原著输入仍需更统一的领域边界。
5. JSON 扩展没有统一版本 registry。
6. 路线设计和 mechanics plan_json 需要持续保持设计与可执行规则的边界。
7. `main.py` 承担较多业务编排，继续扩展会增加耦合。

## 建议

保留 Schema 8、staged storage、entities/source/field_provenance/entity_versions、snapshots、growth_events、character_state、mechanics 历史版本和现有批量预览事务模式。

优先扩展统一 `StateAtChapter` 领域模型、能力生命周期、连续性冲突和人工裁决、JSON 扩展版本校验，以及完整度和模拟准备度两个独立评估维度。暂不进行 Schema 9 或大规模表重构，先在服务层稳定模型。

## 结论

源码确认当前已经具备职业路线、副职业、能力导入、跨职业获取、人物面板、成长事件和按章节状态的基础。文档记录的未来目标中，完整连续性、完整度评估和复杂成长模拟尚未实现。推测部分仅用于差距分析，不能视为已有功能。文档生成没有修改程序、数据库或 Git 历史。
