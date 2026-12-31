"""Real-browser e2e for HMS-WORK-003: 资料库分类浏览、筛选、编辑/保存/历史流程.

Runs the real FastAPI server against a throwaway Schema 9 database migrated from
the read-only Schema 8 pilot fixture, on an isolated port (18096) so the
production temp entry (18082) and other e2e ports are never disturbed. Drives the
real frontend in Chromium. Two dedicated entities are created via the API so the
archive / edit-history flows are deterministic and independent of fixture data.
The formal/production database is never touched.

Coverage: 分类切换过滤(1)、搜索过滤与清除(2)、显示归档切换(3)、
编辑保存版本递增+历史版本查看+回滚预览差异与确认(4)。
Screenshots default to the runtime dir (HMS_E2E_SCREENSHOTS=1 → committed docs).
"""
import json
import os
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
from tools.migrate_schema9_temp import copy_and_migrate

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT.parent / "Staging" / "batches" / "pilot-001-100" / "data" / "hms.db"
TEMP_PORT = int(os.environ.get("HMS_E2E_WORK003_PORT", "18096"))
CHROMIUM = os.environ.get("CHROMIUM_PATH")
_DOCS_SHOTS = ROOT / "docs" / "review" / "HMS-WORK-003" / "screenshots"
if os.environ.get("HMS_E2E_SCREENSHOTS"):
    SHOTS = _DOCS_SHOTS
else:
    SHOTS = Path(os.environ.get(
        "HMS_E2E_SHOT_DIR",
        str(Path.home() / "orca" / "runtime" / "hms-trae-work003" / "e2e-screenshots")))

SERVER = {}
TMP_DIRS = []
TYPES = [("character", "人物"), ("profession", "职业"), ("skill", "技能"), ("equipment", "装备")]


def _port_free(port):
    with socket.socket() as s:
        return s.connect_ex(("127.0.0.1", port)) != 0


def _start_server(data_dir, port):
    if not _port_free(port):
        raise RuntimeError(f"端口 {port} 被占用，请先释放")
    env = {**os.environ, "HMS_DATA_DIR": str(data_dir), "HMS_ENVIRONMENT": "temp",
           "HMS_UI_PORT": str(port), "PYTHONUTF8": "1",
           "PLAYWRIGHT_BROWSERS_PATH": os.environ.get("PLAYWRIGHT_BROWSERS_PATH", "")}
    proc = subprocess.Popen([sys.executable, "-B", "-m", "uvicorn", "tests._schema9_catalog_server:app",
                             "--host", "127.0.0.1", "--port", str(port)], cwd=ROOT, env=env)
    base = f"http://127.0.0.1:{port}"
    for _ in range(200):
        if proc.poll() is not None:
            raise RuntimeError(f"服务启动失败 (exit {proc.returncode})")
        try:
            with urlopen(base + "/api/health", timeout=.5) as r:
                health = json.load(r)
        except OSError:
            time.sleep(.1)
            continue
        assert health["data_mode"] == "custom"
        break
    else:
        raise RuntimeError("服务未就绪")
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


def _new_entity(base, entity_type, name):
    payload = {"entity_type": entity_type, "name": name, "description": "",
               "source_type": "fanmade", "canon_status": "proposed",
               "detail": {}, "aliases": [], "sources": [], "provenance": [], "relations": []}
    status, body = _http_json(base, "/api/entities", payload)
    assert status in (200, 201), (status, body)
    return body["id"]


