# 统一规则来源与审核 V2

## 独立维度

| 维度 | 示例 |
|---|---|
| 内容性质 | CANON、CANON_EXTENSION、FANON_ADDITION、FANON_OVERRIDE、INFERENCE、SIMULATION |
| 来源核验 | unverified、transcribed、verified、disputed、rejected |
| 审核状态 | proposed、under_review、accepted、rejected、deprecated |
| 执行资格 | reference_only、simulation_only、eligible_for_canon_input、active_rule |
| 证据等级 | A、B、C、D、E |

同人来源即使被 accepted，也保留 FANON_* 性质。来源核验不能替代字段级证据，审核状态不能自动赋予计算资格。

## 流程

```text
发现原著空缺 -> 收集来源 -> 记录原始机制 -> 分析共同点/差异
-> 提出 HMS 改编 -> 用户审核 -> 认可版本 -> 规则执行资格
-> 计算引擎引用 -> 后续修订/废弃
```

一个来源可以拆成多个机制，一个机制可以引用多个来源。每次改编保存原始机制、HMS 采用方式、差异、理由、审核人和版本。引用记录不表示版权授权。

## 现有映射

`source_references`、`entity_sources`、`field_provenance`、`canon_import.py` 已支持来源和字段证据，`entity_versions` 可保存版本。当前缺少统一内容性质枚举、审核状态机和规则执行资格服务。建议先在服务层和 JSON 扩展中实现，避免直接改 Schema 8。
