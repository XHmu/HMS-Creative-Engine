"""Real end-to-end browser tests for the Schema 9 catalog.

Unlike test_schema9_catalog_ui.py (which intercepts every /api/v2 call with mock
data), this module runs the *real* FastAPI server against a throwaway Schema 9
database migrated from the read-only Schema 8 pilot fixture, and drives the real
frontend in Chromium. Staging assets are inserted directly (there is no v2 write
API to create them); one observation is created through the real POST endpoint so
the evidence drill-down can be exercised. The formal/production database is never
touched.

Acceptance coverage: 连续审核(1)、多次修订(2)、字段类型保留(3)、renameKey冲突(4)、
观察→来源→来源详情(6)、原始payload不变(7)、正式环境禁写(8)、旧版导入不降级(9)。
异步乱序不串联(5)由 tests.test_schema9_catalog_ui 的确定性 Mock 延迟测试覆盖
（test_out_of_order_entity_detail_does_not_mix_data），真实端到端难以确定性触发。
多次修订后修订历史 UI 可见全部条目(2)在 test_multiple_revisions_accumulate 中断言。
截图默认写入运行目录（HMS_E2E_SCREENSHOTS=1 时才写入已提交的 docs 目录），并生成
screenshots-manifest.json 记录路径与 SHA256，避免重复运行污染工作区。
"""
import hashlib
import json
import os
import re
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from contextlib import closing
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from playwright.sync_api import sync_playwright
from tools.migrate_schema9_temp import copy_and_migrate

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT.parent / "Staging" / "batches" / "pilot-001-100" / "data" / "hms.db"
TEMP_PORT = int(os.environ.get("HMS_E2E_TEMP_PORT", "18092"))
FORMAL_PORT = int(os.environ.get("HMS_E2E_FORMAL_PORT", "18093"))
CHROMIUM = os.environ.get("CHROMIUM_PATH")
_DOCS_SHOTS = ROOT / "docs" / "review" / "HMS-PARALLEL-002-R1" / "screenshots"
# By default write verification screenshots to the runtime dir so repeated runs
# never dirty the committed docs/ tree. Set HMS_E2E_SCREENSHOTS=1 to write into
# the committed docs directory (delivery screenshots) instead.
if os.environ.get("HMS_E2E_SCREENSHOTS"):
    SHOTS = _DOCS_SHOTS
else:
    SHOTS = Path(os.environ.get(
        "HMS_E2E_SHOT_DIR",
        str(Path.home() / "orca" / "runtime" / "hms-trae-schema9" / "e2e-screenshots")))

SERVERS = {}
TMP_DIRS = []


def _port_free(port):
    with socket.socket() as s:
        return s.connect_ex(("127.0.0.1", port)) != 0


def _prepare_db(data_dir, with_staging=True):
    """Migrate the read-only Schema 8 fixture into a fresh Schema 9 DB and (optionally)
    insert reviewable staging assets. Returns (entity_id, source_id) from the fixture."""
    db = Path(data_dir) / "hms.db"
    copy_and_migrate(SOURCE, db)
    entity_id = source_id = None
    with closing(sqlite3.connect(db)) as c:
        entity_id = c.execute("SELECT id FROM entities ORDER BY id LIMIT 1").fetchone()[0]
        source_id = c.execute("SELECT id FROM source_references ORDER BY id LIMIT 1").fetchone()[0]
        if with_staging:
            pkg = "b" * 64
            c.execute(
                "INSERT INTO staging_packages(sha256,package_name,asset_schema,source_book_sha256,row_count,imported_at) "
                "VALUES(?,?,?,?,?,?)", (pkg, "e2e-fixture", "test", None, 6, "2026-12-31T00:00:00+00:00"))
            assets = [
                ("asset-r1", "e2e-batch", "lr1", {"name": "候选1"}, {}),
                ("asset-r2", "e2e-batch", "lr2", {"name": "候选2"}, {}),
                ("asset-r3", "e2e-batch", "lr3", {"name": "候选3"}, {}),
                ("asset-rev", "e2e-batch", "lrev", {"name": "多修订"}, {}),
                ("asset-orig", "e2e-batch", "lorig", {"name": "orig"}, {"name": "原始A1", "level": 5}),
                ("asset-types", "e2e-batch", "ltypes",
                 {"code": "00123", "flag": "true", "nil": "null", "big": "9007199254740993", "plain": "456"}, {}),
                ("asset-rk", "e2e-batch", "lrk", {"a": "va", "b": "vb"}, {}),
            ]
            for aid, unit, lid, cand, orig in assets:
                c.execute(
                    "INSERT INTO staging_assets(asset_id,package_sha256,unit,kind,local_id,chapters_json,"
                    "source_refs_json,reference_candidates_json,locator_json,original_payload_json,row_sha256) "
                    "VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                    (aid, pkg, unit, "candidate", lid, "[]", "[]", "[]", "{}",
                     json.dumps(orig, ensure_ascii=False), "a" * 64))
                c.execute(
                    "INSERT INTO staging_asset_revisions(asset_id,revision,candidate_json,disposition,reason,edited_by,edited_at) "
                    "VALUES(?,?,?,?,?,?,?)",
                    (aid, 1, json.dumps(cand, ensure_ascii=False), "unreviewed", None, "fixture", "2026-12-31T00:00:00+00:00"))
        c.commit()
    return entity_id, source_id


