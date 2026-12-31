# HMS-SCHEMA-002 阶段二实施进度

## 已实施

- 新增 `tools/migrate_schema9_temp.py`
- 新增 `tests/test_schema9_temp_migration.py`
- Schema 8 临时副本迁移至 Schema 9
- 使用规范包 `schema_extension.sql`、`seed_contract.sql`、`staging_schema.sql`
- 迁移结果 62 张表，`PRAGMA user_version=9`
- integrity_check 通过
- foreign_key_check 通过
- 源数据库未写入
- `backend/app/services/storage.py` 已登记 Schema 9 共有表和临时表合同，明确正式 54 表、临时 62 表目标
- 迁移工具支持 `--formal` 生成不含 staging 表的 54 表兼容副本
- `/api/schema9/status` 提供只读合同就绪状态，不触发迁移
- `storage.initialize` 可识别 Schema 9 兼容副本并保持原版本，不会降级或重写
- `/api/v2/schema`、`/api/v2/continuities`、`/api/v2/entities` 已实现基础合同
- `/api/v2/observations` 创建、分页查询和证据来源查询已实现最小值类型与临时写入保护
- `/api/v2/staging/assets` 分页、详情及 CAS 修订接口已实现，原始 payload 保持不可变
- `/api/v2/entities/{id}/relations`、人物叙事事件和叙事拥有状态查询已实现
- `/api/v2/sources/{id}` 已提供来源、章节和核验上下文详情
- `HMS_ENVIRONMENT=formal|temp` 已接入启动脚本和服务端写入权限判断
- 前端新增 Schema 9 目录页面，接入环境状态、实体查询、详情和观察记录查看
- Schema 9 目录页面已接入临时审核资产分页、详情和 CAS 审核状态修改
- 旧 `/api/entities` 创建/编辑在 Schema 9 下维护 `entity_context`，新实体默认进入历史待核连续性
- 统一实体类型扩展至组织、地点、任务、机制等 generic 类型，不创建空壳专表
- 迁移时旧实体自动回填 `cont_legacy_unresolved` / `legacy_unresolved` 上下文

## 当前限制

正式启动器和正式数据库仍未接入自动迁移。后续需要继续实现 schema 模式识别、/api/v2 只读合同、连续性和观察服务，并在临时库验证。

## 测试

`tests.test_schema9_temp_migration`、`tests.test_migration_safety_boundaries`、`tests.test_api` 通过。现有工作区原有未提交改动均保留。

本轮额外验证：Schema 9、迁移边界和 API 相关 unittest 全部通过，`npm run build` 通过，正式库只读 `integrity_check=ok`、Schema 8、28 表。

后续回归：在测试子进程临时设置 `GIT_CONFIG_COUNT=0` 后，完整 `unittest discover` 共 110 项全部通过。该环境变量仅作用于测试子进程，未修改全局 Git 配置。

本轮前端构建在新增目录页面后再次通过。

## P1 环境恢复复核（2026-12-30）
- 按项目约定使用 `.venv\Scripts\python.exe`，版本依赖为 FastAPI 0.141.1、Uvicorn 0.52.1、Pydantic 2.13.4。
- 已将损坏的 `backend/app/main.py` 原样备份至项目外 `D:\Documents\HMS-Creative-Engine\HMS-Temp-Data\recovery-backups\main.py.20261230-045106.broken`，SHA256=`56EB3D63FE92BD3B3C16FDF5B598BACE96FECDC3212C91BB144F2CF2EC7C25F3`，并恢复为 HEAD 版本，未提交恢复动作。
- `python -m py_compile backend/app/main.py` 通过。
- Schema 9 定向回归 `tests.test_schema9_temp_migration tests.test_migration_safety_boundaries tests.test_api` 19 项通过。
- 完整 `unittest discover -s tests -p test*.py` 111 项通过。
- 当前未继续 P1 功能开发，待协调器确认下一子任务。

