"""U-13 canon_status state-machine validation (read-only, no auto-advance).

Value set: the registry ``STATUS`` enum (``verified``/``inferred``/``proposed``/
``disputed``/``deprecated``) — sourced from ``main.STATUS`` / frontend
``CANON_STATUS`` (Schema9Catalog.tsx) / ``App.tsx`` statusLabels, declared in
``promotion_mapping_registry.json`` enums.STATUS (versioned).

Transition rules: ``CANON_STATUS_TRANSITIONS`` is the authoritative graph
defined by ChatGPT in phase 13 (HMS-PARALLEL-013), superseding the phase-12
draft. This module only VALIDATES a requested transition (current -> proposed)
and never mutates state ("不自动推进"). Illegal transition -> the caller
blocks. Unknown current/proposed value -> blocked (enum drift rejected by the
loader). Missing evidence -> blocked by the upstream candidate evaluation
(``no_source_evidence`` / ``source_ref_unresolvable``); see ``docs/review/
HMS-PARALLEL-013/canon-status-状态机合同.md`` §3 for the evidence definition.
"""
from __future__ import annotations

from typing import Any

# Authoritative legal transition graph (current -> set of allowed proposed),
# per ChatGPT phase-13 decision (HMS-PARALLEL-013). Identity (current ==
# proposed) is always allowed and handled explicitly in
# ``is_legal_canon_status_transition``; it is not required to appear here.
#
# Legal edges:
#   proposed -> inferred / verified / disputed
#   inferred -> verified / disputed
#   verified -> disputed / deprecated
#   disputed -> verified / deprecated
#   deprecated -> (terminal; identity only)
#
# NOT legal (blocked): proposed->deprecated, inferred->deprecated,
# inferred->proposed, verified->proposed, verified->inferred,
# disputed->proposed, disputed->inferred, deprecated->any-non-deprecated.
CANON_STATUS_TRANSITIONS: dict[str, set[str]] = {
    "proposed": {"proposed", "inferred", "verified", "disputed"},
    "inferred": {"inferred", "verified", "disputed"},
    "verified": {"verified", "disputed", "deprecated"},
    "disputed": {"disputed", "verified", "deprecated"},
    "deprecated": {"deprecated"},
}


def canon_status_values() -> set[str]:
    """Return the declared canon_status value set (registry STATUS enum)."""
    from backend.app.services import promotion_mapping as pm
    try:
        reg = pm.load()
    except pm.RegistryError:
        return set()
    return set((reg.get("enums") or {}).get("STATUS", {}).get("values") or [])


def is_legal_canon_status_transition(current: str | None, proposed: str | None) -> bool:
    """Return True iff current -> proposed is a legal (or identity) transition.

    Evidence presence is NOT checked here: it is enforced upstream in
    ``_evaluate_candidate`` (``no_source_evidence`` / ``source_ref_unresolvable``
    blockers apply to every candidate, including ones requesting a
    canon_status change). A transition is legal purely on the value graph.
    """
    if proposed is None:
        return True  # candidate does not request a canon_status change → no transition
    values = canon_status_values()
    if values and proposed not in values:
        return False  # unknown proposed value → enum drift, blocked
    if current is None or current == proposed:
        return True  # identity or no known current → allow (no auto-advance)
    if values and current not in values:
        return False  # unknown current value
    allowed = CANON_STATUS_TRANSITIONS.get(current)
    if allowed is None:
        return False
    return proposed in allowed


def canon_status_transition_error(current: str | None, proposed: str | None) -> str | None:
    if is_legal_canon_status_transition(current, proposed):
        return None
    return (f"canon_status 非法流转：{current!r} → {proposed!r}（仅校验，不自动推进；"
            f"流转图见 docs/review/HMS-PARALLEL-013/canon-status-状态机合同.md）")


# Enforcement placeholder: transitions that require an approved approval_reference
# (+ a specific role) at write-execution time. MUST remain empty until the
# (phase-16 confirmed) linkage matrix below is enabled by the owner AND the auth
# + approval-query enablement preconditions are met (see docs/review/
# HMS-PARALLEL-016/). Keeping this empty guarantees existing dry-run / sandbox
# behavior is unchanged: no role/approval linkage is enforced, and a legal,
# evidence-sufficient transition still applies even without an approved
# approval_reference. Nothing in this module reads this constant today.
# Q9 (phase 16): confirmed by ChatGPT — this placeholder STAYS EMPTY for now;
# enforcement is not enabled.
CANON_STATUS_TRANSITIONS_REQUIRING_APPROVAL: frozenset[tuple[str, str]] = frozenset()

