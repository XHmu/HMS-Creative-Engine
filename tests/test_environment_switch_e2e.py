"""Real-browser e2e for HMS-WORK-002: environment detection and switching.

Runs two servers on independent ports (18110 / 18111) so real servers on 8000
and 18082 are never disturbed, each with its own throwaway HMS_DATA_DIR / test
shared data dir. Both servers advertise the e2e ports and expected database
paths via HMS_FORMAL_PORT / HMS_TEMP_PORT / HMS_FORMAL_DATA_DIR /
HMS_TEMP_DATA_DIR so the switch UI navigates between them instead of the
production fixed ports. The formal/temp production databases are never touched.
"""
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
TEMP_PORT = int(os.environ.get("HMS_E2E_ENV_TEMP_PORT", "18110"))
FORMAL_PORT = int(os.environ.get("HMS_E2E_ENV_FORMAL_PORT", "18111"))
CHROMIUM = os.environ.get("CHROMIUM_PATH")
SHOTS = Path(os.environ.get(
    "HMS_E2E_SHOT_DIR",
    str(ROOT.parent / "Runtime" / "TestTemp" / "CodeBuddy-env-e2e" / "e2e-screenshots")))

SERVERS = {}
TMP_DIRS = []


def _port_free(port):
    with socket.socket() as s:
        return s.connect_ex(("127.0.0.1", port)) != 0


def _prepare_shared_db(data_dir):
    """Copy the pilot batch DB into a throwaway shared-mode directory.

    Never reads or writes the protected data/hms.db or the pilot source itself.
    """
    source = ROOT.parent / "Staging" / "batches" / "pilot-001-100" / "data" / "hms.db"
    shutil.copyfile(source, Path(data_dir) / "hms.db")


def _start_server(data_dir, port, mode, temp_data_dir, formal_data_dir):
    for p in (TEMP_PORT, FORMAL_PORT):
        if p == port and not _port_free(p):
            raise RuntimeError(f"端口 {p} 被占用，请先释放")
    env = {**os.environ,
           "HMS_ENVIRONMENT": mode,
           "HMS_UI_PORT": str(port),
           "HMS_TEMP_PORT": str(TEMP_PORT), "HMS_FORMAL_PORT": str(FORMAL_PORT),
           "HMS_TEMP_DATA_DIR": str(temp_data_dir),
           "HMS_FORMAL_DATA_DIR": str(formal_data_dir),
           "PYTHONUTF8": "1",
           "PLAYWRIGHT_BROWSERS_PATH": os.environ.get("PLAYWRIGHT_BROWSERS_PATH", "")}
    if mode == "formal":
        _prepare_shared_db(data_dir)
        env["HMS_E2E_SHARED_DATA_DIR"] = str(data_dir)
    else:
        env["HMS_DATA_DIR"] = str(data_dir)
    proc = subprocess.Popen([sys.executable, "-B", "-m", "uvicorn", "tests._schema9_catalog_server:app",
                             "--host", "127.0.0.1", "--port", str(port)], cwd=ROOT, env=env)
    base = f"http://127.0.0.1:{port}"
    for _ in range(200):
        if proc.poll() is not None:
            raise RuntimeError(f"{mode} 服务启动失败 (exit {proc.returncode})")
        try:
            with urlopen(base + "/api/health", timeout=.5) as r:
                health = json.load(r)
        except OSError:
            time.sleep(.1)
            continue
        assert health["data_mode"] == ("shared" if mode == "formal" else "custom")
        assert health["mode"] == mode
        assert Path(health["data_dir"]).resolve() == Path(data_dir).resolve()
        break
    else:
        raise RuntimeError(f"{mode} 服务未就绪")
    return proc, base


def _http_json(base, path, obj=None):
    data = json.dumps(obj, ensure_ascii=False).encode() if obj is not None else None
    req = Request(base + path, data=data,
                  headers={"content-type": "application/json"} if data else {},
                  method="POST" if data else "GET")
    try:
        with urlopen(req, timeout=8) as r:
            return r.status, json.load(r)
    except HTTPError as e:
        body = e.read().decode("utf-8", "replace")
        try:
            return e.code, json.loads(body)
        except Exception:
            return e.code, body


