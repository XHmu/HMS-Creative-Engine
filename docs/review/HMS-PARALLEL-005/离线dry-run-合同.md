# 离线 dry-run 命令与报告合同（仅 dry-run；非 dry-run 写入一律拒绝）

- 责任 Bot：HMS开发助理-DSH · 工作智能体：应用工程师 TRAE
- 任务编号：HMS-PARALLEL-005（阶段五）
- 分支：`dev/trae-review-workbench` · 基线 HEAD：`40bc36c181846ef3809f99626434350e8cc0a721`
- 裁决来源：ChatGPT 对阶段四未决问题 P-B-4 / P-B-5 的裁决（任务规格 §一）；阶段五范围 §5。
- 关联来源：
  - 阶段四模块 B 合同 `docs/review/HMS-PARALLEL-004/模块B-审批门禁-接口合同.md` §4（离线命令合同，本轮实现其 dry-run 子集）。
  - 本目录《映射注册表-合同》《审计与决策码-合同》。
  - `tools/migrate_schema9_temp.py` — 只读连接、防误连正式库的模式先例（`storage.connect(path, readonly=True)`、拒绝写入 formal shared data dir）。

> **阶段九更新说明（2026-12-31，非实质变更）**：据 ChatGPT 阶段九裁决（U-09）——409 冲突不得强制覆盖，必须 bump `source_revision` 并重新预演；非 dry-run 非沙箱的正式写入请求保持退出码 3 拒绝；受保护路径退出码 5、认证字段缺失退出码 8 均不变。本合同红线已锁定（`tools/promote_staging_to_formal.py` 无 force/overwrite 代码路径与 CLI 参数，由阶段八测试确认），本轮不改实质。裁决全文见 `docs/review/HMS-PARALLEL-009/未决结构裁决记录.md` U-09。

---

## 1. 范围与红线

本模块**仅实现离线命令的 dry-run（只读预演报告）部分**。严格边界：

- **不得出现可执行正式写入的代码路径**：任何非 `--dry-run` 的调用必须以明确信息拒绝（「未获批准 / 本阶段未实现正式写入」），**不得**有备份、事务写入、`INSERT/UPDATE/DELETE`、`apply()` 调用等代码分支被执行。
- **只读**：对 staging 库与 formal 库均使用只读连接（`storage.connect(path, readonly=True)`）；全程不写 staging、不写 formal、不建表、不改 `user_version`。
- **不碰正式库**：目标库路径若落在 formal shared data dir 内 → 拒绝（与 `migrate_schema9_temp.py` 同模式）；测试用独立临时库。
- **manifest 批量按候选独立处理**（P-B-5）：每个候选独立结果、独立审计预览、独立 decision code；不把整批包装成单一事务 / 单一结果。
- **不改锁定 Schema / CHECK / 业务规则 / 实体分类**。
- 不实现：自动晋升、temp→formal 实际写入、在线 Schema 升级、跨环境请求、服务端批量批准状态机。

### 1.1 相对阶段四模块 B §4 合同的微调（需说明）

| 阶段四参数 | 阶段五处理 | 原因 |
|---|---|---|
| `--dry-run` | **必填语义反转**：本阶段仅支持 `--dry-run`；省略 `--dry-run` 即视为请求正式写入 → 拒绝退出 2 | 本阶段不实现写入 |
| `--backup-label` | 不实现（拒绝） | 无写入路径 |
| `--yes` | 忽略（dry-run 无需二次确认） | 只读 |
| `--require-schema9` | 保留，默认开启；formal 非 Schema 9 → 报告 schema_incompatible 阻塞 | 只读校验 |
| `--selection` | 保留：`asset_ids=a1,a2` / `unit=batch` / `asset_id=a1`；新增 `--manifest <path>` 批量 | P-B-5 |
| `--formal-db` | 可选；缺省时只校验 staging（formal 投影以「目标未连接」标记，不阻塞 staging 侧校验但 decision=blocked 因无 formal 比对） | 允许只看 staging 侧 |

---

## 2. 命令合同

**入口**：`python -B -m tools.promote_staging_to_formal`（新建 `tools/promote_staging_to_formal.py`）。

**参数**：

| 参数 | 必填 | 说明 |
|---|---|---|
| `--staging-db <path>` | 是 | staging 所在库路径（只读来源） |
| `--formal-db <path>` | 否 | 目标 formal 库路径（只读比对）；缺省 → formal 比对标记为未连接 |
| `--selection <spec>` | 三选一/与 manifest 二选一 | `asset_ids=a1,a2` 或 `unit=batch-alpha` 或 `asset_id=a1` |
| `--manifest <path>` | 与 selection 二选一 | JSON 文件，批量候选清单（见 §5） |
| `--operator <str>` | 否 | 操作者标识（自由字符串，非凭据；仅审计预览展示） |
| `--reason <str>` | 否 | 理由（仅审计预览展示） |
| `--expected-revisions <json>` | 否 | CAS 快照 `{"asset_id": revision}`；缺省取库内当前 revision |
| `--dry-run` | **是（本阶段）** | 仅输出报告不写入；未提供 → 拒绝 |
| `--require-schema9` | 否（默认开） | 断言 formal 为 Schema 9 且 formal_target_ready |
| `--output <path>` | 否 | 将报告写入 JSON 文件；缺省打印到 stdout |
| `--quiet` | 否 | 仅输出退出码与简要摘要 |

