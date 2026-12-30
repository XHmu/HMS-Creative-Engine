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
import sys
import uuid
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from backend.app import main as _main
from backend.app.core.config import PROJECT_ROOT, shared_data_dir
from backend.app.services import storage, promotion_mapping, promotion_decisions

EXIT_OK = 0
EXIT_USAGE = 2
EXIT_WRITE_REJECTED = 3
EXIT_STAGING_UNAVAILABLE = 4
EXIT_FORMAL_SAFETY = 5
EXIT_REGISTRY_INVALID = 6
EXIT_MANIFEST_INVALID = 7
EXIT_UNEXPECTED = 1


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def _rows(c, sql, args=()) -> list[dict]:
    return [dict(r) for r in c.execute(sql, args)]


def _one(c, sql, args=()):
    r = c.execute(sql, args).fetchone()
    return dict(r) if r else None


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
    content_hash, norm_errors = promotion_decisions.compute_candidate_content_hash(kind, cand, orig)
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
    kind_mapping = promotion_mapping.get_kind_mapping(kind) if reg_version else None
    if reg_version is None:
        blockers.append({"category": "mapping", "code": "registry_invalid",
                         "message": "mapping registry 加载失败", "severity": "blocking"})
    elif kind_mapping is None:
        blockers.append({"category": "mapping", "code": "missing_kind_mapping",
                         "message": f"kind={kind!r} 未在 mapping registry 声明", "severity": "blocking"})
    mapped_keys, unmapped_keys = promotion_mapping.classify_candidate_fields(kind, cand)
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

    ft = promotion_mapping.formal_tables_for_kind(kind)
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
        "asset_id": asset_id, "unit": row.get("unit"), "kind": kind, "local_id": row.get("local_id"),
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
                 "validation_errors": [],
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
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--require-schema9", action="store_true", default=True)
    parser.add_argument("--no-require-schema9", dest="require_schema9", action="store_false")
    parser.add_argument("--output", type=Path, default=None)
    parser.add_argument("--quiet", action="store_true")
    args = parser.parse_args(argv)
    if not args.dry_run:
        sys.stderr.write("拒绝执行：未提供 --dry-run。本阶段未实现正式写入路径（未获批准）；请加 --dry-run 生成只读报告。\n")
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
    report, code = build_report(staging_db=args.staging_db, formal_db=args.formal_db,
                                selection_spec=args.selection, manifest_path=str(args.manifest) if args.manifest else None,
                                operator=args.operator, reason=args.reason, expected_revisions=expected,
                                require_schema9=args.require_schema9,
                                principal_id=args.principal_id, role=args.role, auth_source=args.auth_source,
                                authenticated_at=args.authenticated_at, approval_reference=args.approval_reference)
    if code != EXIT_OK or report is None:
        sys.stderr.write(f"dry-run 失败（退出码 {code}）\n")
        return code
    text = json.dumps(report, ensure_ascii=False, indent=2)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(text, encoding="utf-8")
        if not args.quiet:
            sys.stderr.write(f"dry-run 报告已写入 {args.output}\n")
    else:
        print(text)
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
