"""One-time setup for HMS shared data. Never overwrite an existing database."""
import argparse
import sqlite3
import sys
import tempfile
from pathlib import Path
from contextlib import closing

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from backend.app.core.config import workspace_root
from backend.app.services import storage
from tools.prepare_upgrade import prepare, ensure_unused, publish_directory

def initialize_shared(project_root=ROOT, *, source=None, new=False):
    if (source is None) == (not new):
        raise ValueError("Choose exactly one: --source or --new")
    # Use the literal target to reject symlinks before resolving it.
    destination = workspace_root(project_root) / "data"
    ensure_unused(destination, allow_empty=True)
    if source is not None:
        if Path(source).resolve().name.casefold() == "acceptance-data":
            raise ValueError("Acceptance database is not formal data; select the original data directory")
        prepare(source, destination, allow_empty=True)
    else:
        # Explicit fresh-project initialization; no automatic fallback.
        with tempfile.TemporaryDirectory(prefix="hms-new-", dir=destination.parent) as temp:
            stage = Path(temp) / "data"
            stage.mkdir()
            with closing(storage.connect(stage / "hms.db")) as db:
                db.executescript((ROOT / "backend/schema.sql").read_text(encoding="utf-8"))
                db.execute(f"PRAGMA user_version={storage.SCHEMA_VERSION}")
                storage.structural_check(db)
                db.commit()
            publish_directory(stage, destination, allow_empty=True)
        print("Created a new EMPTY database at", destination)
    print("Shared data directory:", destination)
    return destination

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--source", help="Stopped old project's authoritative data directory")
    mode.add_argument("--new", action="store_true", help="Only for a deliberately fresh project")
    options = parser.parse_args()
    try:
        initialize_shared(source=options.source, new=options.new)
    except (OSError, ValueError, sqlite3.Error) as err:
        print("STOP:", err, file=sys.stderr)
        sys.exit(1)