### 2.1 拒绝条件（退出码）

| 情形 | 退出码 | 说明 |
|---|---|---|
| 正常 dry-run 完成（含候选被阻塞） | 0 | 报告生成成功；阻塞体现在报告 decision，非命令失败 |
| 参数错误 / 缺 staging-db | 2 | 用法错误 |
| 未提供 `--dry-run`（请求正式写入） | 3 | 「未获批准 / 本阶段未实现正式写入路径」 |
| staging 库不可读 / 非 Schema 9 / staging 表缺失 | 4 | 数据源不可用 |
| formal-db 落在 formal shared data dir 内（防误触正式库） | 5 | 安全拒绝 |
| registry 加载失败 / 版本不支持 | 6 | 映射注册表不可用 |
| manifest 解析失败 / 候选项格式非法 | 7 | 批量输入错误 |
| 未预期异常 | 1 | 见 stderr |

---

## 3. 只读执行流程（dry-run）

1. 解析参数；无 `--dry-run` → 退出 3（拒绝写入）。
2. 加载 mapping registry（失败 → 退出 6）。
3. 以只读连接打开 `--staging-db`：校验 `PRAGMA user_version == 9` 且 staging 表存在（失败 → 退出 4）。
4. 解析选择集（selection 或 manifest）；manifest 按候选独立展开。
5. 逐候选（纯 SELECT）：
   - 读取 staging_assets + 最新 revision + candidate_json。
   - 资格判定（accepted + reason 非空 → eligible）。
   - CAS 校验（expected_revisions 与当前 revision；不匹配 → decision=`revision_conflict`）。
   - registry 映射校验：kind 是否在 registry → 否则 `missing_kind_mapping`（blocked）。
   - 字段校验：candidate 键中不在 registry 字段映射的 → `unmapped_field`（blocked），列入 `unmapped_fields`。
   - 目标实体匹配：读 `staging_entity_resolutions` confirmed 行 → 0 条 `no_confirmed_target`、>1 条 `multiple_confirmed_targets`（blocked）；精确匹配到 1 条 → resolved。
   - 来源证据（P-A-5）：source_refs / reference_candidates 为空 → `no_source_evidence`；引用不存在 → `source_ref_unresolvable`；存在但无法关联 → `source_evidence_unrelatable` → 均 `needs_more_evidence`。
   - 计算 canonical content hash 与 idempotency_key。
   - （若 formal-db 提供）只读比对 formal 当前实体 → 生成 diff（基于字段映射契约）；formal 非 Schema 9 / 缺表 → `schema_incompatible`（blocked）。
   - 生成 decision_codes / review_decision（按审计合同 §4）。
   - 生成审计记录预览（JSON，不落库）。
   - 生成「将写入的 formal 表与字段清单」（仅来自 registry；未映射 kind 为空）。
6. 汇总报告 → stdout / `--output` 文件。
7. **全程零写入**：连接均为只读；退出前不 commit 任何写事务（只读连接本就禁止写）。

---

## 4. dry-run 报告结构（JSON）