class EnvironmentSwitchE2ETests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        SHOTS.mkdir(parents=True, exist_ok=True)
        cls.temp_dir = tempfile.TemporaryDirectory()
        cls.formal_dir = tempfile.TemporaryDirectory()
        TMP_DIRS.extend([cls.temp_dir, cls.formal_dir])
        cls.temp_proc, cls.temp_base = _start_server(
            cls.temp_dir.name, TEMP_PORT, "temp", cls.temp_dir.name, cls.formal_dir.name)
        cls.formal_proc, cls.formal_base = _start_server(
            cls.formal_dir.name, FORMAL_PORT, "formal", cls.temp_dir.name, cls.formal_dir.name)
        SERVERS[TEMP_PORT] = cls.temp_proc
        SERVERS[FORMAL_PORT] = cls.formal_proc

    @classmethod
    def tearDownClass(cls):
        for proc in SERVERS.values():
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except Exception:
                proc.kill()
        SERVERS.clear()
        for d in TMP_DIRS:
            try:
                d.cleanup()
            except Exception:
                pass

    def _browser(self):
        p = sync_playwright().start()
        self.addCleanup(p.stop)
        browser = p.chromium.launch(executable_path=CHROMIUM)
        self.addCleanup(browser.close)
        page = browser.new_page()
        page.set_default_timeout(15000)
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        return page, errors

    def _open_settings(self, page, base):
        page.goto(base)
        page.get_by_role("button", name="系统设置").click()
        page.get_by_text("环境状态（只读）", exact=False).wait_for()

    def test_entries_advertise_e2e_ports_and_current_mode(self):
        status, body = _http_json(self.temp_base, "/api/environment/entries")
        self.assertEqual(status, 200)
        self.assertEqual(body["current"], "temp")
        keys = [e["key"] for e in body["entries"]]
        self.assertEqual(keys, ["formal", "temp"])
        by_key = {e["key"]: e for e in body["entries"]}
        self.assertEqual(by_key["temp"]["url"], f"http://127.0.0.1:{TEMP_PORT}")
        self.assertEqual(by_key["formal"]["url"], f"http://127.0.0.1:{FORMAL_PORT}")
        status, body = _http_json(self.formal_base, "/api/environment/entries")
        self.assertEqual(body["current"], "formal")
        self.assertEqual(Path(by_key["temp"]["data_dir"]).resolve(),
                         Path(self.temp_dir.name).resolve())
        self.assertEqual(Path(by_key["formal"]["data_dir"]).resolve(),
                         Path(self.formal_dir.name).resolve())

    def test_cross_origin_business_api_rejected(self):
        req = Request(self.formal_base + "/api/health",
                      headers={"Origin": self.temp_base})
        with urlopen(req, timeout=5) as r:
            self.assertEqual(r.status, 200)
            self.assertEqual(r.headers.get("Access-Control-Allow-Origin"), self.temp_base)
        for path in ("/api/entities", "/api/environment/entries"):
            req = Request(self.formal_base + path, headers={"Origin": self.temp_base})
            with self.assertRaises(HTTPError) as ctx:
                urlopen(req, timeout=5)
            self.assertEqual(ctx.exception.code, 403)

    def test_launch_rejects_arbitrary_entry(self):
        status, body = _http_json(self.temp_base, "/api/environment/launch", {"entry": "calc.exe"})
        self.assertEqual(status, 422)
        status, body = _http_json(self.temp_base, "/api/environment/launch",
                                  {"entry": "temp", "script": "C:/evil.bat"})
        self.assertEqual(status, 422)

    def test_browser_detects_temp_and_switches_to_formal(self):
        page, errors = self._browser()
        self._open_settings(page, self.temp_base)
        page.locator(".env-badge.temp").wait_for()
        page.get_by_text("当前环境：临时环境", exact=False).wait_for()
        page.screenshot(path=str(SHOTS / "01-temp-detection.png"), full_page=True)
        # The other (formal) entry exposes exactly one switch button; no free-form
        # command input is rendered anywhere in the settings panel.
        switch_btn = page.locator(".env-entry").filter(has_text="正式环境").get_by_role("button", name="启动并切换")
        self.assertEqual(switch_btn.count(), 1)
        self.assertEqual(page.locator('input[placeholder*="命令"]').count(), 0)
        switch_btn.click()
        page.wait_for_url(f"{self.formal_base}/**", timeout=20000)
        page.goto(self.formal_base)
        self._open_settings(page, self.formal_base)
        page.locator(".env-badge.formal").wait_for()
        page.get_by_text("当前环境：正式环境", exact=False).wait_for()
        page.screenshot(path=str(SHOTS / "02-formal-after-switch.png"), full_page=True)
        # From formal, the switchable entry is temp (one button), not a command field.
        self.assertEqual(page.locator(".env-entry").filter(has_text="临时环境").get_by_role("button", name="启动并切换").count(), 1)
        assert not errors, errors

    def test_formal_database_is_not_the_temp_one(self):
        temp_health = _http_json(self.temp_base, "/api/health")[1]
        formal_health = _http_json(self.formal_base, "/api/health")[1]
        self.assertNotEqual(temp_health["data_dir"], formal_health["data_dir"])
        self.assertTrue(Path(temp_health["data_dir"]).is_absolute())
        self.assertTrue(Path(formal_health["data_dir"]).is_absolute())


if __name__ == "__main__":
    unittest.main(verbosity=2)
