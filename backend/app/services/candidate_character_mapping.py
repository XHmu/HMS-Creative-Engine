"""Map Schema 9 staging candidate assets (character snapshot / growth event /
acquisition / ability & item instances) into existing business & narrative
tables in an isolated TEMP database.

Design rules (HMS-DATA-ENGINE-005 Task B + R1 fixes):
- Always read the LATEST ``staging_asset_revisions.candidate_json`` (with the
  immutable ``original_payload_json`` only as a field fallback and always kept
  as evidence). Review dispositions (unreviewed / needs_review / accepted /
  duplicate / rejected / unsupported) are reflected in the business projection.
- Candidate-only: every created business/narrative entity is marked
  ``canon_status='proposed'`` / ``identity_status='candidate'`` /
  ``review_status='unreviewed'``; never asserted as confirmed canon fact.
- Source provenance (``source_type``: canon / derived / fanmade / modified) is
  separated from review state (``canon_status`` / disposition). Original-book
  candidates are ``source_type='canon'`` even when unreviewed.
- No fabrication: unresolved or ambiguous references are never forced onto
  first-match names; same-name objects of different categories stay
  independent; unmatched targets stay pending/free-text with explicit reasons.
- No fake growth before/after: candidate growth events land in
  ``narrative_events``, never in ``growth_events``.
- Unknown values stay absent, never auto-zeroed; approximate / inferred /
  incremental values are distinguished from exact observed values.
- Two snapshot structures are supported: the legacy ``character_name`` /
  ``chapter`` / ``level`` structure and the ``subject`` / ``chapter_number`` /
  ``panel`` structure.
- Idempotent: reruns (and identical inputs) never duplicate rows, including
  ``entity_aliases`` (which has no unique constraint in Schema 9).
- Traceable: every mapped row carries ``import_lineage`` back to its staging
  asset (asset_id + source_row_sha256 + latest revision) and evidence via
  ``source_references`` whose ``id`` is the evidence asset ``local_id``.
- User-edited business entities (current_version > 1 / manual flags) are never
  overwritten; rejected candidates are archived/removed from the panel while
  staging revisions and original assets are left untouched.

This module is pure (sqlite3 + json only) so it can run offline from a CLI
without booting FastAPI.
"""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from datetime import datetime, timezone

from backend.app.services import temp_business

CONTINUITY_ID = "cont_temp_candidates"
DOCUMENT_ID = "doc_temp_candidates"
IDENTITY_STATUS = "candidate"
CANON_STATUS = "proposed"
SOURCE_TYPE = "canon"
TRANSFORM_VERSION = "temp-business-characters-1.1"
ZERO_SHA = "0" * 64

# allowed enum values (from table CHECK constraints)
_ASSERTION_KIND = "canon_explicit"
_EVENT_REVIEW_STATUS = "unreviewed"
_EVIDENCE_ROLE = "supports"
_SNAPSHOT_ORIGIN = "canon_observed"
_POSSESSION_LIFECYCLE = "unknown"

_BLOCKED = temp_business.BLOCKED_DISPOSITIONS
_DEFINITION_KINDS = tuple(sorted(temp_business.DEFINITION_KINDS))
_TASK_B_KINDS = ("character_snapshot", "growth_event", "acquisition_candidate",
                 "ability_instance_candidate", "item_instance_candidate")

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
_NUMERIC_RE = re.compile(r"^\s*(\d+)\s*$")
_PAIR_RE = re.compile(r"^\s*(\d+)\s*/\s*(\d+)\s*$")
_APPROX_HINTS = ("约", "≈", "~", "左右", "approx", "estimate", "估计", "推测", "可能", "超过", "近", ">", "＜", "<")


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


