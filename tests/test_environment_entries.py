"""Targeted tests for HMS-WORK-002: read-only environment detection and the
fixed-whitelist local launch entry.

Coverage:
- Detection: /api/health and /api/environment/entries report current mode.
- Whitelist: only formal/temp are advertised, with fixed metadata.
- Reject arbitrary commands: bad key / extra body fields fail fast (422) and
  never reach subprocess.Popen.
- No isolation bypass: the launch subprocess gets a sanitized env without
  inherited HMS_DATA_DIR / HMS_ENVIRONMENT, and argv is the fixed script only.
- Switch behavior: already_current and already_running are no-op launches.
"""
import json
import os
import re
import socket
import sqlite3
import tempfile
import threading
import time
import unittest
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.app import main
from backend.app.core.config import VERSION
from backend.app.services import environment as env_service
from backend.app.services import storage
from backend.app.services.environment import EnvironmentConflict

ROOT = Path(__file__).resolve().parents[1]


def _expected_temp_data_dir():
    """Workspace-isolated temp data dir, matching the active workspace name."""
    name = env_service.PROJECT_ROOT.name
    if name.casefold() == "source":
        slot = "Integration"
    elif name.casefold().startswith("development-"):
        slot = name[len("development-"):]
    else:
        slot = "Integration"
    return ROOT.parent / "Runtime" / "DevData" / slot


def _client_with_temp_db():
    data = Path(tempfile.mkdtemp()).resolve()
    db = data / "hms.db"
    env_patch = patch.dict(os.environ, {"HMS_DATA_DIR": str(data)})
    env_patch.start()
    main_patch = patch.multiple(
        main, DATA=data, DB=db, BACKUPS=data / "backups", DATA_MODE="custom",
        connect=lambda path=db: storage.connect(path),
    )
    main_patch.start()
    with closing(sqlite3.connect(db)) as c, c:
        legacy = (Path(__file__).parent / "fixtures/schema_0_2_0.sql").read_text(encoding="utf-8-sig")
        legacy = re.sub(r"DEFAULT (?:'[^']*'|CURRENT_TIMESTAMP|[0-9]+)", "", legacy)
        c.executescript(legacy)
    client = TestClient(main.app)
    client.__enter__()
    return client, env_patch, main_patch, data


