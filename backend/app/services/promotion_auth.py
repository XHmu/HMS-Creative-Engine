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