def _start_server(data_dir, port, mode):
    for p in (TEMP_PORT, FORMAL_PORT):
        if p == port and not _port_free(p):
            raise RuntimeError(f"端口 {p} 被占用，请先释放")
    env = {**os.environ, "HMS_DATA_DIR": str(data_dir), "HMS_ENVIRONMENT": mode,
           "HMS_UI_PORT": str(port), "PYTHONUTF8": "1",
           "PLAYWRIGHT_BROWSERS_PATH": os.environ.get("PLAYWRIGHT_BROWSERS_PATH", "")}
    proc = subprocess.Popen([sys.executable, "-B", "-m", "uvicorn", "tests._schema9_catalog_server:app",
                             "--host", "127.0.0.1", "--port", str(port)], cwd=ROOT, env=env)
    base = f"http://127.0.0.1:{port}"
    for _ in range(150):
        if proc.poll() is not None:
            raise RuntimeError(f"{mode} 服务启动失败 (exit {proc.returncode})")
        try:
            with urlopen(base + "/api/health", timeout=.5) as r:
                health = json.load(r)
        except OSError:
            time.sleep(.1)
            continue
        assert health["data_mode"] == "custom"
        break
    else:
        raise RuntimeError(f"{mode} 服务未就绪")
    return proc, base


def _http_json(base, path, obj=None, method=None):
    if obj is None:
        req = Request(base + path, method=method or "GET")
    else:
        data = json.dumps(obj, ensure_ascii=False).encode()
        req = Request(base + path, data=data, headers={"content-type": "application/json"},
                      method=method or "POST")
    try:
        with urlopen(req, timeout=8) as r:
            return r.status, json.load(r)
    except HTTPError as e:
        body = e.read().decode("utf-8", "replace")
        try:
            return e.code, json.loads(body)
        except Exception:
            return e.code, body


def _go_catalog(page, base):
    page.goto(base)
    page.get_by_role("button", name="Schema 9 目录").click()


def _open_staging(page, local_id):
    page.get_by_role("row").filter(has_text=local_id).get_by_role("button", name="查看").click()
    page.get_by_text("候选字段（可编辑）", exact=False).wait_for()


def _field_row(page, name):
    rows = page.locator(".inlineform")
    for i in range(rows.count()):
        inp = rows.nth(i).locator('input[aria-label="字段名"]')
        if inp.count() and inp.input_value() == name:
            return rows.nth(i)
    raise AssertionError(f"field row not found: {name}")


