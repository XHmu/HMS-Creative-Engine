# P0 实施计划 V2

以下是基于当前源码的增量顺序，不代表已实现功能。

| 阶段 | 目标 | 主要模块 | 验收 |
|---|---|---|---|
| P0-A | 稳定统一状态与值状态 | character_state、snapshots、provenance | 同一人物按章节重建，未知不变零，来源可追溯 |
| P0-B | 能力生命周期与事件奖励 | character_growth、ability_import、CharacterEngine | 定义/实例/事件分离，永久/临时/装备依赖/失效正确 |
| P0-C | 连续性和时间线隔离 | 新服务层、entity_relations、JSON v7 | 原著与同人同名人物状态完全隔离，可继承并分叉 |
| P0-D | 规则来源审核 | canon_import、provenance、mechanics | CANON/FANON/INFERENCE/SIMULATION 及审核、执行资格独立 |
| P0-E | 完整度和模拟准备度 | 新评估服务、前端面板 | L0-L4 与模拟等级独立显示，缺口可解释 |
| P0-F | 迁移评估 | storage、prepare_upgrade | 只有服务层无法保证约束时才提出 Schema 9，完成回滚演练 |

## 处理建议

- **直接复用**：entities、source_references、field_provenance、entity_versions、snapshots、growth_events、mechanics 历史版本、批量预览事务。
- **增量扩展**：character_state、能力实例生命周期、来源审核模型、JSON 扩展 registry、前端来源和状态显示。
- **需要评估重构**：`main.py` 业务编排逐步拆到领域服务，能力定义与获取事件之间建立明确服务契约。
- **暂时保留**：职业路线编辑器与副职业编辑器。职业路线只描述职业结构，不能作为人物全部能力来源。
- **尚未实现**：Continuity/Timeline 独立模型、通用奖励模型、L0-L4、模拟准备度、完整世界状态。

## 测试计划

每阶段先运行相关 unittest，再运行前端 TypeScript/Vite 和必要 Chromium 流程。所有数据库测试使用临时目录。高风险阶段增加来源隔离、历史快照不变、迁移失败回滚和正式数据库路径防护检查。

## 主要风险

直接升级 Schema 可能破坏 JSON v7 和旧快照。职业路线与成长规则 JSON 已有历史兼容约束。连续性若只放在 metadata 中会缺少外键约束，因此应先稳定服务契约和导入导出，再决定是否需要 Schema 9。
