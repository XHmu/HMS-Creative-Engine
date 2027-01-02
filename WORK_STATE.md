# WORK_STATE

- `dev/data-engine-004-integration`（HMS-DATA-ENGINE-004-R1 限定收尾，0.8.1-dev，已推送）：HEAD `8d8699d`（基于 `911d17a`）修复外部 ChatGPT 确认的两缺陷。任务 A：`promotion_mapping.registry_semantics` 按候选 payload 明确业务语义（entity_kind 细分优先）决定映射——职业知识/专长/天赋/技能共享 skill 定义族并保留 `semantic_subtype`；blueprint/consumable/material/item/robot 以 `unsupported_semantic_subtype` 阻断；含糊组合与 AB 占位值 `ambiguous_semantic_classification` 待确认；缺语义 `missing_business_semantics` 不猜测；四类可晋升与 registry 授权不变。任务 B：`BUSINESS_CATEGORY_EXPR` 与 HTTP/CLI 映射统一候选修订优先（`registry_semantics(kind,cand,orig)`），原始仅兜底，预演输出加 `semantic` 审计字段。
- 真实样例（隔离临时库 42,606，只读）：基础电磁原理/基础虚拟电子技术→skill(profession_knowledge)、轻装动力臂图纸→阻断(blueprint)、同名轻装动力臂装备→equipment、瓦尔基里溶液→阻断(consumable)、泰铂合金→阻断(material)；HTTP 与 CLI 六项一致；目录分类六项正确；修订优先级合成用例 10 项通过。
- 测试：kind 解析 20 项、晋升链路 93 项（1 跳过同基线）、审计/门禁/观察 95 项、目录检索 8 项全通过；未重复 77 项外部测试与全量回归。未解决：test_schema9_catalog_e2e 6/9 项 Playwright 前端定位失败（"临时环境" strict mode 双匹配），后端探针 health/schema/staging/facets 全 200，与本轮后端修正无因果，留前端专项。
- 证据：`HMS-DE4-R1-cli-dryrun-six-assets.json`、`HMS-DE4-R1-test-summary.txt`、`HMS-DE4-R1-notes.txt`、`HMS-DE4-R1-tokens.txt`；审阅包 `HMS-Temp-Data\HMS-DATA-ENGINE-004-R1-v0.8.1-dev-review-bundle.zip`（291 文件，SHA256 `23aae910…7174d`，未修改 package_codex_review_bundle.py --base b9fbfef 生成）。
- 正式库 `a68970c4…`/303,104B/user_version=8 未变；Source `b9fbfef` 干净。VERSION 保持 0.8.1-dev；CHANGELOG 已补 R1 节。消耗 glm-5.3-flash credit=0，calls=84 input=7,844,686 output=41,716（usage.ps1，截至汇报前）。
- 停止：等待最终审查与 owner 集成授权；下一阶段专项（原始词汇↔正式合同字段映射、来源关联、临时实体）未实现不虚报；不自动开始下一轮。
