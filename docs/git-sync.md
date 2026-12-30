# HMS Git 同步工具使用说明

脚本：`tools/git-sync.ps1`

固定仓库：`D:\Documents\HMS-Creative-Engine\HMS-Creative-Engine-0.6.0`

代理：`http://127.0.0.1:12450`

Windows 主机执行：

```powershell
.\tools\git-sync.ps1 doctor
.\tools\git-sync.ps1 status
.\tools\git-sync.ps1 fetch
.\tools\git-sync.ps1 push -Branch feature/0.6.0-profession-routes
.\tools\git-sync.ps1 verify -Branch feature/0.6.0-profession-routes
```

`push` 会在工作区有未提交改动、分支为 main、远端分叉或待推送提交包含 data、HMS-Temp-Data、Raw、SQLite 数据库或 AWS 配置时停止。脚本不提交、不合并、不强制推送、不修改 sing-box 配置，也不保存凭据。

本脚本仅完成静态检查，当前 Codex 执行环境无法代表 Windows 主机完成代理端口和 GitHub 连接验收。