## P1 子任务：Schema 9 v2 路由接线（2026-12-30）
- 将既有 continuity、observation、entity、source、staging、narrative 业务处理器注册为 FastAPI `/api/v2` 路由，未改变正式库写入保护。
- 新增 `tests/test_schema9_api_routes.py` 验证完整路由方法集合。
- 定向回归 20 项通过，完整 unittest 112 项通过。
- 当前未完成：正式环境 Schema 9 迁移仍按既有合同保持禁用。

## P1 子任务：实体关系上下文查询（2026-12-30）
- 新增只读 `/api/v2/entities/{id}/relations`，返回既有 `entity_relations` 及 `relation_context` 时间、断言、审核状态和 `relation_sources` 证据。
- 路由回归覆盖新增接口，定向 20 项与完整 unittest 112 项通过。
- 正式环境仍拒绝 Schema 9 写入与迁移，关系写入和全书导入尚未开放。

## P1 子任务：连续性详情查询（2026-12-30）
- 新增只读 `/api/v2/continuities/{id}`，返回连续性元数据及其 `entity_context` 关联实体和身份状态。
- 路由回归覆盖连续性详情接口，定向 20 项和完整 unittest 112 项通过。
- 正式环境迁移、连续性写入和全书导入仍未开放。

## P1 子任务：Schema 9 API 合同路径兼容（2026-12-30）
- 按合同补齐 `/api/v2/entities/{id}/observations`、`/api/v2/characters/{id}/narrative-events` 和 `/api/v2/characters/{id}/narrative-possessions` 只读路径别名。
- `/api/v2/entities` 增加 `continuity_id`、`entity_type`、`q` 过滤并保持分页上限。
- 路由定向 20 项及完整 unittest 112 项通过，正式迁移和写入保护不变。

## P1 子任务：查询分页与临时资产合同参数（2026-12-30）
- 叙事事件查询返回合同要求的 `items,total,limit,offset`，支持分页。
- 临时资产只读查询补充 `unit`、`limit`、`offset` 参数并保留既有页码兼容路径。
- 定向 Schema 9 测试 20 项及完整 unittest 112 项通过，正式迁移和写入保护不变。

## P1 子任务：连续性父链校验（2026-12-30）
- 连续性临时创建增加自引用、祖先环和缺失父级校验，冲突统一返回 409，避免形成不可解析父链。
- 定向 Schema 9 测试 20 项及完整 unittest 112 项通过。
- 正式迁移、关系写入和全书导入仍保持禁用。

## P1 子任务：观察证据完整性校验（2026-12-30）
- 观察创建现在校验主体实体、entity 类型对象实体及所有来源 ID，缺失引用返回 409，避免产生孤立事实或证据链接。
- 定向 Schema 9 测试 20 项及完整 unittest 112 项通过。
- 正式迁移、关系/连续性写入和全书导入仍保持禁用。

## P1 子任务：临时资产组合筛选回归（2026-12-30）
- 增加 staging assets unit 与 disposition 组合筛选回归，确认组合条件按最新审核 revision 正确过滤。
- 定向 Schema 9 测试 40 项及完整 unittest 132 项通过。
- 正式迁移、关系/连续性写入和全书导入仍保持禁用。

## P1 子任务：临时资产 unit 筛选回归（2026-12-30）
- 增加 staging assets unit 过滤回归，确认只返回匹配 unit 的资产。
- 定向 Schema 9 测试 40 项及完整 unittest 132 项通过。
- 正式迁移、关系/连续性写入和全书导入仍保持禁用。

## P1 子任务：叙事持有目标缺失回归（2026-12-30）
- 增加 narrative possessions 缺失 character_id 回归，确认持有查询返回 404 而非空状态。
- 定向 Schema 9 测试 39 项及完整 unittest 131 项通过。
- 正式迁移、关系/连续性写入和全书导入仍保持禁用。

## P1 子任务：叙事事件目标缺失回归（2026-12-30）
- 增加 narrative events 缺失 entity_id 回归，确认叙事查询返回 404 而不误报空事件列表。
- 定向 Schema 9 测试 38 项及完整 unittest 130 项通过。
- 正式迁移、关系/连续性写入和全书导入仍保持禁用。

