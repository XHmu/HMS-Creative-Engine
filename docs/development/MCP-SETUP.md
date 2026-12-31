# HMS MCP 开发工具链

任务编号为 HMS-MCP-001。

## 持久化位置

Codex 用户级配置位于 `C:\Users\XHmu\.codex\config.toml`。Codex CLI、ChatGPT 桌面端和 Codex IDE 扩展共享该配置。

本轮修改前的配置备份为 `C:\Users\XHmu\.codex\config.toml.bak-HMS-MCP-001-20261230-025328`。

## 已注册服务

### Playwright MCP

使用 Microsoft 官方服务，配置为 `npx @playwright/mcp@latest`。

### Context7 MCP

使用 Upstash 官方服务，配置为 `npx -y @upstash/context7-mcp`。

### GitHub MCP

使用 GitHub 官方远程服务 `https://api.githubcopilot.com/mcp/`。

配置已写入，但 OAuth 登录尚未完成。Codex CLI 报告远程服务不支持当前动态客户端注册流程，当前状态为 `Not logged in`。

## 浏览器缓存

本机已有 Playwright 浏览器缓存，位置为 `C:\Users\XHmu\AppData\Local\ms-playwright`，包含 Chromium、Firefox 和 WebKit 相关运行文件。本轮没有重复下载或修改个人浏览器配置。

## 验证结果

- Windows PowerShell 7.7.0，Windows 10.0.26300。
- Codex CLI 0.180.0-alpha.5.1。
- Node.js 26.15.1，满足 Playwright MCP 和 Context7 CLI 的版本要求。
- `config.toml` 已通过 Python `tomllib` 解析。
- `codex mcp list` 显示 Playwright、Context7 和 GitHub 已注册。
- Playwright 和 Context7 的首次 `npx` 启动尝试受当前网络连接限制，未完成工具握手。
- GitHub 只读工具调用尚未完成，原因是 OAuth 未认证。
- 新 Codex 会话复用配置尚未自行创建新会话验证。官方配置说明确认该用户级配置由 Codex CLI、桌面端和 IDE 扩展共享。

## 用户需要完成的操作

如果 GitHub MCP 需要认证，请在 Codex 客户端的 MCP 设置中选择 GitHub 并完成 OAuth 登录。不要把 PAT 粘贴到项目文件、聊天记录或报告中。

完成认证后，可在新 Codex 窗口发送：

```text
检查 GitHub MCP、Playwright MCP 和 Context7 MCP 的连接状态，并只读查询 HMS-Creative-Engine 的默认分支、最新提交和 React 文档。
```

## 恢复方式

恢复本轮修改前的 Codex 配置时，先关闭 Codex 客户端，再将备份文件复制回 `C:\Users\XHmu\.codex\config.toml`，最后重新启动 Codex。

本文件不保存 API Key、Token 或 OAuth 凭据。
