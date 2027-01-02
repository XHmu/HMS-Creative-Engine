# WORK_STATE

- `dev/data-engine-004-integration`（HMS-DATA-ENGINE-004 第二阶段统一集成候选 0.8.1-dev，基于 `b9fbfef`，已推送）：`89e51c3` squash 纳入 CodeBuddy 阶段 A（分类修正/目录一致性/9.3 版本一致性，任务分支历史保留 @`41be81b`），`e30053f` squash 纳入 TRAE 任务 B（`resolve_registry_kind` 桥接，任务分支 @`89e7b84`）+ 共享文件修复 + 版本记录，`7e4ff68` 集成验证证据。
- 共享文件修复：`/api/v2/staging/promotion-preview` 先 `resolve_registry_kind(kind, orig)` 再查 registry，`classify_candidate_fields`/`formal_tables_for_kind` 同步用 registry_kind，输出补 `registry_kind`，与 CLI dry-run/simulator 一致；真实数据验证 ability_candidate→skill、无 missing_kind_mapping 阻断。
- 版本记录：`VERSION`=0.8.1-dev（无 BOM）；CHANGELOG 新增 0.8.1-dev 节；BASELINE.json development_version=0.8.1-dev + pending_candidates（unified_integration_candidate_awaiting_review，权威仍 68814cd/Source，latest_accepted 仍 0.6.0）；dist 重建 `index-CFoAT2u_.js`（仅含 0.8.1-dev，与后端一致）。
- 验证：隔离临时库（42,606，integrity ok）+ 端口 18093：health 干净树 source_id=`7e4ff68…`、schema 9、temp；facets 总数与分类一致；三指定资产与同名图纸/装备区分正确；韩萧检索 9,119 条；定向测试 14 模块 190 项全通过；正式库 `a68970c4…`/303,104B/user_version=8 未变。
- 审阅包：`HMS-Temp-Data\HMS-DATA-ENGINE-004-v0.8.1-dev-review-bundle.zip`（287 文件，SHA256 `b9262007…`）、`HMS-DATA-ENGINE-004-CodeBuddy-review-bundle.zip`（283 文件，SHA256 `7cde70a9…`，临时 squash 分支生成后已删），均以未修改 `package_codex_review_bundle.py --base b9fbfef` 生成。
- 停止：等待外部 ChatGPT 审查、Source 集成授权、owner 实际验收；未解决：高精度小数与前端交互暂缓项、AB 等歧义值如实保留、主/副职业无统一字段维持单类。消耗 `turn=01a2d63091d2 calls=48 input=8,642,425 output=12,301 credit=0`（模型 glm-5.3-flash）。
