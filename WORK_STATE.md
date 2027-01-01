# WORK_STATE

- HMS-RELEASE-001 已完成统一集成（2027-01-02）：候选 `dev/codebuddy-version-001`（fcd8a33+4 修复：baseline_check 权威基线核验 eca5aea、启动入口版本动态化 9505ec9、正式 Schema 8 目录提示 6834462+dist、dist 补齐）已推送并 ff-only 集成至 Source `dev/parallel-001-integration`@`68814cd`；随后 Source 形成 0.8.0-dev（80e205a：VERSION/CHANGELOG/BASELINE 权威基线指向 68814cd、候选状态清空、测试版本断言同步；b9fbfef：VERSION BOM 修复）并推送。
- 验证：test_version_baseline 12 项（含权威基线 4 项新测试）；test_schema9_catalog_ui 新增 formal Schema8 提示测试与既有 503 测试通过；Source test_version_baseline+test_api 18 项 OK；前端统一构建两工作区同哈希 `index-DbBZRWTn.js`(6982A185…)。
- 验收：Source start_temp.bat 18082 实测 health version=0.8.0-dev source_revision=b9fbfef clean temp/custom；Schema 9 目录临时审核资产 42,606；搜索韩萧 9,119；章节 701 筛选 2 行；资料审核入口可用；三页面样式真实浏览器核对通过；正式库 SHA256 `a68970c4…`、303,104B、user_version=8 未变（mtime 2026-12-26）。
- C2：`Runtime\DevData\Integration` 原为空目录，已用 prepare_fullbook_temp.py 制备全书 Schema 9 临时库（42,606 资产/42,606 修订/integrity ok），无需备份旧库。
- 交付：`HMS-Temp-Data\HMS-RELEASE-001-delivery.md`；验证脚本与截图在 `HMS-Temp-Data\HMS-RELEASE-001-verify\`。TRAE/Codex 同步信息见交付文件。未解决：用户实际验收未进行；高精度小数问题按 owner 指示暂缓；历史工作区清理待统一版本验收后另行授权。
