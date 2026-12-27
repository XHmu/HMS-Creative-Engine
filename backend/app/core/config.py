"""Shared data location; never implicitly fall back to a version-local database."""
import os
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[3]
WORKSPACE_NAME = "HMS-Creative-Engine"
VERSION = "0.7.0-dev"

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