# Phase-16 CONFIRMED linkage matrix (was phase-15 DRAFT) — anchored in code so
# the contract doc and code stay in sync. See docs/review/
# HMS-PARALLEL-016/阶段十五 15 项决策落地记录与合同更新说明.md §1 Q9 and
# docs/review/HMS-PARALLEL-015/canon_status-证据与审批联动矩阵.md §4.1.
# Q9: ChatGPT confirmed the 6-edge matrix as the contract target. It is
# CONFIRMED / NOT ENFORCED / PENDING OWNER ENABLEMENT: must NOT be read by any
# validation path until the owner enables enforcement and preconditions are met.
# Every edge here is a legal transition in CANON_STATUS_TRANSITIONS (locked by
# test). To enable, move these edges into CANON_STATUS_TRANSITIONS_REQUIRING_APPROVAL
# and wire write-side enforcement (after auth + external-query enablement).
CANON_STATUS_TRANSITIONS_REQUIRING_APPROVAL_DRAFT: frozenset[tuple[str, str]] = frozenset({
    ("proposed", "verified"),
    ("inferred", "verified"),
    ("verified", "disputed"),
    ("verified", "deprecated"),
    ("disputed", "verified"),
    ("disputed", "deprecated"),
})


# ---------------------------------------------------------------------------
# Phase-16 (HMS-PARALLEL-016) contract-only decision constants.
#
# ChatGPT finalized rulings on the phase-15 open questions. These constants
# RECORD the finalized decisions as contract targets. They are CONTRACT ONLY /
# NOT ENFORCED: nothing in this module or any validation path reads them to
# change behavior. No blocker codes are added to promotion_decisions, no gate
# exit codes (3/5/7/8) change, and existing dry-run / sandbox results are
# unchanged.
#   See docs/review/HMS-PARALLEL-016/阶段十五 15 项决策落地记录与合同更新说明.md
# ---------------------------------------------------------------------------

# Q9: the 6-edge approval-requiring matrix is CONFIRMED as the contract target,
# but enforcement is NOT enabled (see CANON_STATUS_TRANSITIONS_REQUIRING_APPROVAL
# placeholder above, which stays empty).
APPROVAL_LINKAGE_MATRIX_CONFIRMED: bool = True

# Q10: confirmed classification for missing / unsatisfied approval_reference or
# role linkage (contract target; not enforced until external query + role
# enforcement are enabled). missing/pending → needs_more_evidence;
# rejected/revoked/insufficient_permission/same_identity → blocked.
APPROVAL_REFERENCE_CLASSIFICATION: dict[str, str] = {
    "missing": "needs_more_evidence",
    "pending": "needs_more_evidence",
    "rejected": "blocked",
    "revoked": "blocked",
    "insufficient_permission": "blocked",
    "same_identity_review_execute": "blocked",
}

# Q11 (A): keep the general evidence caliber — do NOT refine source type or
# evidence level per transition. Every status-change transition requires only
# general source evidence (exists & resolvable), enforced upstream.
EVIDENCE_CALIBER_DECISION: str = "general"

# Q13 (A): approval_reference external query is NOT enabled. It may be enabled
# only by the owner after provider + role matrix + approval-system interface +
# isolation test + audit-write preconditions are all met.
EXTERNAL_QUERY_ENABLED: bool = False

# Q14: fail-closed classification for external-query outcomes (contract target;
# not enforced — external query is disabled). pending → needs_more_evidence;
# rejected/revoked/timeout/unreachable/parse_failure/window_mismatch/
# identity_mismatch → blocked. Never default-allow on any anomaly.
EXTERNAL_QUERY_CLASSIFICATION: dict[str, str] = {
    "pending": "needs_more_evidence",
    "approved": "pass",
    "rejected": "blocked",
    "revoked": "blocked",
    "timeout": "blocked",
    "unreachable": "blocked",
    "parse_failure": "blocked",
    "window_mismatch": "blocked",
    "identity_mismatch": "blocked",
}
# Q14: no caching of approval status; single query per write; timeout rejects.
EXTERNAL_QUERY_CACHING_DECISION: str = "no_cache"
EXTERNAL_QUERY_MODE_DECISION: str = "single_query"
EXTERNAL_QUERY_TIMEOUT_POLICY: str = "reject"
