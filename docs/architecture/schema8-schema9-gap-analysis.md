# Schema 8 / Schema 9 差异审查

## 当前基线

当前分支 `feature/0.6.0-profession-routes`，HEAD `3443ef2`。正式数据库只读核验为 Schema 8、28 张表。工作区已有大量未提交改动，均保留。

## 已有功能

现有 Schema 8、entities、来源、人物快照、成长事件、技能/装备定义和人物持有实例表仍可用。临时工具 `migrate_schema9_temp.py` 可在独立副本将 Schema 8 复制到 Schema 9，目标 62 张表，完整性和外键检查通过。

## 缺失功能

正式服务尚未实现 Schema 9 catalog 26 表的业务写入、continuity/entity_context、source_documents/document_chapters、observations、narrative events、acquisition、lineage、staging CAS 修订和 `/api/v2` 合同。

## 风险

正式启动器仍按 Schema 8 逻辑运行。直接接入 Schema 9 需要模式识别、旧 API 兼容和正式/临时路径隔离。当前未接入正式自动迁移，也未修改正式库。

## 决策状态

本轮只完成差异记录和临时迁移验证。后续实现应继续使用独立临时数据库，逐模块添加 v2 服务和测试。
