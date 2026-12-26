# Mechanics 0.3.0 B1：属性字典

## 目标

在现有 A2 工程上完善 `attribute_definitions` 的管理能力，使原著属性可被分类、描述、溯源和安全维护。本阶段不实现人物属性值、人物快照或完整计算公式。

## Schema 6 变更

新增两张表：

### `attribute_definition_metadata`
扩展既有属性定义而不重建旧表，保存：
- 描述；
- 原著别名 JSON；
- 默认值策略；
- 显示可见性；
- 是否资源属性；
- 是否具有当前值/上限配对；
- 启用/归档状态。

### `attribute_definition_sources`
保存属性定义与原著来源之间的关系：
- 来源 ID；
- 证据等级 A/B/C/D/E；
- 来源关系类型 explicit/inferred/supplement；
- 可信度；
- 备注。

原有 `attribute_definitions` 列全部保留。旧版 `default_value` 的 SQL 默认值 `0` 不会自动解释为明确零；旧属性迁移时统一采用 `default_policy=no_default`。

## API

- `GET /api/mechanics/attributes?include_archived=true|false`
- `POST /api/mechanics/attributes`
- `PUT /api/mechanics/attributes/{attribute_id}`
- `POST /api/mechanics/attributes/{attribute_id}/archive`

不提供物理删除。属性被职业成长引用后，内部 key 不允许修改；归档不删除已有成长引用。

## 约束

- `no_default` 不允许设置默认值；
- `explicit_zero` 仅用于数值属性，且零必须在属性范围内；
- `configured_default` 必须有合法默认值；
- `has_current_max` 仅适用于资源属性；
- 资源分类与资源标记保持一致；
- 属性来源证据等级使用 A-E，原有 `evidence_type` 仍表示 explicit/inferred/supplement，不混为一谈。

## 明确不在 B1 范围

- 人物快照和人物属性值；
- 主/副职业实例；
- 成长事件；
- 气力阶梯计算；
- 生命/体力通用公式；
- 技能、专长、装备完整效果引擎。

这些将在 B2、C 阶段按证据和实际需求继续设计。
