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
- Before switching we verify the target's identity: the target port must either
  be free, or serve THIS project (matching ``version``, ``mode``, ``data_mode``
  and the ACTUAL ``data_dir``) in the EXPECTED environment. A port occupied by a
  different service, by HMS in the wrong environment, or by HMS pointing at the
  wrong database is rejected loud (``EnvironmentConflict``) instead of being
  misread as "already running" or navigated into. A cold start is only reported
  as ready after the bounded readiness probe confirms that identity.
- The whole API is local-only (see ``main.local_only``), so only the page on
  this machine can trigger a launch; cross-origin access is limited to the
  read-only health check.

``HMS_FORMAL_PORT`` / ``HMS_TEMP_PORT`` override the advertised and probed
ports (defaults 8000 / 18082), and ``HMS_FORMAL_DATA_DIR`` /
``HMS_TEMP_DATA_DIR`` override the advertised expected data directories. They
exist so browser e2e can run both environments on independent ports and
throwaway databases without colliding with the real servers; production leaves
them unset and the fixed ports / workspace data directories apply.
"""
import json
import os
import socket
import subprocess
import time
import urllib.request
from pathlib import Path
from urllib.parse import urlparse

from backend.app.core.config import PROJECT_ROOT, VERSION, shared_data_dir

ENTRY_KEYS = ("formal", "temp")

_MODE_LABELS = {"formal": "正式", "temp": "临时"}


class EnvironmentConflict(RuntimeError):
    """Target port is occupied by a service that is not the expected environment.

    Raised instead of silently treating the port as free (which would make the
    launcher fail to bind) or as "already running" (which would navigate the
    user into the wrong service). Mapped to HTTP 409 by the launch route.
    """


def expected_data_dir(entry_key):
    """Absolute database directory expected for a whitelisted entry."""
    if entry_key == "formal":
        override = os.environ.get("HMS_FORMAL_DATA_DIR")
        return Path(override).resolve() if override else shared_data_dir()
    if entry_key == "temp":
        override = os.environ.get("HMS_TEMP_DATA_DIR")
        if override:
            return Path(override).resolve()
        name = PROJECT_ROOT.name
        if name.casefold() == "source":
            slot = "Integration"
        elif name.casefold().startswith("development-"):
            slot = name[len("development-"):]
        else:
            slot = "Integration"
        return (PROJECT_ROOT.parent / "Runtime" / "DevData" / slot).resolve()
    raise ValueError("非法环境入口：" + str(entry_key))


def environment_entries():
    """The fixed whitelist of local launch entries. Request input never shapes it."""
    formal_port = int(os.environ.get("HMS_FORMAL_PORT", "8000"))
    temp_port = int(os.environ.get("HMS_TEMP_PORT", "18082"))
    return {
        "formal": {
            "key": "formal",
            "label": "正式环境",
            "description": "公共数据目录 data；正式库只读，审核写入已禁用",
            "port": formal_port,
            "url": f"http://127.0.0.1:{formal_port}",
            "script": "start.bat",
            "data_dir": str(expected_data_dir("formal")),
            "writable": False,
        },
        "temp": {
            "key": "temp",
            "label": "临时环境",
            "description": "独立数据目录 Runtime\\DevData\\<工作区>；可写入、可导入",
            "port": temp_port,
            "url": f"http://127.0.0.1:{temp_port}",
            "script": "start_temp.bat",
            "data_dir": str(expected_data_dir("temp")),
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
    for key in ("HMS_DATA_DIR", "HMS_ENVIRONMENT",
                "HMS_FORMAL_DATA_DIR", "HMS_TEMP_DATA_DIR"):
        env.pop(key, None)
    return env


def _port_listening(host, port):
    """True if something accepts a TCP connection on host:port (short timeout)."""
    with socket.socket() as s:
        s.settimeout(0.5)
        try:
            s.connect((host, port))
            return True
        except OSError:
            return False


def _probe_target(url, expected_mode, expected_data_dir=None):
    """Verify a target port before switching to it.

    Returns ``None`` if nothing listens on the port (free to launch). Returns a
    dict ``{"status": "ok", "payload": ...}`` if the port serves THIS project
    (matching ``version``, ``mode``, ``data_mode`` and, when supplied, the
    actual ``data_dir``). Raises ``EnvironmentConflict`` if the port is occupied
    by anything else: a non-HMS service, an HMS service with the wrong version,
    an HMS service in the wrong environment, or an HMS service whose database
    path does not match the expected entry.

    Comparing ``version`` alone is not enough: a coincidental version string
    would let a foreign server be mistaken for our target, and a same-version
    server in the other environment (or on another database) would be navigated
    into. The TCP pre-check also distinguishes a genuinely free port from one
    occupied by a service that answers 404 / non-JSON on ``/api/health``.
    """
    parsed = urlparse(url)
    host = parsed.hostname or "127.0.0.1"
    port = parsed.port
    if port is None:
        raise EnvironmentConflict(f"无法解析目标地址端口：{url}")
    if not _port_listening(host, port):
        return None
    try:
        with urllib.request.urlopen(f"{url}/api/health", timeout=1) as response:
            payload = json.load(response)
    except OSError:
        raise EnvironmentConflict(
            f"目标端口 {port} 已被占用，但无法识别为本项目服务")
    except ValueError:
        raise EnvironmentConflict(
            f"目标端口 {port} 已被占用，但健康检查响应不是有效 JSON")
    if not isinstance(payload, dict):
        raise EnvironmentConflict(
            f"目标端口 {port} 已被占用，但健康检查响应不是对象")
    got_version = payload.get("version")
    got_mode = payload.get("mode")
    got_data_mode = payload.get("data_mode")
    expected_data_mode = "shared" if expected_mode == "formal" else "custom"
    if (got_version != VERSION or got_mode != expected_mode
            or got_data_mode != expected_data_mode):
        label = _MODE_LABELS.get(expected_mode, expected_mode)
        detail = []
        if got_version is not None or got_mode is not None or got_data_mode is not None:
            detail.append(
                f"检测到 version={got_version!r}, mode={got_mode!r}, data_mode={got_data_mode!r}")
        raise EnvironmentConflict(
            f"目标端口 {port} 已被占用，但不是预期的{label}环境"
            + ("（" + "，".join(detail) + "）" if detail else ""))
    if expected_data_dir is not None:
        got_data_dir = payload.get("data_dir")
        want = Path(expected_data_dir).resolve()
        try:
            actual = Path(str(got_data_dir)).resolve() if got_data_dir is not None else None
        except OSError:
            actual = None
        if actual != want:
            label = _MODE_LABELS.get(expected_mode, expected_mode)
            raise EnvironmentConflict(
                f"目标端口 {port} 的数据库路径与预期{label}环境不符："
                f"检测到 {got_data_dir!r}，预期 {str(want)!r}")
    return {"status": "ok", "payload": payload}


def _wait_for_target(target, proc, timeout=30):
    """Bounded cold-start readiness check; never navigate to an unverified port."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if proc is not None and hasattr(proc, "poll") and proc.poll() is not None:
            raise RuntimeError(
                f"目标环境启动失败（退出码 {proc.returncode}）：{target['label']}")
        probe = _probe_target(target["url"], target["key"], target["data_dir"])
        if probe is not None:
            return probe
        time.sleep(0.5)
    raise RuntimeError(
        f"目标环境启动超时，未确认就绪：{target['label']}（{target['url']}）")


def launch_environment(entry_key, current_env):
    """Launch (or just locate) a whitelisted environment.

    Returns a dict with ``launched``, ``reason``, ``url`` and the entry
    metadata. Raises ValueError for non-whitelisted keys (defense in depth; the
    route model normally rejects them with 422 first). Raises
    EnvironmentConflict if the target port is occupied by a service that is not
    the expected environment (mapped to HTTP 409 by the route), or RuntimeError
    if a cold start fails / does not become ready (mapped to HTTP 500).
    """
    entries = environment_entries()
    if entry_key not in ENTRY_KEYS:
        raise ValueError("非法环境入口：" + str(entry_key))
    target = entries[entry_key]
    if entry_key == current_env:
        return {**target, "launched": False, "reason": "already_current"}
    probe = _probe_target(target["url"], entry_key, target["data_dir"])
    if probe is not None:
        return {**target, "launched": False, "reason": "already_running"}
    proc = subprocess.Popen(
        launch_argv(target),
        cwd=str(PROJECT_ROOT),
        env=sanitized_subprocess_env(),
        creationflags=getattr(subprocess, "DETACHED_PROCESS", 0)
        | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0),
    )
    _wait_for_target(target, proc)
    return {**target, "launched": True, "reason": "started"}
