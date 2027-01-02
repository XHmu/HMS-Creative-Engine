# HMS Creative Engine 版本变更记录

本文件只记录产品版本形成时的重要成果，不记录每次内部协调、测试或细小修改。
产品版本采用 `主版本.功能版本.修订版本`，开发中可带 `-dev`；权威当前版本见根目录 `VERSION`，开发基线见 `BASELINE.json`。版本号、Git 分支/提交、任务编号与数据库 Schema 版本彼此独立，不互相替代。日期与提交优先来自可靠 Git 记录及既有交付文档；无法确认之处明确标注“未知”。

## 0.8.2-dev（开发中，未发布）

- 形成日期：2027-01-03（最终候选由 `dev/data-engine-005-integration` 经 owner 授权以 `git merge --ff-only` 快进集成至 Source `dev/parallel-001-integration`，产品源码提交 `265aafc`，`VERSION` 保持 `0.8.2-dev`；未经 owner 实际验收，未创建 Tag/Release）。本节相对 0.6.0 / 0.8.0-dev / 0.8.1-dev 汇总 HMS-DATA-ENGINE-005 的实际业务化成果；并行任务分支 `dev/codebuddy-data-engine-005` 与 `dev/trae-data-engine-005` 原始提交历史保留供审查。
- 新增功能（HMS-DATA-ENGINE-005 任务 A，CodeBuddy）：全书 42,606 条候选资料中的 5,801 条定义类资产（entity_candidate / profession_candidate / ability_candidate / item_candidate）经统一规范化入口 `temp_business.normalize_definition` 映射为可浏览、可查询、可追溯的临时候选业务数据；候选修订优先、原始 payload 仅明确兜底，名称按固定字段优先级归一，未映射字段按具体原因保留。严格按固定分类合同区分人物、职业、普通技能、专长、天赋、职业知识、明确特殊能力（skill/ability_kind）、机械图纸、装备、普通物品、消耗品、材料；同名不同类型独立，跨批次同名不自动合并。已建立 3,523 个实际临时实体（全部 `canon_status=proposed`、`identity_status=candidate`、v1 版本快照与 `import_lineage` 追溯），448 条 blueprint/item/consumable/material 以只读候选业务视图承载（不伪造实体），1,830 条未知/含糊/不支持类别保留待确认及原因。复用 `local_id`、`asset_id`、`reference_candidates` 与来源解析机制，仅 `local_unique` 唯一解析建立 3,424 条 `entity_sources` 与 3,793 条 `source_references`，明确 `parent_profession_id` 建立 19 条 `entity_relations`，歧义不建正式关联。扩展 `/api/entities`、`/api/v2/entities`、`/api/v2/catalog/facets` 的 `business_category` 筛选与候选标记，新增 `/api/v2/temp-business/status|materialize|pending|candidate-view`（正式环境材料化返回 403）。
- 新增功能（HMS-DATA-ENGINE-005 任务 B，TRAE）：Schema 9 候选人物快照、成长事件、获取记录、技能/装备实例映射到现有业务与叙事表；人物业务页可读真实韩萧候选业务记录与 `SNAP-HANXIAO-001` 等原著快照，候选事件/拥有物未审核展示并可追溯原始资产与章节；`frontend/src/CharacterEngine.tsx` 时间线接通候选成长事件与拥有物；`tools/map_candidate_characters.py` 提供隔离库 CLI 映射入口。
- 统一集成修复：由任务 A 定义映射流程正式产出 `cand_` 候选实体稳定回填契约（`temp_business.ensure_candidate_entity_baseline` / `normalize_candidate_baselines`）：保证一类四类实体具备专属类型表行、`entity_context(candidate)` 与 `entity_versions` v1 基线，移除非法 item/blueprint 候选桩及其结构化依赖（保留自由文本叙事事件），归一化候选属性 category 至 `main.check()` 允许值；任务 B 移除临时修复并统一委派该契约，保持候选/未审核/proposed 状态、幂等、不编造 ID 与原著事实。
- 数据兼容/迁移说明：正式库仍为 Schema 8（user_version=8），未迁移、未导入、未启动正式服务；临时库 Schema 9（62 表）隔离副本，42,606 条原始资产及 `asset_id`/`local_id`/原始 payload/`source_refs`/来源定位/`source_row_sha256`/历史修订/审核状态完整保留；无授权正式迁移或正式入库。
- 主要任务与提交：CodeBuddy 阶段 A（`dev/codebuddy-data-engine-005 @ ce48632`）、TRAE 任务 B（`dev/trae-data-engine-005 @ 347d5be`）、本统一集成分支 squash 提交；外部 ChatGPT 已完成 R1 源码检查与真实全书资产独立数据库重建认可，owner 实际验收待进行。
- 已知重要限制：448 条 blueprint/item/consumable/material 为只读候选业务视图而非数据库实体；1,830 条未知/含糊/不支持类别待确认；候选来源证据为 `unverified` 临时候选证据；0.8.0-dev 已知限制（高精度小数、搜索/查看按钮通用交互、界面美化等暂缓事项）继续适用。
- 限定修复（HMS-DATA-ENGINE-005-R1，2027-01-03，仍为 0.8.2-dev 开发候选；针对外部 ChatGPT 独立确认的缺陷，不扩大范围）：
  - 任务 A（业务字段写入）：修复基线占位记录先写入导致 `_write_entity` 的 `INSERT OR IGNORE` 被忽略的问题，改为基线契约 + UPDATE/UPSERT 写入专属类型表；995 个技能全部写入 `skills.skill_category`（skill 256 / perk 269 / talent 46 / knowledge 112 / power 312，与 `ability_definition_context` 一致），15 个有明确原著品质的装备写入 `equipment.quality`（其余 376 保持 NULL 未知，不编造），40 个有明确体系/分类的职业写入 `professions.profession_category`（其余保持 NULL），2,035 个人物写入 `character_profiles.extra_data` 候选来源与分类信息；业务表、扩展表与 metadata 分类一致。
  - 任务 B（审核修订同步）：定义、人物快照、成长事件、获取事件、能力/物品实例统一读取最新 `staging_asset_revisions.candidate_json`（原始 `original_payload_json` 仅作缺失字段兜底并保持不可变证据）；审核 disposition 反映到实体状态/元数据与叙事记录：accepted 更新名称/内容并按来源标记 verified，rejected/duplicate/unsupported 定义实体归档（metadata `candidate_status` 记录处理状态）、快照/拥有物/获取投影退出人物面板、叙事事件标记 rejected/superseded 并在人物面板隐藏；用户独立编辑（`current_version>1` 或 `user_edited`）不被覆盖，历史修订、稳定关联 ID 与修订来源追溯（`import_lineage` + metadata `source_revision`）保留。
  - 任务 C（重复映射与同名关联）：`entity_aliases` 写入改为存在性检查并在归一化时清理候选重复别名（真实全书 546 条总行=546 条去重后，连续重复执行不增长；不再出现 545→1085 重复）；`entity_sources`/`entity_relations`/`character_snapshots`/`narrative_*`/`acquisition_*` 重复执行行数不变；定义引用优先明确 `definition_id`/`asset_id`/`local_id` 等稳定标识，同名多候选按预期业务族过滤且不再默认取第一个，同名不同类别保持独立——「高燃弹药」图纸保留只读候选视图、装备映射为 `equipment` 实体且互不合并，歧义目标保留待确认原因。
  - 任务 D（人物快照第二结构）：兼容 `character_name/chapter/level` 旧结构与 `subject/chapter_number/panel` 新结构，204 条快照全部解析（旧 18 / 新 186；完整 23 / 部分 181），`SNAP-HANXIAO-001` 等 109 条韩萧快照（旧 10 / 新 99）归入待确认的韩萧快照主体实体（10 个同名候选定义记录保持独立、不默认取第一个）；属性/资源明确数值写 `known`/`explicit_zero`，近似/文本保留原因并记 `unknown`，推断值记 `derived`，未知 NULL 记 `not_provided`，属性增量（`attributes_gained` 等 27 项）与近似值不当作完整属性；14 条快照直接关联唯一定义实体，171 条因同名多候选、19 条因无定义保留待确认主体状态；无法安全映射的字段与原始 payload 保留在快照上下文中。
  - 任务 E（来源标记）：`source_type` 与 `canon_status` 分离——全书 3,523 个定义候选实体与 63 个快照解析人物实体均为 `source_type=canon`、`canon_status=proposed`（未审核不提升为已确认原著事实，也不再误标为 fanmade）；显式推断/派生映射为 `derived` + `inferred`，显式同人/改写映射为 `fanmade`/`modified`，沿用现有枚举不新增表。
  - 任务 F（实际启动入口）：新增 `tools/prepare_temp_business.py` 并在候选工作区 `start_temp.bat` 的 `prepare_fullbook_temp.py` 之后调用；仅对既有 Schema 9 完整临时库增量同步业务投影，以 `staging_import_runs` 的 `temp-business-projection-2.0` + 最新候选修订摘要识别版本（未变化时 `up_to_date` 不写库），完整保留 42,606 条资产与全部修订、不覆盖用户成果；在隔离副本验证 `prepare_fullbook_temp` 保留原库、标准入口命令链产出 3,586 个候选实体/204 条快照，`/api/health` 返回 0.8.2-dev 与本次源码标识、`/api/v2/temp-business/status` 返回投影版本/摘要，前端构建产物与运行服务一致。
  - R1 验证：真实 42,606 条全书资产隔离库 `integrity_check=ok`、`foreign_key_check=0`、`main.check()` 通过；连续重复映射 `entity_aliases` 546/546 无重复、业务/叙事行数不变；修改→accepted→重新映射、拒绝→rejected→重新映射与重开连接校验通过；正式库 SHA256/大小/Schema 8 未变。
  - 最终限定修复与集成（HMS-DATA-ENGINE-005-FINAL，2027-01-03，仍为 0.8.2-dev）：修复候选跨业务类别变更后旧业务投影未同步——`temp_business.write_definition_projection` 在安全转换时同步更新 `entities.entity_type`、业务表、`ability_definition_context`/`item_definition_context` 与 metadata/v1 快照并移除旧业务投影；对暂不可安全转换（存在既有引用/旧行额外数据/无安全业务表/类别待定）或 `rejected`/`duplicate`/`unsupported` 的候选归档并清理有效候选业务字段，保留明确 `projection_status`/`pending_reason`、原实体 ID、引用、修订与审核历史；只读候选视图排除 blocked 状态并返回真实 `candidate_status`，前端候选提示同步真实审核状态；不新增 Schema、不改正式库。外部复现案例：「基础格斗」skill→equipment accepted 后为 equipment 实体且仅保留 equipment 表与 `item_definition_context`；「基础虚拟电子技术」profession_knowledge→blueprint rejected 后 skill 实体归档、metadata 同步 `business_category=blueprint`/`source_revision=2`/`candidate_status=rejected`，旧 skill 业务字段清空且候选视图不再显示为未审核。新增 `tests/test_data_engine_005_final_cross_category.py`（4 项）及 R1/映射/全书隔离集成定向验证通过；经 owner 授权快进集成至 Source `dev/parallel-001-integration`（产品源码提交 `265aafc`），`VERSION` 保持 `0.8.2-dev`；真实 42,606 条临时库备份后增量投影通过（3,586 实体、204 快照、韩萧 109 快照、42,606 资产与 42,606 修订完整保留、正式库未变），标准入口 `start_temp.bat` 健康检查与浏览器验证通过；未经 owner 实际验收。

