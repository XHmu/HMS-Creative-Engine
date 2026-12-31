"""Fixed local environment launch entries.

The frontend may only pick a predefined entry key from a hard-coded whitelist
(``formal`` / ``temp``). No request field controls the script path, arguments,
data directory or executable: the launched script is always one of the fixed
``start.bat`` / ``start_temp.bat`` shipped at the project root, and each script
sets its own ``HMS_ENVIRONMENT`` / ``HMS_DATA_DIR``.

Safety invariants enforced here:
- The launch subprocess inherits a sanitized environment with ``HMS_DATA_DIR``
  and ``HMS_ENVIRONMENT`` removed, so launching the formal entry from a temp
  server can never leak the temp data directory into the formal launcher (which
  would bypass the shared-database read-only boundary).
- The target port is probed first; if it already serves HMS with the matching
  version we return its URL without spawning anything (idempotent switch).
- The whole API is local-only (see ``main.local_only``), so only the page on
  this machine can trigger a launch.

``HMS_FORMAL_PORT`` / ``HMS_TEMP_PORT`` override the advertised and probed
ports (defaults 8000 / 18082). They exist so browser e2e can run both
environments on independent ports without colliding with a real temp server on
18082; production leaves them unset and the fixed ports apply.
"""
import json
import os
import socket
import subprocess
import urllib.request
from pathlib import Path

from backend.app.core.config import PROJECT_ROOT, VERSION

ENTRY_KEYS = ("formal", "temp")


def environment_entries():
    """The fixed whitelist of local launch entries. Request input never shapes it."""
    formal_port = int(os.environ.get("HMS_FORMAL_PORT", "8000"))
    temp_port = int(os.environ.get("HMS_TEMP_PORT", "18082"))
    return {
        "formal": {
            "key": "formal",
            "label": "正式环境",
            "description": "公共数据目录；正式库只读，审核写入已禁用",
            "port": formal_port,
            "url": f"http://127.0.0.1:{formal_port}",
            "script": "start.bat",
            "writable": False,
        },
        "temp": {
            "key": "temp",
            "label": "临时环境",
            "description": "独立数据目录 HMS-Temp-Data；可写入、可导入",
            "port": temp_port,
            "url": f"http://127.0.0.1:{temp_port}",
            "script": "start_temp.bat",
            "writable": True,
        },
    }


def launch_argv(entry):
    """Fixed argv for a whitelisted entry. Never contains request input."""
    script = (PROJECT_ROOT / entry["script"]).resolve()
    if script.parent != PROJECT_ROOT.resolve():
        raise RuntimeError("非法启动脚本路径")
    if not script.is_file():
        raise RuntimeError(f"启动脚本不存在：{entry['script']}")
    return ["cmd.exe", "/c", str(script)]


def sanitized_subprocess_env():
    """Strip HMS_* environment controls so the launched script owns its mode.

    Without this, a temp server (which sets HMS_DATA_DIR) launching start.bat
    would inherit HMS_DATA_DIR and the 'formal' launcher would read the temp
    database instead of the protected shared one.
    """
    env = dict(os.environ)
    for key in ("HMS_DATA_DIR", "HMS_ENVIRONMENT"):
        env.pop(key, None)
    return env


def _probe_health(url):
    try:
        with urllib.request.urlopen(f"{url}/api/health", timeout=1) as response:
            payload = json.load(response)
    except OSError:
        return None
    if payload.get("version") != VERSION:
        return None
    return payload


def launch_environment(entry_key, current_env):
    """Launch (or just locate) a whitelisted environment.

    Returns a dict with ``launched``, ``reason``, ``url`` and the entry
    metadata. Raises ValueError for non-whitelisted keys (defense in depth; the
    route model normally rejects them with 422 first).
    """
    entries = environment_entries()
    if entry_key not in ENTRY_KEYS:
        raise ValueError("非法环境入口：" + str(entry_key))
    target = entries[entry_key]
    if entry_key == current_env:
        return {**target, "launched": False, "reason": "already_current"}
    if _probe_health(target["url"]):
        return {**target, "launched": False, "reason": "already_running"}
    subprocess.Popen(
        launch_argv(target),
        cwd=str(PROJECT_ROOT),
        env=sanitized_subprocess_env(),
        creationflags=getattr(subprocess, "DETACHED_PROCESS", 0)
        | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0),
    )
    return {**target, "launched": True, "reason": "started"}
