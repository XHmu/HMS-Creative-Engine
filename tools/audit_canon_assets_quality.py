"""Read-only aggregate audit for HMS-CANON-ASSETS-001 JSONL assets.

The audit deliberately reports provenance and structural uncertainty.  It does
not attempt to decide whether a statement is true in the source book.
"""
from __future__ import annotations

import argparse
import hashlib
import re
import json
import math
import zipfile
from collections import Counter, defaultdict
from pathlib import Path
from typing import Iterator

EXPECTED_KINDS = {
    "raw_record", "fact_observation", "source_evidence", "entity_candidate",
    "growth_event", "ability_candidate", "item_candidate", "character_snapshot",
    "profession_candidate", "acquisition_candidate", "ability_instance_candidate",
    "item_instance_candidate", "mechanism_observation", "review_issue", "conflict",
    "processing_queue", "legacy_ability_evidence", "legacy_item_evidence",
    "legacy_item_projection", "legacy_skill_projection",
}
SOURCE_TYPES = {"CANON_EXPLICIT", "CANON_INFERRED", "SIMULATION_ASSUMPTION", "UNKNOWN"}
REQUIRED = {"asset_id", "unit", "kind", "local_id", "locator", "payload"}


def _reject_constant(value: str) -> None:
    raise ValueError(f"non-finite number {value}")


def _loads(text: str):
    return json.loads(text, parse_constant=_reject_constant)


def _iter_rows(path: Path) -> Iterator[tuple[str, int, dict]]:
    if path.is_dir():
        root = path / "data"
        for file in sorted(root.glob("*.jsonl")):
            with file.open(encoding="utf-8") as stream:
                for line_no, line in enumerate(stream, 1):
                    if line.strip():
                        yield file.name, line_no, _loads(line)
        return
    with zipfile.ZipFile(path) as archive:
        members = sorted(n for n in archive.namelist() if "/data/" in n and n.endswith(".jsonl"))
        for member in members:
            with archive.open(member) as raw:
                for line_no, line in enumerate(raw, 1):
                    if line.strip():
                        yield member.rsplit("/", 1)[-1], line_no, _loads(line.decode("utf-8"))


def _walk(value, field_path=""):
    if isinstance(value, dict):
        for key, child in value.items():
            yield from _walk(child, f"{field_path}.{key}" if field_path else key)
    elif isinstance(value, list):
        for index, child in enumerate(value):
            yield from _walk(child, f"{field_path}[{index}]")
    elif isinstance(value, (int, float)) and not isinstance(value, bool):
        yield field_path, value