## 0.8.1-dev（开发中，未发布）

- 形成日期：2027-01-02（进行中；HMS-DATA-ENGINE-004-R1 已通过外部 ChatGPT 限定技术审查并快进集成至 Source `dev/parallel-001-integration`，未经 owner 实际验收，未创建 Tag/Release）。本节相对 0.6.0 与 0.8.0-dev 汇总 HMS-DATA-ENGINE-004 的主要新增与修复；并行任务分支 `dev/codebuddy-data-engine-004` 与 `dev/trae-data-engine-004` 原始提交历史保留供审查。
- 新增功能（HMS-DATA-ENGINE-004，集成分支 `dev/data-engine-004-integration`）：
  - 任务 A（CodeBuddy）：全书资料业务分类修正——`BUSINESS_CATEGORY_EXPR` 按最新候选修订 payload 的 `entity_kind`/`entity_type` 优先解析（已编辑候选不被旧原始值覆盖），机械图纸、职业知识、专长、天赋、技法、材料、机械造物等明确业务类别不再归并进「技能/能力」或泛化候选桶（全书 42,606 条统计：ability 530→445、泛化候选 662→0、专长 273、职业知识 119、天赋 46、蓝图 27→44）；列表/筛选/统计/详情/检索共用同一分类逻辑；同名图纸与装备作为不同类别并存。
  - 任务 A 后端接口：目录列表/筛选/分页/详情/修订读取核查；详情接口补 `business_category` 与显示名 `name`，与列表一致。
  - 任务 B（TRAE）：技术类 staging kind 到晋升 registry 业务 kind 的桥接 `promotion_mapping.resolve_registry_kind`（`profession_candidate→profession`、`ability_candidate→skill`、`item_candidate→equipment`、`entity_candidate` 读 payload 语义字段；成长事件/快照等独立通道不映射），CLI dry-run 与 simulator 统一使用。
  - 9.3 版本一致性：前端构建版本由 vite 构建时从同一份根 `VERSION` 文件注入（`__APP_BUILD_VERSION__`），系统设置显示前端构建版本/后端运行版本/Git 源码标识/运行环境/数据库 Schema 版本，两端版本不一致时页面顶部明显告警；`frontend/package.json` 版本号中性化，不再维护第二套产品版本号。
