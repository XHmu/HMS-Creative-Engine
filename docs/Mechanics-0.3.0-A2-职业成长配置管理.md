# Mechanics 0.3.0 · A2 职业成长配置管理

## 本次实现

- 数据库 Schema 从 4 升级到 5。
- 新增 `profession_mechanics_state`：每个职业成长配置的当前修订号与更新时间。
- 新增 `profession_mechanics_versions`：不可变的成长配置快照、修订号、说明和创建时间。
- `GET /api/professions/{id}/mechanics` 返回 `revision`。
- `PUT /api/professions/{id}/mechanics` 使用客户端 `revision` 做乐观并发控制；旧页面提交返回 HTTP 409，不覆盖新数据。
- `GET /api/professions/{id}/mechanics/history` 查询历史。
- `POST /api/professions/{id}/mechanics/restore` 恢复历史快照，但恢复本身产生一个新修订号，不删除旧历史。
- 前端编辑草稿保存在浏览器 localStorage；重新进入时询问是否恢复。页面关闭/刷新时对未保存改动发出浏览器提醒。
- 整库 JSON 导出格式升为 4；兼容导入旧格式 2、3，并为旧格式补充空的 A2 历史表。

## 重要行为

- 成长配置的每次成功保存都会创建新历史版本，包括初次保存。
- 保存请求必须携带读取时的 `revision`。
- 并发冲突返回 409，草稿保留在浏览器本地，不自动覆盖服务器数据。
- 历史恢复要求同时提供目标历史版本与当前 `expected_revision`。
- 历史恢复写入新版本，例如 V4 恢复 V2 后，当前版本成为 V5。
- 草稿是浏览器本地临时数据，不进入正式 SQLite 数据库，不纳入正式历史记录。

## 数据库迁移

- `PRAGMA user_version` 从 4 升至 5。
- 既有职业、职阶、逐级成长和进阶关系保持原样。
- 旧数据库新增两张历史管理表，不为既有配置伪造历史版本。
- 旧配置的 revision 默认为 0；首次在新版本保存后创建 V1。
- 迁移仍由既有候选数据库、备份和验证流程执行。

## API 示例

读取：`GET /api/professions/{id}/mechanics`

```json
{"revision": 2, "stages": [], "transitions": []}
```

保存：`PUT /api/professions/{id}/mechanics`，请求体必须包含读取到的 `revision`。

恢复：`POST /api/professions/{id}/mechanics/restore`

```json
{"revision": 1, "expected_revision": 2}
```

## 尚未实现

- 草稿跨设备同步（当前仅浏览器本地保存）。
- 草稿冲突的可视化三方合并（当前冲突时保留草稿并要求重新加载）。
- 对草稿提供用户可见的命名、手动删除和导出功能。
- 更新器与 A2 无耦合，本次未实现在线更新功能。
