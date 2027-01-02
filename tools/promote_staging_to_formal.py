"""Offline staging->formal promotion dry-run report (READ-ONLY).

Implements ONLY the ``--dry-run`` subset of the contract in
docs/review/HMS-PARALLEL-005/离线dry-run-合同.md. Any request to actually write
(omitting ``--dry-run``) is rejected with exit code 3 before any database is
opened. There is no executable formal-write code path in this module.

Usage:
    python -B -m tools.promote_staging_to_formal \
        --staging-db <path> [--formal-db <path>] \
        (--selection asset_ids=a1,a2 | --selection unit=batch | --selection asset_id=a1 | --manifest <file>) \
        [--operator <str>] [--reason <str>] [--expected-revisions <json>] \
        --dry-run [--output <file>] [--quiet]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
import sys
import tempfile
import uuid
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from backend.app import main as _main
from backend.app.core.config import PROJECT_ROOT, shared_data_dir
from backend.app.services import storage, promotion_mapping, promotion_decisions, promotion_normalization, promotion_auth, promotion_canon_status
from tools import migrate_promotion_audits

EXIT_OK = 0
EXIT_USAGE = 2
EXIT_WRITE_REJECTED = 3
EXIT_STAGING_UNAVAILABLE = 4
EXIT_FORMAL_SAFETY = 5
EXIT_REGISTRY_INVALID = 6
EXIT_MANIFEST_INVALID = 7
EXIT_AUTH_REJECTED = 8
EXIT_UNEXPECTED = 1


class SandboxSafetyError(RuntimeError):
    """Sandbox path is protected (formal/shared/production/staging) — rejected pre-connect."""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def _rows(c, sql, args=()) -> list[dict]:
    return [dict(r) for r in c.execute(sql, args)]


def _one(c, sql, args=()):
    r = c.execute(sql, args).fetchone()
    return dict(r) if r else None


def _make_ref_resolver(c):
    """Return resolve_refs(table, ids) -> set of existing ids for FK checks.

    Used only for read-only structure validation; returns None when no
    connection is available (degraded format-only check per U-01 spec §6).
    """
    if c is None:
        return None

    def resolver(table: str, ids: list[str]) -> set[str]:
        if not ids:
            return set()
        qmarks = ",".join("?" for _ in ids)
        try:
            return {r["id"] for r in _rows(c, f"SELECT id FROM {table} WHERE id IN ({qmarks})", list(ids))}
        except sqlite3.DatabaseError:
            return set()

    return resolver


def _extract_ref_ids(items) -> list[str]:
    ids: list[str] = []
    for it in items or []:
        if isinstance(it, str) and it.strip():
            ids.append(it.strip())
        elif isinstance(it, dict):
            sid = it.get("source_id") or it.get("id")
            if isinstance(sid, str) and sid.strip():
                ids.append(sid.strip())
    return ids


def _load_json(text: str):
    try:
        return json.loads(text) if text else None
    except (TypeError, json.JSONDecodeError):
        return None


def _resolve_selection(staging_c, selection_spec: str | None, manifest_path: str | None) -> tuple[list[str], dict, list[str]]:
    """Return (asset_ids, selection_info, parse_errors)."""
    errors: list[str] = []
    if manifest_path:
        try:
            data = json.loads(Path(manifest_path).read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            return [], {}, [f"manifest 解析失败：{exc}"]
        if not isinstance(data, dict) or not isinstance(data.get("items"), list):
            return [], {}, ["manifest 必须是含 items 数组的对象"]
        ids: list[str] = []
        for it in data["items"]:
            sel = it.get("selection") if isinstance(it, dict) else None
            if not isinstance(sel, dict):
                errors.append("manifest item 缺少 selection"); continue
            mode = sel.get("mode"); val = sel.get("value")
            if mode == "asset_id" and isinstance(val, str):
                ids.append(val)
            elif mode == "asset_ids" and isinstance(val, list):
                ids.extend(str(x) for x in val)
            elif mode == "unit" and isinstance(val, str):
                rows = _rows(staging_c, "SELECT asset_id FROM staging_assets WHERE unit=?", (val,))
                ids.extend(r["asset_id"] for r in rows)
            else:
                errors.append(f"manifest item selection 非法：{sel!r}")
        return ids, {"mode": "manifest", "value": manifest_path, "requested_count": len(ids)}, errors
    if not selection_spec:
        return [], {}, ["需提供 --selection 或 --manifest"]
    if "=" not in selection_spec:
        return [], {}, ["--selection 格式须为 mode=value"]
    mode, _, value = selection_spec.partition("=")
    mode = mode.strip(); value = value.strip()
    if mode == "asset_id":
        return [value], {"mode": "asset_id", "value": value, "requested_count": 1}, errors
    if mode == "asset_ids":
        ids = [x.strip() for x in value.split(",") if x.strip()]
        return ids, {"mode": "asset_ids", "value": value, "requested_count": len(ids)}, errors
    if mode == "unit":
        rows = _rows(staging_c, "SELECT asset_id FROM staging_assets WHERE unit=?", (value,))
        ids = [r["asset_id"] for r in rows]
        return ids, {"mode": "unit", "value": value, "requested_count": len(ids)}, errors
    return [], {}, [f"未知 selection mode：{mode!r}"]


def _formal_target_status(c_formal) -> dict:
    actual = {r[0] for r in c_formal.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}
    common = set(storage.schema9_tables(tuple(_main.TABLES)))
    missing = sorted(common - actual)
    return {"version": storage.version(c_formal), "ready": not missing, "missing_tables": missing, "actual_table_count": len(actual)}


def _table_exists(c, name: str) -> bool:
    return c.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone() is not None


def _validate_auth_fields(*, principal_id, role, auth_source, authenticated_at,
                          approval_reference, require_all: bool) -> list[str]:
    """Format/presence validation for the five authoritative auth fields.

    ``require_all`` is True for the execution simulator (missing any field →
    reject before connecting); False for dry-run (optional, format-only).
    """
    errors: list[str] = []
    presence = [("principal_id", principal_id), ("role", role),
                ("auth_source", auth_source), ("approval_reference", approval_reference)]
    for name, val in presence:
        if require_all and (not isinstance(val, str) or not val.strip()):
            errors.append(f"{name} 缺失（执行模拟器要求完整认证字段：principal_id/role/auth_source/authenticated_at/approval_reference）")
        elif val is not None and isinstance(val, str) and not val.strip():
            errors.append(f"{name} 为空白字符串")
    if authenticated_at is not None:
        try:
            datetime.fromisoformat(authenticated_at.replace("Z", "+00:00"))
        except ValueError:
            errors.append("authenticated_at 不是合法 ISO 8601 时间")
    elif require_all:
        errors.append("authenticated_at 缺失（执行模拟器要求完整认证字段）")
    # U-11: format/enum checks (dry-run 仅格式校验；不实现真实凭据校验).
    pe = promotion_auth.principal_id_error(principal_id)
    if pe:
        errors.append(pe)
    ae = promotion_auth.auth_source_error(auth_source)
    if ae:
        errors.append(ae)
    return errors


def _sandbox_protected_roots() -> list[Path]:
    roots: list[Path] = []
    sdd = shared_data_dir(PROJECT_ROOT)
    if sdd is not None:
        roots.append(sdd)
    roots.append(PROJECT_ROOT / "data")
    return [Path(p).resolve() for p in roots]


def _assert_safe_sandbox(sandbox: Path, staging: Path | None, formal: Path | None) -> None:
    """Reject protected / formal / staging paths BEFORE opening any connection."""
    resolved = sandbox.resolve()
    for root in _sandbox_protected_roots():
        try:
            resolved.relative_to(root)
        except ValueError:
            continue
        raise SandboxSafetyError(
            f"沙箱库路径 {resolved} 落在受保护目录 {root} 内（正式/共享数据目录），"
            "模拟器拒绝在开库前写入；请提供显式独立临时沙箱库路径。")
    others: list[Path] = []
    if staging is not None:
        others.append(Path(staging))
    if formal is not None:
        others.append(Path(formal))
    sdd = shared_data_dir(PROJECT_ROOT)
    if sdd is not None:
        others.append(sdd / "hms.db")
    for other in others:
        try:
            if other.resolve() == resolved:
                raise SandboxSafetyError(
                    f"沙箱库路径 {resolved} 等于正式库/staging/真实 formal 目标，"
                    "模拟器拒绝写入；请提供显式独立临时沙箱库路径。")
        except OSError:
            continue


def _candidate_payload(c_staging, asset_id: str) -> tuple[dict, dict]:
    row = _one(c_staging,
        "SELECT r.candidate_json, a.original_payload_json "
        "FROM staging_assets a LEFT JOIN staging_asset_revisions r ON r.asset_id=a.asset_id "
        "AND r.revision=(SELECT max(revision) FROM staging_asset_revisions WHERE asset_id=a.asset_id) "
        "WHERE a.asset_id=?", (asset_id,))
    if not row:
        return {}, {}
    return _load_json(row["candidate_json"]) or {}, _load_json(row["original_payload_json"]) or {}


def _write_promotion(c_sandbox, kind: str | None, target_id: str | None,
                     normalized: dict[str, Any],
                     structure_rows: dict[str, list[dict[str, Any]]] | None = None) -> int:
    """Simulate the promotion write: UPDATE entities + UPSERT dedicated table +
    project registry-declared list structures (U-01 v1) into the four relation
    subtables with replace semantics, mirroring ``main.apply()``.

    Only registry-mapped fields/structures that normalized successfully are
    written. Structure keys absent from the candidate are left untouched
    (partial merge, consistent with scalar projection); present keys use
    replace (DELETE-then-INSERT). Returns rows affected.
    """
    mapping = promotion_mapping.get_kind_mapping(kind)
    if not mapping or not target_id:
        return 0
    fm = mapping["field_mapping"]
    by_table: dict[str, dict[str, Any]] = {}
    for field, value in normalized.items():
        spec = fm.get(field)
        if spec is None:
            continue
        by_table.setdefault(spec["target_table"], {})[spec["target_column"]] = value
    rows = 0
    if "entities" in by_table:
        sets = by_table["entities"]
        if sets:
            assignments = ",".join(f"{col}=?" for col in sets)
            cur = c_sandbox.execute(f"UPDATE entities SET {assignments} WHERE id=?", [*sets.values(), target_id])
            rows += max(cur.rowcount, 0)
    dt = mapping["dedicated_table"]
    if dt and dt in by_table:
        cols = by_table[dt]
        existing = c_sandbox.execute(f"SELECT 1 FROM {dt} WHERE entity_id=?", (target_id,)).fetchone()
        if existing:
            if cols:
                assignments = ",".join(f"{col}=?" for col in cols)
                cur = c_sandbox.execute(f"UPDATE {dt} SET {assignments} WHERE entity_id=?", [*cols.values(), target_id])
                rows += max(cur.rowcount, 0)
        else:
            payload = {"entity_id": target_id, **cols}
            names = ",".join(payload.keys())
            placeholders = ",".join("?" for _ in payload)
            c_sandbox.execute(f"INSERT INTO {dt} ({names}) VALUES ({placeholders})", list(payload.values()))
            rows += 1
    # U-01 v1: project validated list structures into relation subtables (replace).
    structures = promotion_mapping.get_structure_fields()
    for name, srows in (structure_rows or {}).items():
        spec = structures.get(name)
        if not spec:
            continue
        ttable = spec["target_table"]
        ref_col = spec["entity_ref_column"]
        c_sandbox.execute(f"DELETE FROM {ttable} WHERE {ref_col}=?", (target_id,))
        for srow in srows:
            payload = {ref_col: target_id, **srow}
            names = ",".join(payload.keys())
            placeholders = ",".join("?" for _ in payload)
            c_sandbox.execute(f"INSERT INTO {ttable} ({names}) VALUES ({placeholders})",
                              list(payload.values()))
            rows += 1
    return rows


def _insert_audit_row(c_sandbox, preview: dict[str, Any], *, dry_run: int, result: str) -> None:
    row = dict(preview)
    row["dry_run"] = dry_run
    row["result"] = result
    for jkey in ("blockers_json", "decision_codes_json", "conflict_json"):
        v = row.get(jkey)
        row[jkey] = json.dumps(v, ensure_ascii=False) if v is not None else None
    cols = list(row.keys())
    placeholders = ",".join("?" for _ in cols)
    c_sandbox.execute(
        f"INSERT INTO promotion_audits ({','.join(cols)}) VALUES ({placeholders})",
        [row[k] for k in cols])


def _db_snapshot(path: Path) -> dict[str, Any]:
    with closing(storage.connect(path, readonly=True)) as c:
        tables = [r[0] for r in c.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]
        counts: dict[str, int | None] = {}
        for t in tables:
            try:
                counts[t] = c.execute(f"SELECT count(*) FROM {t}").fetchone()[0]
            except sqlite3.DatabaseError:
                counts[t] = None
    return {"size": path.stat().st_size, "tables": tables, "counts": counts}


def _simulate_one(c_staging, c_sandbox, c_sandbox_ro, asset_id: str, expected: dict,
                  environment: str, operator: str | None, reason: str | None,
                  reg_version: str, reg_id: str, formal_status: dict,
                  principal_id: str | None, role: str | None, auth_source: str | None,
                  authenticated_at: str | None, approval_reference: str | None,
                  *, _inject_failure: bool = False) -> dict[str, Any]:
    eval_result = _evaluate_candidate(
        c_staging, c_sandbox_ro, asset_id, expected, set(), environment, operator, reason, False,
        reg_version, reg_id, formal_status, principal_id, role, auth_source,
        authenticated_at, approval_reference)
    decision = eval_result["review_decision"]
    blockers = eval_result["blockers"]
    preview = eval_result["audit_preview"]
    content_hash = eval_result["content_hash"]
    idem_key = eval_result["idempotency_key"]
    rev = eval_result["source_revision"]
    target_id = eval_result["target_entity"]["resolved_target_id"]
    kind = eval_result["kind"]
    registry_kind = eval_result.get("registry_kind") or kind
    base = {"asset_id": asset_id, "source_revision": rev, "idempotency_key": idem_key,
            "content_hash": content_hash, "target_entity_id": target_id,
            "decision": decision, "blockers": blockers, "audit_preview": preview,
            "rows_written": 0}
    if decision in ("blocked", "needs_more_evidence", "revision_conflict"):
        return {**base, "result": "not_applied",
                "reason": "候选被阻塞或冲突，未执行晋升写入"}
    # idempotency / content-conflict check inside the transaction
    c_sandbox.execute("BEGIN IMMEDIATE")
    try:
        existing = c_sandbox.execute(
            "SELECT content_hash FROM promotion_audits "
            "WHERE environment=? AND asset_id=? AND source_revision=?",
            (environment, asset_id, rev)).fetchone()
        if existing is not None:
            c_sandbox.execute("ROLLBACK")
            if existing["content_hash"] == content_hash:
                return {**base, "result": "no_op", "decision": "already_applied",
                        "reason": "同幂等键同内容已应用，no-op"}
            return {**base, "result": "conflict_409", "decision": "revision_conflict",
                        "reason": "同 (env, asset_id, source_revision) 内容不同 → 409 冲突，要求重新预演"}
        cand, _orig = _candidate_payload(c_staging, asset_id)
        normalized, _norm_errs = promotion_normalization.normalize_candidate(registry_kind, cand)
        rows = _write_promotion(c_sandbox, registry_kind, target_id, normalized,
                                eval_result["normalized_structures"])
        _insert_audit_row(c_sandbox, preview, dry_run=0, result="applied")
        if _inject_failure:
            raise RuntimeError("injected failure for rollback test")
        c_sandbox.execute("COMMIT")
    except Exception:
        c_sandbox.execute("ROLLBACK")
        raise
    return {**base, "result": "applied", "rows_written": rows}


def _evaluate_candidate(c_staging, c_formal, asset_id: str, expected: dict, seen_keys: set[str],
                        environment: str, operator: str | None, reason: str | None,
                        source_evidence_confirmed: bool, reg_version: str | None,
                        reg_id: str, formal_status: dict | None,
                        principal_id: str | None, role: str | None, auth_source: str | None,
                        authenticated_at: str | None, approval_reference: str | None) -> dict:
    row = _one(c_staging,
        "SELECT a.asset_id,a.unit,a.kind,a.local_id,a.source_refs_json,a.reference_candidates_json,"
        "a.original_payload_json,r.revision,r.candidate_json,r.disposition,r.reason "
        "FROM staging_assets a LEFT JOIN staging_asset_revisions r ON r.asset_id=a.asset_id "
        "AND r.revision=(SELECT max(revision) FROM staging_asset_revisions WHERE asset_id=a.asset_id) "
        "WHERE a.asset_id=?", (asset_id,))
    if not row:
        return {"asset_id": asset_id, "not_found": True, "review_decision": "blocked",
                "decision_codes": ["blocked"],
                "blockers": [{"category": "missing", "code": "asset_not_found",
                              "message": f"asset_id={asset_id!r} 在 staging 中不存在", "severity": "blocking"}]}
    disp = row["disposition"] or "unreviewed"; rev = row["revision"] or 0
    cand = _load_json(row["candidate_json"]) or {}
    orig = _load_json(row["original_payload_json"]) or {}
    srefs = _load_json(row["source_refs_json"]) or []
    rcands = _load_json(row["reference_candidates_json"]) or []
    kind = row.get("kind")
    # 最新候选修订的明确业务分类优先，原始 payload 仅作兜底；与 HTTP 晋升预演一致。
    sem = promotion_mapping.registry_semantics(kind, cand, orig)
    registry_kind = sem["registry_kind"]
    content_hash, norm_errors = promotion_decisions.compute_candidate_content_hash(registry_kind, cand, orig)
    idem_key = promotion_decisions.idempotency_key(environment, asset_id, rev, content_hash)

    blockers: list[dict] = []
    # eligibility
    eligible = disp == "accepted" and bool((row["reason"] or "").strip())
    if disp != "accepted":
        blockers.append({"category": "review_status", "code": "disposition_not_accepted",
                         "message": f"disposition={disp}，仅 accepted 可晋升", "severity": "blocking"})
    elif not (row["reason"] or "").strip():
        blockers.append({"category": "missing", "code": "accepted_reason_blank",
                         "message": "accepted 候选 reason 为空", "severity": "blocking"})
    # CAS
    if asset_id in expected and expected[asset_id] != rev:
        blockers.append({"category": "conflict", "code": "revision_conflict",
                         "message": f"revision 冲突：预期 {expected[asset_id]}，当前 {rev}", "severity": "blocking"})
    # mapping
    kind_mapping = promotion_mapping.get_kind_mapping(registry_kind) if reg_version else None
    if reg_version is None:
        blockers.append({"category": "mapping", "code": "registry_invalid",
                         "message": "mapping registry 加载失败", "severity": "blocking"})
    elif sem.get("blocker_code"):
        blockers.append({"category": "mapping", "code": sem["blocker_code"],
                         "message": sem["reason"], "severity": "blocking"})
    elif kind_mapping is None:
        blockers.append({"category": "mapping", "code": "missing_kind_mapping",
                         "message": (f"staging kind={kind!r} → registry_kind={registry_kind!r} "
                                     "未在 mapping registry 声明（不按名称推断）"), "severity": "blocking"})
    mapped_keys, unmapped_keys = promotion_mapping.classify_candidate_fields(registry_kind, cand)
    if kind_mapping is not None and unmapped_keys:
        blockers.append({"category": "mapping", "code": "unmapped_field",
                         "message": "未映射字段：" + ", ".join(sorted(unmapped_keys)[:5]),
                         "severity": "blocking", "fields": sorted(unmapped_keys)})
    for ne in norm_errors:
        blockers.append({"category": "mapping", "code": "normalization_failed",
                         "message": ne["message"], "severity": "blocking", "field": ne["field"]})
    # source evidence (P-A-5)
    ref_ids = _extract_ref_ids(srefs) + _extract_ref_ids(rcands)
    distinct = sorted(set(ref_ids))
    existing = set()
    if distinct:
        qmarks = ",".join("?" * len(distinct))
        existing = {r["id"] for r in _rows(c_staging, f"SELECT id FROM source_references WHERE id IN ({qmarks})", distinct)}
    missing_srcs = [sid for sid in distinct if sid not in existing]
    resolvable = [sid for sid in distinct if sid in existing]
    if missing_srcs:
        blockers.append({"category": "source_evidence", "code": "source_ref_unresolvable",
                         "message": "引用不存在的来源：" + ", ".join(missing_srcs[:5]), "severity": "blocking"})
    elif not ref_ids:
        blockers.append({"category": "missing", "code": "no_source_evidence",
                         "message": "未提供来源证据", "severity": "blocking"})
    elif kind_mapping is not None and not (mapped_keys & set(cand)):
        blockers.append({"category": "source_evidence", "code": "source_evidence_unrelatable",
                         "message": "来源可解析但无法关联到任何已映射候选字段", "severity": "blocking"})
    # target entity
    target_id = None; target_match = "none"
    trows = _rows(c_staging,
        "SELECT target_entity_id FROM staging_entity_resolutions WHERE asset_id=? AND status='confirmed' ORDER BY position",
        (asset_id,))
    confirmed = [t["target_entity_id"] for t in trows]
    if len(confirmed) == 0:
        blockers.append({"category": "target_entity", "code": "no_confirmed_target",
                         "message": "未解析到 confirmed 目标实体", "severity": "blocking"})
    elif len(confirmed) > 1:
        target_match = "multiple"
        blockers.append({"category": "target_entity", "code": "multiple_confirmed_targets",
                         "message": "多条 confirmed 目标实体：" + ", ".join(confirmed[:5]), "severity": "blocking"})
    else:
        target_id = confirmed[0]; target_match = "exact_single"
    # structure validation (U-01 v1): aliases/sources/provenance/relations
    struct_rows: dict[str, list[dict[str, Any]]] = {}
    if kind_mapping is not None:
        struct_rows, struct_errs = promotion_normalization.normalize_structures(
            kind, cand, target_id=target_id, resolve_refs=_make_ref_resolver(c_formal))
        for se in struct_errs:
            blockers.append({"category": "mapping", "code": "structure_invalid",
                             "message": se["message"], "severity": "blocking",
                             "structure": se.get("structure"), "index": se.get("index"),
                             "field": se.get("field")})
    # U-13: canon_status transition validation (only validates, never auto-advances).
    proposed_status = cand.get("canon_status") if isinstance(cand, dict) else None
    if proposed_status is not None:
        current_status = None
        if c_formal is not None and target_id:
            cur = _one(c_formal, "SELECT canon_status FROM entities WHERE id=?", (target_id,))
            current_status = cur["canon_status"] if cur else None
        cs_err = promotion_canon_status.canon_status_transition_error(current_status, proposed_status)
        if cs_err:
            blockers.append({"category": "canon_status", "code": "canon_status_transition_invalid",
                             "message": cs_err, "severity": "blocking",
                             "current": current_status, "proposed": proposed_status})
    # schema incompatible (formal side)
    if formal_status is not None and not formal_status["ready"]:
        blockers.append({"category": "schema_incompatible", "code": "formal_table_missing",
                         "message": "formal 目标缺失表：" + ", ".join(formal_status["missing_tables"][:5]),
                         "severity": "blocking"})
    # diff (only if formal connected + exact single target + mapping defined)
    diff = {"available": False, "reason": "未解析到目标实体，无法生成 formal 对比", "changes": []}
    if kind_mapping is None:
        diff = {"available": False, "reason": "kind 未映射，无法基于字段契约生成 diff", "changes": []}
    elif c_formal is not None and target_id and target_match == "exact_single":
        ent = _one(c_formal, "SELECT id,name,entity_type,description,source_type,canon_status,status,current_version FROM entities WHERE id=?", (target_id,))
        if ent:
            detail = {}
            t = kind_mapping["dedicated_table"]
            if t:
                drow = _one(c_formal, f"SELECT * FROM {t} WHERE entity_id=?", (target_id,))
                if drow:
                    detail = drow
            changes = []
            for field, spec in kind_mapping["field_mapping"].items():
                if field not in cand:
                    continue
                formal_val = ent.get(spec["target_column"]) if spec["target_table"] == "entities" else detail.get(spec["target_column"])
                op = "unchanged" if formal_val == cand[field] else ("changed" if formal_val is not None else "added")
                changes.append({"field": field, "target": f"{spec['target_table']}.{spec['target_column']}",
                                "candidate": cand[field], "formal_current": formal_val, "op": op})
            diff = {"available": True, "reason": None, "changes": changes}
        else:
            diff = {"available": False, "reason": "目标实体在 formal 库中不存在", "changes": []}
    elif c_formal is None:
        diff = {"available": False, "reason": "未提供 --formal-db，跳过 formal 比对", "changes": []}

    decision_codes = promotion_decisions.decision_codes_for_blockers(blockers)
    already = idem_key in seen_keys and not blockers
    review_decision = promotion_decisions.review_decision(decision_codes, already_applied=already)
    seen_keys.add(idem_key)

    ft = promotion_mapping.formal_tables_for_kind(registry_kind)
    write_projection = {"tables": [], "fields": {}}
    if kind_mapping is not None:
        tables = list(kind_mapping["universal_tables"])
        if kind_mapping["dedicated_table"]:
            tables.append(kind_mapping["dedicated_table"])
        fields: dict[str, list[str]] = {}
        for field, spec in kind_mapping["field_mapping"].items():
            if field not in cand:
                continue
            fields.setdefault(spec["target_table"], []).append(spec["target_column"])
        # U-01 v1: include present structures' target columns in the projection
        for sname, srows in struct_rows.items():
            sspec = promotion_mapping.get_structure_fields().get(sname, {})
            ttable = sspec.get("target_table")
            if ttable and sname in cand:
                fields.setdefault(ttable, []).extend(
                    spec["target_column"] for spec in sspec.get("fields", {}).values())
        write_projection = {"tables": tables, "fields": fields}

    formal_schema_version = formal_status["version"] if formal_status else 0
    audit = promotion_decisions.build_audit_preview(
        audit_id="audit_" + uuid.uuid4().hex, decided_at=_now(), operator=operator, operator_role=None,
        environment=environment, asset_id=asset_id, source_revision=rev, content_hash=content_hash,
        idem_key=idem_key, decision=review_decision,
        reason=(blockers[0]["message"] if blockers else (reason or "dry-run 预演通过")),
        source_evidence_confirmed=source_evidence_confirmed, target_entity_id=target_id,
        registry_version=reg_version or "", blockers=blockers, decision_codes=decision_codes,
        formal_schema_version=formal_schema_version, formal_db_identity=None,
        conflict={"asset_id": asset_id, "expected": expected.get(asset_id), "current": rev} if asset_id in expected and expected[asset_id] != rev else None,
        mapping_registry_id=reg_id, principal_id=principal_id, role=role, auth_source=auth_source,
        authenticated_at=authenticated_at, approval_reference=approval_reference)

    return {
        "asset_id": asset_id, "unit": row.get("unit"), "kind": kind, "registry_kind": registry_kind,
        "semantic": sem, "local_id": row.get("local_id"),
        "source_revision": rev, "eligible": eligible,
        "idempotency_key": idem_key, "content_hash": content_hash,
        "mapping": {"defined": kind_mapping is not None,
                    "entity_type": kind_mapping["entity_type"] if kind_mapping else None,
                    "dedicated_table": kind_mapping["dedicated_table"] if kind_mapping else None,
                    "registry_version": reg_version, "unmapped_fields": sorted(unmapped_keys)},
        "target_entity": {"resolved_target_id": target_id, "match": target_match},
        "source_evidence": {"resolvable": [{"source_id": s, "exists": True} for s in resolvable],
                            "missing": missing_srcs,
                            "relatable": bool(kind_mapping and resolvable and (mapped_keys & set(cand)))},
        "diff": diff,
        "formal_write_projection": write_projection,
        "normalized_structures": struct_rows,
        "blockers": blockers, "normalization_errors": norm_errors,
        "decision_codes": decision_codes, "review_decision": review_decision,
        "audit_preview": audit,
    }


def build_report(*, staging_db: Path, formal_db: Path | None, selection_spec: str | None,
                 manifest_path: str | None, operator: str | None, reason: str | None,
                 expected_revisions: dict | None, require_schema9: bool,
                 environment: str = "temp", principal_id: str | None = None,
                 role: str | None = None, auth_source: str | None = None,
                 authenticated_at: str | None = None, approval_reference: str | None = None
                 ) -> tuple[dict | None, int]:
    """Build the dry-run report. Returns (report, exit_code). Read-only throughout."""
    try:
        reg = promotion_mapping.load()
        reg_version: str | None = reg["registry_version"]
        reg_id: str = reg.get("registry_id", "")
        reg_kinds = len(reg["kinds"])
    except promotion_mapping.RegistryError:
        return None, EXIT_REGISTRY_INVALID
    # U-11: dry-run 仅格式校验认证字段（非阻塞，记入报告；不实现真实凭据校验）
    auth_errors = _validate_auth_fields(
        principal_id=principal_id, role=role, auth_source=auth_source,
        authenticated_at=authenticated_at, approval_reference=approval_reference,
        require_all=False)
    if not staging_db.is_file():
        return None, EXIT_STAGING_UNAVAILABLE
    # safety: never let the formal target be the production shared data dir
    if formal_db is not None:
        try:
            formal_db.resolve().relative_to(shared_data_dir(PROJECT_ROOT))
            return None, EXIT_FORMAL_SAFETY
        except ValueError:
            pass
    with closing(storage.connect(staging_db, readonly=True)) as c_staging:
        if storage.version(c_staging) != storage.SCHEMA9_VERSION:
            return None, EXIT_STAGING_UNAVAILABLE
        tables = {r[0] for r in c_staging.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}
        if not {"staging_assets", "staging_asset_revisions"} <= tables:
            return None, EXIT_STAGING_UNAVAILABLE
        asset_ids, selection_info, sel_errors = _resolve_selection(c_staging, selection_spec, manifest_path)
        if sel_errors:
            return {"errors": sel_errors}, EXIT_MANIFEST_INVALID if manifest_path else EXIT_USAGE
        expected = expected_revisions or {}
        formal_status = None
        c_formal = None
        if formal_db is not None and formal_db.is_file():
            c_formal = storage.connect(formal_db, readonly=True)
            formal_status = _formal_target_status(c_formal)
            if require_schema9 and formal_status["version"] != storage.SCHEMA9_VERSION:
                formal_status = dict(formal_status)
                formal_status["ready"] = False
                formal_status["missing_tables"] = formal_status.get("missing_tables", []) + ["(非 Schema 9)"]
        try:
            seen_keys: set[str] = set()
            candidates = [_evaluate_candidate(c_staging, c_formal, aid, expected, seen_keys,
                                              environment, operator, reason, False,
                                              reg_version, reg_id, formal_status,
                                              principal_id, role, auth_source,
                                              authenticated_at, approval_reference)
                          for aid in asset_ids]
        finally:
            if c_formal is not None:
                c_formal.close()
    not_found = [c["asset_id"] for c in candidates if c.get("not_found")]
    summary = {"ready": 0, "needs_more_evidence": 0, "blocked": 0, "revision_conflict": 0, "already_applied": 0}
    blocker_counts: dict[str, int] = {}
    for c in candidates:
        rd = c.get("review_decision")
        if rd in summary:
            summary[rd] += 1
        for b in c.get("blockers", []):
            blocker_counts[b["category"]] = blocker_counts.get(b["category"], 0) + 1
    report = {
        "report_type": "promotion_dry_run", "dry_run": True, "read_only": True, "generated_at": _now(),
        "selection": selection_info,
        "mapping_registry": {"id": reg_id, "version": reg_version, "schema_version": 9, "kinds_enabled": reg_kinds},
        "auth": {"principal_id": principal_id, "role": role, "auth_source": auth_source,
                 "authenticated_at": authenticated_at, "approval_reference": approval_reference,
                 "validation_errors": auth_errors,
                 "note": "认证字段仅作展示/格式校验，不作批准凭据；正式执行须绑定外部认证主体（本阶段不实现）。"},
        "environment": {"staging_db": str(staging_db), "formal_db": str(formal_db) if formal_db else None,
                        "formal_connected": formal_db is not None},
        "schema": {"staging_version": storage.SCHEMA9_VERSION, "staging_tables_present": True,
                   "formal_version": formal_status["version"] if formal_status else None,
                   "formal_target_ready": formal_status["ready"] if formal_status else None,
                   "formal_missing_tables": formal_status["missing_tables"] if formal_status else []},
        "summary": {"total": len(candidates), **summary, "blocker_counts": blocker_counts},
        "candidates": candidates, "not_found": not_found,
        "safety": {"write_path_available": False,
                   "databases_touched": ["staging_db(read-only)"] + (["formal_db(read-only)"] if formal_db else []),
                   "note": "本阶段不实现任何正式写入路径；非 dry-run 调用被拒绝（退出码 3）。"},
    }
    return report, EXIT_OK


def run_simulation(*, staging_db: Path, sandbox_db: Path, selection_spec: str | None,
                   manifest_path: str | None, expected_revisions: dict | None,
                   environment: str, operator: str | None, reason: str | None,
                   principal_id: str | None, role: str | None, auth_source: str | None,
                   authenticated_at: str | None, approval_reference: str | None,
                   require_schema9: bool = True, _inject_failure: bool = False
                   ) -> tuple[dict | None, int]:
    """Protected execution simulator: writes ONLY to an explicit sandbox DB.

    Auth gate (principal_id authoritative) runs before any connection. The
    sandbox path gate rejects protected / formal / staging paths pre-connect.
    Each candidate is a single transaction (promotion write + promotion_audits
    write); failure injection exercises ROLLBACK with no half-state, and a
    pre-simulation backup guarantees restore on unexpected failure.
    """
    auth_errors = _validate_auth_fields(
        principal_id=principal_id, role=role, auth_source=auth_source,
        authenticated_at=authenticated_at, approval_reference=approval_reference,
        require_all=True)
    if auth_errors:
        return {"errors": auth_errors}, EXIT_AUTH_REJECTED
    try:
        reg = promotion_mapping.load()
    except promotion_mapping.RegistryError:
        return None, EXIT_REGISTRY_INVALID
    reg_version: str = reg["registry_version"]
    reg_id: str = reg.get("registry_id", "")
    try:
        _assert_safe_sandbox(Path(sandbox_db), Path(staging_db), None)
    except SandboxSafetyError:
        return None, EXIT_FORMAL_SAFETY
    sandbox = Path(sandbox_db)
    if not sandbox.is_file():
        return None, EXIT_FORMAL_SAFETY
    if not Path(staging_db).is_file():
        return None, EXIT_STAGING_UNAVAILABLE

    # ensure promotion_audits exists in the sandbox (sandbox passed the gate),
    # THEN take the backup so a restore keeps the table structure but undoes writes.
    with closing(storage.connect(sandbox)) as c_prep:
        if not _table_exists(c_prep, "promotion_audits"):
            migrate_promotion_audits.migrate(sandbox)
    with tempfile.TemporaryDirectory(prefix="hms-sim-backup-") as tmpdir:
        backup_dir = Path(tmpdir)
        backup = storage.make_backup(sandbox, backup_dir, "pre-simulation")
        with closing(storage.connect(staging_db, readonly=True)) as c_staging:
            if storage.version(c_staging) != storage.SCHEMA9_VERSION:
                return None, EXIT_STAGING_UNAVAILABLE
            tables = {r[0] for r in c_staging.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}
            if not {"staging_assets", "staging_asset_revisions"} <= tables:
                return None, EXIT_STAGING_UNAVAILABLE
            asset_ids, selection_info, sel_errors = _resolve_selection(c_staging, selection_spec, manifest_path)
            if sel_errors:
                return {"errors": sel_errors}, EXIT_MANIFEST_INVALID if manifest_path else EXIT_USAGE
            with closing(storage.connect(sandbox, readonly=True)) as c_sandbox_ro:
                formal_status = _formal_target_status(c_sandbox_ro)
                if require_schema9 and formal_status["version"] != storage.SCHEMA9_VERSION:
                    formal_status = dict(formal_status)
                    formal_status["ready"] = False
                    formal_status["missing_tables"] = formal_status.get("missing_tables", []) + ["(非 Schema 9)"]
                pre_snap = _db_snapshot(sandbox)
                staging_pre = _db_snapshot(staging_db)
                expected = expected_revisions or {}
                results: list[dict] = []
                failure: Exception | None = None
                try:
                    with closing(storage.connect(sandbox)) as c_sandbox:
                        for aid in asset_ids:
                            results.append(_simulate_one(
                                c_staging, c_sandbox, c_sandbox_ro, aid, expected, environment,
                                operator, reason, reg_version, reg_id, formal_status,
                                principal_id, role, auth_source, authenticated_at, approval_reference,
                                _inject_failure=_inject_failure))
                except Exception as exc:
                    failure = exc
                    storage.copy_database(backup, sandbox)
                post_snap = _db_snapshot(sandbox)
                staging_post = _db_snapshot(staging_db)
                if failure is not None:
                    raise failure

    summary = {"applied": 0, "no_op": 0, "conflict_409": 0, "not_applied": 0}
    for r in results:
        summary[r["result"]] = summary.get(r["result"], 0) + 1
    report = {
        "report_type": "promotion_sandbox_simulation", "dry_run": False, "sandbox_mode": True,
        "generated_at": _now(),
        "selection": selection_info,
        "environment": environment,
        "mapping_registry": {"id": reg_id, "version": reg_version, "schema_version": 9},
        "auth": {"principal_id": principal_id, "role": role, "auth_source": auth_source,
                 "authenticated_at": authenticated_at, "approval_reference": approval_reference,
                 "validation_errors": [],
                 "note": "执行模拟器：principal_id 为权威批准身份；operator 仅显示兼容。缺任一认证字段 → 拒绝（退出码 8），不写入。"},
        "snapshot": {"pre": pre_snap, "post": post_snap,
                     "staging_unchanged": staging_pre == staging_post},
        "summary": {"total": len(results), **summary},
        "candidates": results,
        "safety": {"write_path_available": False, "sandbox_write": True,
                   "databases_touched": [f"sandbox_db(read-write:{sandbox})", "staging_db(read-only)"],
                   "note": "写入仅限通过门禁的显式沙箱库；正式库/受保护目录/真实 temp→formal 在开库前拒绝（退出码 5）；非 dry-run 正式晋升未批准 → 退出码 3。"},
    }
    return report, EXIT_OK


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="promote_staging_to_formal",
                                     description="staging→formal 晋升离线 dry-run 报告（只读；非 dry-run 写入被拒绝）")
    parser.add_argument("--staging-db", type=Path, required=True)
    parser.add_argument("--formal-db", type=Path, default=None)
    parser.add_argument("--selection", type=str, default=None)
    parser.add_argument("--manifest", type=Path, default=None)
    parser.add_argument("--operator", type=str, default=None)
    parser.add_argument("--reason", type=str, default=None)
    parser.add_argument("--principal-id", type=str, default=None, help="外部认证主体标识（仅展示/校验，不作凭据）")
    parser.add_argument("--role", type=str, default=None, help="主体角色（仅展示）")
    parser.add_argument("--auth-source", type=str, default=None, help="认证来源（仅展示）")
    parser.add_argument("--authenticated-at", type=str, default=None, help="认证时间 ISO 8601（仅格式校验）")
    parser.add_argument("--approval-reference", type=str, default=None, help="审批引用（仅展示）")
    parser.add_argument("--expected-revisions", type=str, default=None)
    parser.add_argument("--dry-run", action="store_true",
                        help="只读预演报告，零写入（与 --sandbox-db 互斥）")
    parser.add_argument("--sandbox-db", type=Path, default=None,
                        help="显式独立临时沙箱库路径：在沙箱中模拟晋升写入+审计写入（单事务）；仅限通过门禁的临时库")
    parser.add_argument("--environment", type=str, default=None,
                        help="环境标识（dry-run 默认 temp；沙箱模拟默认 sandbox），参与幂等键")
    parser.add_argument("--require-schema9", action="store_true", default=True)
    parser.add_argument("--no-require-schema9", dest="require_schema9", action="store_false")
    parser.add_argument("--output", type=Path, default=None)
    parser.add_argument("--quiet", action="store_true")
    args = parser.parse_args(argv)
    if args.dry_run and args.sandbox_db is not None:
        sys.stderr.write("--dry-run 与 --sandbox-db 互斥；dry-run 只读，沙箱模拟写入沙箱库。\n")
        return EXIT_USAGE
    if not args.dry_run and args.sandbox_db is None:
        sys.stderr.write("拒绝执行：未提供 --dry-run 也未提供 --sandbox-db。本阶段未实现正式写入路径（未获批准）；请加 --dry-run 生成只读报告，或加 --sandbox-db 在显式临时沙箱库模拟。\n")
        return EXIT_WRITE_REJECTED
    if args.authenticated_at:
        try:
            datetime.fromisoformat(args.authenticated_at.replace("Z", "+00:00"))
        except ValueError:
            sys.stderr.write("--authenticated-at 必须是 ISO 8601 时间\n")
            return EXIT_USAGE
    if not args.selection and not args.manifest:
        sys.stderr.write("需提供 --selection 或 --manifest\n"); return EXIT_USAGE
    if args.selection and args.manifest:
        sys.stderr.write("--selection 与 --manifest 只能二选一\n"); return EXIT_USAGE
    expected = None
    if args.expected_revisions:
        try:
            expected = json.loads(args.expected_revisions)
            if not isinstance(expected, dict):
                raise ValueError
        except (ValueError, TypeError):
            sys.stderr.write("--expected-revisions 必须是 {asset_id: revision} 的 JSON 对象\n"); return EXIT_USAGE
    environment = args.environment or ("sandbox" if args.sandbox_db is not None else "temp")
    if args.sandbox_db is not None:
        report, code = run_simulation(
            staging_db=args.staging_db, sandbox_db=args.sandbox_db,
            selection_spec=args.selection, manifest_path=str(args.manifest) if args.manifest else None,
            expected_revisions=expected, environment=environment,
            operator=args.operator, reason=args.reason, require_schema9=args.require_schema9,
            principal_id=args.principal_id, role=args.role, auth_source=args.auth_source,
            authenticated_at=args.authenticated_at, approval_reference=args.approval_reference)
        label = "沙箱模拟报告"
    else:
        report, code = build_report(staging_db=args.staging_db, formal_db=args.formal_db,
                                    selection_spec=args.selection, manifest_path=str(args.manifest) if args.manifest else None,
                                    operator=args.operator, reason=args.reason, expected_revisions=expected,
                                    require_schema9=args.require_schema9, environment=environment,
                                    principal_id=args.principal_id, role=args.role, auth_source=args.auth_source,
                                    authenticated_at=args.authenticated_at, approval_reference=args.approval_reference)
        label = "dry-run 报告"
    if code != EXIT_OK or report is None:
        sys.stderr.write(f"{label}失败（退出码 {code}）\n")
        return code
    text = json.dumps(report, ensure_ascii=False, indent=2)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(text, encoding="utf-8")
        if not args.quiet:
            sys.stderr.write(f"{label}已写入 {args.output}\n")
    else:
        print(text)
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
