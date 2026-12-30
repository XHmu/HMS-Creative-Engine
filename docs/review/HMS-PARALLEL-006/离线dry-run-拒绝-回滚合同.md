# 离线执行器 dry-run / 拒绝 / 回滚合同（阶段六）

- 责任 Bot：HMS开发助理-DSH · 工作智能体：应用工程师 TRAE
- 分支：`dev/trae-review-workbench` · 基线 HEAD：`6d33ac8a961e7f8c79c783238a05dd26d545f76d`
- 裁决来源：ChatGPT 对 Q-6 / Q-7 / Q-8 的裁决（任务规格 §一）。
- 前置合同：`docs/review/HMS-PARALLEL-005/离线dry-run-合同.md`、本目录《映射注册表-Q6Q7-合同》《认证字段合同》。

---

## 1. 范围与红线

- 本模块**仅实现离线命令的 dry-run（只读预演报告）**；纳入 Q-6 规范化、Q-7 hash 新范围与认证字段展示。
- **不得出现可执行正式写入的代码路径**：任何非 `--dry-run` 调用必须以退出码 3 拒绝（明确中文信息），且不打开任何写连接、不建表、不写库。
- 仓库中不得存在正式写入执行代码（`INSERT/UPDATE/DELETE` 到 formal / `apply()` 调用 / 事务写入分支）。
- 迁移演练工具（`tools/migrate_promotion_audits.py`）的写入**仅限显式临时测试库**，且受保护路径连接前拒绝（见《promotion_audits-表与迁移合同》§5）。
- 不改锁定 Schema / CHECK / 业务规则 / 实体分类。

---

## 2. 命令合同（相对阶段五的增量）

入口不变：`python -B -m tools.promote_staging_to_formal`。

### 2.1 新增参数（认证字段，均可选；见《认证字段合同》§4）

| 参数 | 必填 | 说明 |
|---|---|---|
| `--principal-id <str>` | 否 | 外部认证主体标识（仅展示/格式校验，不作凭据） |
| `--role <str>` | 否 | 主体角色（仅展示） |
| `--auth-source <str>` | 否 | 认证来源（仅展示） |
| `--authenticated-at <iso>` | 否 | 认证时间 ISO 8601（仅格式校验；非法 → 退出码 2） |
| `--approval-reference <str>` | 否 | 审批引用（仅展示） |

### 2.2 拒绝条件（退出码，不变 + 强化）

| 情形 | 退出码 | 说明 |
|---|---|---|
| 正常 dry-run 完成（含候选被阻塞） | 0 | 报告生成成功 |
| 参数错误 / 缺 staging-db / `--authenticated-at` 非法 | 2 | 用法错误 |
| 未提供 `--dry-run`（请求正式写入） | 3 | 「未获批准 / 本阶段未实现正式写入路径；请加 --dry-run」 |
| staging 库不可读 / 非 Schema 9 / staging 表缺失 | 4 | 数据源不可用 |
| formal-db 落在 formal shared data dir 内 | 5 | 安全拒绝（连接前） |
| registry 加载失败 / 版本不支持 | 6 | 映射注册表不可用 |
| manifest 解析失败 / 候选项格式非法 | 7 | 批量输入错误 |
| 未预期异常 | 1 | 见 stderr |

> 退出码 3 的拒绝必须发生在**打开任何数据库连接之前**（包括不打开 staging 只读连接），确保零副作用。

---

## 3. dry-run 只读执行流程（增量）

在阶段五流程基础上：

1. 解析参数；无 `--dry-run` → 退出 3（在任何 DB 打开前）。
2. 校验 `--authenticated-at`（若提供）可解析为 ISO 时间 → 否则退出 2（在任何 DB 打开前）。
3. 加载 mapping registry（失败 → 退出 6）。
4. 只读连接 staging（`storage.connect(path, readonly=True)`）；校验 Schema 9 + staging 表（失败 → 退出 4）。
5. 逐候选（纯 SELECT）：
   - 读取 staging_assets + 最新 revision + `candidate_json` + `original_payload_json`。
   - 资格 / CAS / kind 映射 / 未映射字段 / 来源证据 / 目标实体匹配（同阶段五）。
   - **规范化**：`normalize_candidate(kind, candidate)` → 收集 `normalization_errors`；非空 → 追加 blocker `{category: "mapping", code: "normalization_failed"}`。
   - **content hash（Q-7）**：`compute_candidate_content_hash(kind, candidate, original_payload)` → `content_hash`；`idempotency_key = env:asset_id:source_revision:content_hash`。
   - decision_codes / review_decision（同阶段五，含新增 `normalization_failed` → `blocked`）。
   - 审计预览：`build_audit_preview` 纳入认证字段（`principal_id` / `role` / `auth_source` / `authenticated_at` / `approval_reference`）与 `mapping_registry_id`；`dry_run=1`、`result=preview_only`。
