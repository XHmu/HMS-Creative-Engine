"""Run applicable read-only quality audits and emit one JSON summary."""
import argparse
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATABASE_AUDITS = (
    "audit_ability_equipment_mapping.py", "audit_character_growth.py",
    "audit_growth_replay.py", "audit_provenance_completeness.py",
)
IMPORT_AUDIT = "audit_import_review_contract.py"
CANON_AUDIT = "audit_canon_assets_quality.py"


def run(name, target, is_database):
    args = ["--database" if is_database else "--json", str(target)] if name == DATABASE_AUDITS[0] else [str(target)]
    proc = subprocess.run([sys.executable, "-B", "-X", "utf8", str(ROOT/"tools"/name), *args],
                          capture_output=True, encoding="utf-8")
    try:
        data = json.loads(proc.stdout)
    except json.JSONDecodeError:
        return {"tool":name, "status":"failed", "exit_code":proc.returncode,
                "error":proc.stderr.strip() or "invalid JSON output"}
    findings = data.get("findings", [])
    integrity = data.get("integrity_check")
    violations = data.get("foreign_key_violations")
    failed = proc.returncode >= 3 or any(f.get("status") in ("failed","blocker") for f in findings)
    failed = failed or integrity not in (None, "ok") or bool(violations)
    return {
        "tool":name, "status":"failed" if failed else "needs_review" if findings or proc.returncode == 2 else "passed",
        "exit_code":proc.returncode, "finding_count":len(findings), "findings":findings,
        "unknown_count":sum(f.get("status") == "unknown" for f in findings),
        "pending_review_count":sum(f.get("status") in ("pending_review","needs_review") for f in findings),
        "integrity_check":integrity, "foreign_key_violations":violations,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("input", type=Path)
    target = parser.parse_args().input.resolve()
    workspace = (ROOT.parent/"data").resolve()
    if target == workspace or workspace in target.parents:
        parser.exit(1, "refusing formal public data path\n")
    if not target.exists():
        parser.exit(1, "temporary input not found\n")
    suffix = target.suffix.lower()
    is_database = target.is_file() and suffix in (".db", ".sqlite", ".sqlite3")
    if not (is_database or target.is_dir() or target.is_file() and suffix == ".json"):
        parser.exit(1, "input must be a temporary SQLite database, JSON or review directory\n")
    is_canon_assets = target.is_dir() and (target.name == "HMS-CANON-ASSETS-001" or (target / "data").is_dir())
    applicable = set(DATABASE_AUDITS) if is_database else ({CANON_AUDIT} if is_canon_assets else {IMPORT_AUDIT})
    if target.is_file() and suffix == ".json":
        applicable.add(DATABASE_AUDITS[0])
    tools = (*DATABASE_AUDITS, IMPORT_AUDIT, CANON_AUDIT)
    reports = [run(name,target,is_database) if name in applicable
               else {"tool":name, "status":"not_applicable", "reason":"unsupported input type for this audit"}
               for name in tools]
    states = {report["status"] for report in reports}
    status = "failed" if "failed" in states else "needs_review" if "needs_review" in states else "passed"
    print(json.dumps({"input":str(target), "read_only":True, "reports":reports,
                      "overall_status":status}, ensure_ascii=True, indent=2))
    return 0 if status == "passed" else 2


if __name__ == "__main__":
    raise SystemExit(main())
