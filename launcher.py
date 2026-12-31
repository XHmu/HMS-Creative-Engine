"""Start a local server and open its browser after a successful health check.

端口约定（已由 ChatGPT 决策固定，冲突时 fail-fast，不随机换端口）：
- formal（公共数据目录 / HMS_ENVIRONMENT=formal）→ 127.0.0.1:8000（start.bat）
- temp  （自定义 HMS_DATA_DIR / HMS_ENVIRONMENT=temp）  → 127.0.0.1:18082（start_temp.bat）
"""
import errno
import json
import os
import socket
import sys
import threading
import urllib.request
import webbrowser
from pathlib import Path

from backend.app.core.config import (
    VERSION, DataLocationError, require_prepared_database,
    resolve_data_dir, workspace_dev_data_dir,
)

if "--dev-data-dir" in sys.argv:
    print(workspace_dev_data_dir())
    raise SystemExit(0)

import uvicorn

ROOT = Path(__file__).resolve().parent
HOST = "127.0.0.1"
FORMAL_PORT = 8000
TEMP_PORT = 18082


def selected_environment(mode):
    """Mirror backend runtime_environment(): explicit HMS_ENVIRONMENT wins,
    otherwise derive from the data-dir mode (shared -> formal, custom -> temp)."""
    explicit = os.environ.get("HMS_ENVIRONMENT", "").strip().lower()
    if explicit in ("formal", "temp"):
        return explicit
    return "formal" if mode == "shared" else "temp"


def selected_port(mode):
    env = selected_environment(mode)
    return env, (FORMAL_PORT if env == "formal" else TEMP_PORT)


def bind_listener(listener, port):
    if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
    try:
        listener.bind((HOST, port))
    except OSError as exc:
        if exc.errno == errno.EADDRINUSE or getattr(exc, "winerror", None) in (10048, 10013):
            raise SystemExit(
                f"端口 {port} 已被占用，HMS 无法启动。请先关闭占用该端口的进程"
                "（例如另一个正在运行的 HMS 环境），然后重试。"
            )
        raise
    listener.listen()
    return listener.getsockname()[1]


def open_when_ready(url, stopped):
    for _ in range(120):
        if stopped.is_set():
            return
        try:
            with urllib.request.urlopen(f"{url}/api/health", timeout=1) as response:
                if json.load(response).get("version") == VERSION and not stopped.is_set():
                    webbrowser.open(url)
                    return
        except OSError:
            pass
        stopped.wait(.5)


def main():
    if not (ROOT / "frontend/dist/index.html").is_file():
        raise SystemExit("Frontend build missing")
    try:
        data, mode = resolve_data_dir(ROOT)
        require_prepared_database(data, mode)
    except DataLocationError as exc:
        raise SystemExit(str(exc)) from None
    env, port = selected_port(mode)
    print(f"数据目录 [{mode}]: {data}", flush=True)
    print(f"环境: {env} · 端口: {port}", flush=True)

    from backend.app.main import app

    with socket.socket() as listener:
        actual = bind_listener(listener, port)
        url = f"http://{HOST}:{actual}"
        app.state.listen_port = actual
        server = uvicorn.Server(uvicorn.Config(app, host=HOST, port=actual))
        stopped = threading.Event()
        print(f"{url} · Ctrl+C to stop HMS", flush=True)
        threading.Thread(target=open_when_ready, args=(url, stopped), daemon=True).start()
        try:
            server.run(sockets=[listener])
        finally:
            stopped.set()


if __name__ == "__main__":
    main()
