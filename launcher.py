"""Start a local server and open its browser after a successful health check."""
import errno
import json
import socket
import threading
import urllib.request
import webbrowser
from pathlib import Path

import uvicorn

from backend.app.core.config import VERSION, resolve_data_dir, require_prepared_database, DataLocationError

ROOT = Path(__file__).resolve().parent
HOST = "127.0.0.1"
PREFERRED_PORT = 8000


def bind_listener(listener):
    if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
    try:
        listener.bind((HOST, PREFERRED_PORT))
    except OSError as exc:
        if exc.errno != errno.EADDRINUSE and getattr(exc, "winerror", None) not in (10048, 10013):
            raise
        listener.bind((HOST, 0))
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
    print(f"Data directory [{mode}]: {data}", flush=True)

    from backend.app.main import app

    with socket.socket() as listener:
        port = bind_listener(listener)
        url = f"http://{HOST}:{port}"
        app.state.listen_port = port
        server = uvicorn.Server(uvicorn.Config(app, host=HOST, port=port))
        stopped = threading.Event()
        print(f"{url} · Ctrl+C to stop HMS", flush=True)
        threading.Thread(target=open_when_ready, args=(url, stopped), daemon=True).start()
        try:
            server.run(sockets=[listener])
        finally:
            stopped.set()


if __name__ == "__main__":
    main()