6. 汇总报告 → stdout / `--output`。
7. **全程零写入**：连接均只读；不建表、不改 `user_version`、不写 staging / formal。

---

## 4. dry-run 报告结构增量

- 顶层新增 `auth` 摘要：

```jsonc
"auth": {
  "principal_id": "<str or null>",
  "role": "<str or null>",
  "auth_source": "<str or null>",
  "authenticated_at": "<iso or null>",
  "approval_reference": "<str or null>",
  "validation_errors": [],
  "note": "认证字段仅作展示/格式校验，不作批准凭据；正式执行须绑定外部认证主体（本阶段不实现）。"
}
```

- `candidates[].audit_preview` 新增字段：`principal_id`、`role`、`auth_source`、`authenticated_at`、`approval_reference`、`mapping_registry_id`（对齐 promotion_audits 合同 v1）。
- `candidates[]` 新增 `normalization_errors`（数组，规范化失败明细）。
- `mapping_registry` 摘要新增 `id` 字段。

---

## 5. 回滚 / 无副作用保证（验收断言）

dry-run 与拒绝路径必须满足：

1. **dry-run 无副作用**：执行前后 staging / formal 库的 `size` / `mtime` / SHA256 不变；`staging_asset_revisions` 行数与 `max(revision)` 不变；`original_payload_json` 逐字节不变；不创建 `promotion_audits` 表。
2. **非 dry-run 拒绝零副作用**：退出码 3 时，连 staging 只读连接都不打开；目标库 size/mtime/SHA256 不变。
3. **受保护路径拒绝**：`--formal-db` 或迁移演练 `--target-db` 落在 formal shared data dir / 正式库 → 连接前拒绝，目标零变更。
4. **临时库演练失败回滚**：迁移演练注入失败 → `ROLLBACK` 后目标临时库无 `promotion_audits` 半成品表、无 `promotion_audit_migrations` 残留，恢复到迁移前状态（见《promotion_audits-表与迁移合同》§5.2）。
5. **重复 dry-run 幂等**：同一候选重复 dry-run → 第二次 `review_decision = already_applied`（无其他阻塞时）；不产生新 revision、不写库。
6. **阻断不改变原始数据**：候选被阻塞（缺映射 / 未映射字段 / 规范化失败 / 无目标等）时，原始 `candidate_json` / `original_payload_json` / staging 行不变。

---

## 6. 阻塞与决策码（增量）

新增 blocker（归入 `mapping` 类别 → decision `blocked`）：

| category | code | 触发 | decision |
|---|---|---|---|
| `mapping` | `normalization_failed` | `normalize_candidate` 对某已声明字段规范化失败（类型错 / 越界 / 非法 JSON 等） | `blocked` |

其余 blocker → decision 映射与阶段五《审计与决策码-合同》§4.3 完全一致，不变。

---

## 7. 验收（测试覆盖）

`tests/test_promote_dry_run.py`（扩展）：
1. 非 dry-run → 退出码 3，且在打开 DB 前拒绝（staging size/mtime/SHA256 不变）。
2. 缺映射 kind / 未映射字段 / 无目标 / 多匹配 / 来源缺失 / revision 冲突（同阶段五，保持通过）。
3. **新增**：构造规范化失败候选（如 `max_level` 为负、`is_advanced` 为 2、`*_json` 非法 JSON）→ `blocked` + `normalization_failed`，不崩溃。
4. **新增**：认证参数流入 `audit_preview` 与顶层 `auth`；`--authenticated-at` 非法 → 退出码 2；认证字段不改变 decision。
5. **新增**：两个仅元数据（operator/reason）不同的候选 → 同 `content_hash`；`original_payload` 不同 → hash 不同。
6. dry-run 前后 staging/formal size/mtime/SHA256 不变；无 `promotion_audits` 表；`safety.write_path_available == false`。
7. 重复 dry-run → `already_applied`。
