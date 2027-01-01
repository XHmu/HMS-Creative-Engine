# HMS Creative Engine — Character Engine 0.7.0-dev

《超神机械师》同人创作辅助系统，支持中文资料管理、职业成长和人物引擎。

## Windows 启动

双击 `start.bat` 使用公共正式数据目录 `data`。双击 `preview.bat` 或 `start_temp.bat` 使用当前工作区隔离的 `..\Runtime\DevData\<工作区>` 独立临时目录，适合导入预览和页面验收。三种入口都保留现有 Python 3.12 和前端构建检查。

解压到独立版本目录。双击 `preview.bat` 试用，使用 `..\Runtime\DevData\<工作区>` 中的独立验收库，不与公共 `data` 混用。需要 Python 3.12，首次安装后端依赖需要网络。发布包已包含前端构建产物，运行无需 npm。服务就绪后会自动打开浏览器，关闭窗口前可按 Ctrl+C 停止服务。

正式入口为 `start.bat`。使用前请阅读[变更与数据库升级说明](docs/0.4-变更与数据库升级.md)。当前 SQLite schema 为 8，JSON 交换格式为 7。系统设置会显示实际数据路径。

## 产品版本与开发基线

- `VERSION` 是产品版本唯一来源（如 `0.7.0-dev`）；`CHANGELOG.md` 记录各产品版本的重要变更；`BASELINE.json` 记录权威集成分支、已确认基线提交、最新已验收/当前开发版本及正式/临时 Schema 要求。
- 后端读取根目录 `VERSION`，`/api/health` 返回运行版本、源码标识（Git 提交及是否有未提交修改）、环境类型与数据目录；前端系统信息显示该运行版本。
- 新任务启动前运行 `scripts\check-env.ps1 -ExpectedBaseline <任务指定提交或分支>`，只读显示当前工作区、分支/HEAD、未提交状态并核对基线；不自动清理、覆盖或变基。基线不一致时返回非 0。
- Source 集成后由指定负责者更新版本与基线文件；专项分支提交不自动等于最新有效版本。规则详见 `AGENTS.md`。

## 人物引擎

打开人物资料可管理章节快照、主副职业、技能与装备，记录成长事件并预览属性变化。章节快照支持比较和另存。来源、未知状态和计算明细可在对应页面查看。

## 开发与验收

[Windows 验收报告](docs/0.4-Windows-验收报告.md)包含依赖、构建命令、临时库测试步骤与实测结果。

## 职业成长配置

打开职业资料的「查看 / 编辑」，进入「职阶与成长」。新职业先保存资料，再创建共享属性、添加职阶和逐级成长、配置进阶分支。选择起始职阶和等级后点击「预览成长」，可在草稿上试走路线。点击「保存成长配置」单独保存规则。共享属性在创建时立即保存。原有职业资料及其历史保留，旧职业的文本成长规则不会自动转换为数值。

- 用原有资料接口创建职业。使用 `GET /api/mechanics/attributes` 查询属性 ID；`POST /api/mechanics/attributes` 可创建完整属性定义，`PUT /api/mechanics/attributes/{attribute_id}` 编辑，`POST /api/mechanics/attributes/{attribute_id}/archive` 归档。属性被职业成长引用后，内部 key 不允许修改。
- 用 `GET /api/professions/{profession_id}/mechanics` 读取职阶配置。用同一路径的 `PUT` 一次性保存整套配置，遗漏的职阶和分支会从这套配置中移除。
- 每个职阶填写独立的等级上限。逐级成长是到达该等级时获得的固定增量，可以为负数或显式为零。来源可填原有资料来源 ID。
- 进阶边指向同一职业内另一职阶，可设置前一职阶的最低等级。将互斥路线填入同一个 `choice_group`，预览时同一组最多选择一条边。未填组的进阶只检查前置职阶和等级。分支数可按职业配置。
- 向 `POST /api/professions/{profession_id}/mechanics/preview` 提交从起始职阶开始的 `path`，例如 `{"path":[{"stage_key":"starter","level":2},{"stage_key":"specialist","level":1}]}`。返回累计职业等级、已知增量、来源明细、缺少成长记录的等级和可选下一步。缺少记录的等级不会补零，预览不会写入人物档案。

最小配置示例（属性 ID 请使用属性接口返回的值）

```json
{
  "stages": [
    {
      "stage_key": "starter",
      "name": "测试初阶",
      "max_level": 2,
      "growth": [{"level": 1, "attribute_id": "替换为实际属性ID", "amount": 3}]
    },
    {"stage_key": "specialist", "name": "测试进阶", "max_level": 5}
  ],
  "transitions": [{"from_stage": "starter", "to_stage": "specialist", "required_level": 2}]
}
```

