"""Combined HMS-DATA-ENGINE-005 unified integration browser + data loop.

Isolated copy of the 42,606-asset full-book temp DB, isolated port 18122
(never 18082 or 18118), Task A via HTTP materialize, Task B via CLI, then
real Chromium verification of 韩萧 candidate business record, snapshot
SNAP-HANXIAO-001, narrative events/possessions, category separation and
provenance. Screenshots are written to HMS-Temp-Data (outside Git tree).
"""
import json
import os
import shutil
import socket
import sqlite3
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
SHOT_DIR = ROOT.parent / "HMS-Temp-Data" / "HMS-DATA-ENGINE-005-integration-verify"
CHROMIUM = os.environ.get("CHROMIUM_PATH") or (
    r"C:\Users\XHmu\AppData\Local\ms-playwright\chromium-1260\chrome-win64\chrome.exe")
PORT = 18122
HANXIAO_QUERY = (
    "SELECT id FROM entities WHERE entity_type='character' AND name='韩萧' "
    "AND json_extract(metadata,'$.source')='snapshot_resolution' ORDER BY id LIMIT 1")


def _port_free(port):
    with socket.socket() as s:
        return s.connect_ex(("127.0.0.1", port)) != 0


def _http(base, path, method="GET", payload=None):
    data = json.dumps(payload, ensure_ascii=False).encode() if payload is not None else None
    req = urllib.request.Request(base + path, data=data, method=method,
                                 headers={"content-type": "application/json"} if data else {})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.load(r)