- 修复问题：晋升预览 HTTP 入口（`/api/v2/staging/promotion-preview`）直接以原始 `a.kind` 查 registry，导致全书技术类 kind 资产被 `missing_kind_mapping` 阻断——改为先 `resolve_registry_kind(staging_kind, payload)` 再查 registry，并同步对齐 `classify_candidate_fields`/`formal_tables_for_kind`/输出 `registry_kind` 字段，与 CLI dry-run/simulator 一致。
- 修复问题（HMS-DATA-ENGINE-004-R1 限定收尾，外部 ChatGPT 审查发现后修正）：晋升映射忽略候选 payload 内明确业务分类——`promotion_mapping` 新增 `registry_semantics` 语义解析，`resolve_registry_kind` 不再按技术外层 kind 无条件映射：职业知识/专长/天赋等共享 skill 定义族并保留明确细分类别（`semantic_subtype`），`blueprint` 不再强制映射为 `skill`，`consumable`/`material`/普通 `item` 不再强制映射为 `equipment`（以 `unsupported_semantic_subtype` 明确阻断保留候选），含糊组合（如 `blueprint_or_equipment`、`equipment/item`）与 `AB` 等占位值保持待确认，仅有技术外层 kind、缺少业务语义的候选不再猜测实体类型（`missing_business_semantics` 阻断）；四类可晋升业务实体与 registry 授权范围不变，无新表/Schema/审批门禁变更。候选修订优先级统一：目录分类 `BUSINESS_CATEGORY_EXPR` 与 HTTP/CLI 晋升映射均以最新候选修订的明确分类为第一优先级（细分 `entity_kind` 优先于 `entity_type`），仅在候选修订未提供有效分类时读取原始资料，原始 `entity_kind` 不再无条件覆盖候选修订 `entity_type`；预演输出新增 `semantic` 字段留存语义判定审计。真实样例复验：基础电磁原理/基础虚拟电子技术→skill（subtype=profession_knowledge）、轻装动力臂图纸→阻断（blueprint）、同名轻装动力臂装备→equipment、瓦尔基里溶液→阻断（consumable）、泰铂合金→阻断（material），HTTP 预演与 CLI dry-run 六项结果一致。
- 重要行为变化：目录业务分类筛选值新增 specialty/talent/profession_knowledge/technique/status/material/robot 等（前端补充对应中文标签）；`frontend/package.json` version 为中性占位。
- 数据兼容/迁移说明：正式库仍为 Schema 8（user_version=8），未迁移；临时库 Schema 9。无授权正式迁移或正式入库。
- 主要任务与提交：CodeBuddy 阶段 A（`1809edf`、`3be4328`、`41be81b`，`dev/codebuddy-data-engine-004`）、TRAE 任务 B（`89e7b84`，`dev/trae-data-engine-004`）、本集成分支 squash 提交。
- 已知重要限制：0.8.0-dev 已知限制继续适用（staging PATCH 高精度小数静默舍入暂缓修复等）；`entity_type='AB'` 等歧义值如实保留；主/副职业无统一语义字段，维持 profession 单类；用户实际验收尚未进行。

