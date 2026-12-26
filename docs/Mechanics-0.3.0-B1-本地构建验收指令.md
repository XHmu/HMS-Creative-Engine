# HMS Creative Engine Mechanics 0.3.0 B1 本地构建与验收指令

**用途：** 在 Windows 本地完成前端构建和临时数据库验收。  
**执行者：** Codex / 豆包（仅执行本指令中的命令与截图收集）。  
**限制：** 不修改业务代码、不迁移正式数据库、不访问公共 `data` 目录。

## 1. 解压

将 `HMS-Creative-Engine-0.3.0-B1-source.zip` 解压到独立目录，例如：

`D:\Documents\HMS-Creative-Engine\HMS-Creative-Engine-0.3.0-B1`

不要覆盖现有 0.3.0 / A2 目录。

## 2. 检查 Git 基线

在工程根目录执行：

```powershell
git status --short --branch
git log -5 --oneline --decorate
git tag --list
```

预期：
- 分支 `main`
- 最新提交 `07f75e6`（B1 文档更新提交）
- 前一个代码提交 `7073c98`
- 标签 `mechanics-0.3.0-b1`
- 工作区干净

不要连接远程仓库，不要推送。

## 3. 前端安装与构建

在 PowerShell 中进入工程根目录：

```powershell
npm.cmd --prefix frontend ci
if ($LASTEXITCODE -ne 0) { throw "npm ci 失败，停止验收" }

npm.cmd --prefix frontend run build
if ($LASTEXITCODE -ne 0) { throw "前端构建失败，停止验收" }
```

这一步会生成 `frontend/dist`。不要修改 `frontend/src` 业务代码来绕过构建错误；记录完整错误日志并返回给 ChatGPT。

## 4. 后端自动化测试（临时数据库）

执行：

```powershell
python -B -m unittest discover -s tests -v
if ($LASTEXITCODE -ne 0) { throw "自动化测试失败" }
```

这些测试使用各自的临时数据库，不需要连接正式资料库。

## 5. 浏览器预览（仅临时验收数据）

双击 `preview.bat`，不要双击 `start.bat`。

`preview.bat` 使用工程内的 `acceptance-data` 临时目录。检查：
- 浏览器可以打开；
- 系统设置显示自定义/测试数据目录；
- 页面可正常加载，无明显前端报错；
- 打开任意测试职业的「职阶与成长」页面；
- 「属性字典」能够展开；
- 可创建测试属性，例如 key=`test_strength_b1`、名称=`B1测试力量`、分类=`基础属性`、类型=`整数`；
- 可关联一条临时来源并选择 A 级证据；
- 保存后刷新，属性仍存在；
- 修改名称/描述可保存；
- 归档后显示“已归档”，原有职业成长引用仍保留；
- `GET /api/health` 的 `schema_version` 为 6，`data_mode` 为 custom。

测试属性只允许使用虚构测试资料，不录入韩萧或正式原著数据。

## 6. 禁止事项

- 不运行 `start.bat`；
- 不设置 `HMS_DATA_DIR` 指向 `D:\Documents\HMS-Creative-Engine\data`；
- 不打开或迁移正式 `hms.db`；
- 不把旧版本 `data` 复制进验收目录；
- 不执行 Git reset、clean、checkout 旧版本或删除文件；
- 不修改代码、SQL、配置文件；
- 不把验收数据库打包回传。

## 7. 返回验收结果

请提交：
1. `npm ci` 结果；
2. `npm run build` 结果；
3. 完整 unittest 结果；
4. `/api/health` 截图或 JSON；
5. 属性字典创建、编辑、归档各一张截图；
6. 浏览器控制台错误（如有）；
7. Git `status` 输出。

如果任何一步失败，停止后续步骤并回报错误，不要自行修复代码。
