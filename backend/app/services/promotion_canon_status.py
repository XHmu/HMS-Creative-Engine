"""U-13 canon_status state-machine validation (read-only, no auto-advance).

Value set: the registry ``STATUS`` enum (``verified``/``inferred``/``proposed``/
``disputed``/``deprecated``) — sourced from ``main.STATUS`` / frontend
``CANON_STATUS`` (Schema9Catalog.tsx) / ``App.tsx`` statusLabels, declared in
``promotion_mapping_registry.json`` enums.STATUS (versioned).

Transition rules: ``CANON_STATUS_TRANSITIONS`` is a DRAFT graph pending
ChatGPT/owner confirmation (Q-U13-1/Q-U13-2; published after U-11 role matrix).
This module only VALIDATES a requested transition (current -> proposed) and
never mutates state ("不自动推进"). Illegal transition -> the caller blocks.
Unknown current/proposed value -> blocked (enum drift rejected by the loader).
"""
from __future__ import annotations

from typing import Any

# Draft legal transition graph (current -> set of allowed proposed).
# Identity (current == proposed) is always allowed and handled explicitly.
# STATUS: DRAFT — 待 ChatGPT/owner 确认，不视为生效；仅实现合同明确项 + 机制。
CANON_STATUS_TRANSITIONS: dict[str, set[str]] = {
    "proposed": {"proposed", "inferred", "verified", "disputed", "deprecated"},
    "inferred": {"inferred", "proposed", "verified", "disputed", "deprecated"},
    "verified": {"verified", "inferred", "disputed", "deprecated"},
    "disputed": {"disputed", "proposed", "inferred", "verified", "deprecated"},
    "deprecated": {"deprecated", "proposed"},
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
    """Return True iff current -> proposed is a legal (or identity) transition."""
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
            f"流转图为草案待 ChatGPT/owner 确认）")


# Transitions that require an approval + a specific role are NOT enforced in
# this phase (role matrix pending Q-U11-2). Reserved keys for future use:
CANON_STATUS_TRANSITIONS_REQUIRING_APPROVAL: frozenset[tuple[str, str]] = frozenset({
    # e.g. ("disputed", "verified") — to be defined with the U-11 role matrix.
})