## P1 子任务：来源详情缺失边界回归（2026-12-30）
- 增加 source detail 缺失 source_id 回归，确认来源详情接口返回 404 而非空成功响应。
- 定向 Schema 9 测试 37 项及完整 unittest 129 项通过。
- 正式迁移、关系/连续性写入和全书导入仍保持禁用。

## P1 子任务：观察证据详情缺失边界回归（2026-12-30）
- 增加 observation sources 缺失 observation_id 回归，确认证据详情接口返回 404 而非空成功响应。
- 定向 Schema 9 测试 36 项及完整 unittest 128 项通过。
- 正式迁移、关系/连续性写入和全书导入仍保持禁用。

## P1 子任务：临时资产详情缺失边界回归（2026-12-30）
- 增加 staging asset detail 缺失 asset_id 回归，确认返回 404 而不生成孤立详情或修订。
- 定向 Schema 9 测试 35 项及完整 unittest 127 项通过。
- 正式迁移、关系/连续性写入和全书导入仍保持禁用。

## P1 子任务：临时资产详情最新修订回归（2026-12-30）
- 增加 staging asset detail 回归，确认详情接口返回最新 revision 和 candidate 内容，而非历史修订。
- 定向 Schema 9 测试 34 项及完整 unittest 126 项通过。
- 正式迁移、关系/连续性写入和全书导入仍保持禁用。

## P1 子任务：临时资产最新审核状态回归（2026-12-30）
- 增加 staging disposition 过滤回归，确认查询使用每个 asset 的最新 revision，不返回过期审核状态。
- 定向 Schema 9 测试 33 项及完整 unittest 125 项通过。
- 正式迁移、关系/连续性写入和全书导入仍保持禁用。

## P1 子任务：实体筛选分页组合回归（2026-12-30）
- 增加实体 continuity/type 筛选与分页组合回归，确保 total 和 offset 页结果保持一致。
- 定向 Schema 9 测试 32 项及完整 unittest 124 项通过。
- 正式迁移、关系/连续性写入和全书导入仍保持禁用。

## P1 子任务：实体筛选回归（2026-12-30）
- 增加实体查询 continuity_id、entity_type 与名称 q 过滤回归，确保组合筛选仅返回匹配上下文实体。
- 定向 Schema 9 测试 32 项及完整 unittest 124 项通过。
- 正式迁移、关系/连续性写入和全书导入仍保持禁用。

## P1 子任务：叙事事件分页边界回归（2026-12-30）
- 增加 narrative event 查询 limit/offset 边界回归，确认超大 limit 收敛至 200、负 offset 收敛至 0。
- 定向 Schema 9 测试 31 项及完整 unittest 123 项通过。
- 正式迁移、关系/连续性写入和全书导入仍保持禁用。

## P1 子任务：临时资产分页边界回归（2026-12-30）
- 增加 staging assets 查询 limit/offset 边界回归，确认超大 limit 收敛至 100、负 offset 映射至第一页。
- 定向 Schema 9 测试 30 项及完整 unittest 122 项通过。
- 正式迁移、关系/连续性写入和全书导入仍保持禁用。

## P1 子任务：观察分页边界回归（2026-12-30）
- 增加 observation 查询 limit/offset 边界回归，确认超大 limit 收敛至 200、负 offset 收敛至 0。
- 定向 Schema 9 测试 29 项及完整 unittest 121 项通过。
- 正式迁移、关系/连续性写入和全书导入仍保持禁用。

## P1 子任务：实体分页边界回归（2026-12-30）
- 增加实体查询 limit/offset 边界回归，确认超大 limit 收敛至 200、负 offset 收敛至 0。
- 定向 Schema 9 测试 28 项及完整 unittest 120 项通过。
- 正式迁移、关系/连续性写入和全书导入仍保持禁用。

## P1 子任务：API 错误包络回归（2026-12-30）
- 增加 `/api/v2` 404 错误处理器回归，确认响应包含合同字段 `code`、`message`、`details`。
- 定向 Schema 9 测试 27 项及完整 unittest 119 项通过。
- 正式迁移、关系/连续性写入和全书导入仍保持禁用。

