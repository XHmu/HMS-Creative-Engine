"""Temporary business-ization of definition-class staging candidates.

Pure normalization + idempotent materialization into the EXISTING Schema 9
business tables. No new tables, no schema changes, no formal promotion:
every created entity keeps ``canon_status='proposed'`` (unless its latest
review disposition is ``accepted``) and ``entity_context.identity_status=
'candidate'``, and stays traceable to its original staging asset through
``import_lineage`` and ``metadata``.

The mapping contract is fixed:
  人物=character · 职业=profession · 普通技能=skill(ability_kind=skill)
  专长=skill(perk) · 天赋=skill(talent) · 职业知识=skill(knowledge)
  明确特殊能力=skill(power) · 机械图纸=blueprint · 装备=equipment
  普通物品=item(other) · 消耗品=item(consumable) · 材料=item(material)
Unknown / ambiguous / unsupported categories are NEVER guessed into an
entity; they stay as pending candidate assets with explicit reasons.

Source provenance and review state are kept separate (HMS-DATA-ENGINE-005-R1):
``source_type`` records where the data comes from (canon / derived / fanmade /
modified) while ``canon_status`` and ``staging_asset_revisions.disposition``
record review state. An unreviewed candidate extracted from the original book
is therefore ``source_type='canon'`` + ``canon_status='proposed'``, never
mislabeled as fan-made merely because it has not been reviewed yet.

The latest ``candidate_json`` revision always drives business mapping; the
immutable ``original_payload_json`` is retained as evidence and only used as a
field fallback when the candidate revision omits a key.
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from typing import Any

TRANSFORM_VERSION = "temp-business-1.2"
CONTINUITY_ID = "cont_temp_candidates"
ENTITY_ID_PREFIX = "cand_asset_"
RUN_ID = "temp-business-definitions-v1"
DEFINITION_KINDS = frozenset({
    "entity_candidate", "profession_candidate", "ability_candidate", "item_candidate",
})
# The locked main.check() entity contract only accepts these four entity_types
# with dedicated tables. Other contracted categories (blueprint / item /
# consumable / material) have no safe business table and stay as read-only
# candidate business views instead of fabricated entities.
ENTITY_TABLE_TYPES = frozenset({"character", "profession", "skill", "equipment"})
TYPE_TABLE_BY_ENTITY_TYPE = {
    "character": "character_profiles",
    "profession": "professions",
    "skill": "skills",
    "equipment": "equipment",
}
ALLOWED_ATTRIBUTE_CATEGORIES = frozenset({"base", "derived", "resource", "special", "basic"})
CANDIDATE_ATTRIBUTE_PREFIX = "attr_cand_"
CANDIDATE_ENTITY_PREFIX = "cand_"
# Staging dispositions that must not remain an active business projection.
BLOCKED_DISPOSITIONS = frozenset({"rejected", "duplicate", "unsupported"})
# Stable baseline snapshot accepted by main.read_snapshot (no _snapshot_format
# marker: partial legacy snapshot shape; keeps candidate/unreviewed status).
V1_SNAPSHOT_NOTE = "临时候选业务化（未审核）"

# business_category -> (entity_type, ability_kind, item_kind)
CATEGORY_CONTRACT: dict[str, tuple[str, str | None, str | None]] = {
    "character": ("character", None, None),
    "profession": ("profession", None, None),
    "skill": ("skill", "skill", None),
    "specialty": ("skill", "perk", None),
    "talent": ("skill", "talent", None),
    "profession_knowledge": ("skill", "knowledge", None),
    "ability": ("skill", "power", None),
    "blueprint": ("blueprint", None, None),
    "equipment": ("equipment", None, "equipment"),
    "item": ("item", None, "other"),
    "consumable": ("item", None, "consumable"),
    "material": ("item", None, "material"),
}
_CATEGORY_ALIASES = {"knowledge": "profession_knowledge"}
# Technical staging kinds carry an explicit family when no payload semantic exists.
_KIND_FAMILY_FALLBACK = {
    "profession_candidate": "profession",
    "ability_candidate": "ability",
    "item_candidate": "item",
}

_NAME_KEYS = (
    "canonical_name", "canonical_name_candidate", "normalized_name_candidate",
    "entity_name", "profession_name", "ability_name", "equipment_name", "item_name",
    "definition_name", "name", "raw_name", "title", "subject",
)
_DESC_KEYS = ("description", "summary", "advancement_conditions", "notes", "evidence")
_EXPLICIT_CLASS_KEYS = ("entity_kind", "entity_type")
_JSON_FIELDS = ("chapters_json", "source_refs_json", "reference_candidates_json",
                "locator_json", "original_payload_json", "candidate_json")
_QUALITY_UNKNOWN = frozenset({
    "", "未知", "未明确", "未提供", "不明", "unknown", "n/a", "none", "null", "-",
})


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def _as_json(raw: Any, default: Any) -> Any:
    if not raw:
        return default
    if isinstance(raw, (dict, list)):
        return raw
    try:
        return json.loads(raw)
    except (TypeError, ValueError):
        return default


def _scopes(payload: Any) -> list[dict[str, Any]]:
    if not isinstance(payload, dict):
        return []
    inner = payload.get("payload")
    out: list[dict[str, Any]] = []
    if isinstance(inner, dict):
        out.append(inner)
    out.append(payload)
    return [s for s in out if isinstance(s, dict)]


def merged_scope(candidate: Any, original: Any = None) -> dict[str, Any]:
    """Merge original payload with the latest candidate revision (candidate wins).

    Outer staging envelope keys have lower priority than an embedded ``payload``
    scope; the original payload is used only as a fallback for omitted keys.
    """
    merged: dict[str, Any] = {}
    for payload in (original, candidate):
        for scope in reversed(_scopes(payload)):
            merged.update(scope)
    return merged


def pick_name(candidate: Any, original: Any = None) -> str:
    """Unified display-name entry across extraction batches (candidate wins)."""
    for payload in (candidate, original):
        for scope in _scopes(payload):
            for key in _NAME_KEYS:
                value = scope.get(key)
                if isinstance(value, str) and value.strip():
                    return value.strip()
                if isinstance(value, (int, float)) and not isinstance(value, bool):
                    return str(value)
    return ""


def pick_description(candidate: Any, original: Any = None) -> str | None:
    for payload in (candidate, original):
        for scope in _scopes(payload):
            for key in _DESC_KEYS:
                value = scope.get(key)
                if isinstance(value, str) and value.strip():
                    return value.strip()
    return None


def pick_aliases(candidate: Any, original: Any = None) -> list[str]:
    for payload in (candidate, original):
        for scope in _scopes(payload):
            value = scope.get("aliases")
            if isinstance(value, list):
                aliases = [str(x).strip() for x in value if isinstance(x, str) and x.strip()]
                if aliases:
                    return aliases
            elif isinstance(value, str) and value.strip():
                return [x.strip() for x in value.split("，") if x.strip()]
    return []


def pick_first_chapter(chapters: Any, payload: Any = None) -> int | None:
    if isinstance(payload, dict):
        for scope in _scopes(payload):
            for key in ("first_seen_chapter", "first_appearance_chapter", "chapter_number",
                        "source_chapter", "chapter_first", "chapter"):
                value = scope.get(key)
                if isinstance(value, int) and not isinstance(value, bool) and value > 0:
                    return value
                if isinstance(value, str) and value.strip().isdigit():
                    return int(value.strip())
    if isinstance(chapters, list):
        for ch in chapters:
            if isinstance(ch, int) and not isinstance(ch, bool) and ch > 0:
                return ch
            if isinstance(ch, str) and ch.strip().isdigit():
                return int(ch.strip())
    return None


def _clean_text(value: Any) -> str | None:
    if isinstance(value, str):
        stripped = value.strip()
        if stripped and stripped.lower() not in _QUALITY_UNKNOWN and stripped not in _QUALITY_UNKNOWN:
            return stripped
    return None


def pick_quality(candidate: Any, original: Any = None) -> tuple[str | None, str | None]:
    """Return an explicitly provided equipment quality without inventing one."""
    ambiguous = None
    for payload in (candidate, original):
        for scope in _scopes(payload):
            quality = _clean_text(scope.get("quality"))
            if quality:
                return quality, "quality"
            values = scope.get("quality_values")
            if isinstance(values, list):
                cleaned = [_clean_text(v) for v in values]
                unique = sorted({v for v in cleaned if v})
                if len(unique) == 1:
                    return unique[0], "quality_values"
                if len(unique) > 1 and ambiguous is None:
                    ambiguous = "quality_values_ambiguous:" + "/".join(unique)
            elif isinstance(values, str):
                quality = _clean_text(values)
                if quality:
                    return quality, "quality_values"
            lower = _clean_text(scope.get("quality_lower"))
            upper = _clean_text(scope.get("quality_upper"))
            if lower and upper and lower == upper:
                return lower, "quality_range_equal"
    return None, ambiguous


def pick_explicit_field(candidate: Any, original: Any = None, keys: tuple[str, ...] = ()) -> tuple[Any, str | None]:
    for payload in (candidate, original):
        for scope in _scopes(payload):
            for key in keys:
                value = scope.get(key)
                if isinstance(value, str) and value.strip():
                    return value.strip(), key
                if isinstance(value, int) and not isinstance(value, bool):
                    return value, key
    return None, None


_CATEGORY_UNKNOWN = frozenset({
    "", "未知", "未明确", "未提供", "不明", "unknown", "n/a", "none", "null", "-",
    "system", "placeholder", "其他",
})


def pick_profession_category(candidate: Any, original: Any = None) -> tuple[str | None, str | None]:
    for key in ("profession_category", "category", "system_type", "profession_branch", "track"):
        value, source = pick_explicit_field(candidate, original, (key,))
        if isinstance(value, str):
            stripped = value.strip()
            if stripped and stripped.lower() not in _CATEGORY_UNKNOWN and stripped not in _CATEGORY_UNKNOWN:
                return stripped, source
    return None, None


def _classification_token(candidate: Any, original: Any) -> tuple[str | None, str]:
    """Return (normalized_token, source) from explicit classification fields only."""
    for label, payload in (("candidate", candidate), ("original", original)):
        for scope in _scopes(payload):
            for key in _EXPLICIT_CLASS_KEYS:
                raw = scope.get(key)
                if isinstance(raw, str) and raw.strip():
                    return raw.strip().lower(), label
    return None, "none"


def classify_source(candidate: Any, original: Any = None) -> dict[str, str]:
    """Separate data provenance (source_type) from review status (canon_status).

    Existing product enums are reused: source_type in canon/derived/fanmade/
    modified; canon_status keeps proposed for unreviewed candidates (never
    promoted to verified without an accepted review disposition).
    """
    markers: list[str] = []
    for payload in (candidate, original):
        for scope in _scopes(payload):
            for key in ("source_type", "audit_status", "verification_status",
                        "confidence", "source_classification"):
                value = scope.get(key)
                if isinstance(value, str) and value.strip():
                    markers.append(value.strip().lower())
    joined = " ".join(markers)
    if any(token in joined for token in ("fan_work", "fanmade", "fan-made", "fanon", "同人", "二创")):
        return {"source_type": "fanmade", "canon_status": "proposed",
                "source_classification": "fanmade"}
    if any(token in joined for token in ("modified", "改写", "改编")):
        return {"source_type": "modified", "canon_status": "proposed",
                "source_classification": "modified"}
    if any(token in joined for token in ("canon_derived", "derived", "inferred",
                                          "inference", "推断", "推测")):
        return {"source_type": "derived", "canon_status": "inferred",
                "source_classification": "canon_derived"}
    explicit = any("canon_explicit" in marker or marker == "verified_canon"
                   for marker in markers)
    return {"source_type": "canon", "canon_status": "proposed",
            "source_classification": "canon_explicit" if explicit else "canon_candidate"}


def normalize_disposition(value: str | None) -> str:
    return (value or "unreviewed").strip().lower() or "unreviewed"


def is_blocked_disposition(value: str | None) -> bool:
    return normalize_disposition(value) in BLOCKED_DISPOSITIONS


def projection_state(classification: dict[str, str], disposition: str | None) -> dict[str, str]:
    """Map staging review disposition onto entity status/canon status."""
    disp = (disposition or "unreviewed").strip().lower() or "unreviewed"
    if disp in BLOCKED_DISPOSITIONS:
        return {"disposition": disp, "status": "archived",
                "source_type": classification["source_type"],
                "canon_status": classification["canon_status"]}
    if disp == "accepted":
        canon = classification["canon_status"]
        if classification["source_type"] == "canon":
            canon = "verified"
        return {"disposition": disp, "status": "active",
                "source_type": classification["source_type"], "canon_status": canon}
    return {"disposition": disp, "status": "active",
            "source_type": classification["source_type"],
            "canon_status": classification["canon_status"]}


_TYPE_CONTEXT_TABLES = {
    "skill": "ability_definition_context",
    "equipment": "item_definition_context",
}


def _projection_metadata(d: dict[str, Any], state: dict[str, str], projection_status: str,
                         pending_reason: str | None,
                         projected_aliases: list[str]) -> dict[str, Any]:
    return {
        "candidate": True,
        "candidate_status": state["disposition"],
        "projection_status": projection_status,
        "pending_reason": pending_reason,
        "asset_id": d["asset_id"],
        "local_id": d["local_id"],
        "unit": d["unit"],
        "staging_kind": d["staging_kind"],
        "business_category": d["business_category"],
        "ability_kind": d["ability_kind"],
        "item_kind": d["item_kind"],
        "source_revision": d["revision"],
        "source_row_sha256": d["source_row_sha256"],
        "first_chapter": d["chapter"],
        "unmapped_fields": d["unmapped_fields"],
        "source_type": state["source_type"],
        "canon_status": state["canon_status"],
        "source_classification": d["source_classification"],
        "quality_source": d.get("quality_source"),
        "projected_aliases": projected_aliases,
        "transform_version": TRANSFORM_VERSION,
    }


def _refresh_v1_snapshot(c: Any, eid: str, etype: str, name: str, status: str,
                         state: dict[str, str]) -> None:
    c.execute(
        "UPDATE entity_versions SET snapshot_json=? WHERE entity_id=? AND version_number=1 "
        "AND change_note=?",
        (_json_text({"id": eid, "entity_type": etype, "name": name,
                     "current_version": 1, "status": status,
                     "source_type": state["source_type"],
                     "canon_status": state["canon_status"]}, "{}"),
         eid, V1_SNAPSHOT_NOTE))


def _remove_business_row(c: Any, eid: str, etype: str | None) -> None:
    """Remove one business type-table projection row (and its context row)."""
    if etype not in TYPE_TABLE_BY_ENTITY_TYPE:
        return
    context_table = _TYPE_CONTEXT_TABLES.get(etype)
    if context_table:
        c.execute(f"DELETE FROM {context_table} WHERE entity_id=?", (eid,))
    c.execute(f"DELETE FROM {TYPE_TABLE_BY_ENTITY_TYPE[etype]} WHERE entity_id=?", (eid,))


def _clear_business_projection(c: Any, eid: str, etype: str | None) -> None:
    """Clear candidate-managed business fields while keeping the baseline row
    required by main.check() for the entity's structural entity_type."""
    if etype == "skill":
        c.execute("DELETE FROM ability_definition_context WHERE entity_id=?", (eid,))
        c.execute("UPDATE skills SET skill_category=NULL WHERE entity_id=?", (eid,))
    elif etype == "equipment":
        c.execute("DELETE FROM item_definition_context WHERE entity_id=?", (eid,))
        c.execute("UPDATE equipment SET equipment_type=NULL, quality=NULL WHERE entity_id=?", (eid,))
    elif etype == "profession":
        c.execute("UPDATE professions SET profession_category=NULL WHERE entity_id=?", (eid,))
    elif etype == "character":
        c.execute("UPDATE character_profiles SET extra_data='{}' WHERE entity_id=?", (eid,))


