# WORK_STATE

## HMS-WORK-007（CodeBuddy 专项，已提交）
- 新增 `frontend/src/StagingReviewWorkbench.tsx`、`stagingReviewModel.ts`、`stagingReview.css`，`App.tsx` 增加「资料审核」入口；覆盖结构化详情、差异、修订历史、来源证据、审核与候选编辑（409 保留修改）、正式环境只读。
- 验证：`test_work007_review_workbench_ui` 6 项 + `test_work007_review_workbench_e2e` 2 项通过；`npm run build` 通过。正式库未触碰。

## HMS-WORK-006（TRAE 专项，已提交）
- 分支 `dev/trae-work-006` HEAD `cd68b76`；`tools/prepare_fullbook_temp.py` 幂等制备 42,606 条 Schema 9 staging 资产，`start_temp.bat` 仅缺失时冷启动制备。
- `main.py` list_staging_assets_v2 增加 chapter/business_category 与 q 搜索 original+最新 candidate；`Schema9Catalog.tsx` 增加业务分类筛选/chips/名称列；`/api/health` 返回实际 storage.version。
- 验证：12/12 单测通过；接口 42606 总量 / 韩萧 9119 / 章 701 = 69；正式库未变。

## 集成状态
- `dev/hms-integration-002` 基于 `a6cb302` 接入 WORK-007 与 WORK-006，待完成集成修复与统一构建。
