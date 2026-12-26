# Mechanics 0.3.0 B1 升级说明（开发预览）

**本包当前是开发源码预览，不是可直接部署的正式更新包。前端 dist 未构建，不能直接启动验收。**

1. 不要覆盖旧版本目录。
2. 不要对公共 `data` 目录执行迁移。
3. 不要使用 `start.bat` 指向正式公共数据库。
4. 在 Windows 本地构建前端：`npm.cmd --prefix frontend ci`，再执行 `npm.cmd --prefix frontend run build`。
5. 先用临时 `HMS_DATA_DIR` 运行专项测试和预览程序。
6. 确认前端构建、Windows Python 3.12 测试及浏览器检查通过后，才制作可部署版本。
7. Schema 5 → 6 迁移由启动迁移流程在数据库副本中完成，并在发布前备份；但本轮不授权对用户正式数据库执行迁移。
