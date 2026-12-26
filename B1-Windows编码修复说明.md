# B1 Windows 编码兼容修复说明

## 本次修复

1. `tests/test_api.py`：读取 `schema_0_2_0.sql` 时显式使用 UTF-8-SIG，避免 Windows 中文系统默认 GBK 解码失败。
2. `tests/test_safety.py`：同样显式指定 UTF-8-SIG，修复安全回归测试导入阶段的编码错误。
3. `tests/test_shared_data.py`：启动子进程时显式指定 UTF-8，并使用 `errors="replace"`，避免 Windows 控制台代码页导致 `UnicodeDecodeError`；同时保留完整 stderr 供失败断言使用。
4. `tests/test_api.py`：将“前端是否已构建”与 Python API 测试分离。若 `frontend/dist` 存在则检查首页及静态资源；若不存在则验证服务明确返回 503 和“前端尚未构建”，不再把未执行前端构建误报成 API 测试失败。

## 测试结果

- 命令：`python -B -m unittest discover -s tests -v`
- 结果：28 项测试通过，0 失败，0 错误。
- 执行环境：本次修复容器为 Linux / Python 3.13；不是用户的 Windows / Python 3.12 环境。
- 测试数据库：全部使用测试代码创建的临时目录和临时 SQLite 数据库；未访问正式公共 data 目录。

## 尚未完成 / 无法验证

1. 本次环境访问 npm registry 超时，`npm ci` 未完成，因此未重新执行 `npm run build`。
2. `npm audit` 未能连接 registry 完成依赖审计。
3. 源码锁文件中的 Vite 仍为 6.3.5。公开安全公告显示该版本低于 6.3.6 的修复版本；更新的 2026 公告又要求 6.4.6 或更高的 6.x 修复版本。由于无法可靠更新并验证 package-lock，未手工篡改锁文件，也不声称漏洞已修复。
4. 未在真实 Windows / Python 3.12 机器上执行本轮测试。需要用户本地验收确认 Windows 行为。

## 验收边界

本修复只调整测试编码与测试边界，不改业务逻辑、数据库 schema、迁移逻辑、正式数据库或用户资料。
