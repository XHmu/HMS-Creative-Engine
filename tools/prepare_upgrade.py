"""Copy stopped old HMS data to a NEW data directory, never upgrade in place."""
import argparse, shutil, sqlite3, sys, tempfile
from pathlib import Path
from contextlib import closing
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from backend.app.services import storage

def prepare(source, destination):
    source=Path(source).resolve();destination=Path(destination).resolve()
    if source==destination or source in destination.parents or destination in source.parents:
        raise ValueError("Source and destination must be independent directories")
    if not (source/"hms.db").is_file():
        raise ValueError("Source hms.db not found")
    if destination.exists():
        raise ValueError("Destination already exists; refusing to overwrite")
    if not destination.parent.is_dir():
        raise ValueError("Destination parent does not exist")
    with tempfile.TemporaryDirectory(prefix="hms-copy-",dir=destination.parent) as tmp:
        stage=Path(tmp)/"data";stage.mkdir()
        storage.copy_database(source/"hms.db",stage/"hms.db")
        with closing(storage.connect(stage/"hms.db")) as c:
            c.execute("PRAGMA journal_mode=DELETE")
            if [r[0] for r in c.execute("PRAGMA integrity_check")]!=["ok"]:
                raise ValueError("Source SQLite integrity check failed")
            print("Source schema version:",storage.version(c))
            if "entities" in {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}:
                print("Source entity count:",c.execute("SELECT count(*) FROM entities").fetchone()[0])
        # Preserve any backup files; no filtering, no deletion.
        if (source/"backups").is_dir():
            shutil.copytree(source/"backups",stage/"backups")
        if destination.exists(): raise ValueError("Destination already exists")
        stage.rename(destination)
    print("Copied data to",destination)
    print("Original database not upgraded. Keep the old program stopped.")

if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source",required=True);parser.add_argument("--destination",required=True)
    a=parser.parse_args()
    try: prepare(a.source,a.destination)
    except (OSError, ValueError, sqlite3.Error) as e:
        print("STOP:",e,file=sys.stderr);sys.exit(1)
