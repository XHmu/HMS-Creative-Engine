# 技能与装备实体映射差异审查

规范文件：`Assets/HMS-Creative-Engine-技能与装备实体映射规范-v1.0.md`

## 当前实现

`backend/app/services/ability_import.py` 支持技能/专长/装备批量导入。现有 `skills`、`equipment`、`character_skill_instances`、`character_equipment_instances` 和成长事件表保持定义、实例、获取历史分离。前端 `AbilityImport.tsx` 支持编辑和批量预览。

## 差异

PILOT 技能和装备投影存在批次结构差异。临时导入保留原始 record_id、source_record_id、章节、证据和批次，并把职业关联缺失标为 unknown/not_provided。未使用名称相似度推断职业关系。

人物拥有实例在交付包中未提供，当前实例统计为 0。该状态表示资料未提供，不代表人物明确没有能力。

## 风险与待审查

技能/装备投影不能直接升级为能力定义、人物实例或获取事件。quality、生命周期、获取方式和复杂效果仍需按规范逐条审核。正式导入前需要 ChatGPT 审查映射词典和证据策略。
