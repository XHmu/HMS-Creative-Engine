# PILOT 资料质量工具

## 统一只读审计入口

运行 `python tools/run_quality_audits.py <临时数据库或审查包目录>`。工具汇总技能装备映射、人物成长和导入契约审计，并输出一份 JSON。SQLite 输入会将导入契约审计标记为 `not_applicable`，JSON 或审查包目录可运行导入审计。公共 `data` 路径会被拒绝。工具不写入、不修复、不导入，`unknown` 和 `pending_review` 不视为通过。全部适用审计通过时返回 0，存在待审核项或审计失败时返回 2。

## 单项审计

```powershell
python tools/audit_ability_equipment_mapping.py --database <临时hms.db>
python tools/audit_character_growth.py <临时hms.db>
python tools/audit_growth_replay.py <临时hms.db>
python tools/audit_provenance_completeness.py <临时hms.db>
python tools/audit_import_review_contract.py <JSON或临时审查包目录>
```

所有命令只读。正式 `data` 路径必须先复制到临时目录，不能直接作为输入。

## 审核队列

```powershell
python tools/build_review_queue.py <audit-1.json> <audit-2.json> --output <临时review-queue.json>
```

队列按 blocker、missing、pending_review、unknown、not_provided 排序，保留原始 finding 和来源报告。工具不把未知状态改成批准或拒绝。

## 审查包

默认只输出清单：

```powershell
python tools/package_codex_review_bundle.py --manifest <临时manifest.json>
```

创建 ZIP 必须显式指定位于 `HMS-Temp-Data` 下的输出路径：

```powershell
python tools/package_codex_review_bundle.py --output <HMS-Temp-Data下的review.zip>
```

审查包排除数据库、RAW、依赖缓存、`.venv`、`node_modules`、公共 `data` 和凭据。工具不会提交、推送或修改原始文件。

这些工具只用于交付包审查和 `HMS-Temp-Data` 临时库验证，不修改 `data/hms.db`，不执行正式导入，也不覆盖原始 ZIP。

## 当前路径

源码目录是 `D:\Documents\HMS-Creative-Engine\HMS-Creative-Engine-0.6.0`。

当前临时数据目录是 `D:\Documents\HMS-Creative-Engine\HMS-Temp-Data\pilot-001-100`。

## 预览交付包

```powershell
python tools/preview_pilot_import.py "D:\Documents\HMS-Creative-Engine\HMS-Temp-Data\pilot-001-100\HMS-PILOT-001-100-完整数据交付包"
```

输出 JSON 到标准输出。它统计批次记录、重复 ID、职业冲突、字段结构差异、证据缺失和待审核项。正常返回 0，交付包目录缺失返回非零。技能和装备结构差异标记为人工审核，原始记录始终保留。

## 创建临时数据库

```powershell
python tools/import_pilot_temp.py
```

默认读取临时解包目录，创建 `HMS-Temp-Data/pilot-001-100/data/hms.db`。也可以传入交付包目录和目标数据目录。该工具只创建临时数据库，并生成原始记录 JSONL 与职业冲突报告。

## 验证临时数据库

```powershell
python tools/validate_pilot_temp.py
```

输出 integrity_check、foreign_key_check、实体计数、来源覆盖、实例缺口和冲突计数。正常返回 0，数据库缺失返回非零，完整性失败或外键违规返回 2。

## 后续批次

处理 101—150 时，先解包到新的临时目录，例如 `HMS-Temp-Data/pilot-101-150`，再让预览工具读取该批次目录。不要覆盖 001—100 的临时库或原始文件。确认字段、来源、冲突和未知状态后，才能设计新的临时导入映射。正式数据库导入仍需要单独审核和明确授权。

## 状态语义

`unknown/not_provided` 表示交付资料没有提供足够字段，不能解释为“没有该能力”。`manual_review` 表示需要人工审核。投影记录不是独立能力定义、人物能力实例或获取事件。
