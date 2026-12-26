import sqlite3
from datetime import datetime
from pathlib import Path
from backend.app.core.config import DATABASE_PATH, BACKUP_DIR

def create_backup(label="manual"):
    if not DATABASE_PATH.exists():
        raise FileNotFoundError("Database does not exist yet")
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    target = BACKUP_DIR / f"hms-{label}-{stamp}.db"
    src = sqlite3.connect(str(DATABASE_PATH))
    dst = sqlite3.connect(str(target))
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()
    return target.name

def list_backups():
    return [{"name":p.name,"size":p.stat().st_size,
             "modified":datetime.fromtimestamp(p.stat().st_mtime).isoformat(timespec="seconds")}
            for p in sorted(BACKUP_DIR.glob("*.db"),key=lambda p:p.stat().st_mtime,reverse=True)]

def restore_backup(filename):
    if Path(filename).name != filename or not filename.endswith(".db"):
        raise ValueError("非法备份文件名")
    source = BACKUP_DIR / filename
    if not source.is_file():
        raise FileNotFoundError("备份不存在")
    safety = create_backup("pre-restore") if DATABASE_PATH.exists() else None
    src = sqlite3.connect(str(source))
    dst = sqlite3.connect(str(DATABASE_PATH))
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()
    return {"restored":filename,"safety_backup":safety}