## 0.8.0-dev（开发中，未发布）

- 形成日期：2027-01-02（进行中；正式版本尚未验收形成，未创建 Tag/Release）。本节相对上一有效产品版本 0.6.0 汇总主要新增与修复。
- 新增功能：
  - HMS-WORK-006：全书候选资料临时库持久化制备（42,606 条候选资产及初始修订），中文名称/内容检索、章节/批次/业务分类筛选，前端临时环境优先进入 Schema 9 目录。
  - HMS-WORK-007：独立“资料审核”工作台，支持原始/候选/历史版本对比、真实来源与证据查看、候选编辑保存、409 冲突保留草稿、正式环境只读。
  - HMS-INTEGRATION-002：合并接入 WORK-006/WORK-007；统一业务分类与名称解析、目录只读详情与跳转同 `asset_id`、审核工作台分类/章节筛选、payload 嵌套结构编辑、`start_temp.bat` 四态冷启动保护（已有完整库复用，旧库/空占位库保留原文件并拒绝自动替换）。
  - HMS-NIGHT-004 A–F：能力导入/副职业/原著资料导入视觉统一，资料库审核与人物成长/职业路线/能力编辑/导入缺陷修复，核心链路集成。
  - HMS-VERSION-001：统一产品版本与开发基线机制——`VERSION`/`CHANGELOG.md`/`BASELINE.json` 唯一来源、health 返回运行源码标识与环境、前端统一显示版本、`tools/baseline_check.py`（权威基线以实际 Source 权威记录为准，区分权威基线/当前工作区/任务指定基线；未基于权威基线且非授权候选不通过，无法核实不得假装通过）。
  - HMS-RELEASE-001：统一集成收尾——启动入口标题版本改由 `VERSION` 动态读取；正式 Schema 8 环境资料目录显示“新版资料目录尚未启用”提示而非 Schema 9 接口错误；`Runtime\DevData\Integration` 制备全书 Schema 9 临时库；统一构建前端产物并以哈希核验一致。