class EnvironmentEntryUnitTests(unittest.TestCase):
    def test_whitelist_is_fixed_and_exhaustive(self):
        self.assertEqual(env_service.ENTRY_KEYS, ("formal", "temp"))
        entries = env_service.environment_entries()
        self.assertEqual(set(entries), {"formal", "temp"})
        for key, entry in entries.items():
            self.assertEqual(entry["key"], key)
            self.assertIn(entry["script"], ("start.bat", "start_temp.bat"))
            self.assertTrue(entry["url"].startswith("http://127.0.0.1:"))
            self.assertIsInstance(entry["writable"], bool)
        self.assertEqual(entries["formal"]["writable"], False)
        self.assertEqual(entries["temp"]["writable"], True)
        self.assertEqual(entries["formal"]["script"], "start.bat")
        self.assertEqual(entries["temp"]["script"], "start_temp.bat")

    def test_default_ports_are_fixed(self):
        with patch.dict(os.environ, {}, clear=True):
            entries = env_service.environment_entries()
        self.assertEqual(entries["formal"]["port"], 8000)
        self.assertEqual(entries["temp"]["port"], 18082)
        self.assertEqual(entries["temp"]["url"], "http://127.0.0.1:18082")

    def test_port_overrides_only_affect_advertisement_not_whitelist(self):
        with patch.dict(os.environ, {"HMS_FORMAL_PORT": "18095", "HMS_TEMP_PORT": "18094"}):
            entries = env_service.environment_entries()
        self.assertEqual(entries["formal"]["port"], 18095)
        self.assertEqual(entries["temp"]["port"], 18094)
        self.assertEqual(set(entries), {"formal", "temp"})

    def test_launch_argv_uses_fixed_script_at_project_root(self):
        argv = env_service.launch_argv(env_service.environment_entries()["temp"])
        self.assertEqual(argv[0], "cmd.exe")
        self.assertEqual(argv[1], "/c")
        script = Path(argv[2])
        self.assertEqual(script.name, "start_temp.bat")
        self.assertEqual(script.parent.resolve(), env_service.PROJECT_ROOT.resolve())

    def test_sanitized_env_strips_hms_controls(self):
        with patch.dict(os.environ, {"HMS_DATA_DIR": "/leaked/temp", "HMS_ENVIRONMENT": "temp",
                                     "HMS_FORMAL_DATA_DIR": "/leaked/formal",
                                     "HMS_TEMP_DATA_DIR": "/leaked/other", "PATH": "x"}):
            env = env_service.sanitized_subprocess_env()
        for key in ("HMS_DATA_DIR", "HMS_ENVIRONMENT", "HMS_FORMAL_DATA_DIR", "HMS_TEMP_DATA_DIR"):
            self.assertNotIn(key, env)
        self.assertEqual(env.get("PATH"), "x")

    def test_entries_advertise_expected_data_dirs(self):
        temp_data = _expected_temp_data_dir()
        with patch.dict(os.environ, {"HMS_FORMAL_DATA_DIR": str(ROOT.parent / "data"),
                                     "HMS_TEMP_DATA_DIR": str(temp_data)}):
            entries = env_service.environment_entries()
        self.assertEqual(entries["formal"]["data_dir"], str(ROOT.parent / "data"))
        self.assertEqual(entries["temp"]["data_dir"], str(temp_data))
        self.assertNotIn("HMS-Temp-Data", entries["temp"]["description"])
        with patch.dict(os.environ, {}, clear=True):
            entries = env_service.environment_entries()
        self.assertEqual(entries["temp"]["data_dir"], str(temp_data))
        self.assertEqual(entries["formal"]["data_dir"], str(ROOT.parent / "data"))

    def test_launch_rejects_non_whitelisted_key(self):
        with self.assertRaises(ValueError):
            env_service.launch_environment("rm -rf /", "formal")
        with self.assertRaises(ValueError):
            env_service.launch_environment("", "formal")

    def test_launch_already_current_does_not_spawn(self):
        with patch.object(env_service, "_probe_target", return_value=None) as probe, \
                patch("backend.app.services.environment.subprocess.Popen") as popen:
            result = env_service.launch_environment("formal", "formal")
        self.assertFalse(result["launched"])
        self.assertEqual(result["reason"], "already_current")
        popen.assert_not_called()
        probe.assert_not_called()

    def test_launch_already_running_returns_url_without_spawn(self):
        with patch.object(env_service, "_probe_target", return_value={"status": "ok"}) as probe, \
                patch("backend.app.services.environment.subprocess.Popen") as popen:
            result = env_service.launch_environment("temp", "formal")
        self.assertFalse(result["launched"])
        self.assertEqual(result["reason"], "already_running")
        self.assertEqual(result["url"], "http://127.0.0.1:18082")
        popen.assert_not_called()
        probe.assert_called_once()

    def test_launch_starts_with_fixed_argv_and_sanitized_env(self):
        captured = {}

        def fake_popen(argv, **kwargs):
            captured["argv"] = argv
            captured["env"] = kwargs.get("env")
            captured["cwd"] = kwargs.get("cwd")
            return object()

        with patch.dict(os.environ, {"HMS_DATA_DIR": "/leaked", "HMS_ENVIRONMENT": "temp"}), \
                patch.object(env_service, "_probe_target", return_value=None), \
                patch.object(env_service, "_wait_for_target", return_value={"status": "ok"}) as wait, \
                patch("backend.app.services.environment.subprocess.Popen", side_effect=fake_popen) as popen:
            result = env_service.launch_environment("temp", "formal")
        self.assertTrue(result["launched"])
        self.assertEqual(result["reason"], "started")
        popen.assert_called_once()
        wait.assert_called_once()
        self.assertEqual(captured["argv"][0], "cmd.exe")
        self.assertEqual(Path(captured["argv"][2]).name, "start_temp.bat")
        self.assertNotIn("HMS_DATA_DIR", captured["env"])
        self.assertNotIn("HMS_ENVIRONMENT", captured["env"])
        self.assertEqual(Path(captured["cwd"]).resolve(), env_service.PROJECT_ROOT.resolve())


class EnvironmentEntryHttpTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client, cls._env_patch, cls._main_patch, cls._data = _client_with_temp_db()

    @classmethod
    def tearDownClass(cls):
        cls.client.__exit__(None, None, None)
        cls._main_patch.stop()
        cls._env_patch.stop()

    def test_health_reports_current_mode(self):
        payload = self.client.get("/api/health").json()
        self.assertIn(payload["mode"], ("formal", "temp"))
        self.assertEqual(payload["data_mode"], "custom")

    def test_entries_endpoint_lists_whitelist_and_current(self):
        body = self.client.get("/api/environment/entries").json()
        self.assertIn(body["current"], ("formal", "temp"))
        self.assertEqual([e["key"] for e in body["entries"]], ["formal", "temp"])
        for entry in body["entries"]:
            self.assertIn("url", entry)
            self.assertIn("label", entry)

    def test_current_reflects_hms_environment(self):
        with patch.dict(os.environ, {"HMS_ENVIRONMENT": "formal"}):
            body = self.client.get("/api/environment/entries").json()
        self.assertEqual(body["current"], "formal")
        with patch.dict(os.environ, {"HMS_ENVIRONMENT": "temp"}):
            body = self.client.get("/api/environment/entries").json()
        self.assertEqual(body["current"], "temp")

    def test_launch_rejects_bad_key_without_spawning(self):
        with patch("backend.app.services.environment.subprocess.Popen") as popen:
            resp = self.client.post("/api/environment/launch", json={"entry": "rm -rf /"})
        self.assertEqual(resp.status_code, 422)
        popen.assert_not_called()

    def test_launch_rejects_extra_fields_without_spawning(self):
        with patch("backend.app.services.environment.subprocess.Popen") as popen:
            resp = self.client.post("/api/environment/launch",
                                    json={"entry": "temp", "data_dir": "C:/windows", "cmd": "del c:\\*"})
        self.assertEqual(resp.status_code, 422)
        popen.assert_not_called()

    def test_launch_rejects_missing_entry_field(self):
        with patch("backend.app.services.environment.subprocess.Popen") as popen:
            resp = self.client.post("/api/environment/launch", json={})
        self.assertEqual(resp.status_code, 422)
        popen.assert_not_called()

    def test_launch_valid_entry_spawns_fixed_script(self):
        with patch.dict(os.environ, {"HMS_ENVIRONMENT": "formal", "HMS_DATA_DIR": "/leaked"}), \
                patch.object(env_service, "_probe_target", return_value=None), \
                patch.object(env_service, "_wait_for_target", return_value={"status": "ok"}), \
                patch("backend.app.services.environment.subprocess.Popen") as popen:
            resp = self.client.post("/api/environment/launch", json={"entry": "temp"})
        self.assertEqual(resp.status_code, 200, resp.text)
        body = resp.json()
        self.assertTrue(body["launched"])
        self.assertEqual(body["url"], "http://127.0.0.1:18082")
        popen.assert_called_once()
        _, kwargs = popen.call_args
        self.assertNotIn("HMS_DATA_DIR", kwargs["env"])
        self.assertNotIn("HMS_ENVIRONMENT", kwargs["env"])

    def test_launch_to_already_running_target_is_noop(self):
        with patch.dict(os.environ, {"HMS_ENVIRONMENT": "temp"}), \
                patch.object(env_service, "_probe_target", return_value={"status": "ok"}), \
                patch("backend.app.services.environment.subprocess.Popen") as popen:
            resp = self.client.post("/api/environment/launch", json={"entry": "formal"})
        self.assertEqual(resp.status_code, 200, resp.text)
        self.assertFalse(resp.json()["launched"])
        popen.assert_not_called()

    def test_launch_conflict_returns_409_without_spawning(self):
        with patch("backend.app.services.environment.subprocess.Popen") as popen, \
                patch.object(env_service, "launch_environment",
                             side_effect=EnvironmentConflict("目标端口已被其他环境占用")):
            resp = self.client.post("/api/environment/launch", json={"entry": "temp"})
        self.assertEqual(resp.status_code, 409, resp.text)
        popen.assert_not_called()

    def test_cross_origin_only_allows_readonly_health(self):
        other = {"Origin": "http://127.0.0.1:18094"}
        health = self.client.get("/api/health", headers=other)
        self.assertEqual(health.status_code, 200)
        self.assertEqual(health.headers.get("Access-Control-Allow-Origin"), other["Origin"])
        self.assertEqual(self.client.get("/api/entities", headers=other).status_code, 403)
        self.assertEqual(self.client.post("/api/environment/launch", json={"entry": "temp"},
                                          headers=other).status_code, 403)
        preflight = self.client.options("/api/health", headers=other)
        self.assertEqual(preflight.status_code, 204)
        self.assertEqual(preflight.headers.get("Access-Control-Allow-Methods"), "GET, OPTIONS")


