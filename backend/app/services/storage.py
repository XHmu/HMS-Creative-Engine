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
SCHEMA9_VERSION = 9
SUPPORTED = {0, 1, 2, 3, 4, 5, 6, 7, 8}
V4_TABLES = ("profession_stages", "profession_stage_growth", "profession_stage_transitions")
V5_TABLES = ("profession_mechanics_state", "profession_mechanics_versions")
V6_TABLES = ("attribute_definition_metadata", "attribute_definition_sources")
V7_TABLES = ("character_snapshots", "snapshot_attribute_values")
V8_TABLES = ("character_professions", "character_profession_stages", "growth_events",
             "character_skill_instances", "character_equipment_instances", "character_snapshot_context")
ALL_ADDED_TABLES = V4_TABLES + V5_TABLES + V6_TABLES + V7_TABLES + V8_TABLES
# Schema 002 is additive. These names mirror the checked-in implementation
# contract and are used by migration and read-only verification tools while
# the formal runtime remains Schema 8 until an approved publication.
SCHEMA9_COMMON_TABLES = (
    "continuities", "entity_context", "source_documents", "document_chapters",
    "source_reference_context", "predicate_definitions", "observations",
    "observation_sources", "relation_context", "relation_sources",
    "ability_definition_context", "item_definition_context", "item_profiles",
    "narrative_events", "narrative_event_participants", "narrative_event_sources",
    "narrative_event_changes", "narrative_possessions", "possession_observations",
    "acquisition_events", "acquisition_sources", "narrative_snapshot_context",
    "snapshot_field_sources", "mechanism_versions", "mechanism_version_sources",
    "import_lineage",
)
SCHEMA9_STAGING_TABLES = (
    "staging_packages", "staging_assets", "staging_asset_revisions",
    "staging_entity_resolutions", "staging_issues", "staging_issue_revisions",
    "staging_import_runs", "staging_import_results",
)
SCHEMA9_COMMON_TABLE_COUNT = len(SCHEMA9_COMMON_TABLES) + 28
SCHEMA9_TEMP_TABLE_COUNT = SCHEMA9_COMMON_TABLE_COUNT + len(SCHEMA9_STAGING_TABLES)

def schema9_tables(base_tables, *, include_staging=False):
    """Return the additive Schema 9 table contract for a known Schema 8 base."""
    names = tuple(base_tables) + SCHEMA9_COMMON_TABLES
    return names + (SCHEMA9_STAGING_TABLES if include_staging else ())

def validate_schema9(c):
    """Validate cross-table invariants that SQLite CHECK/FK constraints cannot express."""
    if version(c) != SCHEMA9_VERSION:
        return
    entity_count=c.execute("SELECT count(*) FROM entities").fetchone()[0]
    context_count=c.execute("SELECT count(*) FROM entity_context").fetchone()[0]
    if entity_count != context_count:
        raise StorageError("Schema 9 entity_context 未覆盖全部实体")
    if c.execute("SELECT count(*) FROM entity_context x LEFT JOIN continuities k ON k.id=x.continuity_id WHERE k.id IS NULL").fetchone()[0]:
        raise StorageError("Schema 9 存在无效连续性引用")
    continuities={row["id"]:row["parent_id"] for row in c.execute("SELECT id,parent_id FROM continuities")}
    for continuity_id in continuities:
        seen=set(); current=continuity_id
        while current is not None:
            if current in seen:
                raise StorageError("Schema 9 连续性父链存在循环："+continuity_id)
            seen.add(current); current=continuities.get(current)
    if c.execute("SELECT count(*) FROM observations o LEFT JOIN predicate_definitions p ON p.key=o.predicate_key WHERE p.key IS NULL").fetchone()[0]:
        raise StorageError("Schema 9 存在未知观察谓词")
    if c.execute("SELECT count(*) FROM narrative_event_participants p LEFT JOIN narrative_events e ON e.id=p.event_id LEFT JOIN entities x ON x.id=p.entity_id WHERE e.id IS NULL OR x.id IS NULL").fetchone()[0]:
        raise StorageError("Schema 9 存在孤立叙事参与者")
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
            if v == SCHEMA9_VERSION:
                names={r["name"] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}
                required=set(tables) | set(SCHEMA9_COMMON_TABLES)
                if not required <= names:
                    raise StorageError("Schema 9 数据库缺少共有表："+str(sorted(required-names)))
                validate(c)
                return None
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
    # A Schema 9 backup must round-trip as Schema 9. Rebuilding it from the
    # Schema 8 canonical script would silently drop catalog and staging tables.
    source_version = None
    if source is not None:
        with closing(connect(source, readonly=True)) as inspected:
            source_version = version(inspected)
    with tempfile.TemporaryDirectory(prefix="hms-stage-",dir=Path(db).parent) as d:
        candidate=Path(d)/"candidate.db"
        if source_version == SCHEMA9_VERSION and payload is None:
            copy_database(source, candidate)
            with closing(connect(candidate)) as migrated:
                with migrated:
                    repair(migrated)
                    validate(migrated)
                structural_check(migrated)
        else:
            build_candidate(candidate,schema,tables,source=source,payload=payload,repair=repair,validate=validate)
        saved=make_backup(db,backups,label)
        copy_database(candidate,db)
        return saved
