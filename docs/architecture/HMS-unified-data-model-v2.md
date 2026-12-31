# HMS 统一数据模型 V2

## 概念 ER 图

```mermaid
erDiagram
  CONTINUITY ||--o{ TIMELINE : contains
  CHARACTER ||--|| CHARACTER_IDENTITY : has
  CHARACTER }o--|| CONTINUITY : belongs_to
  CHARACTER ||--o{ CHARACTER_SNAPSHOT : records
  CHARACTER ||--o{ GROWTH_EVENT : changes
  CHARACTER ||--o{ ABILITY_INSTANCE : owns
  ABILITY_DEFINITION ||--o{ ABILITY_INSTANCE : defines
  ACQUISITION_EVENT ||--o{ REWARD : grants
  ACQUISITION_EVENT }o--o{ ABILITY_INSTANCE : creates_or_changes
  SOURCE_REFERENCE ||--o{ FIELD_PROVENANCE : supports
  RULE_VERSION ||--o{ ABILITY_DEFINITION : governs
  RULE_VERSION ||--o{ CHARACTER_SNAPSHOT : evaluates
```

## 主要实体

| 实体 | 关键字段 | 关系 |
|---|---|---|
| Continuity | id, type, source_ref, version | 拥有 timelines |
| Timeline | id, continuity_id, parent_timeline_id | 隔离人物状态 |
| Character | id, continuity_id, timeline_id, status | 快照、事件、能力实例 |
| CharacterSnapshot | character_id, chapter/time, values, rule_version | 历史只读记录 |
| GrowthEvent | character_id, chapter, kind, before/after, source | 多奖励 |
| AbilityDefinition | id, kind, terms, rule_version | 定义能力 |
| AbilityInstance | id, character_id, definition_id, lifecycle, state | 关联获取事件 |
| AcquisitionEvent | actor, chapter, method, source, evidence | 生成奖励 |
| Provenance | target, field_path, source_id, grade, status | 字段追溯 |
| RuleVersion | id, parent, content_type, approval, execution_eligibility | 规则继承 |

现有 Schema 8 的 `entities`、来源、职业、快照、成长事件、技能/装备定义和实例表对应上述部分实体。Continuity、Timeline、通用 AcquisitionEvent/Reward、评分实体目前没有独立表，属于建议设计。

## 兼容与回滚

先用 `metadata`、`state_json` 和 JSON v7 可选字段承载新概念，并在导入器中忽略未知字段但保留原文。需要 SQL 查询或强外键时再评估 Schema 9。迁移应复制到 candidate 库、校验外键和 JSON、备份原库、成功后原子替换，失败保留原库字节不变。
