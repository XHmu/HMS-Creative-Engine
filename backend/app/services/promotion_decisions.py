"""Decision code logic for promotion preview / dry-run (read-only).

Implements the locked contract in docs/review/HMS-PARALLEL-005/审计与决策码-合同.md.
The key invariant: ``needs_more_evidence`` (supplementable) and ``blocked``
(invariant failure) are strictly distinguished and never interchangeable.
"""
from __future__ import annotations

import hashlib
import json
from typing import Any, Iterable

DECISION_READY = "ready"
DECISION_NEEDS_MORE_EVIDENCE = "needs_more_evidence"
DECISION_BLOCKED = "blocked"
DECISION_REVISION_CONFLICT = "revision_conflict"
DECISION_ALREADY_APPLIED = "already_applied"

DECISION_CODES = frozenset({
    DECISION_READY,
    DECISION_NEEDS_MORE_EVIDENCE,
    DECISION_BLOCKED,
    DECISION_REVISION_CONFLICT,
    DECISION_ALREADY_APPLIED,
})

# Aggregate precedence (highest first). blocked > revision_conflict >
# needs_more_evidence > already_applied > ready.
_PRECEDENCE = {
    DECISION_BLOCKED: 5,
    DECISION_REVISION_CONFLICT: 4,
    DECISION_NEEDS_MORE_EVIDENCE: 3,
    DECISION_ALREADY_APPLIED: 2,
    DECISION_READY: 1,
}

# Locked blocker (category, code) -> decision code. Mirrors contract §4.3.
BLOCKER_TO_DECISION: dict[tuple[str, str], str] = {
    ("review_status", "disposition_not_accepted"): DECISION_BLOCKED,
    ("missing", "accepted_reason_blank"): DECISION_BLOCKED,
    ("missing", "no_source_evidence"): DECISION_NEEDS_MORE_EVIDENCE,
    ("source_evidence", "source_ref_unresolvable"): DECISION_NEEDS_MORE_EVIDENCE,
    ("source_evidence", "source_evidence_unrelatable"): DECISION_NEEDS_MORE_EVIDENCE,
    ("target_entity", "no_confirmed_target"): DECISION_BLOCKED,
    ("target_entity", "multiple_confirmed_targets"): DECISION_BLOCKED,
    ("mapping", "missing_kind_mapping"): DECISION_BLOCKED,
    ("mapping", "unmapped_field"): DECISION_BLOCKED,
    ("mapping", "structure_invalid"): DECISION_BLOCKED,
    ("mapping", "registry_invalid"): DECISION_BLOCKED,
    ("canon_status", "canon_status_transition_invalid"): DECISION_BLOCKED,
    ("schema_incompatible", "formal_target_not_ready"): DECISION_BLOCKED,
    ("schema_incompatible", "staging_unavailable"): DECISION_BLOCKED,
    ("schema_incompatible", "formal_table_missing"): DECISION_BLOCKED,
    ("conflict", "revision_conflict"): DECISION_REVISION_CONFLICT,
}

# Category-level fallback for codes not enumerated above (still contract-aligned).
_CATEGORY_FALLBACK: dict[str, str] = {
    "review_status": DECISION_BLOCKED,
    "missing": DECISION_BLOCKED,
    "mapping": DECISION_BLOCKED,
    "target_entity": DECISION_BLOCKED,
    "schema_incompatible": DECISION_BLOCKED,
    "conflict": DECISION_REVISION_CONFLICT,
    "source_evidence": DECISION_NEEDS_MORE_EVIDENCE,
}


def decision_for_blocker(blocker: dict[str, Any]) -> str:
    cat = blocker.get("category")
    code = blocker.get("code")
    if isinstance(cat, str) and isinstance(code, str) and (cat, code) in BLOCKER_TO_DECISION:
        return BLOCKER_TO_DECISION[(cat, code)]
    if isinstance(cat, str) and cat in _CATEGORY_FALLBACK:
        return _CATEGORY_FALLBACK[cat]
    return DECISION_BLOCKED


def decision_codes_for_blockers(blockers: Iterable[dict[str, Any]]) -> list[str]:
    """Return deduplicated, precedence-sorted decision codes hit by blockers."""
    codes: list[str] = []
    seen: set[str] = set()
    for b in blockers:
        dc = decision_for_blocker(b)
        if dc not in seen:
            seen.add(dc)
            codes.append(dc)
    codes.sort(key=lambda c: _PRECEDENCE.get(c, 0), reverse=True)
    return codes