def _conversion_blockers(c: Any, eid: str, old_type: str, new_type: str) -> list[str]:
    """Reasons an existing type projection cannot be safely converted in place.

    Existing references/typed rows would become contradictory if rebuilt under
    another business type, so such candidates are archived as pending instead
    of rewriting references or losing audit/user data.
    """
    if old_type == new_type:
        return []

    def exists(sql: str, args: tuple[Any, ...] = (eid,)) -> bool:
        try:
            return c.execute(sql, args).fetchone() is not None
        except sqlite3.Error:
            return False

    blockers: list[str] = []
    if exists("SELECT 1 FROM narrative_possessions WHERE definition_id=?"):
        blockers.append("narrative_possession_reference")
    if exists("SELECT 1 FROM acquisition_events WHERE definition_id=?"):
        blockers.append("acquisition_event_reference")
    if exists("SELECT 1 FROM possession_observations WHERE definition_id=?"):
        blockers.append("possession_observation_reference")
    if old_type == "skill":
        if exists("SELECT 1 FROM character_skill_instances WHERE definition_id=?"):
            blockers.append("character_skill_instance_reference")
        if exists("SELECT 1 FROM skills WHERE entity_id=? AND (skill_rank IS NOT NULL "
                  "OR max_level IS NOT NULL OR profession_id IS NOT NULL "
                  "OR acquisition_methods_json NOT IN ('[]','') "
                  "OR prerequisites_json NOT IN ('{}',''))"):
            blockers.append("old_business_row_has_extra_data")
    elif old_type == "equipment":
        if exists("SELECT 1 FROM character_equipment_instances WHERE definition_id=?"):
            blockers.append("character_equipment_instance_reference")
        if exists("SELECT 1 FROM equipment WHERE entity_id=? AND (required_level IS NOT NULL "
                  "OR durability IS NOT NULL OR attribute_effects_json NOT IN ('[]','') "
                  "OR special_effects_json NOT IN ('[]',''))"):
            blockers.append("old_business_row_has_extra_data")
    elif old_type == "profession":
        if exists("SELECT 1 FROM character_professions WHERE profession_id=?"):
            blockers.append("character_profession_reference")
        if exists("SELECT 1 FROM professions WHERE parent_profession_id=?"):
            blockers.append("child_profession_reference")
        if exists("SELECT 1 FROM entity_relations WHERE relation_type='parent_profession' "
                  "AND (source_entity_id=? OR target_entity_id=?)", (eid, eid)):
            blockers.append("parent_profession_relation")
        if exists("SELECT 1 FROM professions WHERE entity_id=? AND (parent_profession_id IS NOT NULL "
                  "OR base_attributes_json NOT IN ('{}','') "
                  "OR growth_rules_json NOT IN ('{}','') "
                  "OR special_traits_json NOT IN ('{}','') "
                  "OR coalesce(is_advanced,0) NOT IN (0))"):
            blockers.append("old_business_row_has_extra_data")
    elif old_type == "character":
        if exists("SELECT 1 FROM character_snapshots WHERE character_id=?"):
            blockers.append("character_snapshot_reference")
        if exists("SELECT 1 FROM growth_events WHERE character_id=?"):
            blockers.append("growth_event_reference")
        if exists("SELECT 1 FROM narrative_event_participants WHERE entity_id=?"):
            blockers.append("narrative_event_participant_reference")
        if exists("SELECT 1 FROM character_profiles WHERE entity_id=? AND ("
                  "gender IS NOT NULL OR race_id IS NOT NULL OR birth_date IS NOT NULL "
                  "OR origin_location_id IS NOT NULL OR faction_id IS NOT NULL "
                  "OR background IS NOT NULL OR biography IS NOT NULL "
                  "OR coalesce(personality_json,'{}') NOT IN ('{}','') "
                  "OR coalesce(appearance_json,'{}') NOT IN ('{}',''))"):
            blockers.append("old_business_row_has_extra_data")
    return blockers