def audit(path: Path) -> dict:
    findings = []
    kind_counts = Counter()
    chapter_counts = Counter()
    ids = Counter()
    local_ids = defaultdict(list)
    source_ids = set()
    references = []
    payload_hashes = defaultdict(list)
    invalid_json = 0
    number_issues = 0
    record_count = 0
    provenance_missing = Counter()

    def finding(code, status, file, line, **extra):
        item = {"code": code, "status": status, "file": file, "line": line}
        item.update(extra)
        findings.append(item)

    for file, line, row in _iter_rows(path):
        record_count += 1
        if not isinstance(row, dict):
            finding("record_not_object", "failed", file, line)
            continue
        missing = sorted(REQUIRED - row.keys())
        if missing:
            finding("required_field_missing", "failed", file, line, fields=missing)
        kind = row.get("kind")
        kind_counts[kind or "<missing>"] += 1
        if kind not in EXPECTED_KINDS:
            finding("unknown_kind", "needs_review", file, line, kind=kind)
        asset_id = row.get("asset_id")
        if not isinstance(asset_id, str) or not asset_id:
            finding("asset_id_invalid", "failed", file, line)
        else:
            ids[asset_id] += 1
            if not re.fullmatch(r"a_[0-9a-f]{32}", asset_id):
                finding("asset_id_not_stable", "needs_review", file, line, asset_id=asset_id)
        local_id = row.get("local_id")
        if isinstance(local_id, str) and local_id:
            local_ids[(kind, local_id)].append((file, line))
        else:
            finding("local_id_missing", "failed", file, line)
        chapters = row.get("chapters")
        if not isinstance(chapters, list):
            finding("chapters_not_array", "failed", file, line)
        else:
            for chapter in chapters:
                if not isinstance(chapter, int) or isinstance(chapter, bool) or not 1 <= chapter <= 1463:
                    finding("chapter_invalid", "failed", file, line, chapter=chapter)
                else:
                    chapter_counts[chapter] += 1
        locator = row.get("locator")
        if not isinstance(locator, dict) or not locator.get("member") or not isinstance(locator.get("line"), int):
            finding("locator_missing", "missing", file, line)
        payload = row.get("payload")
        if not isinstance(payload, dict):
            finding("payload_not_object", "failed", file, line)
            continue
        payload_hash = hashlib.sha256(json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        payload_hashes[(kind, payload_hash)].append((file, line, local_id))
        ptype = payload.get("source_type") or payload.get("claim_type") or payload.get("provenance_type")
        if ptype is None and kind in {"fact_observation", "source_evidence", "raw_record"}:
            provenance_missing[kind] += 1
        elif ptype is not None and ptype not in SOURCE_TYPES:
            finding("provenance_value_unknown", "needs_review", file, line, value=ptype)
        if "value" in payload and payload["value"] in (None, "", "unknown", "未知", "N/A"):
            finding("unknown_value", "unknown", file, line, field_path="payload.value")
        if payload.get("value") == 0 and payload.get("value_status") not in {"explicit_zero", "known"}:
            finding("zero_may_mean_unknown", "needs_review", file, line, field_path="payload.value")
        for field_path, number in _walk(payload):
            if isinstance(number, float) and (not math.isfinite(number) or math.isnan(number)):
                number_issues += 1
                finding("non_finite_number", "failed", file, line, field_path=field_path)
            elif abs(number) > 9007199254740991:
                number_issues += 1
                finding("unsafe_integer_precision", "needs_review", file, line, field_path=field_path)
        for ref in row.get("source_refs") or []:
            if isinstance(ref, str):
                references.append((ref, file, line))
        if kind == "source_evidence":
            source_ids.add(row.get("local_id"))

    for key, count in ids.items():
        if count > 1:
            finding("asset_id_duplicate", "failed", "", 0, asset_id=key, count=count)
    for (kind, local_id), locations in local_ids.items():
        if len(locations) > 1:
            finding("local_id_duplicate", "needs_review", locations[0][0], locations[0][1], kind=kind, local_id=local_id, count=len(locations))
    for (kind, digest), locations in payload_hashes.items():
        if len(locations) > 1:
            finding("duplicate_payload", "needs_review", locations[0][0], locations[0][1], kind=kind, count=len(locations))
    known_local_ids = {local_id for (_kind, local_id) in local_ids}
    for kind, count in provenance_missing.items():
        finding("provenance_missing", "unknown", "", 0, kind=kind, count=count,
                field_path="payload.source_type")
    for ref, file, line in references:
        if ref not in known_local_ids and ref not in ids:
            finding("reference_target_missing", "missing", file, line, source_id=ref)
    summary = {"record_count": record_count, "kind_counts": dict(kind_counts), "chapter_count": len(chapter_counts),
               "chapters_with_records": sorted(chapter_counts), "unique_asset_ids": len(ids),
               "duplicate_asset_ids": sum(v > 1 for v in ids.values()), "number_issues": number_issues,
               "finding_count": len(findings)}
    return {"input": str(path.resolve()), "read_only": True, "summary": summary, "findings": findings}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("input", type=Path)
    args = parser.parse_args()
    if not args.input.exists():
        parser.error("asset directory or ZIP not found")
    try:
        report = audit(args.input)
    except (OSError, zipfile.BadZipFile, ValueError, UnicodeError) as exc:
        print(json.dumps({"input": str(args.input), "read_only": True, "summary": {},
                          "findings": [{"code": "asset_parse_failed", "status": "failed", "error": str(exc)}]}, ensure_ascii=False, indent=2))
        return 3
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 2 if report["findings"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
