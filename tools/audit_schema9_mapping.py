"""Check deterministic Schema 9 staging-kind mappings without importing data."""
import argparse, json
from collections import Counter
from pathlib import Path
try:
    from audit_canon_assets_quality import _iter_rows
except ModuleNotFoundError:
    from tools.audit_canon_assets_quality import _iter_rows

MAP = {
    "entity_candidate": "entities/entity_context",
    "character_snapshot": "character_profiles/character_snapshots",
    "growth_event": "growth_events",
    "profession_candidate": "profession_definitions/profession_growth_events",
    "ability_candidate": "ability_definitions",
    "ability_instance_candidate": "character_ability_instances",
    "acquisition_candidate": "acquisition_events",
    "item_candidate": "item_definitions",
    "item_instance_candidate": "character_item_instances",
    "mechanism_observation": "observations",
    "fact_observation": "observations",
    "source_evidence": "source_documents/document_chapters/source_references",
    "review_issue": "staging_issues",
    "conflict": "staging_issues",
}


def audit(path):
    counts = Counter()
    unresolved = Counter()
    unresolved_examples = {}
    findings = []
    rows = []
    for file, line, row in _iter_rows(path):
        rows.append((file, line, row))
        kind = row.get("kind")
        counts[kind] += 1
        if kind not in MAP:
            findings.append({"code": "mapping_not_defined", "status": "pending_review", "kind": kind, "file": file, "line": line})
            continue
        payload = row.get("payload")
        if not isinstance(payload, dict):
            findings.append({"code": "payload_missing", "status": "failed", "kind": kind, "file": file, "line": line})
        refs = row.get("source_refs")
        if kind in {"fact_observation", "growth_event", "ability_candidate", "item_candidate", "character_snapshot"} and not refs:
            unresolved[kind] += 1
            unresolved_examples.setdefault(kind, {"record_id": row.get("local_id"), "file": file, "line": line})
    for kind, count in unresolved.items():
        findings.append({"code": "source_reference_unresolved", "status": "pending_review", "kind": kind, "count": count, **unresolved_examples[kind]})
    local_counts = Counter((row.get("kind"), row.get("local_id")) for _, _, row in rows)
    class_counts = Counter()
    class_examples = {}
    for file, line, row in rows:
        kind = row.get("kind")
        payload = row.get("payload")
        if kind not in MAP or not isinstance(payload, dict):
            category = "current_unable_to_process"
        elif local_counts[(kind, row.get("local_id"))] > 1 or kind in {"conflict", "review_issue"}:
            category = "data_conflict"
        elif kind in {"entity_candidate", "profession_candidate", "ability_candidate", "item_candidate", "ability_instance_candidate", "item_instance_candidate", "acquisition_candidate"} or not row.get("source_refs"):
            category = "needs_manual_review"
        elif kind in {"fact_observation", "source_evidence", "growth_event", "character_snapshot", "mechanism_observation"}:
            category = "direct_mapping"
        else:
            category = "missing_mapping_basis"
        class_counts[category] += 1
        class_examples.setdefault(category, {"kind": kind, "local_id": row.get("local_id"), "file": file, "line": line})
    pending = [{"area": "profession and growth relationship semantics", "status": "pending_review"},
               {"area": "ability/item candidate resolution and instance creation", "status": "pending_review"},
               {"area": "canon versus inferred observation assertion mapping", "status": "pending_review"}]
    return {"input": str(path.resolve()), "read_only": True, "kind_counts": dict(counts),
            "mapping": MAP, "findings": findings, "design_decisions": pending,
            "classification_counts": dict(class_counts), "classification_examples": class_examples,
            "summary": {"records": sum(counts.values()), "finding_count": len(findings), "pending_decisions": len(pending)}}


def main():
    p = argparse.ArgumentParser(); p.add_argument("input", type=Path); args = p.parse_args()
    report = audit(args.input); print(json.dumps(report, ensure_ascii=False, indent=2))
    return 3 if any(x["status"] == "failed" for x in report["findings"]) else 2 if report["findings"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
