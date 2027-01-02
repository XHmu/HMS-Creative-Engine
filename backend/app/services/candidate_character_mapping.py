"""Map Schema 9 staging candidate assets (character snapshot / growth event /
acquisition / ability & item instances) into existing business & narrative
tables in an isolated TEMP database.

Design rules (HMS-DATA-ENGINE-005 Task B):
- Candidate-only: every created business/narrative entity is marked
  ``canon_status='proposed'`` / ``identity_status='candidate'`` /
  ``review_status='unreviewed'``; never asserted as confirmed canon fact.
- No fabrication: unresolved ``definition_id`` is never invented; free-text
  acquisition/instance targets are preserved verbatim in a read-only candidate
  narrative event instead of being forced into a structured row.
- No fake growth before/after: candidate growth events land in
  ``narrative_events``, never in ``growth_events`` (which requires real
  before_json/after_json and drives the calculation engine).
- Unknown values stay absent, never auto-zeroed: numeric snapshot columns that
  the source does not provide are left NULL; only explicitly provided attribute
  values are written to ``snapshot_attribute_values``.
- Idempotent: reruns do not duplicate rows (deterministic ids + INSERT OR IGNORE).
- Traceable: every mapped row carries ``import_lineage`` back to its staging
  asset (asset_id + source_row_sha256) and evidence via ``source_references``
  whose ``id`` is the evidence asset ``local_id`` (Task A shared contract).
- FK-safe: referenced rows (continuity, document, character_profiles, definition
  entity stubs, source_references, attribute_definitions) are ensured first.

This module is pure (sqlite3 + json only) so it can run offline from a CLI
without booting FastAPI. It does NOT touch CodeBuddy-owned shared logic
(promotion_mapping, BUSINESS_CATEGORY_EXPR, catalog/promotion routes).
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone

CONTINUITY_ID = "cont_temp_candidates"
DOCUMENT_ID = "doc_temp_candidates"
IDENTITY_STATUS = "candidate"
CANON_STATUS = "proposed"
SOURCE_TYPE = "fanmade"
TRANSFORM_VERSION = "trae-data-engine-005-b-v1"
ZERO_SHA = "0" * 64

# allowed enum values (from table CHECK constraints)
_ASSERTION_KIND = "canon_explicit"
_EVENT_REVIEW_STATUS = "unreviewed"
_EVIDENCE_ROLE = "supports"
_SNAPSHOT_ORIGIN = "canon_observed"
_POSSESSION_LIFECYCLE = "unknown"

# entity_type values accepted by the app startup validator (main.check). Only
# these four are first-class entities in this schema; items, blueprints and
# other staging categories stay as free-text candidate events (no entity).
_VALID_ENTITY_TYPES = {"character", "profession", "skill", "equipment"}
_TYPE_TABLE = {
    "character": "character_profiles", "profession": "professions",
    "skill": "skills", "equipment": "equipment",
}
# normalize a staging definition category (entity_kind or asset kind) to a
# first-class entity_type, or None when it has no valid entity representation.
_CATEGORY_TO_ENTITY_TYPE = {
    "character": "character",
    "profession": "profession", "profession_candidate": "profession",
    "skill": "skill", "perk": "skill", "talent": "skill", "knowledge": "skill",
    "power": "skill", "ability": "skill", "ability_candidate": "skill",
    "equipment": "equipment", "equipment_candidate": "equipment",
}

# acquisition method enum -> raw event_type prefix kept in method_detail
_ACQ_METHOD_MAP = {
    "skill_learn": "self_learning", "skill_acquired": "self_learning",
    "equipment_gain": "loot", "item_gain": "loot", "loot": "loot",
    "craft": "crafting", "crafting": "crafting", "purchase": "purchase",
    "buy": "purchase", "quest": "quest_reward", "quest_reward": "quest_reward",
    "gift": "gift", "teach": "teaching", "teaching": "teaching",
    "equipment_lost": "other", "lost": "other",
}
_INSTANCE_STATE_MAP = [
    (("已移除", "失效", "丢失", "消耗", "过期"), "inactive"),
    (("已掌握", "已获得", "已制造", "已收录", "拥有", "装备", "已装备"), "owned"),
]


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def _inner(outer: dict) -> dict:
    if isinstance(outer, dict) and isinstance(outer.get("payload"), dict):
        return outer["payload"]
    return outer if isinstance(outer, dict) else {}


def _load_json(text):
    if not text:
        return None
    try:
        return json.loads(text)
    except (TypeError, ValueError):
        return None


def _sha_ok(value: str | None) -> bool:
    return bool(value) and len(value) == 64 and all(c in "0123456789abcdef" for c in value)


# ---------------------------------------------------------------------------
# Setup / resolvers
# ---------------------------------------------------------------------------

def _ensure_continuity(c: sqlite3.Connection) -> None:
    c.execute(
        "INSERT OR IGNORE INTO continuities(id,name,kind,parent_id) VALUES (?,?,?,?)",
        (CONTINUITY_ID, "候选临时映射（Schema 9 staging）", "fanwork", None),
    )


def _ensure_document(c: sqlite3.Connection) -> None:
    c.execute(
        "INSERT OR IGNORE INTO source_documents(id,continuity_id,title,edition,source_kind) VALUES (?,?,?,?,?)",
        (DOCUMENT_ID, CONTINUITY_ID, "候选临时映射文档（staging → 业务）", "candidate-mapping-v1", "derived"),
    )


def _ensure_chapter(c: sqlite3.Connection, chapter) -> None:
    if isinstance(chapter, int) and chapter > 0:
        c.execute(
            "INSERT OR IGNORE INTO document_chapters(document_id,number,title) VALUES (?,?,?)",
            (DOCUMENT_ID, chapter, f"第{chapter}章"),
        )


def _ensure_character_profile(c: sqlite3.Connection, eid: str) -> None:
    if not c.execute("SELECT 1 FROM character_profiles WHERE entity_id=?", (eid,)).fetchone():
        c.execute(
            "INSERT INTO character_profiles(entity_id,extra_data) VALUES (?,?)",
            (eid, "{}"),
        )


def _ensure_entity_type_row(c: sqlite3.Connection, eid: str, etype: str) -> None:
    """Insert the minimal type-table row the app startup validator requires.

    All non-key columns are nullable; NULL values are skipped by check(), so a
    row with only entity_id is valid for skill/equipment/profession stubs."""
    table = _TYPE_TABLE.get(etype)
    if not table:
        return
    if not c.execute(f"SELECT 1 FROM {table} WHERE entity_id=?", (eid,)).fetchone():
        c.execute(f"INSERT INTO {table}(entity_id) VALUES (?)", (eid,))


def _ensure_entity_version_baseline(c: sqlite3.Connection, eid: str, etype: str, name: str) -> None:
    """Ensure entity_versions has a v1 baseline matching entities.current_version
    (required by main.check: max(version_number) == current_version)."""
    has = c.execute("SELECT max(version_number) FROM entity_versions WHERE entity_id=?", (eid,)).fetchone()[0]
    if has is not None:
        return
    c.execute(
        "INSERT INTO entity_versions(entity_id,version_number,snapshot_json,change_note,created_at)"
        " VALUES (?,?,?,?,?)",
        (eid, 1, json.dumps({"id": eid, "entity_type": etype, "name": name,
                             "canon_status": CANON_STATUS}, ensure_ascii=False),
         "候选项映射基准", _now()),
    )


def _character_name_index(c: sqlite3.Connection) -> dict[str, str]:
    idx: dict[str, str] = {}
    for r in c.execute(
        "SELECT asset_id, original_payload_json FROM staging_assets WHERE kind='entity_candidate'"
    ).fetchall():
        p = _inner(_load_json(r["original_payload_json"]) or {})
        if p.get("entity_kind") == "character":
            name = (p.get("canonical_name") or p.get("canonical_name_candidate") or "").strip()
            if name:
                idx.setdefault(name, r["asset_id"])
    return idx


def _definition_index(c: sqlite3.Connection) -> dict[str, tuple[str, str, str]]:
    """Index every name a definition candidate declares about itself (exact
    keys only). No normalization/fuzzy matching of target strings is done here;
    the caller matches a target verbatim against one of these declared names."""
    idx: dict[str, tuple[str, str, str]] = {}
    name_fields = ("canonical_name", "name", "entity_name", "ability_name", "definition_name", "profession_name")
    for kind in ("ability_candidate", "item_candidate", "profession_candidate"):
        for r in c.execute(
            "SELECT asset_id, original_payload_json FROM staging_assets WHERE kind=?", (kind,)
        ).fetchall():
            p = _inner(_load_json(r["original_payload_json"]) or {})
            cat = p.get("entity_kind") or kind
            sub = p.get("ability_kind") or p.get("item_kind") or ""
            for nf in name_fields:
                name = (p.get(nf) or "").strip() if isinstance(p.get(nf), str) else ""
                if name:
                    idx.setdefault(name, (r["asset_id"], cat, sub))
    return idx


def _evidence_asset_index(c: sqlite3.Connection) -> dict[str, dict]:
    idx: dict[str, dict] = {}
    for r in c.execute(
        "SELECT asset_id, local_id, unit, chapters_json, original_payload_json "
        "FROM staging_assets WHERE kind IN ('source_evidence','fact_observation')"
    ).fetchall():
        idx[r["local_id"]] = dict(r)
    return idx


def _ensure_source_reference(c: sqlite3.Connection, local_id: str, ev_index: dict) -> str | None:
    if not local_id:
        return None
    if c.execute("SELECT id FROM source_references WHERE id=?", (local_id,)).fetchone():
        return local_id
    asset = ev_index.get(local_id)
    title = local_id
    chapter = None
    location = None
    notes = None
    if asset:
        p = _inner(_load_json(asset["original_payload_json"]) or {})
        t = p.get("title") or p.get("evidence_title") or p.get("quote") or local_id
        if isinstance(t, str):
            title = t.strip()[:300] or local_id
        chapter = p.get("chapter_number") or p.get("chapter")
        if not isinstance(chapter, int):
            chs = _load_json(asset["chapters_json"])
            if isinstance(chs, list) and chs and isinstance(chs[0], int):
                chapter = chs[0]
        location = asset.get("unit") or None
        notes = p.get("notes")
    c.execute(
        "INSERT OR IGNORE INTO source_references(id,source_type,title,chapter_number,location,notes,created_at)"
        " VALUES (?,?,?,?,?,?,?)",
        (local_id, "canon", title, chapter, location, notes, _now()),
    )
    return local_id


def _ensure_attribute(c: sqlite3.Connection, key: str, name: str, is_resource: bool) -> str:
    row = c.execute("SELECT id FROM attribute_definitions WHERE key=?", (key,)).fetchone()
    if row:
        return row["id"]
    aid = "attr_cand_" + key
    if c.execute("SELECT id FROM attribute_definitions WHERE id=?", (aid,)).fetchone():
        return c.execute("SELECT id FROM attribute_definitions WHERE key=?", (key,)).fetchone()["id"]
    c.execute(
        "INSERT INTO attribute_definitions(id,key,name,category,data_type,default_value) VALUES (?,?,?,?,?,?)",
        (aid, key, name, "resource" if is_resource else "base", "number", None),
    )
    c.execute(
        "INSERT INTO attribute_definition_metadata(attribute_id,original_labels_json,is_resource,has_current_max)"
        " VALUES (?,?,?,?)",
        (aid, json.dumps([name], ensure_ascii=False), 1 if is_resource else 0, 1 if is_resource else 0),
    )
    return aid


def _ensure_definition_entity(c: sqlite3.Connection, def_id: str, name: str, cat: str) -> bool:
    """Ensure a minimal candidate entity stub for a referenced definition.

    Returns True only when a valid, check()-compliant entity exists (created or
    pre-existing). Categories with no first-class entity representation in this
    schema (item, blueprint, ...) return False so the caller preserves the
    record as free-text instead of forcing an invalid structured reference.
    Idempotent: backfills the type-table row and entity_versions baseline that
    the app startup validator requires. Matches Task A id convention
    cand_asset_<asset_id>; Task A will enrich these stubs.
    """
    etype = _CATEGORY_TO_ENTITY_TYPE.get(cat)
    if etype is None:
        return False
    if not c.execute("SELECT 1 FROM entities WHERE id=?", (def_id,)).fetchone():
        c.execute(
            "INSERT INTO entities(id,entity_type,name,source_type,canon_status,status,current_version,metadata,created_at,updated_at)"
            " VALUES (?,?,?,?,?,?,?,?,?,?)",
            (def_id, etype, name, SOURCE_TYPE, CANON_STATUS, "active", 1,
             json.dumps({"candidate": True, "source": "task_b_reference_stub",
                         "business_category": cat}, ensure_ascii=False),
             _now(), _now()),
        )
        c.execute(
            "INSERT INTO entity_context(entity_id,continuity_id,identity_status,created_at) VALUES (?,?,?,?)",
            (def_id, CONTINUITY_ID, IDENTITY_STATUS, _now()),
        )
    _ensure_entity_type_row(c, def_id, etype)
    _ensure_entity_version_baseline(c, def_id, etype, name)
    return True


def _resolve_character_entity(
    c: sqlite3.Connection, name: str, char_key: str | None,
    name_index: dict[str, str], evidence_asset_id: str | None,
    package_sha256: str = "", source_row_sha256: str = "",
    allow_create: bool = True,
) -> tuple[str, bool]:
    if not name:
        return (None, False)
    asset_id = name_index.get(name)
    eid = "cand_asset_" + asset_id if asset_id else "cand_char_" + (char_key or name)
    if c.execute("SELECT id FROM entities WHERE id=?", (eid,)).fetchone():
        _ensure_character_profile(c, eid)
        return (eid, False)
    if not asset_id and not allow_create:
        # No stable character reference and no snapshot-backed entity exists yet;
        # do not invent a character for faction/group/event subjects.
        return (None, False)
    c.execute(
        "INSERT INTO entities(id,entity_type,name,source_type,canon_status,status,current_version,metadata,created_at,updated_at)"
        " VALUES (?,?,?,?,?,?,?,?,?,?)",
        (eid, "character", name, SOURCE_TYPE, CANON_STATUS, "active", 1,
         json.dumps({"candidate": True, "source": "snapshot_resolution",
                     "character_key": char_key, "definition_asset_id": asset_id},
                    ensure_ascii=False),
         _now(), _now()),
    )
    _ensure_character_profile(c, eid)
    c.execute(
        "INSERT INTO entity_versions(entity_id,version_number,snapshot_json,change_note,created_at)"
        " VALUES (?,?,?,?,?)",
        (eid, 1, json.dumps({"id": eid, "entity_type": "character", "name": name,
                             "canon_status": CANON_STATUS}, ensure_ascii=False),
         "候选项映射基准", _now()),
    )
    c.execute(
        "INSERT INTO entity_context(entity_id,continuity_id,identity_status,created_at) VALUES (?,?,?,?)",
        (eid, CONTINUITY_ID, IDENTITY_STATUS, _now()),
    )
    if char_key:
        c.execute("INSERT OR IGNORE INTO entity_aliases(entity_id,alias) VALUES (?,?)", (eid, char_key))
    if evidence_asset_id:
        c.execute(
            "INSERT INTO import_lineage(target_kind,target_id,target_revision,asset_id,package_sha256,source_row_sha256,source_locator_json,transform_version,created_at)"
            " VALUES (?,?,?,?,?,?,?,?,?)",
            ("entity", eid, 0, evidence_asset_id,
             package_sha256 if _sha_ok(package_sha256) else ZERO_SHA,
             source_row_sha256 if _sha_ok(source_row_sha256) else ZERO_SHA,
             json.dumps({"character_key": char_key}, ensure_ascii=False),
             TRANSFORM_VERSION, _now()),
        )
    return (eid, True)


# ---------------------------------------------------------------------------
# lineage + event helpers
# ---------------------------------------------------------------------------

def _lineage(c, target_kind, target_id, asset_id, package_sha256, row_sha, locator):
    c.execute(
        "INSERT OR IGNORE INTO import_lineage(target_kind,target_id,target_revision,asset_id,package_sha256,source_row_sha256,source_locator_json,transform_version,created_at)"
        " VALUES (?,?,?,?,?,?,?,?,?)",
        (target_kind, target_id, 0, asset_id,
         package_sha256 if _sha_ok(package_sha256) else ZERO_SHA,
         row_sha if _sha_ok(row_sha) else ZERO_SHA,
         json.dumps(locator or {}, ensure_ascii=False), TRANSFORM_VERSION, _now()),
    )


def _map_state(raw: str | None) -> str:
    if not raw:
        return "unknown"
    for keys, val in _INSTANCE_STATE_MAP:
        if any(k in raw for k in keys):
            return val
    return "unknown"


def _map_method(raw: str | None) -> str:
    if not raw:
        return "unknown"
    r = raw.lower()
    for k, v in _ACQ_METHOD_MAP.items():
        if k in r:
            return v
    return "other"


def _insert_candidate_event(c, event_id, eid, chapter, event_kind, description,
                            src_refs, ev_index, asset_id, package_sha, row_sha, locator):
    if c.execute("SELECT 1 FROM narrative_events WHERE id=?", (event_id,)).fetchone():
        return False
    _ensure_chapter(c, chapter)
    c.execute(
        "INSERT INTO narrative_events(id,continuity_id,document_id,chapter,event_kind,description,assertion_kind,review_status,created_at)"
        " VALUES (?,?,?,?,?,?,?,?,?)",
        (event_id, CONTINUITY_ID, DOCUMENT_ID,
         chapter if isinstance(chapter, int) and chapter > 0 else None,
         event_kind[:120], description, _ASSERTION_KIND, _EVENT_REVIEW_STATUS, _now()),
    )
    c.execute(
        "INSERT OR IGNORE INTO narrative_event_participants(event_id,entity_id,role) VALUES (?,?,?)",
        (event_id, eid, "subject"),
    )
    for sref in src_refs or []:
        if sref:
            _ensure_source_reference(c, sref, ev_index)
            c.execute(
                "INSERT OR IGNORE INTO narrative_event_sources(event_id,source_id,evidence_role) VALUES (?,?,?)",
                (event_id, sref, _EVIDENCE_ROLE),
            )
    _lineage(c, "event", event_id, asset_id, package_sha, row_sha, locator)
    return True


# ---------------------------------------------------------------------------
# Mappers
# ---------------------------------------------------------------------------

def map_character_snapshots(c, stats, character_filter=None):
    name_index = _character_name_index(c)
    ev_index = _evidence_asset_index(c)
    for r in c.execute(
        "SELECT asset_id, package_sha256, unit, local_id, chapters_json, source_refs_json, original_payload_json, row_sha256, locator_json"
        " FROM staging_assets WHERE kind='character_snapshot' ORDER BY asset_id"
    ).fetchall():
        outer = _load_json(r["original_payload_json"]) or {}
        p = _inner(outer)
        char_key = p.get("character_id")
        name = p.get("character_name")
        if not name:
            lid = r["local_id"] or ""
            if lid.startswith("SNAP-HANXIAO"):
                name, char_key = "韩萧", "char_hanxiao"
            else:
                stats["snapshot_skipped_no_character"] += 1
                continue
        if character_filter and name not in character_filter and char_key not in character_filter:
            continue
        eid, created = _resolve_character_entity(c, name, char_key, name_index, r["asset_id"], r["package_sha256"], r["row_sha256"])
        if created:
            stats["character_entities_created"] += 1
        sid = "cand_snap_" + r["asset_id"]
        if c.execute("SELECT 1 FROM character_snapshots WHERE id=?", (sid,)).fetchone():
            stats["snapshot_idempotent_skip"] += 1
            continue
        chapter = p.get("chapter")
        if not isinstance(chapter, int):
            stats["snapshot_skipped_no_chapter"] += 1
            continue
        lvl = p.get("level") or {}
        total_level = lvl.get("total_level") if isinstance(lvl, dict) else None
        res = p.get("resources") or {}
        evidence = p.get("evidence")
        src_refs = _load_json(r["source_refs_json"]) or []
        source_id = _ensure_source_reference(c, src_refs[0], ev_index) if src_refs else None
        c.execute(
            "INSERT INTO character_snapshots(id,character_id,chapter,name,total_level,experience,race,template,power_rank,free_attribute_points,potential_points,source_id,evidence,created_at)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (sid, eid, chapter, p.get("snapshot_id") or r["local_id"],
             total_level if isinstance(total_level, int) else None,
             p.get("experience") if isinstance(p.get("experience"), int) else None,
             p.get("race"), p.get("template"),
             p.get("rank") or (res.get("rank") if isinstance(res, dict) else None),
             p.get("free_attribute_points") if isinstance(p.get("free_attribute_points"), int) else None,
             p.get("potential_points") if isinstance(p.get("potential_points"), int) else None,
             source_id, evidence, _now()),
        )
        attrs = p.get("attributes") or {}
        if isinstance(attrs, dict):
            for k, v in attrs.items():
                aid = _ensure_attribute(c, k, k, False)
                c.execute(
                    "INSERT OR IGNORE INTO snapshot_attribute_values(snapshot_id,attribute_id,value,status,source_id,evidence_level)"
                    " VALUES (?,?,?,?,?,?)",
                    (sid, aid, v if isinstance(v, (int, float)) else None,
                     "known" if isinstance(v, (int, float)) else "not_provided",
                     source_id, p.get("confidence")),
                )
                stats["snapshot_attributes_written"] += 1
        if isinstance(res, dict):
            pairs = [("hp_current", res.get("hp_max")), ("stamina", None), ("qi", res.get("qi_max"))]
            for k, mx in pairs:
                v = res.get(k)
                if isinstance(v, (int, float)):
                    aid = _ensure_attribute(c, k, k, True)
                    c.execute(
                        "INSERT OR IGNORE INTO snapshot_attribute_values(snapshot_id,attribute_id,current_value,maximum_value,status,source_id,evidence_level)"
                        " VALUES (?,?,?,?,?,?,?)",
                        (sid, aid, v, mx if isinstance(mx, (int, float)) else None, "known", source_id, p.get("confidence")),
                    )
                    stats["snapshot_attributes_written"] += 1
        completeness = p.get("completeness")
        if completeness not in ("full", "partial", "unknown"):
            completeness = "partial"
        context = {
            "candidate": True, "origin": "staging_character_snapshot",
            "snapshot_type": p.get("snapshot_type"), "completeness": completeness,
            "identity": p.get("identity"), "faction": p.get("faction"),
            "main_profession": p.get("main_profession"),
            "sub_professions": p.get("sub_professions") or [],
            "skills": p.get("skills") or [], "specialties": p.get("specialties") or [],
            "equipment": p.get("equipment") or [], "resources_raw": res,
            "energy_level_raw": res.get("energy_level") if isinstance(res, dict) else None,
            "vigor_level_raw": res.get("qi_level") if isinstance(res, dict) else None,
            "asset_id": r["asset_id"], "local_id": r["local_id"], "unit": r["unit"],
            "source_type": p.get("source_type"), "confidence": p.get("confidence"), "evidence": evidence,
        }
        c.execute(
            "INSERT OR REPLACE INTO character_snapshot_context(snapshot_id,growth_revision,state_json) VALUES (?,?,?)",
            (sid, 0, json.dumps(context, ensure_ascii=False, allow_nan=False)),
        )
        c.execute(
            "INSERT OR IGNORE INTO narrative_snapshot_context(snapshot_id,document_id,chapter,completeness,snapshot_origin) VALUES (?,?,?,?,?)",
            (sid, None, None, completeness, _SNAPSHOT_ORIGIN),
        )
        for sref in src_refs:
            _ensure_source_reference(c, sref, ev_index)
            c.execute(
                "INSERT OR IGNORE INTO snapshot_field_sources(snapshot_id,field_path,source_id,evidence_role) VALUES (?,?,?,?)",
                (sid, "snapshot", sref, _EVIDENCE_ROLE),
            )
        _lineage(c, "snapshot", sid, r["asset_id"], r["package_sha256"], r["row_sha256"], _load_json(r["locator_json"]))
        stats["snapshots_written"] += 1


def map_growth_events(c, stats, character_filter=None):
    name_index = _character_name_index(c)
    ev_index = _evidence_asset_index(c)
    for r in c.execute(
        "SELECT asset_id, package_sha256, unit, local_id, chapters_json, source_refs_json, original_payload_json, row_sha256, locator_json"
        " FROM staging_assets WHERE kind='growth_event' ORDER BY asset_id"
    ).fetchall():
        p = _inner(_load_json(r["original_payload_json"]) or {})
        char_key = p.get("character_id")
        name = p.get("subject") or p.get("character_name")
        if char_key and not name:
            name = {"char_hanxiao": "韩萧"}.get(char_key)
        if not name:
            stats["growth_skipped_no_character"] += 1
            continue
        if character_filter and name not in character_filter and char_key not in character_filter:
            continue
        eid, created = _resolve_character_entity(c, name, char_key, name_index, r["asset_id"], r["package_sha256"], r["row_sha256"], allow_create=False)
        if not eid:
            stats["growth_skipped_no_character"] += 1
            continue
        if created:
            stats["character_entities_created"] += 1
        eid_ev = "cand_ev_" + r["asset_id"]
        if c.execute("SELECT 1 FROM narrative_events WHERE id=?", (eid_ev,)).fetchone():
            stats["growth_idempotent_skip"] += 1
            continue
        chapter = p.get("chapter")
        if not isinstance(chapter, int):
            chs = _load_json(r["chapters_json"])
            chapter = chs[0] if isinstance(chs, list) and chs and isinstance(chs[0], int) else None
        event_kind = (str(p.get("event_category") or "other") + ":" + str(p.get("event_type") or "unknown"))[:120]
        desc = p.get("description") or p.get("event_type") or r["local_id"]
        changes = p.get("changes")
        if changes:
            desc = desc + " | 变化: " + json.dumps(changes, ensure_ascii=False)
        src_refs = (_load_json(r["source_refs_json"]) or []) + (p.get("evidence_ids") or [])
        if _insert_candidate_event(c, eid_ev, eid, chapter, event_kind, desc, src_refs, ev_index,
                                   r["asset_id"], r["package_sha256"], r["row_sha256"], _load_json(r["locator_json"])):
            stats["growth_events_written"] += 1


def _resolve_definition(name, def_index):
    if not name:
        return (None, None)
    hit = def_index.get(name.strip())
    if hit:
        asset_id, cat, _sub = hit
        return ("cand_asset_" + asset_id, cat)
    return (None, None)


def map_acquisitions(c, stats, character_filter=None):
    name_index = _character_name_index(c)
    def_index = _definition_index(c)
    ev_index = _evidence_asset_index(c)
    for r in c.execute(
        "SELECT asset_id, package_sha256, unit, local_id, chapters_json, source_refs_json, original_payload_json, row_sha256, locator_json"
        " FROM staging_assets WHERE kind='acquisition_candidate' ORDER BY asset_id"
    ).fetchall():
        p = _inner(_load_json(r["original_payload_json"]) or {})
        name = p.get("subject")
        if not name:
            stats["acq_skipped_no_subject"] += 1
            continue
        if character_filter and name not in character_filter:
            continue
        eid, created = _resolve_character_entity(c, name, None, name_index, r["asset_id"], r["package_sha256"], r["row_sha256"], allow_create=False)
        if not eid:
            stats["acq_skipped_no_subject"] += 1
            continue
        if created:
            stats["character_entities_created"] += 1
        chapter = p.get("chapter_number")
        if not isinstance(chapter, int):
            chs = _load_json(r["chapters_json"])
            chapter = chs[0] if isinstance(chs, list) and chs and isinstance(chs[0], int) else None
        target = p.get("target") or ""
        event_type = p.get("event_type") or "acquisition"
        src_refs = (_load_json(r["source_refs_json"]) or []) + (p.get("evidence_ids") or [])
        eid_ev = "cand_ev_" + r["asset_id"]
        if _insert_candidate_event(c, eid_ev, eid, chapter, "acquisition:" + str(event_type),
                                   f"{name} {event_type}: {target}", src_refs, ev_index,
                                   r["asset_id"], r["package_sha256"], r["row_sha256"], _load_json(r["locator_json"])):
            stats["acq_candidate_events_written"] += 1
        def_id, cat = _resolve_definition(target, def_index)
        if def_id and _ensure_definition_entity(c, def_id, target.strip(), cat):
            aid = "cand_acq_" + r["asset_id"]
            if not c.execute("SELECT 1 FROM acquisition_events WHERE id=?", (aid,)).fetchone():
                c.execute(
                    "INSERT INTO acquisition_events(id,event_id,character_id,definition_id,possession_id,method,method_detail) VALUES (?,?,?,?,?,?,?)",
                    (aid, eid_ev, eid, def_id, None, _map_method(event_type), target),
                )
                for sref in src_refs:
                    if sref:
                        c.execute(
                            "INSERT OR IGNORE INTO acquisition_sources(acquisition_id,source_id,evidence_role) VALUES (?,?,?)",
                            (aid, sref, _EVIDENCE_ROLE),
                        )
                _lineage(c, "acquisition", aid, r["asset_id"], r["package_sha256"], r["row_sha256"], _load_json(r["locator_json"]))
                stats["acq_structured_resolved"] += 1
        else:
            stats["acq_unresolved_freetext"] += 1


def map_instances(c, stats, character_filter=None):
    name_index = _character_name_index(c)
    def_index = _definition_index(c)
    ev_index = _evidence_asset_index(c)
    for r in c.execute(
        "SELECT asset_id, package_sha256, unit, local_id, kind, chapters_json, source_refs_json, original_payload_json, row_sha256, locator_json"
        " FROM staging_assets WHERE kind IN ('ability_instance_candidate','item_instance_candidate') ORDER BY asset_id"
    ).fetchall():
        p = _inner(_load_json(r["original_payload_json"]) or {})
        name = p.get("holder")
        if not name:
            stats["instance_skipped_no_holder"] += 1
            continue
        if character_filter and name not in character_filter:
            continue
        eid, created = _resolve_character_entity(c, name, None, name_index, r["asset_id"], r["package_sha256"], r["row_sha256"], allow_create=False)
        if not eid:
            stats["instance_skipped_no_holder"] += 1
            continue
        if created:
            stats["character_entities_created"] += 1
        is_ability = r["kind"] == "ability_instance_candidate"
        def_name = p.get("ability_name") if is_ability else (p.get("item_name") or p.get("definition_name"))
        state = p.get("state") or p.get("instance_status") or ""
        src_refs = (_load_json(r["source_refs_json"]) or []) + (p.get("evidence_ids") or [])
        label = def_name or p.get("instance_id") or r["local_id"]
        chs = _load_json(r["chapters_json"])
        chapter = chs[0] if isinstance(chs, list) and chs and isinstance(chs[0], int) else None
        # always a free-text candidate event preserving the original record verbatim
        eid_ev = "cand_ev_" + r["asset_id"]
        if _insert_candidate_event(c, eid_ev, eid, chapter,
                                   "instance:" + ("ability" if is_ability else "item"),
                                   f"{name} 拥有记录: {label} · {state}", src_refs, ev_index,
                                   r["asset_id"], r["package_sha256"], r["row_sha256"], _load_json(r["locator_json"])):
            stats["instance_candidate_events_written"] = stats.get("instance_candidate_events_written", 0) + 1
        def_id, cat = _resolve_definition(def_name, def_index)
        if def_id and _ensure_definition_entity(c, def_id, def_name.strip(), cat):
            pid = "cand_pos_" + r["asset_id"]
            if not c.execute("SELECT 1 FROM narrative_possessions WHERE id=?", (pid,)).fetchone():
                pos_kind = "ability" if is_ability else "item"
                c.execute(
                    "INSERT INTO narrative_possessions(id,character_id,definition_id,definition_version,possession_kind,identity_status,created_at)"
                    " VALUES (?,?,?,?,?,?,?)",
                    (pid, eid, def_id, None, pos_kind, IDENTITY_STATUS, _now()),
                )
                _lineage(c, "possession", pid, r["asset_id"], r["package_sha256"], r["row_sha256"], _load_json(r["locator_json"]))
                stats["instance_possessions_resolved"] += 1
        else:
            stats["instance_unresolved_freetext"] += 1


def _repair_candidate_entities(c: sqlite3.Connection) -> None:
    """Make existing candidate stubs compliant with the app startup validator.

    Two repair actions, both idempotent:
    1. Remove candidate entity stubs whose entity_type is not a first-class type
       accepted by main.check (e.g. item/blueprint), together with the
       structured rows that referenced them. The free-text narrative_events
       describing those records are intentionally kept.
    2. Backfill the type-table row and entity_versions v1 baseline for any
       valid-type candidate stub (skill/equipment/profession/character) that is
       missing them, so main.check passes on boot.
    """
    valid = tuple(_VALID_ENTITY_TYPES)
    # 1. drop invalid-type candidate stubs and their structured dependents
    bad = [r[0] for r in c.execute(
        "SELECT id FROM entities WHERE id LIKE 'cand_%' AND entity_type NOT IN ({})".format(
            ",".join("?" * len(valid))), valid).fetchall()]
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
        c.execute("DELETE FROM entity_context WHERE entity_id=?", (eid,))
        c.execute("DELETE FROM entities WHERE id=?", (eid,))
    # 2. backfill type-table + version baseline for valid-type candidate stubs
    for eid, etype, name in c.execute(
        "SELECT id, entity_type, name FROM entities WHERE id LIKE 'cand_%' AND entity_type IN ({})".format(
            ",".join("?" * len(valid))), valid).fetchall():
        _ensure_entity_type_row(c, eid, etype)
        _ensure_entity_version_baseline(c, eid, etype, name)
    # 3. normalize attribute category for candidate-created attributes (the
    #    app validator only accepts base/derived/resource/special/basic).
    c.execute(
        "UPDATE attribute_definitions SET category='base' "
        "WHERE id LIKE 'attr_cand_%' AND category NOT IN ('base','derived','resource','special','basic')"
    )


def run_mapping(c: sqlite3.Connection, character_filter=None) -> dict:
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA foreign_keys=ON")
    _ensure_continuity(c)
    _ensure_document(c)
    _repair_candidate_entities(c)
    stats = {
        "snapshots_written": 0, "snapshot_attributes_written": 0,
        "snapshot_idempotent_skip": 0, "snapshot_skipped_no_character": 0, "snapshot_skipped_no_chapter": 0,
        "growth_events_written": 0, "growth_idempotent_skip": 0, "growth_skipped_no_character": 0,
        "acq_candidate_events_written": 0, "acq_structured_resolved": 0, "acq_unresolved_freetext": 0, "acq_skipped_no_subject": 0,
        "instance_candidate_events_written": 0, "instance_possessions_resolved": 0, "instance_unresolved_freetext": 0, "instance_skipped_no_holder": 0,
        "character_entities_created": 0,
    }
    map_character_snapshots(c, stats, character_filter)
    map_growth_events(c, stats, character_filter)
    map_acquisitions(c, stats, character_filter)
    map_instances(c, stats, character_filter)
    stats["db_counts"] = {
        "character_entities_candidate": c.execute("SELECT count(*) FROM entities WHERE canon_status='proposed' AND entity_type='character'").fetchone()[0],
        "definition_entity_stubs": c.execute("SELECT count(*) FROM entities WHERE metadata LIKE '%task_b_reference_stub%'").fetchone()[0],
        "character_snapshots": c.execute("SELECT count(*) FROM character_snapshots").fetchone()[0],
        "snapshot_attribute_values": c.execute("SELECT count(*) FROM snapshot_attribute_values").fetchone()[0],
        "narrative_events_candidate": c.execute("SELECT count(*) FROM narrative_events WHERE review_status='unreviewed'").fetchone()[0],
        "acquisition_events": c.execute("SELECT count(*) FROM acquisition_events").fetchone()[0],
        "narrative_possessions_candidate": c.execute("SELECT count(*) FROM narrative_possessions WHERE identity_status='candidate'").fetchone()[0],
        "source_references": c.execute("SELECT count(*) FROM source_references").fetchone()[0],
        "import_lineage": c.execute("SELECT count(*) FROM import_lineage").fetchone()[0],
        "fk_violations": c.execute("PRAGMA foreign_key_check").fetchall().__len__(),
    }
    return stats
