# HMS Creative Engine 开发工具链

- 涉及 GitHub 远端查询、分支信息和 PR 审查时，优先使用已配置的 GitHub MCP。
- 本地 Git 提交和标准推送继续使用 Git，不使用 MCP 文件上传替代 Git 历史同步。
- 涉及前端功能验证时，优先使用 Playwright MCP 或项目已有的浏览器自动化能力。
- 涉及 React、TypeScript、Vite、FastAPI、Python、Playwright 等第三方库接口时，优先使用 Context7 查询对应版本文档。
- MCP 不可用时使用安全替代方法，并在交接记录中说明限制。
- MCP 不得绕过正式数据库保护、临时环境隔离或 Git 安全规则。
- 单个 MCP 不可用时继续推进其他不受影响的开发工作。