def review_decision(codes: Iterable[str], *, already_applied: bool = False) -> str:
    """Aggregate a single decision by precedence."""
    best = DECISION_READY
    for c in codes:
        if _PRECEDENCE.get(c, 0) > _PRECEDENCE.get(best, 0):
            best = c
    if already_applied and best == DECISION_READY:
        return DECISION_ALREADY_APPLIED
    return best


def canonical_content_hash(*, registry_id: str, registry_version: str,
                           normalized_candidate: dict, original_payload: Any,
                           normalized_structures: dict[str, list[dict[str, Any]]] | None = None) -> str:
    """Stable SHA256 over the canonical content envelope (Q-7, extended v1.3.0).

    Scope is fixed: mapping registry {id, version} + registry-normalized
    candidate scalar field set + registry-normalized structure rows (U-01 v1,
    format-only so the hash is DB-independent) + immutable original_payload.
    Audit/runtime metadata (edited_by/edited_at/operator/reason/port/...) and
    source_revision are excluded — source_revision participates only in the
    idempotency key.
    """
    envelope = {
        "mapping_registry": {"id": registry_id, "version": registry_version},
        "normalized_candidate": normalized_candidate,
        "original_payload": original_payload,
    }
    if normalized_structures is not None:
        envelope["normalized_structures"] = normalized_structures
    canonical = json.dumps(envelope, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def compute_candidate_content_hash(kind: str | None, candidate: Any,
                                   original_payload: Any) -> tuple[str, list[dict[str, Any]]]:
    """Load the registry, normalize the declared candidate fields, and hash.

    Returns ``(content_hash, normalization_errors)``. Errors are reported to
    the caller (which surfaces them as ``normalization_failed`` blockers); the
    hash is still computed over the fields that normalized successfully so a
    content identity is always available for reporting. Structure rows (U-01)
    are included format-only (no FK resolver) so structure content changes
    affect the hash for idempotency/no-op/409 correctness.
    """
    from backend.app.services import promotion_mapping as pm
    from backend.app.services import promotion_normalization as pn
    reg = pm.load()
    normalized, errors = pn.normalize_candidate(kind, candidate)
    struct_rows, _struct_errs = pn.normalize_structures(kind, candidate)
    h = canonical_content_hash(registry_id=reg["registry_id"], registry_version=reg["registry_version"],
                               normalized_candidate=normalized, original_payload=original_payload,
                               normalized_structures=struct_rows)
    return h, errors


def idempotency_key(environment: str, asset_id: str, source_revision: int, content_hash: str) -> str:
    return f"{environment}:{asset_id}:{source_revision}:{content_hash}"


def build_audit_preview(*, audit_id: str, decided_at: str, operator: str | None,
                        operator_role: str | None, environment: str, asset_id: str,
                        source_revision: int, content_hash: str, idem_key: str,
                        decision: str, reason: str | None, source_evidence_confirmed: bool,
                        target_entity_id: str | None, registry_version: str,
                        blockers: list[dict[str, Any]], decision_codes: list[str],
                        formal_schema_version: int, formal_db_identity: str | None,
                        conflict: dict[str, Any] | None = None,
                        principal_id: str | None = None, role: str | None = None,
                        auth_source: str | None = None, authenticated_at: str | None = None,
                        approval_reference: str | None = None,
                        mapping_registry_id: str = "") -> dict[str, Any]:
    """Build an audit record preview (JSON only, never persisted to a DB)."""
    return {
        "audit_id": audit_id,
        "decided_at": decided_at,
        "operator": operator or "",
        "operator_role": operator_role,
        "principal_id": principal_id,
        "role": role,
        "auth_source": auth_source,
        "authenticated_at": authenticated_at,
        "approval_reference": approval_reference,
        "environment": environment,
        "asset_id": asset_id,
        "source_revision": source_revision,
        "content_hash": content_hash,
        "idempotency_key": idem_key,
        "decision": decision,
        "reason": reason,
        "source_evidence_confirmed": 1 if source_evidence_confirmed else 0,
        "target_entity_id": target_entity_id,
        "mapping_registry_id": mapping_registry_id,
        "mapping_registry_version": registry_version,
        "blockers_json": blockers,
        "decision_codes_json": decision_codes,
        "formal_schema_version_at_decision": formal_schema_version,
        "formal_db_identity": formal_db_identity,
        "dry_run": 1,
        "result": "preview_only",
        "conflict_json": conflict,
    }
