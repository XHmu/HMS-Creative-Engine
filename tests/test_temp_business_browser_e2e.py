"""Real browser business loop for temporary definition data (isolated port/DB).

Starts the real FastAPI app on an unused port with an isolated copy of the
42,606-asset full-book temp database, materializes through the HTTP endpoint,
then drives real Chromium through the business pages. Never touches 18082,
the reserved Integration audit database, or the formal database.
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
import urllib.error
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
SOURCE_DB = ROOT.parent / "HMS-Temp-Data" / "HMS-DATA-ENGINE-004-verify" / "hms.db"
CHROMIUM = os.environ.get("CHROMIUM_PATH") or (
    r"C:\Users\XHmu\AppData\Local\ms-playwright\chromium-1260\chrome-win64\chrome.exe")
PORT = 18118


def _port_free(port):
    with socket.socket() as s:
        return s.connect_ex(("127.0.0.1", port)) != 0


def _http(base, path, method="GET", payload=None):
    data = json.dumps(payload, ensure_ascii=False).encode() if payload is not None else None
    req = urllib.request.Request(base + path, data=data, method=method,
                                 headers={"content-type": "application/json"} if data else {})
    with urllib.request.urlopen(req, timeout=15) as r:
        return json.load(r)


class TempBusinessBrowserE2E(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not _port_free(PORT):
            raise RuntimeError(f"端口 {PORT} 被占用，请改用其他隔离端口")
        cls._tmp = tempfile.TemporaryDirectory()
        cls.data_dir = Path(cls._tmp.name)
        shutil.copy2(SOURCE_DB, cls.data_dir / "hms.db")
        env = {**os.environ, "HMS_DATA_DIR": str(cls.data_dir), "HMS_ENVIRONMENT": "temp",
               "HMS_UI_PORT": str(PORT), "PYTHONUTF8": "1"}
        cls.proc = subprocess.Popen(
            [sys.executable, "-B", "-m", "uvicorn", "tests._schema9_catalog_server:app",
             "--host", "127.0.0.1", "--port", str(PORT)],
            cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        cls.base = f"http://127.0.0.1:{PORT}"
        for _ in range(150):
            if cls.proc.poll() is not None:
                raise RuntimeError(f"服务启动失败 exit={cls.proc.returncode}")
            try:
                health = _http(cls.base, "/api/health")
                if health.get("status") == "ok":
                    cls.health = health
                    break
            except (OSError, urllib.error.URLError):
                time.sleep(.1)
        else:
            cls.proc.kill()
            raise RuntimeError("服务未就绪")
        cls.materialized = _http(cls.base, "/api/v2/temp-business/materialize", "POST")

    @classmethod
    def tearDownClass(cls):
        cls.proc.terminate()
        try:
            cls.proc.wait(timeout=8)
        except subprocess.TimeoutExpired:
            cls.proc.kill()
        cls._tmp.cleanup()

    def test_real_browser_candidate_business_loop(self):
        self.assertEqual(self.health["mode"], "temp")
        self.assertEqual(self.materialized["raw_candidate_assets"], 5801)
        self.assertEqual(self.materialized["temporary_entities"], 3523)
        self.assertEqual(self.materialized["candidate_view_records"], 448)
        self.assertEqual(self.materialized["pending_or_unmapped"], 1830)
        with sync_playwright() as p:
            browser = p.chromium.launch(executable_path=CHROMIUM)
            page = browser.new_page()
            try:
                page.goto(self.base, wait_until="networkidle")
                self.assertIn("临时环境", page.locator("header").inner_text())
                # Main business page reads candidate entities from /api/entities.
                page.get_by_role("button", name="全部资料").click()
                table = page.locator("section.box table")
                table.wait_for(state="visible")
                self.assertIn("cand_asset_", table.inner_text())
                # Character tab filters to candidate + existing character entities.
                page.get_by_role("button", name="人物", exact=True).first.click()
                char_rows = page.locator("section.box table tbody tr").count()
                self.assertGreater(char_rows, 0)
                # Skill tab shows candidate skill/specialty/talent/knowledge/power definitions.
                page.get_by_role("button", name="技能", exact=True).first.click()
                skill_rows = page.locator("section.box table tbody tr").count()
                self.assertGreater(skill_rows, 0)
                # Open one candidate detail: candidate banner must render without crash.
                page.locator("section.box table tbody tr button").first.click()
                banner = page.get_by_text("临时候选业务资料")
                banner.wait_for(state="visible")
                self.assertIn("来源候选资产 a_", banner.inner_text())
                self.assertIn("未审核 · proposed", banner.inner_text())
                self.assertIn("待确认", page.locator("section.box.form").inner_text())
                # Schema 9 catalog facets expose entity business categories.
                page.get_by_role("button", name="Schema 9 目录").click()
                facet = page.locator("details.inset").filter(has_text="分类浏览与计数").first
                facet.wait_for(state="visible")
                facet.get_by_text("机械图纸").wait_for(state="visible", timeout=15000)
                # API category filter contract (blueprint/item are read-only views).
                blueprint = _http(self.base, "/api/v2/temp-business/candidate-view?business_category=blueprint&limit=50")
                self.assertEqual(blueprint["total"], 37)
                knowledge = _http(self.base, "/api/v2/entities?business_category=profession_knowledge&limit=50")
                self.assertEqual(knowledge["total"], 112)
                status = _http(self.base, "/api/v2/temp-business/status")
                self.assertEqual(status["temporary_entities"], 3523)
                self.assertEqual(status["valid_associations"], 3443)
            finally:
                browser.close()


if __name__ == "__main__":
    unittest.main()