def _num(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _is_approx_text(value) -> bool:
    if not isinstance(value, str):
        return False
    lowered = value.lower()
    return any(h in lowered for h in _APPROX_HINTS)


def _stable_subject_id(name: str) -> str:
    digest = hashlib.sha1(name.encode("utf-8")).hexdigest()[:16]
    return "cand_char_subject_" + digest


def _review_status_for_disposition(disposition: str | None) -> str:
    disp = (disposition or "unreviewed").strip().lower()
    if disp == "accepted":
        return "verified"
    if disp == "rejected":
        return "rejected"
    if disp == "unsupported":
        return "rejected"
    if disp == "duplicate":
        return "superseded"
    return "unreviewed"


def _assertion_kind_for_source(classification: dict) -> str:
    st = classification.get("source_type")
    if st == "fanmade":
        return "fanon_approved"
    if st == "derived":
        return "inference"
    if st == "modified":
        return "legacy_unknown"
    return "canon_explicit"


def _snapshot_origin_for_source(classification: dict) -> str:
    st = classification.get("source_type")
    if st == "fanmade":
        return "fanon_observed"
    if st == "canon" or st == "derived":
        return "canon_observed"
    return "legacy_unknown"


# ---------------------------------------------------------------------------
# Setup / resolvers
# ---------------------------------------------------------------------------

def _ensure_continuity(c: sqlite3.Connection) -> None:
    temp_business.ensure_candidate_continuity(c)


def _ensure_document(c: sqlite3.Connection) -> None:
    c.execute(
        "INSERT OR IGNORE INTO source_documents(id,continuity_id,title,edition,source_kind) VALUES (?,?,?,?,?)",
        (DOCUMENT_ID, CONTINUITY_ID, "候选临时映射文档（staging → 业务）", "candidate-mapping-v1", "derived"),
    )


def _ensure_chapter(c: sqlite3.Connection, chapter) -> None:
    if isinstance(chapter, int) and not isinstance(chapter, bool) and chapter > 0:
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


# Candidate entity baseline contract (type-table row, entity_context,
# entity_versions v1) is owned by temp_business.ensure_candidate_entity_baseline
# and temp_business.normalize_candidate_baselines; Task B delegates there.


def _latest_rows(c: sqlite3.Connection, kinds: tuple[str, ...]):
    placeholders = ",".join("?" * len(kinds))
    sql = (
        "SELECT a.asset_id,a.package_sha256,a.unit,a.kind,a.local_id,a.chapters_json,"
        "a.source_refs_json,a.original_payload_json,a.row_sha256,a.locator_json,"
        "r.revision AS source_revision,r.candidate_json,r.disposition,r.reason AS disposition_reason "
        "FROM staging_assets a LEFT JOIN staging_asset_revisions r ON r.asset_id=a.asset_id "
        "AND r.revision=(SELECT max(revision) FROM staging_asset_revisions WHERE asset_id=a.asset_id) "
        f"WHERE a.kind IN ({placeholders}) ORDER BY a.asset_id"
    )
    return c.execute(sql, kinds).fetchall()


def _effective_payload(row) -> tuple[dict, dict, dict, dict]:
    """Return (effective_payload, candidate_inner, original_inner, classification)."""
    original_outer = _load_json(row["original_payload_json"]) or {}
    candidate_outer = _load_json(row["candidate_json"]) or {} if row["candidate_json"] else {}
    original = _inner(original_outer)
    candidate = _inner(candidate_outer) if candidate_outer else {}
    merged = dict(original) if isinstance(original, dict) else {}
    if isinstance(candidate, dict):
        merged.update(candidate)
    classification = temp_business.classify_source(candidate if candidate else merged, original)
    return merged, candidate, original, classification


def _definition_indexes(definitions: list[dict]):
    by_name: dict[str, list[dict]] = {}
    by_id: dict[str, list[dict]] = {}
    chars_by_name: dict[str, list[dict]] = {}
    id_keys = ("asset_id", "local_id", "entity_id", "definition_id", "profession_id",
               "candidate_id", "skill_id", "item_id", "equipment_id")
    for d in definitions:
        name = (d.get("name") or "").strip()
        if name:
            by_name.setdefault(name, []).append(d)
            if d.get("entity_type") == "character":
                chars_by_name.setdefault(name, []).append(d)
        payload = d.get("payload") if isinstance(d.get("payload"), dict) else {}
        identifiers = {str(d.get(k)) for k in ("asset_id", "local_id") if isinstance(d.get(k), str) and d.get(k)}
        for key in id_keys:
            value = payload.get(key)
            if isinstance(value, str) and value.strip():
                identifiers.add(value.strip())
        for ident in identifiers:
            by_id.setdefault(ident, []).append(d)
    return by_name, by_id, chars_by_name


def _valid_def(d: dict) -> bool:
    return bool(d.get("entity_type") in temp_business.ENTITY_TABLE_TYPES
                and (d.get("disposition") or "unreviewed") not in _BLOCKED)


def _resolve_explicit_id(explicit_ids: list[str], by_id: dict[str, list[dict]]):
    for ident in explicit_ids:
        if not isinstance(ident, str) or not ident.strip():
            continue
        matches = by_id.get(ident.strip())
        if not matches:
            continue
        unique = {m["asset_id"]: m for m in matches}
        if len(unique) == 1:
            entry = next(iter(unique.values()))
            if _valid_def(entry):
                return entry, "explicit_id"
            return None, "definition_rejected_or_unsupported"
        return None, "ambiguous_explicit_id"
    return None, None


def _filter_definition_candidates(candidates: list[dict], preferred_kind: str | None) -> list[dict]:
    valid = [d for d in candidates if _valid_def(d)]
    if preferred_kind == "ability":
        return [d for d in valid if d.get("entity_type") == "skill"]
    if preferred_kind in ("item", "equipment"):
        return [d for d in valid if d.get("entity_type") == "equipment"]
    if preferred_kind == "skill":
        return [d for d in valid if d.get("entity_type") == "skill"]
    if preferred_kind == "profession":
        return [d for d in valid if d.get("entity_type") == "profession"]
    return [d for d in valid if d.get("entity_type") in temp_business.ENTITY_TABLE_TYPES]


def _resolve_definition(c, target_name: str | None, preferred_kind: str | None,
                        explicit_ids: list[str], by_name: dict[str, list[dict]],
                        by_id: dict[str, list[dict]]) -> tuple[dict | None, str | None]:
    """Resolve a definition reference without guessing on ambiguity.

    Priority: explicit stable id -> exact declared name filtered by expected
    business family -> pending/unresolved with concrete reason.
    """
    entry, reason = _resolve_explicit_id(explicit_ids, by_id)
    if entry is not None:
        return entry, "explicit_id"
    if reason is not None:
        return None, reason
    if not target_name or not isinstance(target_name, str) or not target_name.strip():
        return None, "missing_definition_name"
    name = target_name.strip()
    raw = by_name.get(name, [])
    if not raw:
        return None, "missing_definition"
    valid = [d for d in raw if _valid_def(d)]
    if not valid:
        return None, "definition_rejected_or_unsupported"
    filtered = _filter_definition_candidates(valid, preferred_kind)
    if len(filtered) == 1:
        return filtered[0], "unique_name"
    if len(filtered) > 1:
        categories = sorted({str(d.get("business_category")) for d in filtered})
        return None, "ambiguous_definition_name:" + "/".join(categories)
    categories = sorted({str(d.get("business_category")) for d in valid})
    if preferred_kind in ("ability", "item", "equipment"):
        return None, "unsupported_definition_category:" + "/".join(categories)
    if len(valid) > 1:
        return None, "ambiguous_definition_name:" + "/".join(categories)
    return None, "unsupported_definition_category:" + "/".join(categories)


def _ensure_definition_entity(c: sqlite3.Connection, entry: dict, now: str | None = None) -> bool:
    """Project a resolved definition entity (idempotent Task A contract)."""
    if not _valid_def(entry):
        return False
    eid = entry["entity_id"]
    row = c.execute("SELECT id, status FROM entities WHERE id=?", (eid,)).fetchone()
    if row is None:
        outcome = temp_business.write_definition_projection(c, entry, now or _now())
        if outcome == "blocked":
            return False
        row = c.execute("SELECT id, status FROM entities WHERE id=?", (eid,)).fetchone()
    if row is None:
        return False
    temp_business.ensure_candidate_entity_baseline(
        c, eid, entry["entity_type"], entry["name"], now or _now(),
        source_type=entry.get("source_type", SOURCE_TYPE),
        canon_status=entry.get("canon_status", CANON_STATUS),
        status="active")
    return _row_value(row, "status", 1) == "active"


def _row_value(row, key: str, index: int):
    try:
        return row[key]
    except (TypeError, KeyError, IndexError):
        return row[index] if row is not None else None


def _find_character_by_key(c, char_key: str):
    if not char_key:
        return None
    rows = c.execute(
        "SELECT id, metadata FROM entities WHERE id LIKE 'cand_%' AND entity_type='character' "
        "AND json_valid(metadata) AND json_extract(metadata,'$.character_key')=?",
        (char_key,)).fetchall()
    active = []
    for r in rows:
        try:
            meta = json.loads(_row_value(r, "metadata", 1) or "{}")
        except (TypeError, ValueError):
            meta = {}
        if meta.get("candidate_status") in _BLOCKED:
            continue
        active.append(_row_value(r, "id", 0))
    if len(active) == 1:
        return active[0]
    return None


def _find_snapshot_subject_entity(c, name: str, char_key: str | None = None):
    rows = c.execute(
        "SELECT id, metadata FROM entities WHERE id LIKE 'cand_%' AND entity_type='character' "
        "AND name=? AND json_valid(metadata) AND ("
        "json_extract(metadata,'$.snapshot_subject')=? OR "
        "(? IS NOT NULL AND json_extract(metadata,'$.character_key')=?))",
        (name, name, char_key, char_key)).fetchall()
    active = []
    for r in rows:
        try:
            meta = json.loads(_row_value(r, "metadata", 1) or "{}")
        except (TypeError, ValueError):
            meta = {}
        if meta.get("candidate_status") in _BLOCKED:
            continue
        active.append(_row_value(r, "id", 0))
    if len(active) == 1:
        return active[0]
    return None


def _create_snapshot_character(c, name: str, char_key: str | None, resolution: str,
                               ambiguous: list[str], evidence_asset_id: str,
                               package_sha256: str, row_sha256: str, revision: int,
                               classification: dict, now: str) -> tuple[str, bool]:
    if char_key:
        eid = "cand_char_" + char_key
    else:
        eid = _stable_subject_id(name)
    existing = c.execute("SELECT id FROM entities WHERE id=?", (eid,)).fetchone()
    if existing:
        _ensure_character_profile(c, eid)
        temp_business.ensure_candidate_entity_baseline(
            c, eid, "character", name, now,
            source_type=classification.get("source_type", SOURCE_TYPE),
            canon_status=classification.get("canon_status", CANON_STATUS), status="active")
        if char_key:
            if not c.execute("SELECT 1 FROM entity_aliases WHERE entity_id=? AND alias=?",
                             (eid, char_key)).fetchone():
                c.execute("INSERT INTO entity_aliases(entity_id,alias) VALUES (?,?)", (eid, char_key))
        return eid, False
    metadata = {
        "candidate": True,
        "candidate_status": "unreviewed",
        "source": "snapshot_resolution",
        "resolution_source": resolution,
        "snapshot_subject": name,
        "character_key": char_key,
        "ambiguous_definition_candidates": ambiguous,
        "source_type": classification.get("source_type", SOURCE_TYPE),
        "canon_status": classification.get("canon_status", CANON_STATUS),
        "business_category": "character",
        "source_revision": revision,
        "transform_version": TRANSFORM_VERSION,
    }
    c.execute(
        "INSERT INTO entities(id,entity_type,name,source_type,canon_status,status,current_version,"
        "metadata,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
        (eid, "character", name, classification.get("source_type", SOURCE_TYPE),
         classification.get("canon_status", CANON_STATUS), "active", 1,
         json.dumps(metadata, ensure_ascii=False), now, now))
    _ensure_character_profile(c, eid)
    temp_business.ensure_candidate_entity_baseline(
        c, eid, "character", name, now,
        source_type=classification.get("source_type", SOURCE_TYPE),
        canon_status=classification.get("canon_status", CANON_STATUS), status="active")
    if char_key:
        if not c.execute("SELECT 1 FROM entity_aliases WHERE entity_id=? AND alias=?",
                         (eid, char_key)).fetchone():
            c.execute("INSERT INTO entity_aliases(entity_id,alias) VALUES (?,?)", (eid, char_key))
    if evidence_asset_id:
        c.execute(
            "INSERT OR IGNORE INTO import_lineage(target_kind,target_id,target_revision,asset_id,"
            "package_sha256,source_row_sha256,source_locator_json,transform_version,created_at) "
            "VALUES (?,?,?,?,?,?,?,?,?)",
            ("entity", eid, revision or 0, evidence_asset_id,
             package_sha256 if _sha_ok(package_sha256) else ZERO_SHA,
             row_sha256 if _sha_ok(row_sha256) else ZERO_SHA,
             json.dumps({"resolution": resolution, "snapshot_subject": name,
                         "character_key": char_key, "ambiguous_candidates": ambiguous},
                        ensure_ascii=False),
             TRANSFORM_VERSION, now))
    return eid, True


def _resolve_character_entity(
    c: sqlite3.Connection, name: str, char_key: str | None,
    char_index: dict[str, list[dict]], evidence_asset_id: str | None,
    package_sha256: str = "", source_row_sha256: str = "",
    allow_create: bool = True, revision: int = 0,
    classification: dict | None = None,
) -> tuple[str | None, bool]:
    """Resolve a candidate character entity.

    Never defaults to the first candidate when several definitions share the
    same name: ambiguous names resolve to a deterministic pending
    snapshot-subject entity (metadata records the ambiguity) instead of one of
    the conflicting definition records.
    """
    if not name:
        return None, False
    classification = classification or {"source_type": SOURCE_TYPE,
                                        "canon_status": CANON_STATUS}
    if char_key:
        found = _find_character_by_key(c, char_key)
        if found:
            _ensure_character_profile(c, found)
            return found, False
    candidates = char_index.get(name, [])
    valid = [d for d in candidates if _valid_def(d)]
    if len(valid) == 1:
        entry = valid[0]
        if _ensure_definition_entity(c, entry):
            _ensure_character_profile(c, entry["entity_id"])
            return entry["entity_id"], False
    if len(valid) > 1:
        found = _find_snapshot_subject_entity(c, name, char_key)
        if found:
            _ensure_character_profile(c, found)
            return found, False
        if not allow_create:
            return None, False
        return _create_snapshot_character(
            c, name, char_key, "pending_ambiguous_definition_name",
            sorted(d["asset_id"] for d in valid), evidence_asset_id or "",
            package_sha256, source_row_sha256, revision, classification, _now())
    if len(candidates) == 0:
        if not allow_create:
            return None, False
        return _create_snapshot_character(
            c, name, char_key, "snapshot_subject_no_definition", [],
            evidence_asset_id or "", package_sha256, source_row_sha256, revision,
            classification, _now())
    # All matching definitions are blocked/rejected/unsupported.
    found = _find_snapshot_subject_entity(c, name, char_key)
    if found:
        _ensure_character_profile(c, found)
        return found, False
    if not allow_create:
        return None, False
    return _create_snapshot_character(
        c, name, char_key, "definition_rejected_or_unsupported",
        sorted(d["asset_id"] for d in candidates), evidence_asset_id or "",
        package_sha256, source_row_sha256, revision, classification, _now())


def _character_name_index(c: sqlite3.Connection) -> dict[str, list[dict]]:
    _, _, chars = _definition_indexes(temp_business.load_definitions(c)[0])
    return chars


def _evidence_asset_index(c: sqlite3.Connection) -> dict[str, dict]:
    idx: dict[str, dict] = {}
    for r in c.execute(
        "SELECT asset_id, local_id, unit, chapters_json, original_payload_json "
        "FROM staging_assets WHERE kind IN ('source_evidence','fact_observation')"
    ).fetchall():
        if r["local_id"]:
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
    existing = c.execute("SELECT id FROM attribute_definitions WHERE id=?", (aid,)).fetchone()
    if existing:
        return existing["id"]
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


# ---------------------------------------------------------------------------
# lineage + event helpers
# ---------------------------------------------------------------------------

def _lineage(c, target_kind, target_id, asset_id, package_sha256, row_sha, locator,
             revision: int = 0):
    c.execute(
        "INSERT OR IGNORE INTO import_lineage(target_kind,target_id,target_revision,asset_id,"
        "package_sha256,source_row_sha256,source_locator_json,transform_version,created_at)"
        " VALUES (?,?,?,?,?,?,?,?,?)",
        (target_kind, target_id, revision or 0, asset_id,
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


def _event_sources(c, event_id):
    return sorted(r[0] for r in c.execute(
        "SELECT source_id FROM narrative_event_sources WHERE event_id=?", (event_id,)).fetchall())


def _upsert_candidate_event(c, event_id, eid, chapter, event_kind, description,
                            src_refs, ev_index, asset_id, package_sha, row_sha,
                            locator, *, assertion_kind, review_status, revision,
                            stats, written_key, updated_key, idempotent_key):
    _ensure_chapter(c, chapter)
    chapter_value = chapter if isinstance(chapter, int) and not isinstance(chapter, bool) and chapter > 0 else None
    event_kind = (event_kind or "other")[:120]
    description = description if isinstance(description, str) and description.strip() else asset_id
    src_list = []
    for sref in src_refs or []:
        if isinstance(sref, str) and sref.strip() and sref.strip() not in src_list:
            src_list.append(sref.strip())
    existing = c.execute(
        "SELECT chapter,event_kind,description,assertion_kind,review_status "
        "FROM narrative_events WHERE id=?", (event_id,)).fetchone()
    participants = [r[0] for r in c.execute(
        "SELECT entity_id FROM narrative_event_participants WHERE event_id=? AND role='subject'",
        (event_id,)).fetchall()]
    old_sources = _event_sources(c, event_id)
    new_sources = sorted(src_list)
    desired = (chapter_value, event_kind, description, assertion_kind, review_status)
    if existing is not None:
        current = (existing["chapter"], existing["event_kind"], existing["description"],
                   existing["assertion_kind"], existing["review_status"])
        if current == desired and participants == [eid] and old_sources == new_sources:
            stats[idempotent_key] = stats.get(idempotent_key, 0) + 1
            _lineage(c, "event", event_id, asset_id, package_sha, row_sha, locator, revision)
            return False
        c.execute(
            "UPDATE narrative_events SET chapter=?, event_kind=?, description=?, "
            "assertion_kind=?, review_status=? WHERE id=?",
            (*desired, event_id))
        c.execute("DELETE FROM narrative_event_participants WHERE event_id=?", (event_id,))
        c.execute("DELETE FROM narrative_event_sources WHERE event_id=?", (event_id,))
        stats[updated_key] = stats.get(updated_key, 0) + 1
    else:
        c.execute(
            "INSERT INTO narrative_events(id,continuity_id,document_id,chapter,event_kind,"
            "description,assertion_kind,review_status,created_at) VALUES (?,?,?,?,?,?,?,?,?)",
            (event_id, CONTINUITY_ID, DOCUMENT_ID, chapter_value, event_kind, description,
             assertion_kind, review_status, _now()))
        stats[written_key] = stats.get(written_key, 0) + 1
    c.execute(
        "INSERT OR IGNORE INTO narrative_event_participants(event_id,entity_id,role) VALUES (?,?,?)",
        (event_id, eid, "subject"))
    for sref in new_sources:
        _ensure_source_reference(c, sref, ev_index)
        c.execute(
            "INSERT OR IGNORE INTO narrative_event_sources(event_id,source_id,evidence_role) VALUES (?,?,?)",
            (event_id, sref, _EVIDENCE_ROLE))
    _lineage(c, "event", event_id, asset_id, package_sha, row_sha, locator, revision)
    return existing is None


def _delete_asset_projection(c, kind: str, asset_id: str, disposition: str) -> int:
    """Remove/deactivate projections of a blocked (rejected/duplicate/unsupported) asset."""
    removed = 0
    if kind == "character_snapshot":
        sid = "cand_snap_" + asset_id
        if c.execute("SELECT 1 FROM character_snapshots WHERE id=?", (sid,)).fetchone():
            for table in ("snapshot_field_sources", "snapshot_attribute_values",
                          "character_snapshot_context", "narrative_snapshot_context"):
                c.execute(f"DELETE FROM {table} WHERE snapshot_id=?", (sid,))
            c.execute("DELETE FROM character_snapshots WHERE id=?", (sid,))
            c.execute("DELETE FROM import_lineage WHERE target_kind='snapshot' AND target_id=?", (sid,))
            removed += 1
    ev_id = "cand_ev_" + asset_id
    if c.execute("SELECT 1 FROM narrative_events WHERE id=?", (ev_id,)).fetchone():
        c.execute("UPDATE narrative_events SET review_status=? WHERE id=?",
                  (_review_status_for_disposition(disposition), ev_id))
        if disposition in ("rejected", "unsupported"):
            c.execute("DELETE FROM narrative_event_participants WHERE event_id=?", (ev_id,))
        removed += 1
    acq_id = "cand_acq_" + asset_id
    if c.execute("SELECT 1 FROM acquisition_events WHERE id=?", (acq_id,)).fetchone():
        c.execute("DELETE FROM acquisition_sources WHERE acquisition_id=?", (acq_id,))
        c.execute("DELETE FROM acquisition_events WHERE id=?", (acq_id,))
        c.execute("DELETE FROM import_lineage WHERE target_kind='acquisition' AND target_id=?", (acq_id,))
        removed += 1
    pos_id = "cand_pos_" + asset_id
    if c.execute("SELECT 1 FROM narrative_possessions WHERE id=?", (pos_id,)).fetchone():
        c.execute("DELETE FROM narrative_possessions WHERE id=?", (pos_id,))
        c.execute("DELETE FROM import_lineage WHERE target_kind='possession' AND target_id=?", (pos_id,))
        removed += 1
    return removed


# ---------------------------------------------------------------------------
# Snapshot value extraction (both structures, strict value provenance)
# ---------------------------------------------------------------------------

def _value_status(number, *, source_classification: str) -> str:
    if number == 0:
        return "explicit_zero"
    if source_classification == "canon_derived":
        return "derived"
    return "known"


def _collect_snapshot_values(p: dict, structure: str, classification: dict):
    """Return (values, attribute_provenance, approx_values, delta_values, unmapped)."""
    values: dict[str, dict] = {}
    provenance: dict[str, str] = {}
    approx: dict[str, object] = {}
    delta: dict[str, object] = {}
    unmapped: dict[str, str] = {}
    base_status = classification.get("source_classification", "canon_candidate")
    panel_scope = p.get("panel") if isinstance(p.get("panel"), dict) else {}

    def put_value(key: str, value, origin: str):
        if _num(value):
            status = _value_status(value, source_classification=base_status)
            entry = {"value": float(value), "status": status, "derivation": None}
            if status == "derived":
                entry["derivation"] = "候选推断值（未确认）"
            values[key] = {**values.get(key, {}), **entry}
            provenance[key] = f"{origin}:exact"
        elif isinstance(value, str):
            if _is_approx_text(value):
                approx[key] = value
                provenance[key] = f"{origin}:approx"
                values.setdefault(key, {"status": "unknown",
                                        "derivation": "近似值未转精确数值：" + value[:120]})
                unmapped[f"attributes.{key}"] = "approximate_value_not_written_as_exact"
            elif _NUMERIC_RE.match(value):
                iv = int(_NUMERIC_RE.match(value).group(1))
                status = _value_status(iv, source_classification=base_status)
                values[key] = {**values.get(key, {}),
                               "value": float(iv), "status": status,
                               "derivation": "numeric_text_value" if status == "derived" else None}
                provenance[key] = f"{origin}:numeric_text"
            else:
                approx[key] = value
                provenance[key] = f"{origin}:non_numeric_text"
                values.setdefault(key, {"status": "unknown",
                                        "derivation": "非数值原文保留：" + value[:120]})
                unmapped[f"attributes.{key}"] = "text_value_not_numeric"
        elif value is None:
            values.setdefault(key, {})
            provenance[key] = f"{origin}:not_provided"

    def put_resource(key: str, current, maximum, origin: str):
        cur = current if _num(current) else None
        mx = maximum if _num(maximum) else None
        if cur is None and mx is None:
            if current is not None or maximum is not None:
                approx[key] = {"current": current, "maximum": maximum}
                provenance[key] = f"{origin}:approx_or_text"
                raw = f"current={current!r}, maximum={maximum!r}"
                values.setdefault(key, {"status": "unknown",
                                        "derivation": "非数值资源原文保留：" + raw[:160]})
                unmapped[f"resources.{key}"] = "non_numeric_resource_value"
            return
        status = "derived" if base_status == "canon_derived" else "known"
        entry = {"current": float(cur) if cur is not None else None,
                 "maximum": float(mx) if mx is not None else None,
                 "status": status}
        if status == "derived":
            entry["derivation"] = "候选推断值（未确认）"
        values[key] = {**values.get(key, {}), **entry}
        provenance[key] = f"{origin}:exact_resource"

    attrs = panel_scope.get("attributes") if structure == "subject_panel" else p.get("attributes")
    if isinstance(attrs, dict):
        for k, v in attrs.items():
            if not isinstance(k, str) or not k.strip():
                continue
            if "括号" in k:
                unmapped[f"attributes.{k}"] = "annotated_alternate_value_not_mapped"
                approx[k] = v
                continue
            put_value(k, v, "panel.attributes" if structure == "subject_panel" else "attributes")
    elif attrs is not None:
        unmapped["attributes"] = "unexpected_structure"
    gained = p.get("attributes_gained")
    if gained is None and isinstance(p.get("panel"), dict):
        gained = panel_scope.get("attributes_gained")
    if gained is not None:
        delta["attributes_gained"] = gained
        unmapped["attributes_gained"] = "attribute_increment_not_full_value"

    if structure == "character_name":
        resources = p.get("resources") if isinstance(p.get("resources"), dict) else {}
        put_resource("hp", resources.get("hp_current"), resources.get("hp_max"), "resources")
        if resources.get("qi") is not None or resources.get("qi_max") is not None:
            put_resource("qi", resources.get("qi"), resources.get("qi_max"), "resources")
        if resources.get("stamina") is not None:
            put_resource("stamina", resources.get("stamina"), None, "resources")
        for key in ("hp_display", "hp_status", "qi_level", "energy_level", "rank",
                    "qi_level_bonus"):
            if key in resources and resources[key] is not None:
                if key == "qi_level_bonus":
                    delta[key] = resources[key]
                    unmapped[f"resources.{key}"] = "bonus_not_full_value"
                elif key not in ("rank",):
                    approx[key] = resources[key]
                    unmapped[f"resources.{key}"] = "descriptor_retained_in_context"
    else:
        panel = p.get("panel") if isinstance(p.get("panel"), dict) else {}
        hp = panel.get("hp")
        if isinstance(hp, dict):
            put_resource("hp", hp.get("current"), hp.get("max"), "panel.hp")
        elif _num(hp):
            put_resource("hp", hp, None, "panel.hp")
        elif isinstance(hp, str):
            pair = _PAIR_RE.match(hp)
            if pair:
                put_resource("hp", int(pair.group(1)), int(pair.group(2)), "panel.hp")
            else:
                put_value("hp", hp, "panel.hp")
        elif hp is not None:
            unmapped["panel.hp"] = "unexpected_structure"
        energy = panel.get("energy")
        if _num(energy):
            put_resource("qi", energy, None, "panel.energy")
        elif isinstance(energy, str):
            match = _NUMERIC_RE.match(energy)
            if match:
                put_resource("qi", int(match.group(1)), None, "panel.energy")
            else:
                put_value("qi", energy, "panel.energy")
        elif energy is not None:
            unmapped["panel.energy"] = "unexpected_structure"
        stamina = panel.get("stamina")
        if _num(stamina):
            put_resource("stamina", stamina, panel.get("stamina_max"), "panel.stamina")
        elif isinstance(stamina, str):
            match = _NUMERIC_RE.match(stamina)
            if match:
                put_resource("stamina", int(match.group(1)), panel.get("stamina_max"), "panel.stamina")
            else:
                put_value("stamina", stamina, "panel.stamina")
        for key in ("hp_approx", "hp_estimate", "energy_approx", "level_energy_approx",
                    "energy_level", "level_energy", "potential", "reputation", "status",
                    "statuses", "note", "notes", "profession_level", "level_before",
                    "level_after_total", "level_after"):
            if key in panel and panel[key] is not None:
                if key in ("level_before", "level_after_total", "level_after"):
                    unmapped[f"panel.{key}"] = "incremental_level_not_total"
                    delta[key] = panel[key]
                else:
                    approx[key] = panel[key]
                    unmapped[f"panel.{key}"] = "descriptor_or_approx_retained_in_context"
        for key in ("energy_bonus", "rank_bonus", "profession_bonus", "profession_bonuses"):
            if key in panel and panel[key] is not None:
                delta[key] = panel[key]
                unmapped[f"panel.{key}"] = "bonus_or_increment_not_full_value"
    return values, provenance, approx, delta, unmapped


def _snapshot_parse(p: dict):
    structure = "character_name" if ("character_name" in p or "chapter" in p) else (
        "subject_panel" if ("subject" in p or "chapter_number" in p or "panel" in p) else "unknown")
    panel = p.get("panel") if isinstance(p.get("panel"), dict) else {}
    name = p.get("character_name") or p.get("subject")
    char_key = p.get("character_id")
    chapter = p.get("chapter") if structure == "character_name" else p.get("chapter_number")
    if not isinstance(chapter, int) or isinstance(chapter, bool):
        chapter = None
    level = p.get("level") if isinstance(p.get("level"), dict) else {}
    total_level = None
    level_provenance = None
    level_unmapped = None
    if structure == "character_name":
        if isinstance(level.get("total_level"), int) and not isinstance(level.get("total_level"), bool):
            total_level = level["total_level"]
            level_provenance = "level.total_level:exact"
        elif isinstance(p.get("total_level"), int) and not isinstance(p.get("total_level"), bool):
            total_level = p["total_level"]
            level_provenance = "total_level:exact"
    else:
        if isinstance(panel.get("total_level"), int) and not isinstance(panel.get("total_level"), bool):
            total_level = panel["total_level"]
            level_provenance = "panel.total_level:exact"
        elif isinstance(panel.get("level"), int) and not isinstance(panel.get("level"), bool):
            total_level = panel["level"]
            level_provenance = "panel.level:exact"
        elif isinstance(panel.get("level"), str) and _NUMERIC_RE.match(panel["level"]):
            total_level = int(_NUMERIC_RE.match(panel["level"]).group(1))
            level_provenance = "panel.level:numeric_text"
        elif panel.get("level") is not None:
            level_unmapped = "panel.level_non_numeric:retained_in_context"
        if panel.get("level_before") is not None or panel.get("level_after_total") is not None:
            if total_level is None:
                level_unmapped = "incremental_level_only_not_total"
    return {
        "structure": structure,
        "panel": panel,
        "level_obj": level,
        "name": name if isinstance(name, str) and name.strip() else None,
        "char_key": char_key if isinstance(char_key, str) and char_key.strip() else None,
        "chapter": chapter,
        "total_level": total_level,
        "level_provenance": level_provenance,
        "level_unmapped": level_unmapped,
    }


def map_character_snapshots(c, stats, character_filter=None, definitions=None):
    if definitions is None:
        definitions, _ = temp_business.load_definitions(c)
    _, _, char_index = _definition_indexes(definitions)
    ev_index = _evidence_asset_index(c)
    now = _now()
    stats.setdefault("snapshots_by_structure", {})
    stats.setdefault("snapshot_values_status", {})
    stats.setdefault("snapshot_completeness", {})
    stats.setdefault("snapshot_character_resolution", {})
    stats.setdefault("snapshot_identity_pending", 0)
    stats.setdefault("snapshot_approx_values_retained", 0)
    stats.setdefault("snapshot_delta_fields_retained", 0)
    stats.setdefault("snapshot_unmapped_fields_retained", 0)
    stats.setdefault("snapshot_removed_rejected", 0)
    stats.setdefault("snapshot_skipped_disposition", 0)
    stats.setdefault("snapshot_skipped_missing_character", 0)
    stats.setdefault("snapshot_skipped_missing_chapter", 0)
    for r in _latest_rows(c, ("character_snapshot",)):
        asset_id = r["asset_id"]
        disposition = (r["disposition"] or "unreviewed").strip().lower()
        revision = r["source_revision"] or 0
        if disposition in _BLOCKED:
            removed = _delete_asset_projection(c, "character_snapshot", asset_id, disposition)
            stats["snapshot_skipped_disposition"] += 1
            if removed:
                stats["snapshot_removed_rejected"] += 1
            continue
        p, cand, orig, classification = _effective_payload(r)
        parsed = _snapshot_parse(p)
        structure = parsed["structure"]
        name = parsed["name"]
        if not name:
            stats["snapshot_skipped_no_character"] += 1
            continue
        if character_filter and name not in character_filter and parsed["char_key"] not in character_filter:
            continue
        if parsed["chapter"] is None:
            stats["snapshot_skipped_no_chapter"] += 1
            continue
        eid, created = _resolve_character_entity(
            c, name, parsed["char_key"], char_index, asset_id, r["package_sha256"],
            r["row_sha256"], allow_create=True, revision=revision,
            classification=classification)
        if not eid:
            stats["snapshot_skipped_no_character"] += 1
            continue
        if created:
            stats["character_entities_created"] += 1
        entity_meta_row = c.execute("SELECT metadata FROM entities WHERE id=?", (eid,)).fetchone()
        try:
            entity_meta = json.loads(entity_meta_row[0] or "{}") if entity_meta_row else {}
        except (TypeError, ValueError):
            entity_meta = {}
        if entity_meta.get("source") == "snapshot_resolution":
            resolution = entity_meta.get("resolution_source") or "snapshot_resolution"
            if resolution in ("pending_ambiguous_definition_name", "snapshot_subject_no_definition",
                              "definition_rejected_or_unsupported"):
                stats["snapshot_identity_pending"] += 1
        elif parsed["char_key"] and entity_meta.get("character_key") == parsed["char_key"]:
            resolution = "stable_character_key"
        else:
            resolution = "definition_entity"
        stats["snapshot_character_resolution"][resolution] = \
            stats["snapshot_character_resolution"].get(resolution, 0) + 1
        stats["snapshots_by_structure"][structure] = stats["snapshots_by_structure"].get(structure, 0) + 1
        sid = "cand_snap_" + asset_id
        chapter = parsed["chapter"]
        panel = parsed["panel"]
        values, provenance, approx, delta, unmapped = _collect_snapshot_values(p, structure, classification)
        stats["snapshot_approx_values_retained"] += len(approx)
        stats["snapshot_delta_fields_retained"] += len(delta)
        stats["snapshot_unmapped_fields_retained"] += len(unmapped)
        level_obj = parsed["level_obj"]
        resources = p.get("resources") if isinstance(p.get("resources"), dict) else {}
        if structure == "character_name":
            experience = p.get("experience") if _num(p.get("experience")) and isinstance(p.get("experience"), int) else None
            free_points = p.get("free_attribute_points") if isinstance(p.get("free_attribute_points"), int) else None
            potential_points = p.get("potential_points") if isinstance(p.get("potential_points"), int) else None
            race = p.get("race") if isinstance(p.get("race"), str) else None
            template = p.get("template") if isinstance(p.get("template"), str) else None
            power_rank = p.get("rank") if isinstance(p.get("rank"), str) else (
                resources.get("rank") if isinstance(resources.get("rank"), str) else None)
            main_profession = p.get("main_profession")
            sub_professions = p.get("sub_professions")
            skills = p.get("skills")
            specialties = p.get("specialties")
            equipment = p.get("equipment")
            identity = p.get("identity")
            faction = p.get("faction")
            snapshot_type = p.get("snapshot_type")
            evidence_text = p.get("evidence") if isinstance(p.get("evidence"), str) else None
            chapter_title = None
            notes = p.get("notes")
            source_type_raw = p.get("source_type")
            confidence = p.get("confidence")
        else:
            experience = panel.get("experience") if isinstance(panel.get("experience"), int) else None
            free_points = panel.get("free_attribute_points") if isinstance(panel.get("free_attribute_points"), int) else None
            potential_points = panel.get("potential_points") if isinstance(panel.get("potential_points"), int) else None
            race = panel.get("race") if isinstance(panel.get("race"), str) else None
            template = panel.get("template") if isinstance(panel.get("template"), str) else None
            power_rank = panel.get("rank") if isinstance(panel.get("rank"), str) else None
            main_profession = panel.get("main_profession") if panel.get("main_profession") is not None else panel.get("profession")
            sub_professions = panel.get("sub_professions") if panel.get("sub_professions") is not None else panel.get("sub_profession")
            skills = panel.get("skills")
            specialties = panel.get("specialties")
            equipment = panel.get("equipment")
            identity = panel.get("identity")
            faction = panel.get("faction") if panel.get("faction") is not None else panel.get("affiliation")
            snapshot_type = p.get("snapshot_type")
            evidence_text = p.get("notes") if isinstance(p.get("notes"), str) else None
            chapter_title = p.get("chapter_title") if isinstance(p.get("chapter_title"), str) else None
            notes = p.get("notes")
            source_type_raw = p.get("source_type")
            confidence = p.get("confidence") or p.get("audit_status")
        if parsed["level_unmapped"]:
            unmapped["level"] = parsed["level_unmapped"]
        # Preserve panel/level fields that have no safe column destination.
        top_known = {
            "snapshot_id", "character_id", "character_name", "chapter", "snapshot_type",
            "completeness", "identity", "faction", "level", "experience", "attributes",
            "resources", "main_profession", "sub_professions", "free_attribute_points",
            "potential_points", "skills", "specialties", "equipment", "source_type",
            "confidence", "evidence", "contains_qi_bonus", "contains_rank_bonus", "notes",
            "rank", "subject", "chapter_number", "chapter_title", "panel", "evidence_ids",
            "audit_status", "batch_id", "source_batch", "migration_source_file", "v2_layer_status",
            "v2_unit", "inherited_source_id", "extracted_at", "inherited_source_file",
            "inherited", "unit", "source_workgroup", "source_shard",
        }
        for key in p:
            if key not in top_known and key not in unmapped:
                unmapped[key] = "field_retained_in_context"
        for key in panel:
            if key not in {
                "level", "total_level", "attributes", "attributes_gained", "hp", "hp_approx",
                "hp_estimate", "energy", "energy_approx", "stamina", "stamina_max", "rank",
                "race", "template", "free_attribute_points", "potential_points", "skills",
                "specialties", "equipment", "main_profession", "profession", "sub_professions",
                "sub_profession", "identity", "faction", "affiliation", "note", "notes",
                "statuses", "status", "abilities", "ability", "specialty", "tier",
                "level_before", "level_after_total", "level_after", "energy_level",
                "level_energy", "level_energy_approx", "energy_bonus", "rank_bonus",
                "profession_bonus", "profession_bonuses", "potential", "reputation",
                "profession_level", "completeness",
            } and f"panel.{key}" not in unmapped:
                unmapped[f"panel.{key}"] = "field_retained_in_context"
        completeness = p.get("completeness")
        if completeness not in ("full", "partial", "unknown"):
            completeness = "unknown"
            unmapped["completeness"] = "missing_or_invalid_defaults_unknown"
        stats["snapshot_completeness"][completeness] = stats["snapshot_completeness"].get(completeness, 0) + 1
        src_refs_raw = _load_json(r["source_refs_json"]) or []
        evidence_ids = p.get("evidence_ids") if isinstance(p.get("evidence_ids"), list) else []
        src_refs = []
        for sref in list(src_refs_raw) + list(evidence_ids):
            if isinstance(sref, str) and sref.strip() and sref.strip() not in src_refs:
                src_refs.append(sref.strip())
        source_id = _ensure_source_reference(c, src_refs[0], ev_index) if src_refs else None
        context = {
            "candidate": True, "origin": "staging_character_snapshot",
            "structure": structure,
            "source_revision": revision, "source_disposition": disposition,
            "source_classification": classification["source_classification"],
            "canon_status": classification["canon_status"],
            "snapshot_type": snapshot_type, "completeness": completeness,
            "identity": identity, "faction": faction,
            "main_profession": main_profession, "sub_professions": sub_professions or [],
            "skills": skills or [], "specialties": specialties or [],
            "equipment": equipment or [],
            "resources_raw": resources if resources else None,
            "panel_raw": panel if structure == "subject_panel" else None,
            "energy_level_raw": (resources.get("energy_level") if resources else None)
            if structure == "character_name" else panel.get("energy_level"),
            "vigor_level_raw": (resources.get("qi_level") if resources else None)
            if structure == "character_name" else panel.get("energy_level"),
            "asset_id": asset_id, "local_id": r["local_id"], "unit": r["unit"],
            "source_type": classification["source_type"],
            "source_type_raw": source_type_raw,
            "confidence": confidence, "evidence": evidence_text,
            "chapter_title": chapter_title, "notes": notes,
            "level_provenance": parsed["level_provenance"],
            "value_provenance": provenance,
            "approximate_values": approx,
            "delta_values": delta,
            "unmapped_fields": unmapped,
            "raw_payload": orig if isinstance(orig, dict) else {},
            "candidate_revision_payload": cand if isinstance(cand, dict) else {},
        }
        attrs_rows = _snapshot_attribute_rows(c, sid, values, source_id, confidence)
        chapter_row = {
            "character_id": eid, "chapter": chapter,
            "name": p.get("snapshot_id") or r["local_id"], "total_level": parsed["total_level"],
            "experience": experience, "race": race, "template": template,
            "power_rank": power_rank, "free_attribute_points": free_points,
            "potential_points": potential_points, "source_id": source_id,
            "evidence": evidence_text,
        }
        existing = c.execute("SELECT * FROM character_snapshots WHERE id=?", (sid,)).fetchone()
        context_json = json.dumps(context, ensure_ascii=False, sort_keys=True)
        if existing is not None:
            old_context_row = c.execute(
                "SELECT state_json FROM character_snapshot_context WHERE snapshot_id=?", (sid,)).fetchone()
            old_context_json = old_context_row[0] if old_context_row else None
            old_attrs = sorted(
                (r2["attribute_id"], r2["value"], r2["current_value"], r2["maximum_value"],
                 r2["status"], r2["derivation"])
                for r2 in c.execute(
                    "SELECT attribute_id,value,current_value,maximum_value,status,derivation "
                    "FROM snapshot_attribute_values WHERE snapshot_id=?", (sid,)).fetchall())
            desired_attrs = sorted(
                (a["attribute_id"], a["value"], a["current_value"], a["maximum_value"],
                 a["status"], a["derivation"]) for a in attrs_rows)
            old_row = (existing["character_id"], existing["chapter"], existing["name"],
                       existing["total_level"], existing["experience"], existing["race"],
                       existing["template"], existing["power_rank"],
                       existing["free_attribute_points"], existing["potential_points"],
                       existing["source_id"], existing["evidence"])
            new_row = (chapter_row["character_id"], chapter_row["chapter"], chapter_row["name"],
                       chapter_row["total_level"], chapter_row["experience"], chapter_row["race"],
                       chapter_row["template"], chapter_row["power_rank"],
                       chapter_row["free_attribute_points"], chapter_row["potential_points"],
                       chapter_row["source_id"], chapter_row["evidence"])
            if old_row == new_row and old_context_json == context_json and old_attrs == desired_attrs:
                stats["snapshot_idempotent_skip"] += 1
                _lineage(c, "snapshot", sid, asset_id, r["package_sha256"], r["row_sha256"],
                         _load_json(r["locator_json"]), revision)
                continue
            c.execute(
                "UPDATE character_snapshots SET character_id=?,chapter=?,name=?,total_level=?,"
                "experience=?,race=?,template=?,power_rank=?,free_attribute_points=?,"
                "potential_points=?,source_id=?,evidence=? WHERE id=?",
                (*new_row, sid))
            c.execute("DELETE FROM snapshot_attribute_values WHERE snapshot_id=?", (sid,))
            c.execute("DELETE FROM snapshot_field_sources WHERE snapshot_id=?", (sid,))
            c.execute("DELETE FROM narrative_snapshot_context WHERE snapshot_id=?", (sid,))
            stats["snapshots_updated"] = stats.get("snapshots_updated", 0) + 1
        else:
            c.execute(
                "INSERT INTO character_snapshots(id,character_id,chapter,name,total_level,experience,race,"
                "template,power_rank,free_attribute_points,potential_points,source_id,evidence,created_at)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (sid, chapter_row["character_id"],
                 chapter_row["chapter"], chapter_row["name"], chapter_row["total_level"],
                 chapter_row["experience"], chapter_row["race"], chapter_row["template"],
                 chapter_row["power_rank"], chapter_row["free_attribute_points"],
                 chapter_row["potential_points"], chapter_row["source_id"],
                 chapter_row["evidence"], now))
            stats["snapshots_written"] += 1
        for a in attrs_rows:
            c.execute(
                "INSERT OR IGNORE INTO snapshot_attribute_values(snapshot_id,attribute_id,value,"
                "current_value,maximum_value,status,source_id,evidence_level,derivation)"
                " VALUES (?,?,?,?,?,?,?,?,?)",
                (sid, a["attribute_id"], a["value"], a["current_value"], a["maximum_value"],
                 a["status"], a["source_id"], a["evidence_level"], a["derivation"]))
            stats["snapshot_attributes_written"] += 1
            stats["snapshot_values_status"][a["status"]] = stats["snapshot_values_status"].get(a["status"], 0) + 1
        c.execute(
            "INSERT OR REPLACE INTO character_snapshot_context(snapshot_id,growth_revision,state_json) "
            "VALUES (?,?,?)", (sid, 0, context_json))
        c.execute(
            "INSERT OR REPLACE INTO narrative_snapshot_context(snapshot_id,document_id,chapter,"
            "completeness,snapshot_origin) VALUES (?,?,?,?,?)",
            (sid, None, None, completeness, _snapshot_origin_for_source(classification)))
        for sref in src_refs:
            _ensure_source_reference(c, sref, ev_index)
            c.execute(
                "INSERT OR IGNORE INTO snapshot_field_sources(snapshot_id,field_path,source_id,evidence_role)"
                " VALUES (?,?,?,?)", (sid, "snapshot", sref, _EVIDENCE_ROLE))
        _lineage(c, "snapshot", sid, asset_id, r["package_sha256"], r["row_sha256"],
                 _load_json(r["locator_json"]), revision)


def _snapshot_attribute_rows(c, sid, values: dict, source_id, evidence_level):
    rows = []
    for key, entry in sorted(values.items()):
        is_resource = any(k in entry for k in ("current", "maximum"))
        aid = _ensure_attribute(c, key, key, is_resource)
        if is_resource:
            status = entry.get("status")
            if status in ("known", "derived") and entry.get("current") is None and entry.get("maximum") is None:
                continue
            rows.append({
                "attribute_id": aid, "value": None,
                "current_value": entry.get("current"), "maximum_value": entry.get("maximum"),
                "status": status or "known", "source_id": source_id,
                "evidence_level": evidence_level if isinstance(evidence_level, str) else None,
                "derivation": entry.get("derivation"),
            })
        else:
            status = entry.get("status")
            if status is None:
                status = "not_provided"
            value = entry.get("value") if status in ("known", "explicit_zero", "derived") else None
            if status in ("known", "explicit_zero", "derived") and value is None:
                continue
            rows.append({
                "attribute_id": aid, "value": value,
                "current_value": None, "maximum_value": None,
                "status": status, "source_id": source_id,
                "evidence_level": evidence_level if isinstance(evidence_level, str) else None,
                "derivation": entry.get("derivation"),
            })
    return rows


def map_growth_events(c, stats, character_filter=None, definitions=None):
    if definitions is None:
        definitions, _ = temp_business.load_definitions(c)
    _, _, char_index = _definition_indexes(definitions)
    ev_index = _evidence_asset_index(c)
    stats.setdefault("growth_events_updated", 0)
    stats.setdefault("growth_events_rejected", 0)
    for r in _latest_rows(c, ("growth_event",)):
        asset_id = r["asset_id"]
        disposition = (r["disposition"] or "unreviewed").strip().lower()
        revision = r["source_revision"] or 0
        if disposition in _BLOCKED:
            removed = _delete_asset_projection(c, "growth_event", asset_id, disposition)
            stats["growth_events_rejected"] += 1
            continue
        p, cand, orig, classification = _effective_payload(r)
        char_key = p.get("character_id")
        name = p.get("subject") or p.get("character_name")
        if char_key and not name:
            name = {"char_hanxiao": "韩萧"}.get(char_key)
        if not name:
            stats["growth_skipped_no_character"] += 1
            continue
        if character_filter and name not in character_filter and char_key not in character_filter:
            continue
        eid, created = _resolve_character_entity(
            c, name, char_key, char_index, asset_id, r["package_sha256"], r["row_sha256"],
            allow_create=False, revision=revision, classification=classification)
        if not eid:
            stats["growth_skipped_no_character"] += 1
            continue
        if created:
            stats["character_entities_created"] += 1
        chapter = p.get("chapter") if isinstance(p.get("chapter"), int) and not isinstance(p.get("chapter"), bool) else None
        if chapter is None and isinstance(p.get("chapter_number"), int) and not isinstance(p.get("chapter_number"), bool):
            chapter = p.get("chapter_number")
        if chapter is None:
            chs = _load_json(r["chapters_json"])
            chapter = chs[0] if isinstance(chs, list) and chs and isinstance(chs[0], int) else None
        event_kind = (str(p.get("event_category") or "other") + ":" + str(p.get("event_type") or "unknown"))[:120]
        desc = p.get("description") or p.get("event_type") or r["local_id"]
        changes = p.get("changes")
        if changes:
            desc = desc + " | 变化: " + json.dumps(changes, ensure_ascii=False)
        src_refs = list(_load_json(r["source_refs_json"]) or [])
        for extra in p.get("evidence_ids") or []:
            if extra not in src_refs:
                src_refs.append(extra)
        _upsert_candidate_event(
            c, "cand_ev_" + asset_id, eid, chapter, event_kind, desc, src_refs, ev_index,
            asset_id, r["package_sha256"], r["row_sha256"], _load_json(r["locator_json"]),
            assertion_kind=_assertion_kind_for_source(classification),
            review_status=_review_status_for_disposition(disposition), revision=revision,
            stats=stats, written_key="growth_events_written",
            updated_key="growth_events_updated", idempotent_key="growth_idempotent_skip")


def _dedupe(values):
    out = []
    for v in values:
        if isinstance(v, str) and v.strip() and v.strip() not in out:
            out.append(v.strip())
    return out


def map_acquisitions(c, stats, character_filter=None, definitions=None):
    if definitions is None:
        definitions, _ = temp_business.load_definitions(c)
    by_name, by_id, char_index = _definition_indexes(definitions)
    ev_index = _evidence_asset_index(c)
    now = _now()
    stats.setdefault("acq_unresolved_reasons", {})
    stats.setdefault("acq_updated", 0)
    stats.setdefault("acq_removed_stale", 0)
    for r in _latest_rows(c, ("acquisition_candidate",)):
        asset_id = r["asset_id"]
        disposition = (r["disposition"] or "unreviewed").strip().lower()
        revision = r["source_revision"] or 0
        if disposition in _BLOCKED:
            _delete_asset_projection(c, "acquisition_candidate", asset_id, disposition)
            continue
        p, cand, orig, classification = _effective_payload(r)
        name = p.get("subject")
        if not name:
            stats["acq_skipped_no_subject"] += 1
            continue
        if character_filter and name not in character_filter:
            continue
        eid, created = _resolve_character_entity(
            c, name, p.get("character_id"), char_index, asset_id, r["package_sha256"],
            r["row_sha256"], allow_create=False, revision=revision, classification=classification)
        if not eid:
            stats["acq_skipped_no_subject"] += 1
            continue
        if created:
            stats["character_entities_created"] += 1
        chapter = p.get("chapter_number") if isinstance(p.get("chapter_number"), int) and not isinstance(p.get("chapter_number"), bool) else p.get("chapter")
        if not isinstance(chapter, int):
            chs = _load_json(r["chapters_json"])
            chapter = chs[0] if isinstance(chs, list) and chs and isinstance(chs[0], int) else None
        target = p.get("target") or p.get("acquired_definition_name") or p.get("target_raw") or ""
        event_type = p.get("event_type") or p.get("acquisition_method") or "acquisition"
        src_refs = _dedupe(list(_load_json(r["source_refs_json"]) or []) + list(p.get("evidence_ids") or []))
        eid_ev = "cand_ev_" + asset_id
        _upsert_candidate_event(
            c, eid_ev, eid, chapter, "acquisition:" + str(event_type),
            f"{name} {event_type}: {target}", src_refs, ev_index,
            asset_id, r["package_sha256"], r["row_sha256"], _load_json(r["locator_json"]),
            assertion_kind=_assertion_kind_for_source(classification),
            review_status=_review_status_for_disposition(disposition), revision=revision,
            stats=stats, written_key="acq_candidate_events_written",
            updated_key="acq_events_updated", idempotent_key="acq_event_idempotent_skip")
        explicit_ids = [p.get(k) for k in ("acquired_definition_id", "definition_id",
                                           "target_definition_id", "target_asset_id")
                        if isinstance(p.get(k), str)]
        preferred = None
        et = str(event_type).lower()
        if any(k in et for k in ("skill", "ability", "learn")):
            preferred = "ability"
        elif any(k in et for k in ("equipment", "item", "loot", "gain")):
            preferred = "item"
        entry, reason = _resolve_definition(c, target, preferred, explicit_ids, by_name, by_id)
        aid = "cand_acq_" + asset_id
        if entry is not None and _ensure_definition_entity(c, entry, now):
            existing = c.execute("SELECT * FROM acquisition_events WHERE id=?", (aid,)).fetchone()
            method = _map_method(event_type)
            if existing is not None:
                desired = (eid_ev, eid, entry["entity_id"], method, target)
                current = (existing["event_id"], existing["character_id"], existing["definition_id"],
                           existing["method"], existing["method_detail"])
                old_sources = sorted(r2[0] for r2 in c.execute(
                    "SELECT source_id FROM acquisition_sources WHERE acquisition_id=?", (aid,)).fetchall())
                if current == desired and old_sources == sorted(src_refs):
                    _lineage(c, "acquisition", aid, asset_id, r["package_sha256"], r["row_sha256"],
                             _load_json(r["locator_json"]), revision)
                    stats["acq_idempotent_skip"] = stats.get("acq_idempotent_skip", 0) + 1
                    continue
                c.execute(
                    "UPDATE acquisition_events SET event_id=?, character_id=?, definition_id=?, "
                    "method=?, method_detail=? WHERE id=?", (*desired, aid))
                c.execute("DELETE FROM acquisition_sources WHERE acquisition_id=?", (aid,))
                stats["acq_updated"] += 1
            else:
                c.execute(
                    "INSERT INTO acquisition_events(id,event_id,character_id,definition_id,"
                    "possession_id,method,method_detail) VALUES (?,?,?,?,?,?,?)",
                    (aid, eid_ev, eid, entry["entity_id"], None, method, target))
                stats["acq_structured_resolved"] += 1
            for sref in src_refs:
                _ensure_source_reference(c, sref, ev_index)
                c.execute(
                    "INSERT OR IGNORE INTO acquisition_sources(acquisition_id,source_id,evidence_role)"
                    " VALUES (?,?,?)", (aid, sref, _EVIDENCE_ROLE))
            _lineage(c, "acquisition", aid, asset_id, r["package_sha256"], r["row_sha256"],
                     _load_json(r["locator_json"]), revision)
        else:
            reason = reason or "unresolved"
            stats["acq_unresolved_freetext"] += 1
            stats["acq_unresolved_reasons"][reason] = stats["acq_unresolved_reasons"].get(reason, 0) + 1
            existing = c.execute("SELECT 1 FROM acquisition_events WHERE id=?", (aid,)).fetchone()
            if existing:
                c.execute("DELETE FROM acquisition_sources WHERE acquisition_id=?", (aid,))
                c.execute("DELETE FROM acquisition_events WHERE id=?", (aid,))
                c.execute("DELETE FROM import_lineage WHERE target_kind='acquisition' AND target_id=?", (aid,))
                stats["acq_removed_stale"] += 1


def map_instances(c, stats, character_filter=None, definitions=None):
    if definitions is None:
        definitions, _ = temp_business.load_definitions(c)
    by_name, by_id, char_index = _definition_indexes(definitions)
    ev_index = _evidence_asset_index(c)
    now = _now()
    stats.setdefault("instance_unresolved_reasons", {})
    stats.setdefault("instance_possessions_updated", 0)
    stats.setdefault("instance_removed_stale", 0)
    for r in _latest_rows(c, ("ability_instance_candidate", "item_instance_candidate")):
        asset_id = r["asset_id"]
        disposition = (r["disposition"] or "unreviewed").strip().lower()
        revision = r["source_revision"] or 0
        if disposition in _BLOCKED:
            _delete_asset_projection(c, r["kind"], asset_id, disposition)
            continue
        p, cand, orig, classification = _effective_payload(r)
        name = p.get("holder") or p.get("owner") or p.get("subject")
        if not name:
            stats["instance_skipped_no_holder"] += 1
            continue
        if character_filter and name not in character_filter:
            continue
        eid, created = _resolve_character_entity(
            c, name, p.get("character_id"), char_index, asset_id, r["package_sha256"],
            r["row_sha256"], allow_create=False, revision=revision, classification=classification)
        if not eid:
            stats["instance_skipped_no_holder"] += 1
            continue
        if created:
            stats["character_entities_created"] += 1
        is_ability = r["kind"] == "ability_instance_candidate"
        def_name = p.get("ability_name") if is_ability else (
            p.get("item_name") or p.get("definition_name"))
        if not def_name:
            def_name = p.get("definition_name") or p.get("ability_name") or p.get("item_name")
        state = p.get("state") or p.get("instance_status") or ""
        src_refs = _dedupe(list(_load_json(r["source_refs_json"]) or []) + list(p.get("evidence_ids") or []))
        label = def_name or p.get("instance_id") or r["local_id"]
        chapter = p.get("chapter_number") if isinstance(p.get("chapter_number"), int) and not isinstance(p.get("chapter_number"), bool) else p.get("chapter")
        if not isinstance(chapter, int):
            chs = _load_json(r["chapters_json"])
            chapter = chs[0] if isinstance(chs, list) and chs and isinstance(chs[0], int) else None
        eid_ev = "cand_ev_" + asset_id
        _upsert_candidate_event(
            c, eid_ev, eid, chapter, "instance:" + ("ability" if is_ability else "item"),
            f"{name} 拥有记录: {label} · {state}", src_refs, ev_index,
            asset_id, r["package_sha256"], r["row_sha256"], _load_json(r["locator_json"]),
            assertion_kind=_assertion_kind_for_source(classification),
            review_status=_review_status_for_disposition(disposition), revision=revision,
            stats=stats, written_key="instance_candidate_events_written",
            updated_key="instance_events_updated", idempotent_key="instance_event_idempotent_skip")
        explicit_ids = [p.get(k) for k in ("definition_id", "definition_asset_id", "ability_id",
                                           "item_id", "entity_id")
                        if isinstance(p.get(k), str)]
        preferred = "ability" if is_ability else "equipment"
        entry, reason = _resolve_definition(c, def_name, preferred, explicit_ids, by_name, by_id)
        pid = "cand_pos_" + asset_id
        if entry is not None and _ensure_definition_entity(c, entry, now):
            existing = c.execute("SELECT * FROM narrative_possessions WHERE id=?", (pid,)).fetchone()
            pos_kind = "ability" if is_ability else "item"
            if existing is not None:
                desired = (eid, entry["entity_id"], pos_kind)
                current = (existing["character_id"], existing["definition_id"], existing["possession_kind"])
                if current == desired:
                    _lineage(c, "possession", pid, asset_id, r["package_sha256"], r["row_sha256"],
                             _load_json(r["locator_json"]), revision)
                    stats["instance_idempotent_skip"] = stats.get("instance_idempotent_skip", 0) + 1
                    continue
                c.execute(
                    "UPDATE narrative_possessions SET character_id=?, definition_id=?, "
                    "possession_kind=?, identity_status=? WHERE id=?",
                    (eid, entry["entity_id"], pos_kind, IDENTITY_STATUS, pid))
                stats["instance_possessions_updated"] += 1
            else:
                c.execute(
                    "INSERT INTO narrative_possessions(id,character_id,definition_id,definition_version,"
                    "possession_kind,identity_status,created_at) VALUES (?,?,?,?,?,?,?)",
                    (pid, eid, entry["entity_id"], None, pos_kind, IDENTITY_STATUS, now))
                stats["instance_possessions_resolved"] += 1
            _lineage(c, "possession", pid, asset_id, r["package_sha256"], r["row_sha256"],
                     _load_json(r["locator_json"]), revision)
        else:
            reason = reason or "unresolved"
            stats["instance_unresolved_freetext"] += 1
            stats["instance_unresolved_reasons"][reason] = stats["instance_unresolved_reasons"].get(reason, 0) + 1
            existing = c.execute("SELECT 1 FROM narrative_possessions WHERE id=?", (pid,)).fetchone()
            if existing:
                c.execute("DELETE FROM narrative_possessions WHERE id=?", (pid,))
                c.execute("DELETE FROM import_lineage WHERE target_kind='possession' AND target_id=?", (pid,))
                stats["instance_removed_stale"] += 1


def _projection_status_summary(c) -> dict:
    parts: dict[str, int] = {}
    for kind in ("snapshot", "event", "acquisition", "possession"):
        parts[kind + "_rows"] = c.execute(
            "SELECT count(*) FROM import_lineage WHERE target_kind=?", (kind,)).fetchone()[0]
    return parts


def run_mapping(c: sqlite3.Connection, character_filter=None) -> dict:
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA foreign_keys=ON")
    _ensure_continuity(c)
    _ensure_document(c)
    # Delegated to the Task A owned stable contract (no temporary repair logic).
    baseline_stats = temp_business.normalize_candidate_baselines(c)
    definitions, _ = temp_business.load_definitions(c)
    stats = {
        "transform_version": TRANSFORM_VERSION,
        "snapshots_written": 0, "snapshots_updated": 0, "snapshot_attributes_written": 0,
        "snapshot_idempotent_skip": 0, "snapshot_skipped_no_character": 0,
        "snapshot_skipped_no_chapter": 0, "snapshot_skipped_disposition": 0,
        "snapshot_removed_rejected": 0,
        "snapshots_by_structure": {}, "snapshot_values_status": {},
        "growth_events_written": 0, "growth_events_updated": 0, "growth_events_rejected": 0,
        "growth_idempotent_skip": 0, "growth_skipped_no_character": 0,
        "acq_candidate_events_written": 0, "acq_events_updated": 0,
        "acq_event_idempotent_skip": 0, "acq_structured_resolved": 0,
        "acq_unresolved_freetext": 0, "acq_unresolved_reasons": {},
        "acq_updated": 0, "acq_removed_stale": 0, "acq_skipped_no_subject": 0,
        "instance_candidate_events_written": 0, "instance_events_updated": 0,
        "instance_event_idempotent_skip": 0, "instance_possessions_resolved": 0,
        "instance_possessions_updated": 0, "instance_unresolved_freetext": 0,
        "instance_unresolved_reasons": {}, "instance_removed_stale": 0,
        "instance_skipped_no_holder": 0,
        "character_entities_created": 0,
        "baseline_normalization": baseline_stats,
    }
    if character_filter:
        for key in list(stats):
            if key in ("character_entities_created", "character_entities_updated"):
                pass
    map_character_snapshots(c, stats, character_filter, definitions)
    map_growth_events(c, stats, character_filter, definitions)
    map_acquisitions(c, stats, character_filter, definitions)
    map_instances(c, stats, character_filter, definitions)
    stats["db_counts"] = {
        "character_entities_candidate": c.execute("SELECT count(*) FROM entities WHERE canon_status='proposed' AND entity_type='character'").fetchone()[0],
        "definition_entity_stubs": c.execute("SELECT count(*) FROM entities WHERE metadata LIKE '%task_b_reference_stub%'").fetchone()[0],
        "character_snapshots": c.execute("SELECT count(*) FROM character_snapshots").fetchone()[0],
        "snapshot_attribute_values": c.execute("SELECT count(*) FROM snapshot_attribute_values").fetchone()[0],
        "narrative_events_candidate": c.execute("SELECT count(*) FROM narrative_events WHERE review_status='unreviewed'").fetchone()[0],
        "narrative_events_rejected": c.execute("SELECT count(*) FROM narrative_events WHERE review_status IN ('rejected','superseded')").fetchone()[0],
        "acquisition_events": c.execute("SELECT count(*) FROM acquisition_events").fetchone()[0],
        "narrative_possessions_candidate": c.execute("SELECT count(*) FROM narrative_possessions WHERE identity_status='candidate'").fetchone()[0],
        "source_references": c.execute("SELECT count(*) FROM source_references").fetchone()[0],
        "import_lineage": c.execute("SELECT count(*) FROM import_lineage").fetchone()[0],
        "entity_aliases_total": c.execute("SELECT count(*) FROM entity_aliases").fetchone()[0],
        "entity_aliases_distinct": c.execute("SELECT count(*) FROM (SELECT DISTINCT entity_id,alias FROM entity_aliases)").fetchone()[0],
        "fk_violations": c.execute("PRAGMA foreign_key_check").fetchall().__len__(),
    }
    stats["projection_status"] = _projection_status_summary(c)
    return stats
