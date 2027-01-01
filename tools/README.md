# tools/ — 工程与审阅工具

权威实现位于本目录（仓库内 `tools/`）。复用优先，不重写；一个能力只维护一份。
各脚本 `--help` 为参数权威来源；以下为用途与调用入口速查。安全：均只读或操作
隔离临时目录，不碰正式库 `data\hms.db`。

## Git 同步 / 审阅包

| 脚本 | 用途 | 调用 | 限制 |
|---|---|---|---|
| `git-sync.ps1` | Git 状态/拉取/安全推送/校验/代理诊断：`status fetch push verify doctor` | `tools\git-sync.ps1 status` 等 | **仅推送当前分支**；`-Branch` 与当前分支不一致时拒绝（exit 5）。推送前 `RequireSafePush` 针对实际待推送分支/提交对象校验：脏工作区(2)、main(2)、与远端分叉(3)、待推送提交含禁止路径(4)、无法判定基线(5) 均 fail-closed。无上游新分支以与 origin 默认分支的 merge-base 为基线。代理 `http://127.0.0.1:12450`。文件须 UTF-8 BOM（PS5.1 解析中文）。 |
| `package_codex_review_bundle.py` | 生成可复现审阅包：文件清单 + SHA256 + Git 提交/diff/状态 + 测试摘要 + 交付说明 + 可选 tokens | `python tools\package_codex_review_bundle.py --output <HMS-Temp-Data 下> --base <基线> --test-summary <文件> --notes <文件> --tokens <文件>`；无 `--output` 则打印 manifest JSON | 排除 `.git/.venv/node_modules/data/HMS-Temp-Data/Raw/Assets/Archive/Staging/Runtime/Automation/*.db/*.log/*.zip/凭据` 等；`docs/review/` 排除。`--output` 仅限 `..\HMS-Temp-Data` 下。`--include` 每个文件解析到真实路径后校验仍位于允许根、不含敏感目录段、后缀允许集（json/txt/log/sha256/png），不满足则非零退出，不静默跳过。 |
| `baseline_check.py` | 只读版本与开发基线检查：工作区、分支/HEAD、未提交文件、`VERSION`、`BASELINE.json`、任务指定基线核对；权威基线以实际权威工作区（如 Source）中的 `BASELINE.json` 记录为准，区分权威基线/当前工作区/任务指定基线三者 | `python tools\baseline_check.py [--workspace <目录>] [--expected <提交或分支>] [--authoritative-workspace <目录>] [--json]`（默认读取 `HMS_EXPECTED_BASELINE`；权威工作区按 `authoritative_workspace` 字段自动定位同级目录；由 `scripts\check-env.ps1` 自动调用） | 不修改任何文件/分支；退出码 0=一致（允许警告），2=基线不一致或缺失；新任务 HEAD 未基于权威基线且非已登记授权候选时不通过，无法核实权威基线时不得假装通过 |

## 只读质量审计

| 脚本 | 用途 |
|---|---|
| `audit_*.py` | ability/equipment 映射、canon CSV、人物成长、成长回放、导入审阅合同、provenance 完整度、schema002 staging（各自 `--help`） |
| `run_quality_audits.py` | 批量跑适用只读审计，输出一份 JSON 汇总 |
| `build_review_queue.py` | 从审计 JSON 生成只读优先审阅队列 |

## PILOT / canon / schema 工具（隔离临时，只读预演）

| 脚本 | 用途 |
|---|---|
| `preview_*.py` / `validate_pilot_temp.py` / `import_pilot_temp.py` | PILOT/canon 资产只读预览、校验、隔离临时库导入 |
| `migrate_schema9_temp.py` / `migrate_promotion_audits.py` | 临时库 schema9 构建、promotion_audits 迁移演练（TEMP-ONLY） |
| `promote_staging_to_formal.py` | staging→formal 晋升预演（READ-ONLY）；正式写入须 owner 书面批准 |
| `prepare_upgrade.py` / `prepare_shared_data.py` | 升级/共享数据准备 |

## 依赖

- `.py` 用 `.venv\Scripts\python.exe`（先 `scripts\setup-dev.ps1`）。
- `.ps1` 在 PowerShell 5.1 下执行；含中文的脚本须 UTF-8 BOM。