## P1 子任务：来源 ID 格式边界（2026-12-30）
- ObservationSourceLink source_id 采用与 Source ID 一致的字母、数字、下划线和连字符格式约束，拒绝路径型或其他非法 ID。
- 定向 Schema 9 测试 26 项及完整 unittest 118 项通过。
- 正式迁移、关系/连续性写入和全书导入仍保持禁用。

## P1 子任务：来源目标缺失回归（2026-12-30）
- 新增内存数据库回归，确认 observation 证据链接引用不存在 source_id 时返回 409，防止孤立来源关联。
- 定向 Schema 9 测试 26 项及完整 unittest 118 项通过。
- 正式迁移、关系/连续性写入和全书导入仍保持禁用。

## P1 子任务：field_path 模型边界回归（2026-12-30）
- 增加 ObservationSourceLink 空 field_path 的模型回归，确保证据定位字段在 API 入口拒绝空值。
- 定向 Schema 9 测试 25 项及完整 unittest 117 项通过。
- 正式迁移、关系/连续性写入和全书导入仍保持禁用。

## P1 子任务：来源字段模型回归（2026-12-30）
- 增加 ObservationSourceLink 空 source_id 的模型回归，确保证据来源字段在 API 入口即被拒绝。
- 定向 Schema 9 测试 25 项及完整 unittest 117 项通过。
- 正式迁移、关系/连续性写入和全书导入仍保持禁用。

## P1 子任务：来源证据空白字段边界（2026-12-30）
- observation source links 拒绝仅空白的 source_id 与 field_path，避免无法定位来源的证据关联。
- 定向 Schema 9 测试 25 项及完整 unittest 117 项通过。
- 正式迁移、关系/连续性写入和全书导入仍保持禁用。

## P1 子任务：证据字段最小边界（2026-12-30）
- Continuity、Observation 和 ObservationSourceLink 的 ID、名称、谓词及 field_path 字段拒绝空字符串，避免空目标或无法定位的证据链接。
- 定向 Schema 9 测试 25 项及完整 unittest 117 项通过。
- 正式迁移、关系/连续性写入和全书导入仍保持禁用。

## P1 子任务：证据重复关联回归（2026-12-30）
- 新增内存数据库回归，确认同一 observation 重复 source/field/evidence 关联返回 409，防止重复证据边。
- 定向 Schema 9 测试 25 项及完整 unittest 117 项通过。
- 正式迁移、关系/连续性写入和全书导入仍保持禁用。

## P1 子任务：审核终态理由回归（2026-12-30）
- 新增内存数据库回归，确认 rejected 等终态 disposition 缺失有效 reason 时返回 400 且不产生修订。
- 定向 Schema 9 测试 24 项及完整 unittest 116 项通过。
- 正式迁移、关系/连续性写入和全书导入仍保持禁用。

## P1 子任务：staging CAS 成功路径回归（2026-12-30）
- 新增真实内存数据库回归，确认匹配 expected_revision 会追加下一版本并保存 accepted disposition。
- 定向 Schema 9 测试 23 项及完整 unittest 115 项通过。
- 正式迁移、关系/连续性写入和全书导入仍保持禁用。

## P1 子任务：staging CAS 冲突回归（2026-12-30）
- 新增真实内存数据库回归，确认过期 expected_revision 始终返回 409 且不会写入新修订。
- 定向 Schema 9 测试 22 项及完整 unittest 114 项通过。
- 正式迁移、关系/连续性写入和全书导入仍保持禁用。

## P1 子任务：审核输入边界回归覆盖（2026-12-30）
- 新增回归断言覆盖 staging `expected_revision >= 0` 与未知字段拒绝，确保 CAS 审核请求不会绕过输入合同。
- 定向 Schema 9 测试 21 项及完整 unittest 113 项通过。
- 正式迁移、关系/连续性写入和全书导入仍保持禁用。