- 修复问题：临时审核资产精确查询与通配符转义、无修订资产审核、观察证据清理、人物按章节状态职业过滤与事件顺序校验、职业路线同页配置保存 409 重试、能力导入 payload 混入文件名与换文件旧预览残留、启动入口陈旧硬编码版本号等（详见对应任务记录）。
- 重要行为变化：临时资料库标准启动调用 `prepare_fullbook_temp.py`，对旧版/空占位/部分 Schema 9 数据库保留原文件并停止启动；Schema 9 目录对暂存资产只读，审核写入统一由资料审核工作台执行；正式环境保持只读写入口。
- 数据兼容/迁移说明：正式库仍为 Schema 8（user_version=8），未迁移；临时库为 Schema 9（62 表）。没有授权正式迁移或正式入库；42,606 条为候选资产及修订总量，不等于正式实体。
- 主要任务与提交：HMS-WORK-006（`7d90465`、`aab3df2`）、HMS-WORK-007（`334973e`）、HMS-NIGHT-004（`9845d7c` 等）、TOOLCHAIN-001（`f76c756`）、DATA-ENGINE/INTEGRATION-001（`562cf1d`…`3832e5a`）、HMS-INTEGRATION-002（`0ee1208`）、HMS-VERSION-001 与 HMS-RELEASE-001 统一集成（`5c648d3`…`68814cd`，均为 `dev/parallel-001-integration` 提交）。
- 已知重要限制：staging PATCH 高精度小数仍会静默舍入（owner 已明确暂缓修复）；用户实际验收尚未进行；当前标准临时目录若存在旧版/空占位数据库，`start_temp.bat` 会保留并拒绝启动，需由用户决定保留或初始化。

## 0.6.0