class Work003CatalogFlowE2ETests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        SHOTS.mkdir(parents=True, exist_ok=True)
        cls.temp_dir = tempfile.TemporaryDirectory()
        TMP_DIRS.append(cls.temp_dir)
        copy_and_migrate(SOURCE, Path(cls.temp_dir.name) / "hms.db")
        cls.temp_proc, cls.base = _start_server(cls.temp_dir.name, TEMP_PORT)
        SERVER[TEMP_PORT] = cls.temp_proc
        cls.archive_id = _new_entity(cls.base, "character", "work003归档测试角色")
        cls.edit_id = _new_entity(cls.base, "character", "work003编辑测试角色")

    @classmethod
    def tearDownClass(cls):
        for proc in SERVER.values():
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except Exception:
                proc.kill()
        SERVER.clear()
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
        # 归档 / 回滚 / 刷新均使用 window.confirm，真实用户手动确认；这里自动接受以驱动流程。
        page.on("dialog", lambda d: d.accept())
        return page, errors

    def _assert_back_to_list(self, page):
        # 「新增资料」按钮仅存在于列表工具栏，用它确认已从详情返回列表。
        try:
            page.get_by_role("button", name="新增资料").wait_for(timeout=8000)
        except Exception:
            self._shot(page, "ERR-not-back-to-list.png")
            heading = page.locator("h1").first.inner_text() if page.locator("h1").count() else "?"
            raise AssertionError(f"未返回列表，当前标题：{heading}")

    def _shot(self, page, name):
        page.screenshot(path=str(SHOTS / name), full_page=True)

    def _go(self, page, nav_label):
        page.goto(self.base)
        # 限定在侧边栏，避免与 dashboard 卡片按钮或"副职业"等包含同名的按钮冲突。
        page.locator("aside").get_by_role("button", name=nav_label, exact=True).click()

    def _row_type_cells(self, page):
        rows = page.locator(".tablewrap tbody tr")
        return [rows.nth(i).locator("td").nth(1).inner_text() for i in range(rows.count())]

    def test_category_tabs_filter_list(self):
        page, errors = self._browser()
        self._go(page, "全部资料")
        page.locator(".tablewrap tbody tr").first.wait_for()
        mixed = set(self._row_type_cells(page))
        self.assertTrue(mixed.issuperset({"人物", "装备"}), mixed)
        self._shot(page, "01-all-mixed.png")
        for key, label in TYPES:
            page.locator("aside").get_by_role("button", name=label, exact=True).click()
            page.wait_for_timeout(300)
            cells = self._row_type_cells(page)
            self.assertTrue(cells, f"{label} 列表为空")
            self.assertEqual(set(cells), {label}, f"{label} 出现其他类型: {set(cells)}")
            others = [l for _, l in TYPES if l != label]
            self.assertFalse(set(cells) & set(others))
        self._shot(page, "02-category-equipment.png")
        assert not errors, errors

    def test_search_filters_and_clears(self):
        page, errors = self._browser()
        self._go(page, "全部资料")
        box = page.get_by_placeholder("搜索名称、别名或简介")
        box.fill("work003编辑测试角色")
        page.wait_for_timeout(500)
        rows = page.locator(".tablewrap tbody tr")
        self.assertEqual(rows.count(), 1)
        self.assertIn("work003编辑测试角色", rows.first.inner_text())
        self._shot(page, "03-search-filtered.png")
        box.fill("")
        page.wait_for_timeout(500)
        self.assertGreater(page.locator(".tablewrap tbody tr").count(), 1)
        assert not errors, errors

    def test_archive_checkbox_toggles_visibility(self):
        page, errors = self._browser()
        self._go(page, "全部资料")
        # Open the dedicated archive entity and archive it through the UI.
        page.get_by_placeholder("搜索名称、别名或简介").fill("work003归档测试角色")
        page.wait_for_timeout(500)
        page.locator(".tablewrap tbody tr").filter(has_text="work003归档测试角色") \
            .get_by_role("button", name="查看 / 编辑").click()
        page.get_by_text("资料详情", exact=False).wait_for()
        page.get_by_role("button", name="归档", exact=True).click()
        page.get_by_text("状态已更新", exact=False).wait_for()
        page.get_by_role("button", name="返回列表").first.click()
        self._assert_back_to_list(page)
        # Default list hides archived entries.
        page.get_by_placeholder("搜索名称、别名或简介").fill("")
        page.wait_for_timeout(300)
        page.get_by_placeholder("搜索名称、别名或简介").fill("work003归档测试角色")
        page.wait_for_timeout(500)
        self.assertEqual(page.locator(".tablewrap tbody tr").count(), 0)
        self._shot(page, "04-archived-hidden.png")
        # 勾选显示归档 → 已归档词条出现。
        page.get_by_label("显示归档").check()
        page.wait_for_timeout(300)
        rows = page.locator(".tablewrap tbody tr")
        self.assertEqual(rows.count(), 1)
        self.assertIn("已归档", rows.first.inner_text())
        self._shot(page, "05-archived-visible.png")
        # 取消勾选 → 已归档词条从列表消失（仍在列表页，未进入详情）。
        page.get_by_label("显示归档").uncheck()
        page.wait_for_timeout(300)
        self.assertEqual(page.locator(".tablewrap tbody tr").count(), 0)
        self._shot(page, "06-archived-hidden-after-uncheck.png")
        # 重新勾选后进入详情取消归档；词条恢复有效，无需勾选即可见。
        page.get_by_label("显示归档").check()
        page.wait_for_timeout(300)
        page.locator(".tablewrap tbody tr").first.get_by_role("button", name="查看 / 编辑").click()
        page.get_by_text("资料详情", exact=False).wait_for()
        page.get_by_role("button", name="取消归档", exact=True).click()
        # 等待详情刷新到新版本（v3），确认取消归档完成后再返回列表；
        # 不能只等"状态已更新"，该文案在归档时已显示过会造成陈旧匹配。
        page.locator("h2").filter(has_text="基础信息").get_by_text("v3", exact=False).wait_for()
        page.get_by_role("button", name="返回列表").first.click()
        self._assert_back_to_list(page)
        self._shot(page, "07-after-unarchive-return.png")
        # 重新搜索以服务端最新状态断言（用 placeholder 精确定位搜索框，排除同工具栏的复选框）。
        box = page.get_by_placeholder("搜索名称、别名或简介")
        box.fill("")
        page.wait_for_timeout(300)
        box.fill("work003归档测试角色")
        page.wait_for_timeout(500)
        rows = page.locator(".tablewrap tbody tr")
        self.assertEqual(rows.count(), 1)
        self.assertNotIn("已归档", rows.first.inner_text())
        assert not errors, errors

    def test_edit_save_history_view_and_rollback(self):
        page, errors = self._browser()
        self._go(page, "全部资料")
        page.get_by_placeholder("搜索名称、别名或简介").fill("work003编辑测试角色")
        page.wait_for_timeout(500)
        page.locator(".tablewrap tbody tr").filter(has_text="work003编辑测试角色") \
            .get_by_role("button", name="查看 / 编辑").click()
        page.get_by_text("资料详情", exact=False).wait_for()
        page.locator("textarea").first.fill("第一次编辑后的简介")
        page.get_by_role("button", name="保存资料").click()
        page.get_by_text("资料已保存", exact=False).wait_for()
        # 版本号同时出现在页头与历史表格，限定到「基础信息」标题避免歧义。
        page.locator("h2").filter(has_text="基础信息").get_by_text("v2", exact=False).wait_for()
        self._shot(page, "06-after-save-v2.png")
        # History panel lists v1 and v2.
        page.get_by_text("历史版本", exact=False).click()
        v_rows = page.locator(".tablewrap").last.locator("tbody tr")
        self.assertEqual(v_rows.count(), 2)
        # View v1 snapshot.
        v_rows.filter(has_text="v1").get_by_role("button", name="查看").click()
        page.locator("pre").first.wait_for()
        self._shot(page, "07-history-v1-snapshot.png")
        # Rollback to v1: preview diff, then confirm.
        v_rows.filter(has_text="v1").get_by_role("button", name="回滚").click()
        page.get_by_text("回滚差异预览", exact=False).wait_for()
        page.get_by_role("button", name="确认回滚").click()
        page.get_by_text("回滚完成", exact=False).wait_for()
        page.locator("h2").filter(has_text="基础信息").get_by_text("v3", exact=False).wait_for()
        self._shot(page, "08-after-rollback-v3.png")
        # Verify the edit was reverted server-side.
        status, body = _http_json(self.base, "/api/entities/" + self.edit_id)
        self.assertEqual(status, 200)
        self.assertEqual(body["current_version"], 3)
        self.assertEqual(body["description"], "")
        assert not errors, errors


if __name__ == "__main__":
    unittest.main(verbosity=2)