class Schema9CatalogE2ETests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        SHOTS.mkdir(parents=True, exist_ok=True)
        cls._shot_hashes = []
        cls.temp_dir = tempfile.TemporaryDirectory()
        cls.formal_dir = tempfile.TemporaryDirectory()
        TMP_DIRS.extend([cls.temp_dir, cls.formal_dir])
        cls.entity_id, cls.source_id = _prepare_db(cls.temp_dir.name, with_staging=True)
        _prepare_db(cls.formal_dir.name, with_staging=True)
        cls.temp_proc, cls.temp_base = _start_server(cls.temp_dir.name, TEMP_PORT, "temp")
        cls.formal_proc, cls.formal_base = _start_server(cls.formal_dir.name, FORMAL_PORT, "formal")
        SERVERS[TEMP_PORT] = cls.temp_proc
        SERVERS[FORMAL_PORT] = cls.formal_proc
        # Create one observation (with a source) through the real API for criterion 6.
        cls.obs_id = "e2e-obs-1"
        status, body = _http_json(cls.temp_base, "/api/v2/observations", {
            "id": cls.obs_id, "subject_entity_id": cls.entity_id, "predicate_key": "character.level",
            "value_kind": "number", "value_status": "known", "value": 42, "unit": "级",
            "assertion_kind": "inference", "review_status": "unreviewed",
            "sources": [{"source_id": cls.source_id, "field_path": "$", "evidence_role": "supports"}]})
        assert status in (200, 201), (status, body)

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
        if cls._shot_hashes:
            (SHOTS / "screenshots-manifest.json").write_text(
                json.dumps(cls._shot_hashes, ensure_ascii=False, indent=2), encoding="utf-8")

    def _browser(self):
        p = sync_playwright().start()
        self.addCleanup(p.stop)
        browser = p.chromium.launch(executable_path=CHROMIUM)
        self.addCleanup(browser.close)
        page = browser.new_page()
        page.set_default_timeout(10000)
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        return page, errors

    def _shot(self, page, name):
        path = SHOTS / name
        page.screenshot(path=str(path), full_page=True)
        type(self)._shot_hashes.append({
            "name": name, "path": str(path),
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest()})

    def test_overview_screenshot(self):
        page, errors = self._browser()
        _go_catalog(page, self.temp_base)
        page.get_by_text("临时环境", exact=False).wait_for()
        page.get_by_text("Schema 9 资料目录", exact=False).wait_for()
        self._shot(page, "01-overview-temp.png")
        page.get_by_text("临时审核资产", exact=False).first.wait_for()
        self._shot(page, "02-staging-list.png")
        assert not errors, errors

    def test_consecutive_review_three_assets(self):
        page, errors = self._browser()
        _go_catalog(page, self.temp_base)
        for i in range(1, 4):
            _open_staging(page, f"lr{i}")
            page.get_by_label("审核原因", exact=True).fill(f"已核验 {i}")
            btn = page.get_by_role("button", name="接受", exact=True)
            assert not btn.is_disabled()
            btn.click()
            page.get_by_text("审核已提交", exact=False).wait_for()
            assert not btn.is_disabled(), f"button stuck disabled after review #{i}"
            page.get_by_role("button", name="关闭").first.click()
        assert not errors, errors

    def test_multiple_revisions_accumulate(self):
        page, errors = self._browser()
        _go_catalog(page, self.temp_base)
        _open_staging(page, "lrev")
        for k in range(2):
            page.get_by_label("审核原因", exact=True).fill(f"第{k+1}次修订")
            page.get_by_role("button", name="待人工审核", exact=True).click()
            page.get_by_text("审核已提交", exact=False).wait_for()
        page.get_by_text("修订 3", exact=False).wait_for()
        page.get_by_text("修订历史 3", exact=False).wait_for()
        page.get_by_text("#3", exact=True).wait_for()
        self._shot(page, "03-multi-revision.png")
        status, body = _http_json(self.temp_base, "/api/v2/staging/assets/asset-rev/revisions")
        self.assertEqual(status, 200)
        self.assertEqual([r["revision"] for r in body["revisions"]], [1, 2, 3])
        assert not errors, errors

    def test_candidate_field_types_preserved(self):
        page, errors = self._browser()
        _go_catalog(page, self.temp_base)
        _open_staging(page, "ltypes")
        expectations = {"code": ("text", "00123"), "flag": ("text", "true"),
                        "nil": ("text", "null"), "big": ("text", "9007199254740993")}
        for k, (typ, raw) in expectations.items():
            row = _field_row(page, k)
            self.assertEqual(row.locator('select[aria-label="字段类型"]').input_value(), typ, k)
            self.assertEqual(row.locator('input[aria-label="字段值"]').input_value(), raw, k)
        _field_row(page, "code").locator('input[aria-label="字段值"]').fill("00456")
        page.get_by_label("审核原因", exact=True).fill("类型保留复核")
        page.get_by_role("button", name="待人工审核", exact=True).click()
        page.get_by_text("审核已提交", exact=False).wait_for()
        self.assertEqual(_field_row(page, "code").locator('select[aria-label="字段类型"]').input_value(), "text")
        self.assertEqual(_field_row(page, "code").locator('input[aria-label="字段值"]').input_value(), "00456")
        self.assertEqual(_field_row(page, "big").locator('input[aria-label="字段值"]').input_value(), "9007199254740993")
        self._shot(page, "04-field-types-preserved.png")
        assert not errors, errors

    def test_rename_key_conflict_blocks_and_preserves(self):
        page, errors = self._browser()
        _go_catalog(page, self.temp_base)
        _open_staging(page, "lrk")
        rows = page.locator(".inlineform")
        rows.nth(0).locator('input[aria-label="字段名"]').fill("b")
        page.get_by_text("已存在", exact=False).wait_for()
        self.assertEqual(rows.nth(0).locator('input[aria-label="字段值"]').input_value(), "va")
        self.assertEqual(rows.nth(1).locator('input[aria-label="字段名"]').input_value(), "b")
        self.assertEqual(rows.nth(1).locator('input[aria-label="字段值"]').input_value(), "vb")
        page.get_by_label("审核原因", exact=True).fill("x")
        page.get_by_role("button", name="待人工审核", exact=True).click()
        page.get_by_text("候选字段存在错误", exact=False).wait_for()
        assert not errors, errors

    def test_observation_evidence_drilldown(self):
        page, errors = self._browser()
        _go_catalog(page, self.temp_base)
        page.get_by_placeholder("名称或 ID").fill(self.entity_id)
        page.wait_for_timeout(500)
        page.get_by_role("row").filter(has_text=self.entity_id).get_by_role("button", name="查看详情").click()
        page.get_by_text(re.compile(r"观察记录\s+\d+")).wait_for()
        page.get_by_role("button", name="证据").first.click()
        page.get_by_role("button", name="来源详情").first.wait_for()
        page.get_by_role("button", name="来源详情").first.click()
        page.get_by_role("heading", name="来源详情").wait_for()
        self._shot(page, "05-evidence-drilldown.png")
        assert not errors, errors

    def test_patch_preserves_original_payload(self):
        before = _http_json(self.temp_base, "/api/v2/staging/assets/asset-orig")[1]["asset"]["original_payload"]
        self.assertEqual(before, {"name": "原始A1", "level": 5})
        status, body = _http_json(self.temp_base, "/api/v2/staging/assets/asset-orig",
                                  {"expected_revision": 1, "candidate": {"name": "已编辑", "code": "00123"},
                                   "disposition": "needs_review", "reason": "编辑不影响原始记录"}, "PATCH")
        self.assertEqual(status, 200, body)
        after = _http_json(self.temp_base, "/api/v2/staging/assets/asset-orig")[1]["asset"]["original_payload"]
        self.assertEqual(after, before)

    def test_formal_environment_hides_controls_and_blocks_writes(self):
        page, errors = self._browser()
        _go_catalog(page, self.formal_base)
        page.get_by_text("正式环境", exact=False).wait_for()
        page.get_by_role("row").filter(has_text="lr1").get_by_role("button", name="查看").click()
        page.get_by_text("候选字段（只读）", exact=False).wait_for()
        page.get_by_text("当前为正式环境，审核写入已禁用", exact=False).wait_for()
        self.assertEqual(page.get_by_role("button", name="接受", exact=True).count(), 0)
        self._shot(page, "06-formal-readonly.png")
        status, body = _http_json(self.formal_base, "/api/v2/staging/assets/asset-r1",
                                  {"expected_revision": 1, "candidate": {}, "disposition": "accepted", "reason": "x"}, "PATCH")
        self.assertEqual(status, 403, body)
        self.assertEqual(body["code"], 403)
        assert not errors, errors

    def test_legacy_import_does_not_downgrade_schema9(self):
        with closing(sqlite3.connect(Path(self.temp_dir.name) / "hms.db")) as c:
            before_version = c.execute("PRAGMA user_version").fetchone()[0]
            before_tables = c.execute(
                "SELECT count(*) FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'").fetchone()[0]
        status, _ = _http_json(self.temp_base, "/api/import?confirm=true",
                               {"format": "hms-foundation", "version": 7, "tables": {}})
        self.assertEqual(status, 409)
        with closing(sqlite3.connect(Path(self.temp_dir.name) / "hms.db")) as c:
            self.assertEqual(c.execute("PRAGMA user_version").fetchone()[0], before_version)
            after_tables = c.execute(
                "SELECT count(*) FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'").fetchone()[0]
        self.assertEqual(after_tables, before_tables)


if __name__ == "__main__":
    unittest.main(verbosity=2)
