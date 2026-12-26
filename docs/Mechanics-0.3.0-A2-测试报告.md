# Mechanics 0.3.0 · A2 测试报告

## 结果

后端自动化测试：**21 passed，8 subtests passed**。

执行命令：

```powershell
$env:HMS_DATA_DIR = "<独立临时目录的绝对路径>"
python -m pytest -q
```

所有测试使用临时 SQLite 数据库，不访问正式数据目录。

## 覆盖内容

- 职业成长配置初次保存与 revision 递增。
- 历史版本列表查询。
- 旧 revision 保存请求返回 409。
- 历史恢复生成新 revision，旧版本仍保留。
- Schema 4 到 Schema 5 迁移，保留既有职阶资料。
- Schema 2/3 旧 JSON 导入兼容。
- 职业基础资料编辑后职阶与成长记录保留。
- 现有安全、共享数据、API 工作流回归。

## 未能验证

- 本轮前端依赖安装尝试超时；离线安装因 npm 缓存缺少 `yallist` 包失败。
- 因此 TypeScript/Vite 重新构建未能完成，ZIP 内 `frontend/dist` 仍是 A2 修改前构建产物。前端源代码已更新，但新的历史面板与草稿交互尚未进入可运行构建产物。
- 本轮没有执行 Windows Python 3.12 本地测试。
- 没有执行完整浏览器端到端测试。
- 没有操作正式数据库。

## 发布判断

这是开发预览阶段的 A2 源码交付，不应直接作为稳定版更新安装。需在具有 npm 依赖的 Windows/Codex 环境完成 `npm ci`、`npm run build` 后，再生成可部署构建包。
