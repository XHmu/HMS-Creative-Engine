"""Test-only ASGI entrypoint: reuse the real app but advertise the actual
listen port so the local-only origin middleware accepts same-origin requests.
This module must NOT be imported by production code; it exists only so the
browser UI test can run the server on a non-default port without modifying
backend/app/main.py.

HMS_E2E_SHARED_DATA_DIR is a test-only override that binds a throwaway
directory as the 'shared' formal-mode database, so e2e can exercise the real
formal identity contract without touching the protected data/hms.db.
"""
import os
from pathlib import Path

from backend.app import main
from backend.app.main import app
from backend.app.services import storage

shared = os.environ.get("HMS_E2E_SHARED_DATA_DIR")
if shared:
    data = Path(shared).resolve()
    main.DATA = data
    main.DB = data / "hms.db"
    main.BACKUPS = data / "backups"
    main.DATA_MODE = "shared"
    main.connect = lambda path=main.DB: storage.connect(path)
    os.environ.pop("HMS_DATA_DIR", None)

app.state.listen_port = int(os.environ.get("HMS_UI_PORT", "18082"))