- 形成日期：2026-12-29（PR #5 合并 `6a335f9`；后续修订提交 `03c7c78` 2026-12-30）
- 新增功能：主职业/副职业体系与职业路线可视化编辑器（HMS-NIGHT-004 前置 0.6.0 A/B）；副职业编辑器与 JSON/CSV 互通（C）；能力/专长/装备编辑、获取记录与批量导入（D/E）；人物能力面板与成长时间线（F）；能力编辑器与来源筛选（G/H/I）。
- 修复问题：职业成长规则扩展字段保护、能力生命周期展示等（历史细节以 Git/交付文档为准）。
- 重要行为变化：职业路线采用 `profession_mechanics_versions.plan_json` 的可选 `route_graph` 扩展；原有人物实例继续绑定历史规则版本。
- 数据兼容/迁移说明：SQLite Schema 8、JSON 交换格式 v7，无正式迁移。
- 主要任务与提交：HMS 0.6.0 A–I（`b1e6cf4`、`c002ebe`、`d52aadb`、`d75799a` 等）、PR #5 `6a335f9`、`03c7c78`。
- 已知重要限制：旧版 0.5.0 校验器可能拒绝带路线扩展的备份；回退应使用独立备份。

## 0.5.0

- 形成日期：2026-12-27（PR #4 合并 `c1f798e`，Tag `v0.5.0` 指向 `2db30756ef9830ee7df732d92929ff0e8b97ec43`）
- 新增功能：原著资料导入底座（Canon Library 第一阶段），原著候选导入、证据等级、字段级计算资格与证据核验模型。
- 修复问题：PR #4 多轮审查修复（详见 `docs/0.5.0-PR4-*.md`）。
- 重要行为变化：候选导入默认预览，显式确认后在同一事务重做冲突检查并追加写入，旧快照不被覆盖。
- 数据兼容/迁移说明：承接 0.4.1 的 Schema 8；无正式迁移授权。
- 主要任务与提交：HMS 0.5.0 PR #4（`9c1983c`、`f491e0f`、`c1f798e`）。
- 已知重要限制：无独立 Release API；阶段性能/持久化后续由 0.7.0-dev 继续完善。

## 0.4.1

- 形成日期：2026-12-27（PR #3 合并 `b413223`）
- 新增功能：计算兼容性与 Windows 验收测试补齐。
- 修复问题：人物属性计算、成长实例校验与迁移完整性检查修复；启动端口相关行为在当时版本中调整（后续由环境隔离合同统一为固定端口）。
- 重要行为变化：计算预览不覆盖章节快照；副职业计算前逐项确认规则适用性。
- 数据兼容/迁移说明：无新增正式迁移；Schema 8 延续。
- 主要任务与提交：`935b5fe`、`f3787f2`、`275904e`、`4d8115a`、`b413223`。
- 已知重要限制：未知，详见 `docs/0.4.1*.md`。

## 0.4.0

- 形成日期：2026-12-26（分支 `feature/0.4-character-engine`，末次提交 `bfb896f`）
- 新增功能：中文人物面板、章节快照与比较、成长事件记录、属性计算与计算明细追踪。
- 修复问题：B1 Windows 测试修复与发布说明整理（`0e3786e`、`461e021`、`bfb896f`）。
- 重要行为变化：正式入口 `start.bat`、预览入口使用独立验收目录；SQLite Schema 8、JSON 交换格式 7。
- 数据兼容/迁移说明：见 `docs/0.4-变更与数据库升级.md`；历史数据库升级需按该说明执行。
- 主要任务与提交：0.4 人物引擎与 B1（`7073c98`、`e7434ab`、`461e021`、`bfb896f`）。
- 已知重要限制：历史版本目录 `Historical Version\HMS-Creative-Engine-0.3.0-B1-Windows-Fix` 实际内含 0.4.0 源码（目录名与版本不一致）。

## 0.3.0 / 更早

- 形成日期：未知（仅能从 Git 标签确认部分节点）。
- 已确认记录：Tag `mechanics-0.3.0-b1` 对应 Mechanics 0.3.0 B1 属性字典（`7073c98` 附近）；Tag `v0.2.0` 对应 `fc3a661` “Foundation 0.2.0 original release baseline”（2026-12-26）；另存在 `v0.2.1`、`v0.2.2` 标签，具体变更内容未在交付记录中确认，标记未知。
- 数据兼容/迁移说明：未知。
- 已知重要限制：更早版本的完整程序副本已被早期清理或仅存 Git 历史，无法据此补全全部细节。