```jsonc
{
  "report_type": "promotion_dry_run",
  "dry_run": true,
  "generated_at": "<iso utc>",
  "command": "python -B -m tools.promote_staging_to_formal ...",
  "read_only": true,
  "selection": {"mode": "asset_ids|unit|asset_id|manifest", "value": "...", "requested_count": 3},
  "mapping_registry": {"version": "1.0.0", "schema_version": 9, "kinds_enabled": 4},
  "environment": {"staging_db": "<path>", "formal_db": "<path or null>", "formal_connected": true},
  "schema": {
    "staging_version": 9, "staging_tables_present": true,
    "formal_version": 9, "formal_target_ready": true, "formal_missing_tables": []
  },
  "summary": {
    "total": 3, "ready": 1, "needs_more_evidence": 1, "blocked": 1,
    "revision_conflict": 0, "already_applied": 0,
    "blocker_counts": {"mapping": 1, "source_evidence": 1}
  },
  "candidates": [
    {
      "asset_id": "asset-a1", "unit": "batch-a", "kind": "character", "local_id": "lid",
      "source_revision": 3, "eligible": true,
      "idempotency_key": "temp:asset-a1:3:<sha256>",
      "content_hash": "<sha256>",
      "mapping": {
        "defined": true, "entity_type": "character", "dedicated_table": "character_profiles",
        "registry_version": "1.0.0", "unmapped_fields": []
      },
      "target_entity": {"resolved_target_id": "<eid>", "match": "exact_single", "note": ""},
      "source_evidence": {
        "source_refs": [...], "resolvable": [{"source_id":"s1","exists":true}], "missing": [],
        "confirmed_by_operator": false, "relatable": true
      },
      "diff": {"available": true, "changes": [{"field":"name","target":"entities.name","candidate":"X","formal_current":"Y","op":"changed"}]},
      "formal_write_projection": {
        "tables": ["entities","character_profiles","entity_aliases","entity_sources","field_provenance","entity_relations"],
        "fields": {"entities":["name","description","source_type","canon_status"], "character_profiles":["gender", "..."]}
      },
      "blockers": [...],
      "decision_codes": ["blocked"],
      "review_decision": "blocked",
      "audit_preview": {  // 不落库，仅预览，结构对齐 promotion_audits 合同
        "audit_id": "<uuid>", "decided_at": "<iso>", "operator": "<op>", "operator_role": null,
        "environment": "temp", "asset_id": "asset-a1", "source_revision": 3,
        "content_hash": "<sha256>", "idempotency_key": "...", "decision": "blocked",
        "reason": "...", "source_evidence_confirmed": 0, "target_entity_id": null,
        "mapping_registry_version": "1.0.0", "blockers_json": [...], "decision_codes_json": ["blocked"],
        "formal_schema_version_at_decision": 9, "formal_db_identity": null,
        "dry_run": 1, "result": "preview_only", "conflict_json": null
      }
    }
  ],
  "not_found": ["asset-zzz"],
  "safety": {
    "write_path_available": false,
    "databases_touched": ["staging_db(read-only)"],
    "note": "本阶段不实现任何正式写入路径；非 dry-run 调用被拒绝。"
  }
}
```

---

## 5. manifest 批量合同（P-B-5：按候选独立）

`--manifest <path>` 指向 JSON：

```jsonc
{
  "operator": "dsh",
  "reason": "...",
  "expected_revisions": {"asset-a1": 3},
  "items": [
    {"selection": {"mode": "asset_id", "value": "asset-a1"}},
    {"selection": {"mode": "asset_ids", "value": ["asset-a2","asset-a3"]}}
  ]
}
```

- 展开为独立候选项列表；每个候选独立走 §3 流程、独立 decision、独立审计预览。
- 不做整批事务；一个候选失败不影响其他候选的报告（报告中各自标记）。
- manifest 整体格式错误 → 退出 7；单个候选不存在 → 进入 `not_found`，其余正常。

---

## 6. 数据安全保证（验收断言）

- staging / formal 库全程使用只读连接；命令执行前后两库的 `size` / `mtime` / SHA256 不变（dry-run 为纯读，逻辑内容不变）。
- 不创建 `promotion_audits` 表：dry-run 后 `sqlite_master` 无该表。
- 不产生新 revision：`staging_asset_revisions` 行数与 `max(revision)` 不变。
- `original_payload_json` 逐字节不变。
- `--dry-run` 缺省 → 退出 3 且对两库零写入（甚至不打开写连接）。

---

## 7. 验收（测试覆盖）

`tests/test_promote_dry_run.py`：
1. `--dry-run` 缺省 → 退出 3，stderr 含「未获批准 / 未实现正式写入」，两库未被写入。
2. 缺映射 kind（如 `candidate`）→ candidate.decision=`blocked`，code `missing_kind_mapping`，`formal_write_projection.tables` 为空。
3. 未映射字段 → `unmapped_field`，`unmapped_fields` 列出键；已映射字段进入 diff 与 write_projection。
4. 目标实体无匹配 → `no_confirmed_target` blocked；多匹配 → `multiple_confirmed_targets` blocked。
5. 来源为空 → `needs_more_evidence` + `no_source_evidence`；引用不存在 → `needs_more_evidence` + `source_ref_unresolvable`。
6. Schema 不兼容（formal 缺表 / 非 9）→ `blocked` + `schema_incompatible`。
7. `--expected-revisions` 不匹配 → `revision_conflict`（不与 blocked/needs_more_evidence 互换）。
8. 同键同内容重复 dry-run → `already_applied` / no-op；同 revision 不同内容 → 冲突（content_hash 不同）。
9. `needs_more_evidence` 与 `blocked` 不互换：构造仅来源缺失的候选 → 只有 needs_more_evidence，无 blocked；构造仅缺映射的候选 → 只有 blocked，无 needs_more_evidence。
10. 正式库（或任意目标）size/mtime/SHA256 全程不变；staging revision 行数与 original_payload 不变。
11. 不创建 `promotion_audits` 表；`safety.write_path_available == false`。
12. manifest 批量：两候选独立 decision，一个阻塞不影响另一个的报告。