def _free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _pick_confirmed_free_port():
    for _ in range(50):
        port = _free_port()
        if not env_service._port_listening("127.0.0.1", port):
            return port
    raise RuntimeError("无法找到空闲端口")


class _CannedHealthHandler(BaseHTTPRequestHandler):
    payload = None
    status = 200

    def do_GET(self):
        body = self.payload
        if isinstance(body, (dict, list)):
            data = json.dumps(body).encode("utf-8")
            ctype = "application/json"
        else:
            data = str(body).encode("utf-8") if body is not None else b""
            ctype = "text/plain"
        self.send_response(self.status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


def _start_canned_server(payload, status=200):
    port = _pick_confirmed_free_port()
    handler = type("CannedH", (_CannedHealthHandler,), {"payload": payload, "status": status})
    server = ThreadingHTTPServer(("127.0.0.1", port), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    for _ in range(100):
        try:
            with socket.socket() as s:
                s.connect(("127.0.0.1", port))
                break
        except OSError:
            time.sleep(0.01)
    return server, port, thread


def _stop_canned_server(server, thread):
    server.shutdown()
    server.server_close()
    thread.join(timeout=2)


class EnvironmentProbeIdentityTests(unittest.TestCase):
    """Real-socket verification of target identity before switching.

    All servers bind 127.0.0.1 on auto-assigned free ports, so the production
    fixed ports (8000 / 18082) and the protected databases are never touched.
    """

    def test_free_port_probes_none_and_launches(self):
        port = _pick_confirmed_free_port()
        self.assertIsNone(env_service._probe_target(f"http://127.0.0.1:{port}", "temp"))
        with patch.dict(os.environ, {"HMS_TEMP_PORT": str(port)}), \
                patch.object(env_service, "_wait_for_target", return_value={"status": "ok"}), \
                patch("backend.app.services.environment.subprocess.Popen") as popen:
            result = env_service.launch_environment("temp", "formal")
        self.assertTrue(result["launched"])
        self.assertEqual(result["reason"], "started")
        popen.assert_called_once()

    def test_correct_identity_is_already_running(self):
        expected = str(_expected_temp_data_dir())
        server, port, thread = _start_canned_server(
            {"version": VERSION, "mode": "temp", "data_mode": "custom", "data_dir": expected})
        try:
            probe = env_service._probe_target(f"http://127.0.0.1:{port}", "temp", expected)
            self.assertEqual(probe["status"], "ok")
            with patch.dict(os.environ, {"HMS_TEMP_PORT": str(port)}), \
                    patch("backend.app.services.environment.subprocess.Popen") as popen:
                result = env_service.launch_environment("temp", "formal")
            self.assertFalse(result["launched"])
            self.assertEqual(result["reason"], "already_running")
            popen.assert_not_called()
        finally:
            _stop_canned_server(server, thread)

    def test_wrong_database_path_conflicts(self):
        expected = str(_expected_temp_data_dir())
        server, port, thread = _start_canned_server(
            {"version": VERSION, "mode": "temp", "data_mode": "custom",
             "data_dir": str(ROOT.parent / "Runtime" / "DevData" / "__mismatch__")})
        try:
            with self.assertRaises(EnvironmentConflict):
                env_service._probe_target(f"http://127.0.0.1:{port}", "temp", expected)
            with patch.dict(os.environ, {"HMS_TEMP_PORT": str(port),
                                         "HMS_TEMP_DATA_DIR": expected}), \
                    patch("backend.app.services.environment.subprocess.Popen") as popen:
                with self.assertRaises(EnvironmentConflict):
                    env_service.launch_environment("temp", "formal")
            popen.assert_not_called()
        finally:
            _stop_canned_server(server, thread)

    def test_missing_database_path_conflicts(self):
        server, port, thread = _start_canned_server(
            {"version": VERSION, "mode": "temp", "data_mode": "custom"})
        try:
            with self.assertRaises(EnvironmentConflict):
                env_service._probe_target(
                    f"http://127.0.0.1:{port}", "temp",
                    str(_expected_temp_data_dir()))
        finally:
            _stop_canned_server(server, thread)

    def test_wait_for_target_detects_startup_failure_and_timeout(self):
        target = env_service.environment_entries()["temp"]
        dead = type("DeadProc", (), {"returncode": 3, "poll": lambda self: 3})()
        with self.assertRaises(RuntimeError) as ctx:
            env_service._wait_for_target(target, dead, timeout=1)
        self.assertIn("启动失败", str(ctx.exception))
        alive = type("AliveProc", (), {"returncode": None, "poll": lambda self: None})()
        with patch.object(env_service, "_probe_target", return_value=None), \
                patch.object(env_service.time, "sleep"):
            with self.assertRaises(RuntimeError) as ctx:
                env_service._wait_for_target(target, alive, timeout=0.01)
        self.assertIn("启动超时", str(ctx.exception))
        with patch.object(env_service, "_probe_target", return_value={"status": "ok"}):
            self.assertEqual(env_service._wait_for_target(target, alive, timeout=1)["status"], "ok")

    def test_wrong_environment_on_target_port_conflicts(self):
        server, port, thread = _start_canned_server({"version": VERSION, "mode": "formal", "data_mode": "shared"})
        try:
            with self.assertRaises(EnvironmentConflict):
                env_service._probe_target(f"http://127.0.0.1:{port}", "temp")
            with patch.dict(os.environ, {"HMS_TEMP_PORT": str(port)}), \
                    patch("backend.app.services.environment.subprocess.Popen") as popen:
                with self.assertRaises(EnvironmentConflict):
                    env_service.launch_environment("temp", "formal")
            popen.assert_not_called()
        finally:
            _stop_canned_server(server, thread)

    def test_non_project_service_on_target_port_conflicts(self):
        server, port, thread = _start_canned_server({"version": "1.2.3", "mode": "temp"})
        try:
            with self.assertRaises(EnvironmentConflict):
                env_service._probe_target(f"http://127.0.0.1:{port}", "temp")
            with patch.dict(os.environ, {"HMS_TEMP_PORT": str(port)}), \
                    patch("backend.app.services.environment.subprocess.Popen") as popen:
                with self.assertRaises(EnvironmentConflict):
                    env_service.launch_environment("temp", "formal")
            popen.assert_not_called()
        finally:
            _stop_canned_server(server, thread)

    def test_non_json_response_conflicts(self):
        server, port, thread = _start_canned_server("<html>not hms</html>")
        try:
            with self.assertRaises(EnvironmentConflict):
                env_service._probe_target(f"http://127.0.0.1:{port}", "temp")
        finally:
            _stop_canned_server(server, thread)

    def test_health_404_on_occupied_port_conflicts(self):
        server, port, thread = _start_canned_server("not found", status=404)
        try:
            with self.assertRaises(EnvironmentConflict):
                env_service._probe_target(f"http://127.0.0.1:{port}", "temp")
        finally:
            _stop_canned_server(server, thread)


if __name__ == "__main__":
    unittest.main(verbosity=2)