def _start_server(data_dir, port, env_extra=None):
    env = {**os.environ, "HMS_DATA_DIR": str(data_dir), "HMS_ENVIRONMENT": "temp",
           "HMS_UI_PORT": str(port), "PYTHONUTF8": "1", **(env_extra or {})}
    proc = subprocess.Popen(
        [sys.executable, "-B", "-m", "uvicorn", "tests._schema9_catalog_server:app",
         "--host", "127.0.0.1", "--port", str(port)],
        cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    base = f"http://127.0.0.1:{port}"
    for _ in range(150):
        if proc.poll() is not None:
            raise RuntimeError(f"server failed exit={proc.returncode}")
        try:
            health = _http(base, "/api/health")
            if health.get("status") == "ok":
                return proc, base, health
        except (OSError, urllib.error.URLError):
            time.sleep(.1)
    proc.kill()
    raise RuntimeError("server not ready")


class DataEngine005IntegrationE2E(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not _port_free(PORT):
            raise RuntimeError(f"port {PORT} busy")
        cls._tmp = tempfile.TemporaryDirectory()
        cls.data_dir = Path(cls._tmp.name)
        cls.db = cls.data_dir / "hms.db"
        shutil.copy2(SOURCE_DB, cls.db)
        SHOT_DIR.mkdir(parents=True, exist_ok=True)
        cls.proc, cls.base, cls.health = _start_server(cls.data_dir, PORT)
        cls.task_a = _http(cls.base, "/api/v2/temp-business/materialize", "POST")
        cli = subprocess.run(
            [sys.executable, "-B", "tools/map_candidate_characters.py", "--db", str(cls.db)],
            cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace")
        if cli.returncode != 0:
            raise RuntimeError(f"Task B CLI failed: {cli.stdout[-1000:]} {cli.stderr[-1000:]}")
        cls.task_b = cli.stdout
        with sqlite3.connect(f"file:{cls.db}?mode=ro", uri=True) as c:
            row = c.execute(HANXIAO_QUERY).fetchone()
            if not row:
                raise RuntimeError("韩萧 snapshot-resolved candidate entity missing")
            cls.hanxiao_eid = row[0]

    @classmethod
    def tearDownClass(cls):
        cls.proc.terminate()
        try:
            cls.proc.wait(timeout=8)
        except subprocess.TimeoutExpired:
            cls.proc.kill()
        cls._tmp.cleanup()

    def test_01_data_and_category_contract(self):
        self.assertEqual(self.health["version"], "0.8.2-dev")
        self.assertEqual(self.health["mode"], "temp")
        self.assertEqual(self.task_a["raw_candidate_assets"], 5801)
        self.assertEqual(self.task_a["mapped_business_records"], 3523)
        self.assertEqual(self.task_a["temporary_entities"], 3523)
        self.assertEqual(self.task_a["candidate_view_records"], 448)
        self.assertEqual(self.task_a["valid_associations"], 3443)
        self.assertEqual(self.task_a["pending_or_unmapped"], 1830)
        # Category separation: profession_knowledge / skill / specialty / blueprint.
        self.assertEqual(_http(self.base, "/api/v2/entities?business_category=profession_knowledge")["total"], 112)
        self.assertEqual(_http(self.base, "/api/v2/entities?business_category=specialty")["total"], 269)
        self.assertEqual(_http(self.base, "/api/v2/entities?business_category=skill")["total"], 256)
        self.assertEqual(_http(self.base, "/api/v2/temp-business/candidate-view?business_category=blueprint")["total"], 37)
        know = _http(self.base, "/api/v2/entities?business_category=profession_knowledge&limit=5")["items"]
        self.assertTrue(all(x["ability_kind"] == "knowledge" and x["canon_status"] == "proposed" for x in know))
        # 韩萧 real candidate record, snapshot, events, possessions, provenance.
        han = _http(self.base, f"/api/entities/{self.hanxiao_eid}")
        self.assertEqual(han["name"], "韩萧")
        self.assertEqual(han["canon_status"], "proposed")
        self.assertEqual(han["source_type"], "canon")
        snaps = _http(self.base, f"/api/characters/{self.hanxiao_eid}/snapshots")
        self.assertTrue(any(s["name"] == "SNAP-HANXIAO-001" for s in snaps))
        events = _http(self.base, f"/api/v2/characters/{self.hanxiao_eid}/narrative-events?limit=200")
        self.assertGreater(events["total"], 0)
        pos = _http(self.base, f"/api/v2/characters/{self.hanxiao_eid}/narrative-possessions")
        self.assertGreater(len(pos["instances"]), 0)
        with sqlite3.connect(f"file:{self.db}?mode=ro", uri=True) as c:
            self.assertEqual(c.execute("PRAGMA integrity_check").fetchone()[0], "ok")
            self.assertEqual(c.execute("PRAGMA foreign_key_check").fetchall(), [])
            self.assertEqual(c.execute("SELECT count(*) FROM staging_assets").fetchone()[0], 42606)
            # 韩萧's own candidate asset carries no source_refs; traceability is the
            # import_lineage row back to the original staging asset + chapter evidence
            # on the snapshot / narrative events mapped by Task B.
            self.assertGreater(c.execute("SELECT count(*) FROM import_lineage WHERE target_id=?", (self.hanxiao_eid,)).fetchone()[0], 0)
            self.assertGreater(c.execute("SELECT count(*) FROM entity_sources WHERE entity_id LIKE 'cand_%'").fetchone()[0], 0)
            snap = c.execute("SELECT chapter,evidence FROM character_snapshots WHERE character_id=? AND name='SNAP-HANXIAO-001'", (self.hanxiao_eid,)).fetchone()
            self.assertIsNotNone(snap)
            self.assertEqual(snap[0], 1)
            self.assertGreater(c.execute("SELECT count(*) FROM character_snapshots WHERE character_id=?", (self.hanxiao_eid,)).fetchone()[0], 0)
            # Explicit possession/event references resolve to real candidate definition entities.
            poss = c.execute("SELECT definition_id FROM narrative_possessions WHERE character_id=?", (self.hanxiao_eid,)).fetchall()
            self.assertGreater(len(poss), 0)
            for (definition_id,) in poss:
                row = c.execute("SELECT id,canon_status FROM entities WHERE id=?", (definition_id,)).fetchone()
                self.assertIsNotNone(row, definition_id)
                self.assertEqual(row[1], "proposed")
            self.assertGreater(c.execute("SELECT count(*) FROM narrative_events e JOIN narrative_event_participants p ON p.event_id=e.id WHERE p.entity_id=? AND e.chapter IS NOT NULL", (self.hanxiao_eid,)).fetchone()[0], 0)
            self.assertEqual(c.execute("SELECT count(*) FROM growth_events WHERE character_id=?", (self.hanxiao_eid,)).fetchone()[0], 0)
            self.assertEqual(c.execute("SELECT review_status FROM narrative_events WHERE review_status='unreviewed' LIMIT 1").fetchone()[0], "unreviewed")
            self.assertGreater(c.execute("SELECT count(*) FROM source_references").fetchone()[0], 3700)

    def test_02_real_browser_business_loop(self):
        with sync_playwright() as p:
            browser = p.chromium.launch(executable_path=CHROMIUM)
            page = browser.new_page(viewport={"width": 1440, "height": 1000})
            try:
                page.goto(self.base, wait_until="networkidle")
                self.assertIn("临时环境", page.locator("header").inner_text())
                # Dashboard counts show candidate entities; search 韩萧 in 全部资料.
                page.get_by_role("button", name="全部资料").click()
                page.get_by_placeholder("搜索名称、别名或简介").fill("韩萧")
                page.locator("section.box table tbody tr").first.wait_for(state="visible")
                self.assertIn("韩萧", page.locator("section.box table").inner_text())
                # Open 韩萧 candidate entity directly from the 全部资料 list.
                page.get_by_role("button", name="全部资料").click()
                page.get_by_placeholder("搜索名称、别名或简介").fill("韩萧")
                row = page.locator("section.box table tbody tr").filter(has_text=self.hanxiao_eid)
                row.get_by_role("button", name="查看 / 编辑").first.click()
                banner = page.get_by_text("临时候选业务资料")
                banner.wait_for(state="visible", timeout=15000)
                self.assertIn("未审核 · proposed", banner.inner_text())
                self.assertIn("待确认", page.locator("section.box.form").first.inner_text())
                # Real canonical snapshot + candidate timeline/possessions with linked definitions.
                page.get_by_text("候选成长事件").wait_for(state="visible", timeout=15000)
                main_text = page.locator("main").inner_text()
                self.assertIn("候选拥有物", main_text)
                self.assertIn("SNAP-HANXIAO-001", main_text)
                self.assertIn("天生械灵", main_text)
                self.assertIn("皇者机甲", main_text)
                page.screenshot(path=str(SHOT_DIR / "hanxiao-detail.png"), full_page=True)
                # Schema 9 catalog facets and category labels.
                page.get_by_role("button", name="Schema 9 目录").click()
                facet = page.locator("details.inset").filter(has_text="分类浏览与计数").first
                facet.get_by_text("机械图纸").wait_for(state="visible", timeout=15000)
                self.assertIn("职业知识", facet.inner_text())
                page.screenshot(path=str(SHOT_DIR / "schema9-catalog.png"), full_page=True)
            finally:
                browser.close()

    def test_03_restart_startup_validator(self):
        """Both Task A+B results survive server restart (main.check passes)."""
        proc, base, health = _start_server(self.data_dir, PORT)
        try:
            self.assertEqual(health["status"], "ok")
            self.assertEqual(health["version"], "0.8.2-dev")
            self.assertEqual(_http(base, "/api/v2/temp-business/status")["temporary_entities"], 3523)
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=8)
            except subprocess.TimeoutExpired:
                proc.kill()


if __name__ == "__main__":
    unittest.main()
