"""Temporary business-ization of definition-class staging candidates.

Pure normalization + idempotent materialization into the EXISTING Schema 9
business tables. No new tables, no schema changes, no formal promotion:
every created entity keeps ``canon_status='proposed'`` and
``entity_context.identity_status='candidate'``, and stays traceable to its
original staging asset through ``import_lineage`` and ``metadata``.

The mapping contract is fixed:
  人物=character · 职业=profession · 普通技能=skill(ability_kind=skill)
  专长=skill(perk) · 天赋=skill(talent) · 职业知识=skill(knowledge)
  明确特殊能力=skill(power) · 机械图纸=blueprint · 装备=equipment
  普通物品=item(other) · 消耗品=item(consumable) · 材料=item(material)
Unknown / ambiguous / unsupported categories are NEVER guessed into an
entity; they stay as pending candidate assets with explicit reasons.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

TRANSFORM_VERSION = "temp-business-1.0"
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
    if isinstance(chapters, list):
        for ch in chapters:
            if isinstance(ch, int) and not isinstance(ch, bool) and ch > 0:
                return ch
            if isinstance(ch, str) and ch.strip().isdigit():
                return int(ch.strip())
    for scope in _scopes(payload):
        for key in ("first_seen_chapter", "first_appearance_chapter", "chapter_number",
                    "source_chapter", "chapter_first"):
            value = scope.get(key)
            if isinstance(value, int) and not isinstance(value, bool) and value > 0:
                return value
            if isinstance(value, str) and value.strip().isdigit():
                return int(value.strip())
    return None


def _classification_token(candidate: Any, original: Any) -> tuple[str | None, str]:
    """Return (normalized_token, source) from explicit classification fields only."""
    for label, payload in (("candidate", candidate), ("original", original)):
        for scope in _scopes(payload):
            for key in _EXPLICIT_CLASS_KEYS:
                raw = scope.get(key)
                if isinstance(raw, str) and raw.strip():
                    return raw.strip().lower(), label
    return None, "none"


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
    payload_scope = _scopes(cand)[0] if _scopes(cand) else {}
    name = pick_name(cand, orig)
    category, pending_reason = classify_category(row.get("kind"), cand, orig)
    if not name:
        category, pending_reason = None, "missing_name"
    entity_type, ability_kind, item_kind = CATEGORY_CONTRACT.get(category, (None, None, None))
    # Explicit fields that have no safe business-column destination are retained
    # with a reason rather than dropped or coerced into a formula.
    unmapped: dict[str, str] = {}
    scope = payload_scope if isinstance(payload_scope, dict) else {}
    for key, value in scope.items():
        if isinstance(value, (dict, list)) and key not in {"aliases", "effects", "quality_values",
                                                          "restrictions", "learn_conditions",
                                                          "learning_conditions", "facts"}:
            unmapped[key] = "structure_not_mapped"
        elif isinstance(value, str) and key in {"ability_type", "definition_type", "definition_kind",
                                                "type", "category", "source_category"}:
            # Description text and source descriptors are never turned into formulas.
            unmapped[key] = "descriptor_retained_not_calculated"
    return {
        "asset_id": row["asset_id"],
        "local_id": row.get("local_id"),
        "unit": row.get("unit"),
        "staging_kind": row.get("kind"),
        "revision": row.get("revision") or 0,
        "package_sha256": row.get("package_sha256"),
        "source_row_sha256": row.get("row_sha256"),
        "locator": locator if isinstance(locator, dict) else {},
        "entity_id": ENTITY_ID_PREFIX + row["asset_id"],
        "name": name,
        "description": pick_description(cand, orig),
        "aliases": pick_aliases(cand, orig),
        "chapter": pick_first_chapter(chapters, cand) or pick_first_chapter([], orig),
        "chapters": chapters if isinstance(chapters, list) else [],
        "business_category": category,
        "entity_type": entity_type,
        "ability_kind": ability_kind,
        "item_kind": item_kind,
        "source_refs": source_refs if isinstance(source_refs, list) else [],
        "reference_candidates": reference_candidates if isinstance(reference_candidates, list) else [],
        "pending_reason": pending_reason,
        "unmapped_fields": unmapped,
        "payload": scope,
        "candidate": cand,
        "original": orig,
        "disposition": row.get("disposition") or "unreviewed",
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
                                     now: str | None = None) -> None:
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
                                   "current_version": 1, "status": "active",
                                   "source_type": "fanmade", "canon_status": "proposed"}, "{}"),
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
    return {"invalid_candidate_stubs_removed": len(bad),
            "candidate_baselines_ensured": backfilled,
            "attribute_categories_normalized": cur.rowcount}


def _write_entity(c: Any, d: dict[str, Any], now: str) -> None:
    eid = d["entity_id"]
    metadata = {
        "candidate": True,
        "candidate_status": "unreviewed",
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
        "transform_version": TRANSFORM_VERSION,
    }
    c.execute(
        "INSERT OR IGNORE INTO entities(id,entity_type,name,description,source_type,canon_status,"
        "status,current_version,metadata,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
        (eid, d["entity_type"], d["name"], d["description"], "fanmade", "proposed", "active",
         1, _json_text(metadata, "{}"), now, now),
    )
    ensure_candidate_entity_baseline(c, eid, d["entity_type"], d["name"], now)
    cat = d["business_category"]
    p = d["payload"]
    if cat == "character":
        c.execute("INSERT OR IGNORE INTO character_profiles(entity_id,extra_data) VALUES(?,?)",
                  (eid, _json_text({"candidate_source_asset_id": d["asset_id"]}, "{}")))
    elif cat == "profession":
        c.execute("INSERT OR IGNORE INTO professions(entity_id,profession_category) VALUES(?,?)",
                  (eid, "candidate_unclassified"))
    elif d["entity_type"] == "skill":
        c.execute("INSERT OR IGNORE INTO skills(entity_id,skill_category) VALUES(?,?)",
                  (eid, d["ability_kind"]))
        c.execute("INSERT OR IGNORE INTO ability_definition_context"
                  "(entity_id,ability_kind,activation_kind,lifecycle,restrictions_json) "
                  "VALUES(?,?,?,?,?)", (eid, d["ability_kind"], "unknown", "unknown", "[]"))
    elif d["entity_type"] == "equipment":
        quality = p.get("quality") if isinstance(p.get("quality"), str) else None
        c.execute("INSERT OR IGNORE INTO equipment(entity_id,equipment_type,quality) VALUES(?,?,?)",
                  (eid, "candidate_unclassified", quality))
        c.execute("INSERT OR IGNORE INTO item_definition_context(entity_id,item_kind,restrictions_json) "
                  "VALUES(?,?,?)", (eid, "equipment", "[]"))
    for alias in d["aliases"]:
        c.execute("INSERT OR IGNORE INTO entity_aliases(entity_id,alias) VALUES(?,?)", (eid, alias))
    if d["package_sha256"] and d["source_row_sha256"]:
        c.execute(
            "INSERT OR IGNORE INTO import_lineage(target_kind,target_id,target_revision,asset_id,"
            "package_sha256,source_row_sha256,source_locator_json,transform_version,created_at) "
            "VALUES(?,?,?,?,?,?,?,?,?)",
            ("entity", eid, 1, d["asset_id"], d["package_sha256"], d["source_row_sha256"],
             _json_text(d["locator"], "{}"), TRANSFORM_VERSION, now),
        )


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
    mapped = [d for d in definitions if d["entity_type"] in ENTITY_TABLE_TYPES]
    candidate_view = [d for d in definitions
                      if d["entity_type"] and d["entity_type"] not in ENTITY_TABLE_TYPES]
    pending = [d for d in definitions if not d["entity_type"]]
    _ensure_continuity(c, now)
    for d in mapped:
        _write_entity(c, d, now)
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
    summary = {
        "transform_version": TRANSFORM_VERSION,
        "raw_candidate_assets": len(definitions),
        "mapped_business_records": len(mapped),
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
        "baseline_normalization": baseline_stats,
        "materialized_at": now,
    }
    pkg = c.execute("SELECT sha256 FROM staging_packages LIMIT 1").fetchone()
    c.execute("INSERT OR IGNORE INTO staging_import_runs(id,package_sha256,transform_version,status,"
              "started_at,finished_at,summary_json) VALUES(?,?,?,?,?,?,?)",
              (RUN_ID, pkg["sha256"] if pkg else "0" * 64, TRANSFORM_VERSION, "succeeded",
               now, now, _json_text(summary, "{}")))
    c.execute("UPDATE staging_import_runs SET summary_json=?, finished_at=? WHERE id=?",
              (_json_text(summary, "{}"), now, RUN_ID))
    return summary


def status(c: Any) -> dict[str, Any]:
    """Read-only summary including pending/unmapped reasons (no writes)."""
    definitions, _ = load_definitions(c)
    mapped = [d for d in definitions if d["entity_type"] in ENTITY_TABLE_TYPES]
    candidate_view = [d for d in definitions
                      if d["entity_type"] and d["entity_type"] not in ENTITY_TABLE_TYPES]
    pending = [d for d in definitions if not d["entity_type"]]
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
    return {
        "transform_version": TRANSFORM_VERSION,
        "raw_candidate_assets": len(definitions),
        "mapped_business_records": len(mapped),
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
    }
