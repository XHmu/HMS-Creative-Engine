"""SQLite migration and validated snapshot publication.

Never replace a live WAL database using file-copy/rename. SQLite backup publishes
the staged image as a destination transaction. All calls are under the app lock.
"""
from contextlib import contextmanager, closing
from datetime import datetime, timezone
from pathlib import Path
import sqlite3
import os
import tempfile
import uuid

SCHEMA_VERSION = 8
SUPPORTED = {0, 1, 2, 3, 4, 5, 6, 7, 8}
V4_TABLES = ("profession_stages", "profession_stage_growth", "profession_stage_transitions")
V5_TABLES = ("profession_mechanics_state", "profession_mechanics_versions")
V6_TABLES = ("attribute_definition_metadata", "attribute_definition_sources")
V7_TABLES = ("character_snapshots", "snapshot_attribute_values")
V8_TABLES = ("character_professions", "character_profession_stages", "growth_events",
             "character_skill_instances", "character_equipment_instances", "character_snapshot_context")
ALL_ADDED_TABLES = V4_TABLES + V5_TABLES + V6_TABLES + V7_TABLES + V8_TABLES
TIME_COLUMNS = {
    "growth_events": ("created_at",),
    "character_snapshots": ("created_at",),
    "entities": ("created_at", "updated_at"),
    "source_references": ("created_at",),
    "entity_versions": ("created_at",),
}
class StorageError(ValueError):
    pass

def timestamp(value):
    if not isinstance(value, str) or not value:
        raise StorageError("缺失或无效时间字段")
    try:
        d = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as e:
        raise StorageError("无法解析时间：" + value) from e
    # Both 0.1.1 Python now() and 0.2 SQLite CURRENT_TIMESTAMP use UTC.
    if d.tzinfo is None:
        d = d.replace(tzinfo=timezone.utc)
    return d.astimezone(timezone.utc).isoformat(timespec="microseconds")

def connect(path, *, readonly=False):
    if readonly:
        c = sqlite3.connect(Path(path).resolve().as_uri()+"?mode=ro", uri=True, timeout=15)
    else:
        c = sqlite3.connect(path, timeout=15)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA foreign_keys=ON")
    return c

def schema_signature(c):
    return tuple(tuple(r) for r in c.execute(
        "SELECT type,name,tbl_name,sql FROM sqlite_master WHERE name NOT LIKE 'sqlite_%' ORDER BY type,name"
    ))

def version(c):
    return c.execute("PRAGMA user_version").fetchone()[0]

def columns(c, table):
    return [r["name"] for r in c.execute(f"PRAGMA table_info({table})")]

def structural_check(c):
    if [r[0] for r in c.execute("PRAGMA integrity_check")] != ["ok"]:
        raise StorageError("SQLite 物理完整性检查失败")
    fk = c.execute("PRAGMA foreign_key_check").fetchall()
    if fk:
        raise StorageError("外键冲突：" + "; ".join(str(tuple(x)) for x in fk[:10]))

def copy_database(source, target):
    """Existing target remains unchanged if SQLite backup raises before commit."""
    with closing(connect(source, readonly=True)) as src, closing(connect(target)) as dst:
        src.backup(dst, pages=256, sleep=.02)

def make_backup(db, directory, label):
    directory.mkdir(parents=True, exist_ok=True)
    target=directory / f"hms-{label}-{datetime.now().strftime('%Y%m%d-%H%M%S-%f')}-{uuid.uuid4().hex[:8]}.db"
    partial=target.with_suffix(".partial")
    try:
        copy_database(db, partial)
        with closing(connect(partial)) as c:
            # A backup is a standalone file; do not leave WAL/SHM companions.
            c.execute("PRAGMA journal_mode=DELETE")
            # A pre-upgrade backup must preserve even a logically invalid database.
            if [r[0] for r in c.execute("PRAGMA integrity_check")] != ["ok"]:
                raise StorageError("备份物理完整性检查失败")
        os.replace(partial, target)
    finally:
        partial.unlink(missing_ok=True)
    return target

@contextmanager
def data_lock(directory):
    """Single cooperating HMS process per data directory; releases after crash."""
    directory.mkdir(parents=True, exist_ok=True)
    with open(directory/".hms.lock", "a+b") as f:
        f.seek(0, 2)
        if f.tell() == 0:
            f.write(b"0"); f.flush()
        f.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as e:
            raise StorageError("数据目录已有其他 HMS 进程使用，请先关闭旧程序") from e
        try:
            yield
        finally:
            f.seek(0)
            if os.name == "nt":
                msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(f.fileno(), fcntl.LOCK_UN)

