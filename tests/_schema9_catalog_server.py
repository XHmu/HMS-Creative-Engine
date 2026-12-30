"""Test-only ASGI entrypoint: reuse the real app but advertise the actual
listen port so the local-only origin middleware accepts same-origin requests.
This module must NOT be imported by production code; it exists only so the
browser UI test can run the server on a non-default port (18082) without
modifying backend/app/main.py."""
import os

from backend.app.main import app

app.state.listen_port = int(os.environ.get("HMS_UI_PORT", "18082"))
