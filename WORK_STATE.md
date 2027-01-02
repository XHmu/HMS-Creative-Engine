# WORK_STATE

- `dev/codebuddy-data-engine-004`（HMS-DATA-ENGINE-004 阶段 A，基于 `dev/parallel-001-integration`@`b9fbfef`）：重写 `BUSINESS_CATEGORY_EXPR`（main.py）——优先最新候选修订 payload 的 entity_kind/entity_type，其次原始 payload，最后按 kind 家族归类；机械图纸/职业知识/专长/天赋等不再归并进「技能/能力」或泛化候选桶。列表/筛选/统计/详情/检索使用同一表达式；统计查询补最新修订 JOIN；详情接口补 business_category 与 name。
- 全书库（42,606 资产）只读统计：修正前 ability 530 / entity_candidate 泛化 662 / blueprint 27；修正后 ability 445、specialty 273、profession_knowledge 119、talent 46、blueprint 44、skill 279、equipment 420、robot 88 等，总数不变。三指定资产验证：SKILLENT-200022E06121/3A2FF9D08501→profession_knowledge、6E35C6F583A4→blueprint。
- 9.3 版本一致性：vite.config.ts 构建时读仓库根 VERSION 注入 `__APP_BUILD_VERSION__`；App.tsx 系统设置显示前端构建版本/后端运行版本/源码标识/环境/Schema，不一致时顶部 role=alert 提示；package.json 版本改 0.0.0（不维护第二套版本号）；dist 重建（`index-BO_iSquF.js`，仅 1 处 0.8.0-dev 注入）。
- 测试：定向 78 项（schema9 api/v2 http/staging preview/work006/version baseline/data-engine-003/prepare_fullbook_temp）全通过（work006 两断言按新分类语义更新）；UI/环境入口 44 项 1 错误（18082 被外部进程占用，环境冲突非代码回归）、1 跳过。正式库 `a68970c4…`/303,104B/user_version=8 未变。
- 未解决：主/副职业无统一语义字段（维持 profession 单类）；'ab'/'equipment/item' 等歧义值如实保留；18082 被外部进程占用；第二阶段等待 TRAE 成果集成 0.8.1-dev。分析脚本与报告在 `HMS-Temp-Data/a1_*`、`a2_*`、`a3_*`。
