"""U-11 auth format/enum contract helpers (read-only, dry-run/sandbox only).

Declares:
  - ``principal_id`` format validation (draft, pending provider confirmation).
  - ``auth_source`` allowed value set resolved from the versioned registry enum
    ``AUTH_SOURCE`` (abstract enum; NO value is treated as authenticated in
    formal execution — provider/binding TBD by owner; dry-run is format-only).
  - ``approval_reference`` status value set (contract constant; NOT enforced
    against an external system in this phase — external queries disabled).
  - ``ROLES`` / ``ROLE_PERMISSION_MATRIX``: the minimal separation-of-duties
    matrix finalized by ChatGPT in phase 13. Contract/documentation ONLY —
    roles are not enabled until the authentication system is approved and
    isolated-tested; no permission is enforced here and the gate exit-code
    semantics are unchanged (role existence check only, exit code 8).

No real credential validation, no external calls, no auth enablement. Mirrors
the contracts in docs/review/HMS-PARALLEL-012/ (updated by
docs/review/HMS-PARALLEL-013/).
"""
from __future__ import annotations

import re
from typing import Any

# Draft principal_id format — allowed chars and length bounded. Provider TBD;
# recorded as an open question in the U-11 contract. Format-only, not identity.
PRINCIPAL_ID_PATTERN = re.compile(r"^[A-Za-z0-9_.:-]{2,128}$")

# approval_reference statuses defined by the U-11 contract. Used only for
# documentation/reporting in this phase; no external status query is performed
# (decision #5: external approval_reference queries are NOT enabled).
APPROVAL_REFERENCE_STATUSES: tuple[str, ...] = ("pending", "approved", "rejected", "revoked")

AUTH_SOURCE_ENUM_NAME = "AUTH_SOURCE"

# Minimal separation-of-duties role matrix, finalized by ChatGPT in phase 13
# (HMS-PARALLEL-013, decision #2). CONTRACT ONLY — not enforced in this phase:
# role enablement still requires the authentication system to be approved and
# isolated-tested. The simulator gate keeps only a role *existence* check
# (exit code 8); no value/permission enforcement is wired in here.
#
#   viewer   — read-only
#   reviewer — may submit / confirm review decisions, but CANNOT execute a
#              formal migration
#   executor — may only execute a migration that already has an approval
#              reference
#   admin    — may manage configuration and revoke approvals, but CANNOT
#              complete both review and execution under the same identity
ROLES: tuple[str, ...] = ("viewer", "reviewer", "executor", "admin")

ROLE_PERMISSION_MATRIX: dict[str, dict[str, bool]] = {
    "viewer":   {"read": True,  "submit_review": False, "confirm_review": False,
                 "execute_migration": False, "manage_config": False, "revoke_approval": False},
    "reviewer": {"read": True,  "submit_review": True,  "confirm_review": True,
                 "execute_migration": False, "manage_config": False, "revoke_approval": False},
    "executor": {"read": True,  "submit_review": False, "confirm_review": False,
                 "execute_migration": True,  "manage_config": False, "revoke_approval": False},
    "admin":    {"read": True,  "submit_review": True,  "confirm_review": True,
                 "execute_migration": True,  "manage_config": True,  "revoke_approval": True},
}
# Invariant: no single role may both confirm a review and execute a migration,
# except admin — and even admin cannot complete both review and execution under
# the same identity (enforced operationally when auth is enabled, not here).


# ---------------------------------------------------------------------------
# Phase-16 (HMS-PARALLEL-016) contract-only decision constants.
#
# ChatGPT finalized rulings on the 15 phase-15 open questions (Q1–Q15). These
# constants RECORD the finalized decisions as contract targets. They are
# CONTRACT ONLY / NOT ENFORCED: nothing in this module or any validation path
# reads them to change behavior. All enforcement (real auth, external approval
# queries, role permission checks, canon_status linkage enforcement, audit
# writes) remains disabled until the owner separately confirms enablement and
# all preconditions are met. Existing dry-run / sandbox behavior and the gate
# exit-code semantics (3/5/7/8) are unchanged.
#   See docs/review/HMS-PARALLEL-016/阶段十五 15 项决策落地记录与合同更新说明.md
# ---------------------------------------------------------------------------