def build_candidate(path, schema, tables, *, source=None, payload=None, repair, validate):
    """Build canonical DB; only exact known columns are accepted. Unknown fields
    and tables are blockers, not discarded. Candidate never opens official DB."""
    with closing(connect(path)) as dst:
        dst.executescript(schema)
        expected = set(tables)
        if source is not None:
            with closing(connect(source, readonly=True)) as src:
                if version(src) not in SUPPORTED:
                    raise StorageError("不支持的数据库结构版本："+str(version(src)))
                structural_check(src)
                names={r["name"] for r in src.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}
                if version(src) < 4:
                    expected_source = expected - set(ALL_ADDED_TABLES)
                elif version(src) < 5:
                    expected_source = expected - set(V5_TABLES) - set(V6_TABLES) - set(V7_TABLES) - set(V8_TABLES)
                elif version(src) < 6:
                    expected_source = expected - set(V6_TABLES) - set(V7_TABLES) - set(V8_TABLES)
                elif version(src) < 7:
                    expected_source = expected - set(V7_TABLES) - set(V8_TABLES)
                elif version(src) < 8:
                    expected_source = expected - set(V8_TABLES)
                else:
                    expected_source = expected
                if names != expected_source:
                    raise StorageError("数据库表集合不匹配；缺失："+str(sorted(expected_source-names))+"；未知："+str(sorted(names-expected_source)))
                custom=list(src.execute("SELECT name FROM sqlite_master WHERE type IN ('trigger','view')"))
                if custom: raise StorageError("存在未识别的触发器或视图，不自动迁移")
                for t in expected_source:
                    if set(columns(src,t)) != set(columns(dst,t)):
                        raise StorageError("数据库字段不兼容："+t)
                payload={t:[dict(r) for r in src.execute(f"SELECT * FROM {t}")] if t in names else [] for t in tables}
        if payload is None:
            payload={t:[] for t in tables}
        if not isinstance(payload,dict) or set(payload)!=expected:
            raise StorageError("导入表集合不匹配")
        with dst:
            dst.execute("BEGIN IMMEDIATE")
            dst.execute("PRAGMA defer_foreign_keys=ON")
            for t in tables:
                names=columns(dst,t)
                if not isinstance(payload[t],list):
                    raise StorageError("表必须为数组："+t)
                for row in payload[t]:
                    if not isinstance(row,dict) or set(row)!=set(names) or any(isinstance(v,(list,dict)) for v in row.values()):
                        raise StorageError("表字段必须完整且为标量："+t)
                    row=dict(row)
                    for k in TIME_COLUMNS.get(t,()):
                        row[k]=timestamp(row[k])
                    dst.execute(f"INSERT INTO {t} ({','.join(names)}) VALUES ({','.join('?' for _ in names)})",[row[k] for k in names])
            repair(dst)
            validate(dst)
            dst.execute(f"PRAGMA user_version={SCHEMA_VERSION}")
        structural_check(dst)

def initialize(db, backups, schema, tables, *, repair, validate):
    """All noncanonical schemas are migrated on a disposable copy. Newer schema
    is rejected even if columns look identical. A failed migration preserves DB."""
    db=Path(db)
    if db.exists():
        with closing(connect(db, readonly=True)) as c, closing(sqlite3.connect(":memory:")) as canonical:
            canonical.executescript(schema)
            v=version(c)
            if v not in SUPPORTED:
                raise StorageError("不支持的数据库版本："+str(v))
            if v==SCHEMA_VERSION and schema_signature(c)==schema_signature(canonical):
                validate(c)
                return None
        original=make_backup(db,backups,"pre-upgrade")
    else:
        original=None
    with tempfile.TemporaryDirectory(prefix="hms-stage-",dir=db.parent) as d:
        candidate=Path(d)/"candidate.db"
        build_candidate(candidate,schema,tables,source=original,repair=repair,validate=validate)
        # Candidate validation/commit finished before publication. SQLite backup
        # handles WAL and commits destination transaction; no post-copy mutation.
        copy_database(candidate,db)
    return original

def stage_replace(db, backups, schema, tables, *, source=None, payload=None, repair, validate, label):
    with tempfile.TemporaryDirectory(prefix="hms-stage-",dir=Path(db).parent) as d:
        candidate=Path(d)/"candidate.db"
        build_candidate(candidate,schema,tables,source=source,payload=payload,repair=repair,validate=validate)
        saved=make_backup(db,backups,label)
        copy_database(candidate,db)
        return saved