## P1 子任务：审核 disposition 理由边界（2026-12-30）
- staging accepted、duplicate、rejected、unsupported 审核状态均要求非空 reason，防止无依据的终态审核记录。
- 定向 Schema 9 测试 20 项及完整 unittest 112 项通过。
- 正式迁移、关系/连续性写入和全书导入仍保持禁用。

## P1 子任务：临时资产 CAS 输入边界（2026-12-30）
- staging 修订 `expected_revision` 要求非负整数，accepted disposition 必须提供 reason，避免无依据审核接受和无效版本号。
- 定向 Schema 9 测试 20 项及完整 unittest 112 项通过。
- 正式迁移、关系/连续性写入和全书导入仍保持禁用。

## P1 子任务：临时资产审核目标边界（2026-12-30）
- staging asset CAS 修订现在先校验资产存在，未知 asset_id 返回 404，不再尝试创建孤立修订记录。
- 定向 Schema 9 测试 20 项及完整 unittest 112 项通过。
- 正式迁移、关系/连续性写入和全书导入仍保持禁用。

## P1 子任务：叙事查询实体边界（2026-12-30）
- narrative-events 查询要求实体存在，narrative-possessions 查询要求 character 类型实体存在，缺失资源统一返回 404。
- 定向 Schema 9 测试 20 项及完整 unittest 112 项通过。
- 正式迁移、关系/连续性写入和全书导入仍保持禁用。

## P1 子任务：证据来源关联一致性（2026-12-30）
- verified observation 必须至少包含 supports 证据，来源关联键重复会返回 409，避免矛盾或重复证据记录。
- 定向 Schema 9 测试 20 项及完整 unittest 112 项通过。
- 正式迁移、关系/连续性写入和全书导入仍保持禁用。

## P1 子任务：观察 JSON 边界校验（2026-12-30）
- observation `value_json` 与 `context_json` 写入使用严格 JSON 序列化，拒绝 NaN、Infinity 和不可序列化对象并返回 400。
- 定向 Schema 9 测试 20 项及完整 unittest 112 项通过。
- 正式迁移、关系/连续性写入和全书导入仍保持禁用。

## P1 子任务：观察值类型一致性（2026-12-30）
- 观察写入按 `value_kind` 校验 number/text/boolean/entity 的值类型，entity 值要求有效对象实体，未知状态保持空值语义。
- 定向 Schema 9 测试 20 项及完整 unittest 112 项通过。
- 正式迁移、关系/连续性写入和全书导入仍保持禁用。

## P1 子任务：Schema 9 请求未知字段拒绝（2026-12-30）
- Continuity、Observation、ObservationSourceLink 和 StagingAssetPatch 模型启用 `extra=forbid`，未知 JSON 字段进入统一 422 错误包络。
- 定向 Schema 9 测试 20 项及完整 unittest 112 项通过。
- 正式迁移、关系/连续性写入和全书导入仍保持禁用。

## P1 子任务：验证错误包络一致性（2026-12-30）
- `/api/v2` 请求校验失败统一返回 `{code:422,message,details.errors}`，并使用 JSON 可编码错误详情。
- 旧 `/api` 校验响应保持原有 `detail` 结构，完整回归 112 项通过。
- 正式迁移、关系/连续性写入和全书导入仍保持禁用。

## P1 子任务：Schema 9 错误响应包络（2026-12-30）
- `/api/v2` HTTP 错误统一返回 `{code,message,details}`，保留旧 `/api` 响应格式兼容性。
- 资源缺失、冲突和临时写入拒绝均由统一处理器输出合同字段，定向 Schema 9 测试 20 项及完整 unittest 112 项通过。
- 正式迁移、关系/连续性写入和全书导入仍保持禁用。

## P1 子任务：只读资源缺失状态一致性（2026-12-30）
- entity、source 和 observation evidence 详情查询对不存在资源统一返回 404，避免将缺失资源误报为权限错误或空证据集合。
- 定向 Schema 9 测试 20 项及完整 unittest 112 项通过。
- 正式迁移、关系/连续性写入和全书导入仍保持禁用。
