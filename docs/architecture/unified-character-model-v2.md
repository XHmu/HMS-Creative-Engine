# 统一人物模型 V2

## 概念层

`CharacterEntity` 是某一连续性中的独立人物。`CharacterIdentity` 保存原名、别名、原型或对应人物关系。`Continuity` 标识原著或同人作品，`Timeline` 标识该连续性中的时间轴。人物状态只属于一个 continuity/timeline 组合。

```text
CharacterEntity
 ├─ Identity / aliases / correspondence
 ├─ Continuity + Timeline
 ├─ Profile
 ├─ CharacterStateAt(chapter)
 │   ├─ profession instances
 │   ├─ ability instances
 │   ├─ attributes/resources
 │   └─ equipment instances
 ├─ Snapshots
 ├─ GrowthEvents
 ├─ Completeness(L0-L4)
 └─ SimulationReadiness
```

不同同人韩萧可以通过 `corresponds_to`、`derived_from` 等关系连接，但关系不能授权状态或能力自动共享。继承原著章节状态必须生成明确的引用基线，之后的同人修改写入自己的时间线。

## 数据状态

每个字段和值都应携带 `value_status`。允许 `KNOWN`、`UNKNOWN`、`NOT_APPLICABLE`、`NOT_YET_REVEALED`、`NOT_RECORDED`、`INFERENCE`、`SIMULATION`。这些状态不可转换为零。`CANON`、`CANON_EXTENSION`、`FANON_ADDITION`、`FANON_OVERRIDE` 是内容性质，不能替代值状态。

## 评估维度

资料完整度 L0-L4 评估记录是否齐全，模拟能力独立评估属性、能力、局部成长、指定范围和完整成长。一个人物可以资料 L4 但模拟能力有限，也可以有高模拟准备度但资料仍缺失。

## 现有映射与差距

现有 `character_profiles`、`character_snapshots`、`growth_events` 可复用。`character_state.py` 是目标 `CharacterStateAt` 的起点，但需补连续性隔离、统一值状态、能力失效和完整事件重放。完整度与模拟评分当前未实现。
