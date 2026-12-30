# 统一能力模型 V2

## 三层关系

```text
AbilityDefinition 1 ──< AbilityInstance >── 1 CharacterEntity
AbilityInstance  >──< AcquisitionEvent
AcquisitionEvent 1 ──< Reward
```

`AbilityDefinition` 描述技能、专长、职业知识或特殊能力的规范名称、专用字段、适用规则和效果版本。装备仍保留 `EquipmentDefinition` 的耐久、品质和槽位字段，但可以通过统一奖励接口授予人物。`AbilityInstance` 保存等级、当前效果、生命周期、适用规则和所属连续性。`AcquisitionEvent` 保存人物、章节、获取方式、来源人物/道具/任务、证据和奖励列表。

## 生命周期与效果

能力实例应明确 `permanent`、`equipment_dependent`、`temporary`、`expired`，并记录失效章节或条件。计算引擎只读取当前连续性、当前章节有效的实例。定义、实例和效果引用必须分别校验，避免通过错误 `effect_ref` 关联其他实例。

## 现有代码映射

现有 `skills`、`equipment` 是定义表，`character_skill_instances`、`character_equipment_instances` 是实例表，`growth_events` 是事件雏形，`ability_import.py` 是导入入口。当前差距是事件奖励仍主要编码在 JSON，定义与实例的多事件关系、职业知识和统一奖励清单尚未形成稳定服务契约。

## 增量方案

先在 JSON v7 扩展中使用稳定的 `definition_ref`、`instance_id`、`acquisition_event_ids`、`lifecycle` 和 `continuity_id`，由服务层强制校验。后续若需要 SQL 外键和多事件查询，再评估 Schema 9，迁移必须可回滚并保留旧 JSON 导入。
