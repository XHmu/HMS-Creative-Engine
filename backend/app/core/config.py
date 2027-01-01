"""Shared data location; never implicitly fall back to a version-local database."""
import os
import subprocess
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[3]
WORKSPACE_NAME = "HMS-Creative-Engine"


def load_version(project_root=PROJECT_ROOT):
    """Single source of truth for the product version: root VERSION file."""
    path = Path(project_root) / "VERSION"
    version = path.read_text(encoding="utf-8").strip()
    if not version:
        raise ValueError(f"VERSION file is empty: {path}")
    return version


def read_source_identity(project_root=PROJECT_ROOT):
    """Best-effort Git identity of the running source tree (read-only)."""
    revision = None
    dirty = None
    try:
        head = subprocess.run(
            ["git", "-C", str(project_root), "rev-parse", "HEAD"],
            capture_output=True, text=True, timeout=5,
        )
        if head.returncode == 0 and head.stdout.strip():
            revision = head.stdout.strip()
            status = subprocess.run(
                ["git", "-C", str(project_root), "status", "--porcelain"],
                capture_output=True, text=True, timeout=5,
            )
            if status.returncode == 0:
                dirty = bool(status.stdout.strip())
    except (OSError, subprocess.SubprocessError):
        pass
    source_id = "unknown"
    if revision:
        source_id = revision + ("-dirty" if dirty else "")
    return {"source_revision": revision, "source_dirty": dirty, "source_id": source_id}


VERSION = load_version()
SOURCE_IDENTITY = read_source_identity()
SOURCE_REVISION = SOURCE_IDENTITY["source_revision"]
SOURCE_DIRTY = SOURCE_IDENTITY["source_dirty"]
SOURCE_ID = SOURCE_IDENTITY["source_id"]

class DataLocationError(ValueError):
    pass

def workspace_root(project_root=PROJECT_ROOT):
    """Works for both flat and double-nested version ZIP extractions."""
    project_root = Path(project_root).resolve()
    for parent in project_root.parents:
        if parent.name.casefold() == WORKSPACE_NAME.casefold():
            return parent
    raise DataLocationError(
        "找不到 HMS-Creative-Engine 总目录。请将版本文件夹放入该总目录，"
        "或显式设置绝对路径 HMS_DATA_DIR。不会自动创建版本内空库。"
    )

def shared_data_dir(project_root=PROJECT_ROOT):
    return (workspace_root(project_root) / "data").resolve()

def workspace_dev_data_dir(project_root=PROJECT_ROOT):
    """Per-workspace isolated temp/acceptance data directory.

    ``Source`` uses ``Runtime/DevData/Integration``; ``Development-<slot>`` uses
    ``Runtime/DevData/<slot>``. Shared by start_temp.bat, preview.bat and
    ``environment.expected_data_dir('temp')`` so no common source hardcodes an
    engineer-specific path.
    """
    root = Path(project_root).resolve()
    name = root.name
    if name.casefold() == "source":
        slot = "Integration"
    elif name.casefold().startswith("development-"):
        slot = name[len("development-"):]
    else:
        slot = "Integration"
    return (workspace_root(root) / "Runtime" / "DevData" / slot).resolve()

def resolve_data_dir(project_root=PROJECT_ROOT, environ=None):
    """Explicit override is for deliberate custom/test directories."""
    env = os.environ if environ is None else environ
    if "HMS_DATA_DIR" in env:
        value = env["HMS_DATA_DIR"]
        if not value or not Path(value).is_absolute():
            raise DataLocationError("HMS_DATA_DIR 必须是非空绝对路径。")
        return Path(value).resolve(), "custom"
    return shared_data_dir(project_root), "shared"

def require_prepared_database(data, mode):
    if mode == "shared":
        db = Path(data) / "hms.db"
        if not db.is_file() or db.stat().st_size == 0:
            raise DataLocationError(
                f"公共数据库尚未准备或为空：{db}。请先使用 tools/prepare_shared_data.py "
                "一次性复制旧库；全新项目才可使用 --new。不会自动创建空库。"
            )