def classify_category(staging_kind: str | None, candidate: Any,
                      original: Any = None) -> tuple[str | None, str | None]:
    """Resolve the fixed business category. Returns (category, pending_reason)."""
    token, source = _classification_token(candidate, original)
    if token is None:
        family = _KIND_FAMILY_FALLBACK.get(staging_kind or "")
        if family:
            return family, None
        return None, "missing_business_semantics"
    if "/" in token or "_or_" in token:
        return None, "ambiguous_business_category"
    category = _CATEGORY_ALIASES.get(token, token)
    if category in CATEGORY_CONTRACT:
        return category, None
    if category in {"unknown", "other", "ab"}:
        return None, "unknown_business_category"
    return None, "unsupported_business_category"


def normalize_definition(row: dict[str, Any]) -> dict[str, Any]:
    """Pure A1 unified normalization entry for one definition-class staging asset."""
    cand = _as_json(row.get("candidate_json"), {})
    orig = _as_json(row.get("original_payload_json"), {})
    chapters = _as_json(row.get("chapters_json"), [])
    source_refs = _as_json(row.get("source_refs_json"), [])
    reference_candidates = _as_json(row.get("reference_candidates_json"), [])
    locator = _as_json(row.get("locator_json"), {})
    scope = merged_scope(cand, orig)
    name = pick_name(cand, orig)
    category, pending_reason = classify_category(row.get("kind"), cand, orig)
    if not name:
        category, pending_reason = None, "missing_name"
    entity_type, ability_kind, item_kind = CATEGORY_CONTRACT.get(category, (None, None, None))
    disposition = normalize_disposition(row.get("disposition"))
    revision = row.get("revision") or 0
    classification = classify_source(cand, orig)
    quality, quality_source = pick_quality(cand, orig)
    profession_category, profession_category_source = pick_profession_category(cand, orig)
    equipment_type, equipment_type_source = pick_explicit_field(
        cand, orig, ("equipment_type", "equipment_type_raw"))
    max_level, max_level_source = pick_explicit_field(cand, orig, ("max_level",))
    if not (isinstance(max_level, int) and not isinstance(max_level, bool) and max_level >= 0):
        max_level, max_level_source = None, None
    # Explicit fields that have no safe business-column destination are retained
    # with a reason rather than dropped or coerced into a formula.
    unmapped: dict[str, str] = {}
    for key, value in scope.items():
        if isinstance(value, (dict, list)) and key not in {"aliases", "effects", "quality_values",
                                                          "restrictions", "learn_conditions",
                                                          "learning_conditions", "facts"}:
            unmapped[key] = "structure_not_mapped"
        elif isinstance(value, str) and key in {"ability_type", "definition_type", "definition_kind",
                                                "type", "category", "source_category"}:
            # Description text and source descriptors are never turned into formulas.
            unmapped[key] = "descriptor_retained_not_calculated"
    if quality_source and quality_source.startswith("quality_values_ambiguous"):
        unmapped["quality"] = quality_source
    return {
        "asset_id": row["asset_id"],
        "local_id": row.get("local_id"),
        "unit": row.get("unit"),
        "staging_kind": row.get("kind"),
        "revision": revision,
        "package_sha256": row.get("package_sha256"),
        "source_row_sha256": row.get("row_sha256"),
        "locator": locator if isinstance(locator, dict) else {},
        "entity_id": ENTITY_ID_PREFIX + row["asset_id"],
        "name": name,
        "description": pick_description(cand, orig),
        "aliases": pick_aliases(cand, orig),
        "chapter": pick_first_chapter(chapters, merged_scope(cand, orig)) or pick_first_chapter(chapters, orig),
        "chapters": chapters if isinstance(chapters, list) else [],
        "business_category": category,
        "entity_type": entity_type,
        "ability_kind": ability_kind,
        "item_kind": item_kind,
        "quality": quality if entity_type == "equipment" else None,
        "quality_source": quality_source if entity_type == "equipment" else None,
        "profession_category": profession_category if entity_type == "profession" else None,
        "profession_category_source": profession_category_source if entity_type == "profession" else None,
        "equipment_type": equipment_type if entity_type == "equipment" and isinstance(equipment_type, str) else None,
        "max_level": max_level if entity_type == "profession" else None,
        "source_type": classification["source_type"],
        "canon_status": classification["canon_status"],
        "source_classification": classification["source_classification"],
        "source_refs": source_refs if isinstance(source_refs, list) else [],
        "reference_candidates": reference_candidates if isinstance(reference_candidates, list) else [],
        "pending_reason": pending_reason,
        "unmapped_fields": unmapped,
        "payload": scope,
        "candidate": cand,
        "original": orig,
        "disposition": disposition,
        "revision_reason": row.get("reason"),
    }