# Q2 (B2): principal_id uses an auth_source-prefixed namespace
# "{auth_source}:{native_id}". Decision is FINALIZED but landing (updating
# PRINCIPAL_ID_PATTERN / validation) is PENDING provider confirmation. For now
# PRINCIPAL_ID_PATTERN already accepts the ':' char so prefixed ids pass the
# existing format check; no validation behavior or exit-code-8 gate changes.
PRINCIPAL_ID_NAMESPACE_DECISION: str = "{auth_source}:{native_id}"

# Q4 (D3): the auth adapter does NOT retry or lock internally; it passes the
# provider's strategy/result straight through. No adapter exists yet.
AUTH_RETRY_POLICY_DECISION: str = "passthrough"

# Q5 (E1): keep the AUTH_SOURCE value set as-is (oidc/saml/feishu/internal/
# external), no convergence, no aliases. Validation still reads the live
# registry enum (auth_source_allowed_values); this is a contract record only.
AUTH_SOURCE_VALUE_SET_DECISION: frozenset[str] = frozenset(
    {"oidc", "saml", "feishu", "internal", "external"})

# Q7: ROLES is declared up front (see ROLES above) and marked contract_only;
# it does NOT participate in enforcement. The registry does NOT declare a ROLES
# enum yet (to avoid loader drift false positives) until enablement.
ROLES_DECLARATION_PHASE: str = "contract_only"

# Q8a: revocation takes effect immediately — no caching, or only a provably
# expired ultra-short cache. resolve_principal revalidation is not implemented
# yet (roles not enabled).
REVOCATION_PROPAGATION_DECISION: str = "immediate"

# Q8b: audit write failure is fail-closed — the write side must refuse to
# execute (no "write without audit"). Formal promotion_audits table is not
# built and audit writes are not enabled yet.
AUDIT_WRITE_FAILURE_POLICY: str = "fail_closed"


def principal_id_error(value: Any) -> str | None:
    """Return an error message if principal_id fails the declared format, else None."""
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip():
        return "principal_id 缺失或为空"
    if not PRINCIPAL_ID_PATTERN.match(value.strip()):
        return ("principal_id 格式不合法（允许 A-Za-z0-9_.:-，长度 2-128；"
                "提供方未定，格式为草案待确认）")
    return None


def auth_source_allowed_values() -> set[str]:
    from backend.app.services import promotion_mapping as pm
    try:
        reg = pm.load()
    except pm.RegistryError:
        return set()
    enums = reg.get("enums") or {}
    entry = enums.get(AUTH_SOURCE_ENUM_NAME) or {}
    return set(entry.get("values") or [])


def auth_source_error(value: Any) -> str | None:
    """Return an error message if auth_source is not in the declared enum, else None."""
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip():
        return "auth_source 缺失或为空"
    allowed = auth_source_allowed_values()
    if not allowed:
        return "registry 未声明 AUTH_SOURCE 枚举，无法校验 auth_source"
    if value.strip() not in allowed:
        return f"auth_source 取值 {value!r} 不在声明枚举 {AUTH_SOURCE_ENUM_NAME} 中: {sorted(allowed)}"
    return None


def approval_reference_status_error(value: Any) -> str | None:
    """Contract-only check: approval_reference *status* value set.

    NOTE: this phase does NOT resolve an approval_reference to its external
    status. This helper validates only a locally-supplied status token against
    the declared value set, for reporting/tests. Unknown → error.
    """
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip():
        return "approval_reference 状态缺失或为空"
    if value.strip() not in APPROVAL_REFERENCE_STATUSES:
        return (f"approval_reference 状态 {value!r} 不在声明值集 "
                f"{list(APPROVAL_REFERENCE_STATUSES)} 中")
    return None