def load_definitions(c: Any) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Read every definition-class staging asset with its latest candidate revision."""
    latest = ("FROM staging_assets a LEFT JOIN staging_asset_revisions r ON r.asset_id=a.asset_id "
              "AND r.revision=(SELECT max(revision) FROM staging_asset_revisions WHERE asset_id=a.asset_id)")
    sql = ("SELECT a.*, r.revision, r.candidate_json, r.disposition, r.reason " + latest +
           " WHERE a.kind IN (" + ",".join("?" * len(DEFINITION_KINDS)) + ") ORDER BY a.kind, a.local_id")
    rows = [dict(r) for r in c.execute(sql, tuple(sorted(DEFINITION_KINDS)))]
    definitions = [normalize_definition(r) for r in rows]
    return definitions, rows


def _json_text(value: Any, default: str) -> str:
    return json.dumps(value, ensure_ascii=False, allow_nan=False) if value is not None else default


def ensure_candidate_continuity(c: Any) -> None:
    """Single authority for the temporary candidate continuity row."""
    c.execute("INSERT OR IGNORE INTO continuities(id,name,kind,parent_id) VALUES(?,?,?,NULL)",
              (CONTINUITY_ID, "临时候选业务资料（未审核）", "legacy_unresolved"))


def _ensure_continuity(c: Any, now: str) -> None:
    ensure_candidate_continuity(c)


def ensure_candidate_entity_baseline(c: Any, eid: str, etype: str, name: str,
                                     now: str | None = None, *,
                                     source_type: str = "canon",
                                     canon_status: str = "proposed",
                                     status: str = "active") -> None:
    """Authoritative candidate-entity baseline contract (Task A owned).

    Every ``cand_%`` entity that uses a first-class entity_type accepted by
    ``main.check()`` must have the matching dedicated type-table row, a
    ``candidate`` entity_context and an ``entity_versions`` v1 baseline. No
    fabricated IDs, no promoted canon status, idempotent on rerun. Used by both
    Task A definition materialization and Task B reference stubs.
    """
    if etype not in ENTITY_TABLE_TYPES:
        return
    stamp = now or _now()
    table = TYPE_TABLE_BY_ENTITY_TYPE[etype]
    c.execute(f"INSERT OR IGNORE INTO {table}(entity_id) VALUES(?)", (eid,))
    c.execute("INSERT OR IGNORE INTO entity_context(entity_id,continuity_id,identity_status,created_at) "
              "VALUES(?,?,?,?)", (eid, CONTINUITY_ID, "candidate", stamp))
    c.execute("INSERT OR IGNORE INTO entity_versions(entity_id,version_number,snapshot_json,"
              "change_note,created_at) VALUES(?,?,?,?,?)",
              (eid, 1, _json_text({"id": eid, "entity_type": etype, "name": name,
                                   "current_version": 1, "status": status,
                                   "source_type": source_type, "canon_status": canon_status}, "{}"),
               V1_SNAPSHOT_NOTE, stamp))


def normalize_candidate_baselines(c: Any) -> dict[str, int]:
    """Formal replacement for TRAE's temporary startup-check repair.

    1. Drop candidate entity stubs with an entity_type outside the locked
       four-type contract (e.g. legacy ``item``/``blueprint`` stubs) and their
       structured dependents; free-text narrative_events are preserved.
    2. Backfill the dedicated type-table row and entity_versions v1 baseline for
       every valid ``cand_%`` entity (definitions + Task B reference stubs).
    3. Normalize candidate-created attribute_definitions.category to a value
       allowed by ``main.check()`` (``base``/``derived``/``resource``/``special``/``basic``).
    4. Remove duplicate candidate entity_aliases rows (entity_aliases has no
       natural unique constraint, so repeated mapping must be de-duplicated).
    """
    now = _now()
    placeholders = ",".join("?" * len(ENTITY_TABLE_TYPES))
    bad = [r[0] for r in c.execute(
        f"SELECT id FROM entities WHERE id LIKE ? AND entity_type NOT IN ({placeholders})",
        (CANDIDATE_ENTITY_PREFIX + "%", *sorted(ENTITY_TABLE_TYPES))).fetchall()]
    for eid in bad:
        pos_ids = [r[0] for r in c.execute(
            "SELECT id FROM narrative_possessions WHERE definition_id=?", (eid,)).fetchall()]
        if pos_ids:
            ph = ",".join("?" * len(pos_ids))
            c.execute(f"DELETE FROM import_lineage WHERE target_kind='possession' AND target_id IN ({ph})", pos_ids)
            c.execute(f"DELETE FROM narrative_possessions WHERE id IN ({ph})", pos_ids)
        acq_ids = [r[0] for r in c.execute(
            "SELECT id FROM acquisition_events WHERE definition_id=?", (eid,)).fetchall()]
        if acq_ids:
            ph = ",".join("?" * len(acq_ids))
            c.execute(f"DELETE FROM acquisition_sources WHERE acquisition_id IN ({ph})", acq_ids)
            c.execute(f"DELETE FROM import_lineage WHERE target_kind='acquisition' AND target_id IN ({ph})", acq_ids)
            c.execute(f"DELETE FROM acquisition_events WHERE id IN ({ph})", acq_ids)
        c.execute("DELETE FROM import_lineage WHERE target_kind='entity' AND target_id=?", (eid,))
        c.execute("DELETE FROM entity_versions WHERE entity_id=?", (eid,))
        c.execute("DELETE FROM entity_context WHERE entity_id=?", (eid,))
        c.execute("DELETE FROM entities WHERE id=?", (eid,))
    backfilled = 0
    for eid, etype, name in c.execute(
        f"SELECT id, entity_type, name FROM entities WHERE id LIKE ? AND entity_type IN ({placeholders})",
        (CANDIDATE_ENTITY_PREFIX + "%", *sorted(ENTITY_TABLE_TYPES))).fetchall():
        ensure_candidate_entity_baseline(c, eid, etype, name, now)
        backfilled += 1
    allowed = ",".join("?" * len(ALLOWED_ATTRIBUTE_CATEGORIES))
    cur = c.execute(
        f"UPDATE attribute_definitions SET category='base' WHERE id LIKE ? "
        f"AND category NOT IN ({allowed})",
        (CANDIDATE_ATTRIBUTE_PREFIX + "%", *sorted(ALLOWED_ATTRIBUTE_CATEGORIES)))
    duplicate_aliases = c.execute(
        "SELECT count(*) FROM entity_aliases WHERE entity_id LIKE ? AND id NOT IN "
        "(SELECT min(id) FROM entity_aliases GROUP BY entity_id, alias)",
        (CANDIDATE_ENTITY_PREFIX + "%",)).fetchone()[0]
    if duplicate_aliases:
        c.execute(
            "DELETE FROM entity_aliases WHERE entity_id LIKE ? AND id NOT IN "
            "(SELECT min(id) FROM entity_aliases GROUP BY entity_id, alias)",
            (CANDIDATE_ENTITY_PREFIX + "%",))
    return {"invalid_candidate_stubs_removed": len(bad),
            "candidate_baselines_ensured": backfilled,
            "attribute_categories_normalized": cur.rowcount,
            "duplicate_aliases_removed": duplicate_aliases}


def _row_get(row: Any, key: str, index: int = 0) -> Any:
    try:
        return row[key]
    except (TypeError, KeyError, IndexError):
        return row[index] if row is not None else None


def _entity_editable(c: Any, eid: str) -> tuple[bool, dict[str, Any] | None]:
    """Return (editable, metadata). User-edited entities are never overwritten."""
    row = c.execute("SELECT current_version, metadata FROM entities WHERE id=?", (eid,)).fetchone()
    if not row:
        return True, None
    try:
        meta = json.loads(_row_get(row, "metadata", 1) or "{}")
    except (TypeError, ValueError):
        meta = {}
    if not isinstance(meta, dict):
        meta = {}
    version = _row_get(row, "current_version", 0) or 1
    if version > 1 or meta.get("user_edited") or meta.get("manual_edit"):
        return False, meta
    return True, meta


def _character_extra_data(d: dict[str, Any]) -> str:
    p = d["payload"] if isinstance(d["payload"], dict) else {}
    extra: dict[str, Any] = {
        "candidate_source_asset_id": d["asset_id"],
        "source_revision": d["revision"],
        "business_category": d["business_category"],
        "source_type": d["source_type"],
        "source_classification": d["source_classification"],
    }
    if d.get("aliases"):
        extra["aliases"] = d["aliases"]
    if d.get("chapter"):
        extra["first_chapter"] = d["chapter"]
    for key in ("notes", "source_evidence_ids", "evidences", "confidence", "audit_status"):
        if key in p and p[key] not in (None, "", [], {}):
            extra[key] = p[key]
    return _json_text(extra, "{}")


def write_definition_projection(c: Any, d: dict[str, Any], now: str | None = None) -> str:
    """Idempotently write one normalized definition into existing business tables.

    Returns one of: ``created``, ``updated``, ``unchanged``, ``blocked``,
    ``retired``, ``candidate_view``, ``pending``, ``preserved_user_edited``.
    The placeholder row created by the baseline contract is enriched with
    UPDATE/UPSERT (never blocked by INSERT OR IGNORE). When the latest candidate
    revision changes business category, safe conversions rewrite entity_type and
    replace the old type-table/context rows; unsafe or blocked changes archive
    the old projection with an explicit pending/blocked status instead of
    leaving contradictory active business types.
    """
    stamp = now or _now()
    eid = d["entity_id"]
    classification = {"source_type": d["source_type"],
                      "canon_status": d["canon_status"],
                      "source_classification": d["source_classification"]}
    state = projection_state(classification, d.get("disposition"))
    disposition = state["disposition"]
    blocked = disposition in BLOCKED_DISPOSITIONS
    declared_type = d.get("entity_type")
    target_type = declared_type if declared_type in ENTITY_TABLE_TYPES else None
    existing = c.execute(
        "SELECT id, entity_type, name, description, source_type, canon_status, status, metadata "
        "FROM entities WHERE id=?", (eid,)).fetchone()

    if existing is None:
        if blocked:
            return "blocked"
        if target_type is None:
            return "candidate_view" if declared_type else "pending"
        metadata = _projection_metadata(d, state, "active", None, sorted(set(d["aliases"])))
        c.execute(
            "INSERT INTO entities(id,entity_type,name,description,source_type,canon_status,"
            "status,current_version,metadata,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
            (eid, target_type, d["name"], d["description"], state["source_type"],
             state["canon_status"], "active", 1, _json_text(metadata, "{}"), stamp, stamp))
        ensure_candidate_entity_baseline(c, eid, target_type, d["name"], stamp,
                                         source_type=state["source_type"],
                                         canon_status=state["canon_status"], status="active")
        outcome = "created"
        previous_aliases = None
    else:
        editable, _old_meta = _entity_editable(c, eid)
        old_type = _row_get(existing, "entity_type", 1)
        old_name = _row_get(existing, "name", 2)
        old_desc = _row_get(existing, "description", 3)
        old_source_type = _row_get(existing, "source_type", 4)
        old_canon_status = _row_get(existing, "canon_status", 5)
        old_status = _row_get(existing, "status", 6)
        try:
            old_meta = json.loads(_row_get(existing, "metadata", 7) or "{}") or {}
        except (TypeError, ValueError):
            old_meta = {}
        if not isinstance(old_meta, dict):
            old_meta = {}
        previous = old_meta.get("projected_aliases")
        previous_aliases = previous if isinstance(previous, list) else None

        def retire(projection_status: str, pending_reason: str | None) -> str:
            aliases = previous_aliases if previous_aliases is not None else sorted(set(d["aliases"]))
            metadata = _projection_metadata(d, state, projection_status, pending_reason, aliases)
            c.execute(
                "UPDATE entities SET name=?, description=?, source_type=?, canon_status=?, "
                "status='archived', metadata=?, updated_at=? WHERE id=? AND current_version=1",
                (d["name"], d["description"], state["source_type"], state["canon_status"],
                 _json_text(metadata, "{}"), stamp, eid))
            _clear_business_projection(c, eid, old_type)
            _refresh_v1_snapshot(c, eid, old_type, d["name"], "archived", state)
            changed = (old_name, old_desc, old_source_type, old_canon_status, old_status) != (
                d["name"], d["description"], state["source_type"], state["canon_status"], "archived") \
                or old_meta.get("candidate_status") != disposition \
                or old_meta.get("source_revision") != d["revision"] \
                or old_meta.get("business_category") != d["business_category"] \
                or old_meta.get("projection_status") != projection_status \
                or old_meta.get("pending_reason") != pending_reason
            if blocked:
                return "blocked" if changed else "unchanged"
            return "retired" if changed else "unchanged"

        if blocked or target_type is None:
            if not editable:
                return "preserved_user_edited"
            if blocked:
                return retire("blocked", None)
            reason = d.get("pending_reason") or ("no_safe_business_table:" + str(declared_type))
            return retire("pending_unsafe_conversion", reason)
        if not editable:
            return "preserved_user_edited"

        if old_type != target_type:
            blockers = _conversion_blockers(c, eid, old_type, target_type)
            if blockers:
                return retire("pending_unsafe_conversion",
                              "unsafe_business_conversion:" + ",".join(blockers))
            try:
                _remove_business_row(c, eid, old_type)
                for other_type in sorted(ENTITY_TABLE_TYPES):
                    if other_type != target_type:
                        _remove_business_row(c, eid, other_type)
            except sqlite3.IntegrityError:
                return retire("pending_unsafe_conversion",
                              "unsafe_business_conversion:old_business_row_referenced")
            metadata = _projection_metadata(d, state, "active", None, sorted(set(d["aliases"])))
            c.execute(
                "UPDATE entities SET entity_type=?, name=?, description=?, source_type=?, "
                "canon_status=?, status='active', metadata=?, updated_at=? "
                "WHERE id=? AND current_version=1",
                (target_type, d["name"], d["description"], state["source_type"],
                 state["canon_status"], _json_text(metadata, "{}"), stamp, eid))
            _refresh_v1_snapshot(c, eid, target_type, d["name"], "active", state)
            outcome = "updated"
        else:
            for other_type in sorted(ENTITY_TABLE_TYPES):
                if other_type == target_type:
                    continue
                try:
                    _remove_business_row(c, eid, other_type)
                except sqlite3.IntegrityError:
                    pass
            metadata = _projection_metadata(d, state, "active", None, sorted(set(d["aliases"])))
            old_snapshot = (old_name, old_desc, old_source_type, old_canon_status, old_status)
            new_snapshot = (d["name"], d["description"], state["source_type"],
                            state["canon_status"], "active")
            changed = old_snapshot != new_snapshot or old_meta.get("source_revision") != d["revision"] \
                or old_meta.get("candidate_status") != disposition \
                or old_meta.get("business_category") != d["business_category"] \
                or old_meta.get("source_classification") != d["source_classification"] \
                or old_meta.get("projection_status") != "active" \
                or old_meta.get("ability_kind") != d["ability_kind"] \
                or old_meta.get("item_kind") != d["item_kind"]
            if changed:
                c.execute(
                    "UPDATE entities SET name=?, description=?, source_type=?, canon_status=?, "
                    "status='active', metadata=?, updated_at=? WHERE id=? AND current_version=1",
                    (d["name"], d["description"], state["source_type"], state["canon_status"],
                     _json_text(metadata, "{}"), stamp, eid))
            # Refresh the v1 baseline snapshot so source markers match the entity.
            _refresh_v1_snapshot(c, eid, target_type, d["name"], "active", state)
            outcome = "updated" if changed else "unchanged"

    editable, _ = _entity_editable(c, eid)
    if not editable:
        return "preserved_user_edited"
    cat = d["business_category"]
    if d["entity_type"] == "character":
        extra = _character_extra_data(d)
        cur = c.execute("UPDATE character_profiles SET extra_data=? WHERE entity_id=?", (extra, eid))
        if cur.rowcount == 0:
            c.execute("INSERT INTO character_profiles(entity_id,extra_data) VALUES(?,?)", (eid, extra))
    elif d["entity_type"] == "profession":
        cur = c.execute(
            "UPDATE professions SET profession_category=? WHERE entity_id=?",
            (d.get("profession_category"), eid))
        if cur.rowcount == 0:
            c.execute("INSERT INTO professions(entity_id,profession_category) VALUES(?,?)",
                      (eid, d.get("profession_category")))
    elif d["entity_type"] == "skill":
        cur = c.execute("UPDATE skills SET skill_category=? WHERE entity_id=?",
                        (d["ability_kind"], eid))
        if cur.rowcount == 0:
            c.execute("INSERT INTO skills(entity_id,skill_category) VALUES(?,?)",
                      (eid, d["ability_kind"]))
        c.execute(
            "INSERT INTO ability_definition_context(entity_id,ability_kind,activation_kind,"
            "lifecycle,restrictions_json) VALUES(?,?,?,?,?) "
            "ON CONFLICT(entity_id) DO UPDATE SET ability_kind=excluded.ability_kind",
            (eid, d["ability_kind"], "unknown", "unknown", "[]"))
    elif d["entity_type"] == "equipment":
        cur = c.execute(
            "UPDATE equipment SET equipment_type=?, quality=? WHERE entity_id=?",
            (d.get("equipment_type"), d.get("quality"), eid))
        if cur.rowcount == 0:
            c.execute("INSERT INTO equipment(entity_id,equipment_type,quality) VALUES(?,?,?)",
                      (eid, d.get("equipment_type"), d.get("quality")))
        c.execute(
            "INSERT INTO item_definition_context(entity_id,item_kind,restrictions_json) "
            "VALUES(?,?,?) ON CONFLICT(entity_id) DO UPDATE SET item_kind='equipment'",
            (eid, "equipment", "[]"))
    new_aliases = sorted(set(d["aliases"]))
    if previous_aliases is not None:
        stale = set(previous_aliases) - set(new_aliases)
        for alias in stale:
            if isinstance(alias, str) and alias.strip():
                c.execute("DELETE FROM entity_aliases WHERE entity_id=? AND alias=?", (eid, alias))
    for alias in new_aliases:
        if not alias:
            continue
        if not c.execute("SELECT 1 FROM entity_aliases WHERE entity_id=? AND alias=?",
                         (eid, alias)).fetchone():
            c.execute("INSERT INTO entity_aliases(entity_id,alias) VALUES(?,?)", (eid, alias))
    if d["package_sha256"] and d["source_row_sha256"]:
        c.execute(
            "INSERT OR IGNORE INTO import_lineage(target_kind,target_id,target_revision,asset_id,"
            "package_sha256,source_row_sha256,source_locator_json,transform_version,created_at) "
            "VALUES(?,?,?,?,?,?,?,?,?)",
            ("entity", eid, d["revision"] or 1, d["asset_id"], d["package_sha256"],
             d["source_row_sha256"], _json_text(d["locator"], "{}"), TRANSFORM_VERSION, stamp))
    return outcome


def _write_entity(c: Any, d: dict[str, Any], now: str) -> None:
    write_definition_projection(c, d, now)


def _write_sources(c: Any, definitions: list[dict[str, Any]], now: str) -> tuple[int, int]:
    """Resolve source_refs / reference_candidates by unique local_id to evidence assets."""
    needed: set[str] = set()
    for d in definitions:
        for sid in d["source_refs"]:
            if isinstance(sid, str):
                needed.add(sid)
        for rc in d["reference_candidates"]:
            if isinstance(rc, dict) and isinstance(rc.get("source_id"), str):
                needed.add(rc["source_id"])
    by_local: dict[str, list[dict[str, Any]]] = {}
    for r in c.execute("SELECT asset_id,local_id,unit,kind,chapters_json,row_sha256,"
                       "package_sha256,original_payload_json FROM staging_assets"):
        if r["local_id"] in needed:
            by_local.setdefault(r["local_id"], []).append(dict(r))
    evidence: dict[str, dict[str, Any]] = {}
    for sid, matches in by_local.items():
        if len(matches) != 1:
            continue
        m = matches[0]
        payload = _as_json(m.get("original_payload_json"), {})
        scope = _scopes(payload)[0] if _scopes(payload) else {}
        scope = scope if isinstance(scope, dict) else {}
        chapter = pick_first_chapter(_as_json(m.get("chapters_json"), []), payload)
        title = (scope.get("source_title") or scope.get("chapter_title") or scope.get("title")
                 or scope.get("evidence_id") or sid)
        if isinstance(title, str) and title.strip():
            title = title.strip()
        else:
            title = sid
        evidence[sid] = {
            "asset_id": m["asset_id"],
            "package_sha256": m["package_sha256"],
            "row_sha256": m["row_sha256"],
            "locator": _as_json(m.get("chapters_json"), []),
            "title": title,
            "chapter_number": chapter,
            "chapter_title": scope.get("chapter_title"),
            "location": scope.get("source_locator"),
            "quote": scope.get("evidence_text"),
        }
    source_count = 0
    for sid, ev in evidence.items():
        c.execute("INSERT OR IGNORE INTO source_references(id,source_type,title,chapter_number,"
                  "chapter_title,location,quote,notes,created_at) VALUES(?,?,?,?,?,?,?,?,?)",
                  (sid, "canon", ev["title"], ev["chapter_number"], ev["chapter_title"],
                   ev["location"], ev["quote"], "临时候选证据 · 未审核", now))
        c.execute("INSERT OR IGNORE INTO source_reference_context(source_id,locator_short,"
                  "verification_status) VALUES(?,?,?)",
                  (sid, ev["location"], "unverified"))
        if ev["package_sha256"] and ev["row_sha256"]:
            c.execute("INSERT OR IGNORE INTO import_lineage(target_kind,target_id,target_revision,"
                      "asset_id,package_sha256,source_row_sha256,source_locator_json,"
                      "transform_version,created_at) VALUES(?,?,?,?,?,?,?,?,?)",
                      ("source", sid, 1, ev["asset_id"], ev["package_sha256"], ev["row_sha256"],
                       _json_text({"chapters": ev["locator"]}, "{}"), TRANSFORM_VERSION, now))
    source_count = c.execute("SELECT count(*) FROM source_references").fetchone()[0]
    link_count = 0
    for d in definitions:
        if d["entity_type"] not in ENTITY_TABLE_TYPES:
            continue
        if is_blocked_disposition(d.get("disposition")):
            continue
        # Only local_unique corroborated source_refs become valid evidence links.
        unique_candidates = {
            rc.get("source_id") for rc in d["reference_candidates"]
            if isinstance(rc, dict) and rc.get("status") == "local_unique"
            and isinstance(rc.get("source_id"), str)
        }
        has_candidates = bool(d["reference_candidates"])
        for sid in sorted(set(d["source_refs"])):
            if not isinstance(sid, str) or sid not in evidence:
                continue
            if has_candidates and sid not in unique_candidates:
                continue
            c.execute("INSERT OR IGNORE INTO entity_sources(entity_id,source_id,evidence_type,"
                      "confidence,notes) VALUES(?,?,?,?,?)",
                      (d["entity_id"], sid, "explicit", None, "临时候选证据 · 未审核"))
    link_count = c.execute("SELECT count(*) FROM entity_sources WHERE entity_id LIKE ?",
                           (ENTITY_ID_PREFIX + "%",)).fetchone()[0]
    return source_count, link_count


def _write_relations(c: Any, definitions: list[dict[str, Any]]) -> int:
    """Create relations only from explicit, uniquely resolved stable identifiers."""
    by_local: dict[str, str] = {}
    for d in definitions:
        if d["entity_type"] in ENTITY_TABLE_TYPES and d["local_id"]:
            by_local.setdefault(d["local_id"], d["entity_id"])
    for d in definitions:
        if d["entity_type"] not in ENTITY_TABLE_TYPES:
            continue
        if is_blocked_disposition(d.get("disposition")):
            continue
        p = d["payload"]
        parent = p.get("parent_profession_id") if isinstance(p, dict) else None
        if isinstance(parent, str) and parent in by_local and by_local[parent] != d["entity_id"]:
            exists = c.execute("SELECT 1 FROM entity_relations WHERE source_entity_id=? AND "
                               "target_entity_id=? AND relation_type=?",
                               (d["entity_id"], by_local[parent], "parent_profession")).fetchone()
            if not exists:
                c.execute("INSERT INTO entity_relations(source_entity_id,target_entity_id,"
                          "relation_type,direction,metadata) VALUES(?,?,?,?,?)",
                          (d["entity_id"], by_local[parent], "parent_profession", "directed",
                           _json_text({"candidate": True, "status": "proposed"}, "{}")))
    return c.execute("SELECT count(*) FROM entity_relations WHERE source_entity_id LIKE ?",
                     (ENTITY_ID_PREFIX + "%",)).fetchone()[0]


def materialize(c: Any) -> dict[str, Any]:
    """Idempotently materialize definition candidates into existing Schema 9 tables."""
    now = _now()
    definitions, _ = load_definitions(c)
    mapped = [d for d in definitions if d["entity_type"] in ENTITY_TABLE_TYPES
              and not is_blocked_disposition(d.get("disposition"))]
    blocked = [d for d in definitions if is_blocked_disposition(d.get("disposition"))]
    candidate_view = [d for d in definitions
                      if d["entity_type"] and d["entity_type"] not in ENTITY_TABLE_TYPES
                      and not is_blocked_disposition(d.get("disposition"))]
    pending = [d for d in definitions
               if not d["entity_type"] and not is_blocked_disposition(d.get("disposition"))]
    _ensure_continuity(c, now)
    outcomes: dict[str, int] = {}
    for d in mapped:
        outcome = write_definition_projection(c, d, now)
        outcomes[outcome] = outcomes.get(outcome, 0) + 1
    for d in blocked:
        outcome = write_definition_projection(c, d, now)
        outcomes[outcome] = outcomes.get(outcome, 0) + 1
    # Non-business categories and pending definitions never create entities, but
    # an existing projection from an earlier category must exit the active
    # business scope (archived/pending) when the latest revision changes category.
    for d in candidate_view + pending:
        outcome = write_definition_projection(c, d, now)
        outcomes[outcome] = outcomes.get(outcome, 0) + 1
    projection_state_counts: dict[str, int] = {}
    for row in c.execute(
            "SELECT status, json_extract(metadata,'$.candidate_status') AS cand_status, count(*) "
            "FROM entities WHERE id LIKE ? GROUP BY 1,2",
            (ENTITY_ID_PREFIX + "%",)):
        key = f"{row[0]}:{row[1] or 'unreviewed'}"
        projection_state_counts[key] = row[2]
    projection_state_counts = dict(sorted(projection_state_counts.items()))
    source_count, link_count = _write_sources(c, definitions, now)
    relation_count = _write_relations(c, definitions)
    baseline_stats = normalize_candidate_baselines(c)
    by_category: dict[str, int] = {}
    for d in mapped + candidate_view:
        by_category[d["business_category"]] = by_category.get(d["business_category"], 0) + 1
    pending_reasons: dict[str, int] = {}
    for d in pending:
        reason = d["pending_reason"] or "unknown"
        pending_reasons[reason] = pending_reasons.get(reason, 0) + 1
    dispositions: dict[str, int] = {}
    for d in definitions:
        disp = normalize_disposition(d.get("disposition"))
        dispositions[disp] = dispositions.get(disp, 0) + 1
    source_types: dict[str, int] = {}
    for d in mapped:
        st = d["source_type"]
        source_types[st] = source_types.get(st, 0) + 1
    field_stats = {
        "skill_categories_written": c.execute(
            "SELECT count(*) FROM skills WHERE entity_id LIKE ? AND skill_category IS NOT NULL",
            (ENTITY_ID_PREFIX + "%",)).fetchone()[0],
        "equipment_quality_written": c.execute(
            "SELECT count(*) FROM equipment WHERE entity_id LIKE ? AND quality IS NOT NULL",
            (ENTITY_ID_PREFIX + "%",)).fetchone()[0],
        "profession_categories_written": c.execute(
            "SELECT count(*) FROM professions WHERE entity_id LIKE ? AND profession_category IS NOT NULL",
            (ENTITY_ID_PREFIX + "%",)).fetchone()[0],
        "character_extra_data_written": c.execute(
            "SELECT count(*) FROM character_profiles WHERE entity_id LIKE ? AND extra_data IS NOT NULL "
            "AND extra_data <> '{}'", (ENTITY_ID_PREFIX + "%",)).fetchone()[0],
    }
    summary = {
        "transform_version": TRANSFORM_VERSION,
        "raw_candidate_assets": len(definitions),
        "mapped_business_records": len(mapped),
        "blocked_by_disposition": len(blocked),
        "candidate_view_records": len(candidate_view),
        "temporary_entities": c.execute("SELECT count(*) FROM entities WHERE id LIKE ?",
                                        (ENTITY_ID_PREFIX + "%",)).fetchone()[0],
        "valid_associations": link_count + relation_count,
        "entity_sources": link_count,
        "entity_relations": relation_count,
        "source_references": source_count,
        "pending_or_unmapped": len(pending),
        "by_business_category": dict(sorted(by_category.items())),
        "candidate_view_by_category": dict(sorted(
            {k: sum(1 for d in candidate_view if d["business_category"] == k)
             for k in {d["business_category"] for d in candidate_view}}.items())),
        "pending_reasons": dict(sorted(pending_reasons.items())),
        "by_disposition": dict(sorted(dispositions.items())),
        "source_type_counts": dict(sorted(source_types.items())),
        "projection_state": projection_state_counts,
        "field_stats": field_stats,
        "baseline_normalization": baseline_stats,
        "materialized_at": now,
    }
    pkg = c.execute("SELECT sha256 FROM staging_packages LIMIT 1").fetchone()
    c.execute("INSERT OR IGNORE INTO staging_import_runs(id,package_sha256,transform_version,status,"
              "started_at,finished_at,summary_json) VALUES(?,?,?,?,?,?,?)",
              (RUN_ID, pkg["sha256"] if pkg else "0" * 64, TRANSFORM_VERSION, "succeeded",
               now, now, _json_text(summary, "{}")))
    c.execute("UPDATE staging_import_runs SET summary_json=?, finished_at=?, transform_version=? WHERE id=?",
              (_json_text(summary, "{}"), now, TRANSFORM_VERSION, RUN_ID))
    return summary


def status(c: Any) -> dict[str, Any]:
    """Read-only summary including pending/unmapped reasons (no writes)."""
    definitions, _ = load_definitions(c)
    mapped = [d for d in definitions if d["entity_type"] in ENTITY_TABLE_TYPES
              and not is_blocked_disposition(d.get("disposition"))]
    blocked = [d for d in definitions if is_blocked_disposition(d.get("disposition"))]
    candidate_view = [d for d in definitions
                      if d["entity_type"] and d["entity_type"] not in ENTITY_TABLE_TYPES
                      and not is_blocked_disposition(d.get("disposition"))]
    pending = [d for d in definitions
               if not d["entity_type"] and not is_blocked_disposition(d.get("disposition"))]
    by_category: dict[str, int] = {}
    pending_reasons: dict[str, int] = {}
    for d in mapped + candidate_view:
        by_category[d["business_category"]] = by_category.get(d["business_category"], 0) + 1
    for d in pending:
        reason = d["pending_reason"] or "unknown"
        pending_reasons[reason] = pending_reasons.get(reason, 0) + 1
    actual = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    ent_ids = {r[0] for r in c.execute("SELECT id FROM entities WHERE id LIKE ?",
                                       (ENTITY_ID_PREFIX + "%",))}
    links = c.execute("SELECT count(*) FROM entity_sources WHERE entity_id LIKE ?",
                      (ENTITY_ID_PREFIX + "%",)).fetchone()[0] if "entity_sources" in actual else 0
    rels = c.execute("SELECT count(*) FROM entity_relations WHERE source_entity_id LIKE ?",
                     (ENTITY_ID_PREFIX + "%",)).fetchone()[0] if "entity_relations" in actual else 0
    projection = None
    if "staging_import_runs" in actual:
        run = c.execute("SELECT transform_version, summary_json, finished_at FROM staging_import_runs "
                        "WHERE id=?", ("temp-business-projection-v2",)).fetchone()
        if run:
            try:
                meta = json.loads(run["summary_json"] or "{}")
            except (TypeError, ValueError):
                meta = {}
            projection = {"transform_version": run["transform_version"],
                          "source_digest": meta.get("source_digest"),
                          "applied_at": run["finished_at"]}
    return {
        "transform_version": TRANSFORM_VERSION,
        "raw_candidate_assets": len(definitions),
        "mapped_business_records": len(mapped),
        "blocked_by_disposition": len(blocked),
        "candidate_view_records": len(candidate_view),
        "temporary_entities": len(ent_ids),
        "valid_associations": links + rels,
        "entity_sources": links,
        "entity_relations": rels,
        "source_references": c.execute("SELECT count(*) FROM source_references").fetchone()[0]
        if "source_references" in actual else 0,
        "pending_or_unmapped": len(pending),
        "by_business_category": dict(sorted(by_category.items())),
        "candidate_view_by_category": dict(sorted(
            {k: sum(1 for d in candidate_view if d["business_category"] == k)
             for k in {d["business_category"] for d in candidate_view}}.items())),
        "pending_reasons": dict(sorted(pending_reasons.items())),
        "projection": projection,
    }
