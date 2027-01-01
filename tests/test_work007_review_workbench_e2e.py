"""Real end-to-end verification for the independent staging review workbench (HMS-WORK-007).

Builds a throwaway Schema 9 temporary database from an isolated in-memory/test Schema 8
source (never reads or writes the formal `data/hms.db`), starts the real FastAPI app on
isolated ports for temp and formal modes, and drives the real built frontend in Chromium
without intercepting any API request.

Covers: structured detail + unknown/0/big number display; real source_reference and
staging source_evidence resolution; candidate edit + confirmation + revision append;
original_payload immutability; real 409 conflict isolation + explicit resubmit; formal
read-only. Screenshots are written to a dedicated run directory (HMS_WORK007_SHOT_DIR).
"""
import hashlib
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from playwright.sync_api import sync_playwright

from tools.migrate_schema9_temp import copy_and_migrate

ROOT = Path(__file__).resolve().parents[1]
TEMP_PORT = int(os.environ.get("HMS_WORK007_TEMP_PORT", "18122"))
FORMAL_PORT = int(os.environ.get("HMS_WORK007_FORMAL_PORT", "18123"))
CHROMIUM = os.environ.get("CHROMIUM_PATH")
SHOTS = Path(os.environ.get(
    "HMS_WORK007_SHOT_DIR",
    str(Path.home() / "orca" / "runtime" / "hms-codebuddy-work007" / "screenshots")))
SERVERS = []
TMP_DIRS = []


def _make_source_db(path: Path):
    with closing(sqlite3.connect(path)) as db:
        db.executescript((ROOT / "backend" / "schema.sql").read_text(encoding="utf-8"))
        db.execute(
            "INSERT INTO entities(id,entity_type,name,description,source_type,canon_status,status,current_version,metadata) "
            "VALUES('char-demo','character','演示人物','测试人物','canon','verified','active',1,'{}')")
        db.execute("INSERT INTO character_profiles(entity_id,extra_data) VALUES('char-demo','{}')")
        snap = {"id": "char-demo", "entity_type": "character", "name": "演示人物", "description": "测试人物",
                "source_type": "canon", "canon_status": "verified", "status": "active", "current_version": 1}
        db.execute(
            "INSERT INTO entity_versions(entity_id,version_number,snapshot_json,change_note,created_at) "
            "VALUES('char-demo',1,?,'e2e','2026-12-31 00:00:00')", (json.dumps(snap, ensure_ascii=False),))
        db.execute(
            "INSERT INTO source_references(id,title,source_type,chapter_number,chapter_title,location,quote,notes) "
            "VALUES('pilot-source-001','《超神机械师》第1章','canon',1,'穿越','卷1','测试引用原文','W007 e2e')")
        db.execute("PRAGMA user_version=8")
        db.commit()


def _prepare_db(data_dir: Path):
    source = data_dir / "source-schema8.db"
    db_path = data_dir / "hms.db"
    _make_source_db(source)
    # The Orca worktree lives outside a folder literally named HMS-Creative-Engine;
    # patch only the formal-directory guard to a sibling throwaway path.
    with patch("tools.migrate_schema9_temp.shared_data_dir", lambda root: data_dir / "formal-guard"):
        copy_and_migrate(source, db_path)
    source.unlink()
    pkg = "a" * 64
    with closing(sqlite3.connect(db_path)) as db:
        db.execute(
            "INSERT INTO source_documents(id,continuity_id,title,edition,source_kind) "
            "VALUES('doc-demo','cont_canon','超神机械师','初版','novel_text')")
        db.execute(
            "INSERT INTO document_chapters(document_id,number,title,start_offset,end_offset,index_version) "
            "VALUES('doc-demo',1,'穿越',0,100,1)")
        db.execute(
            "INSERT INTO source_reference_context(source_id,document_id,chapter,locator_short,verification_status,grade,verified_by,verified_at) "
            "VALUES('pilot-source-001','doc-demo',1,'第1章第2段','verified','A','e2e','2026-12-31T00:00:00+00:00')")
        db.execute(
            "INSERT INTO staging_packages(sha256,package_name,asset_schema,source_book_sha256,row_count,imported_at) "
            "VALUES(?,?,?,?,?,?)", (pkg, "work007-e2e", "test", None, 3, "2026-12-31T00:00:00+00:00"))

        def add_asset(aid, unit, kind, lid, candidate, original, *, chapters, source_refs,
                      ref_candidates, locator, disposition="unreviewed", reason=None,
                      extras=()):
            db.execute(
                "INSERT INTO staging_assets(asset_id,package_sha256,unit,kind,local_id,chapters_json,"
                "source_refs_json,reference_candidates_json,locator_json,original_payload_json,row_sha256) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                (aid, pkg, unit, kind, lid, json.dumps(chapters), json.dumps(source_refs),
                 json.dumps(ref_candidates), json.dumps(locator), json.dumps(original, ensure_ascii=False),
                 hashlib.sha256(aid.encode()).hexdigest()))
            revs = [(1, original, "unreviewed", None, "fixture", "2026-12-31T00:00:00+00:00")]
            if candidate != original:
                revs.append((2, candidate, disposition, reason, "api", "2026-12-31T00:05:00+00:00"))
            revs.extend(extras)
            for rev in revs:
                db.execute(
                    "INSERT INTO staging_asset_revisions(asset_id,revision,candidate_json,disposition,reason,edited_by,edited_at) "
                    "VALUES(?,?,?,?,?,?,?)",
                    (aid, rev[0], json.dumps(rev[1], ensure_ascii=False), rev[2], rev[3], rev[4], rev[5]))

        main_candidate = {
            "name": "真实候选", "description": "候选描述", "level": 5, "score": 0,
            "unknown_field": None, "character_name": "演示人物", "profession_name": "机械师",
            "skill_name": "图纸解析", "big_number": "9007199254740993",
        }
        main_original = {"name": "原始技能", "level": 5, "old_field": "保留"}
        add_asset(
            "asset-real-main", "0701-0825", "ability_candidate", "REAL-001",
            main_candidate, main_original,
            chapters=[701, 705], source_refs=["pilot-source-001", "EV-REAL-1", "EV-MISSING"],
            ref_candidates=[{"source_id": "EV-REAL-1", "target_asset_id": "asset-real-ev", "status": "local_unique"}],
            locator={"archive": "real-archive.zip", "member": "data/real.jsonl", "line": 7, "row_sha256": "d" * 64},
            disposition="needs_review", reason="初次审核待核实",
        )
        ev_payload = {
            "evidence_id": "EV-REAL-1", "evidence_text": "真实来源证据原文。",
            "source_title": "《超神机械师》第701章", "source_locator": "第701章第4段",
            "chapter_number": 701, "verification_status": "verified", "source_type": "novel_text",
        }
        add_asset(
            "asset-real-ev", "0701-0825", "source_evidence", "EV-REAL-1",
            ev_payload, ev_payload, chapters=[701], source_refs=[], ref_candidates=[], locator={},
        )
        conflict_candidate = {"name": "冲突候选", "description": "初始描述", "level": 3}
        add_asset(
            "asset-real-conflict", "0701-0825", "ability_candidate", "REAL-CONFLICT",
            conflict_candidate, conflict_candidate, chapters=[701], source_refs=[], ref_candidates=[],
            locator={}, disposition="unreviewed", reason=None,
        )
        db.commit()


def _port_free(port):
    import socket
    with socket.socket() as s:
        return s.connect_ex(("127.0.0.1", port)) != 0


def _start_server(data_dir: Path, port: int, mode: str):
    if not _port_free(port):
        raise RuntimeError(f"端口 {port} 被占用，请先释放")
    env = {**os.environ, "HMS_DATA_DIR": str(data_dir), "HMS_ENVIRONMENT": mode,
           "HMS_UI_PORT": str(port), "PYTHONUTF8": "1",
           "PLAYWRIGHT_BROWSERS_PATH": os.environ.get("PLAYWRIGHT_BROWSERS_PATH", "")}
    proc = subprocess.Popen(
        [sys.executable, "-B", "-m", "uvicorn", "tests._schema9_catalog_server:app",
         "--host", "127.0.0.1", "--port", str(port)],
        cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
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
        proc.kill()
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


class Work007ReviewWorkbenchE2ETests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        SHOTS.mkdir(parents=True, exist_ok=True)
        cls._shots = []
        cls.temp_dir = tempfile.TemporaryDirectory(prefix="hms-w007-temp-")
        cls.formal_dir = tempfile.TemporaryDirectory(prefix="hms-w007-formal-")
        TMP_DIRS.extend([cls.temp_dir, cls.formal_dir])
        _prepare_db(Path(cls.temp_dir.name))
        _prepare_db(Path(cls.formal_dir.name))
        cls.temp_proc, cls.temp_base = _start_server(Path(cls.temp_dir.name), TEMP_PORT, "temp")
        cls.formal_proc, cls.formal_base = _start_server(Path(cls.formal_dir.name), FORMAL_PORT, "formal")
        SERVERS.extend([cls.temp_proc, cls.formal_proc])

    @classmethod
    def tearDownClass(cls):
        for proc in SERVERS:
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
        if cls._shots:
            (SHOTS / "screenshots-manifest.json").write_text(
                json.dumps(cls._shots, ensure_ascii=False, indent=2), encoding="utf-8")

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
        type(self)._shots.append({"name": name, "path": str(path),
                                  "sha256": hashlib.sha256(path.read_bytes()).hexdigest()})

    def _open_workbench(self, page, base, row_text):
        page.goto(base)
        page.get_by_role("button", name="资料审核", exact=True).click()
        page.locator("section.review-workbench").wait_for()
        page.get_by_role("row").filter(has_text=row_text).get_by_role("button", name="审核 / 查看").click()
        page.locator(".review-detail").wait_for()
        page.locator(".review-detail-head").get_by_text(row_text, exact=False).wait_for()

    def test_01_structured_evidence_review_save_real_backend(self):
        page, errors = self._browser()
        self._open_workbench(page, self.temp_base, "真实候选")
        page.get_by_text("临时环境（可写审核）", exact=False).wait_for()
        page.get_by_role("row").filter(has_text="技能/能力候选").first.wait_for()
        page.get_by_role("row").filter(has_text="REAL-001").wait_for()
        self._shot(page, "01-workbench-list.png")

        panel = page.locator('[role="tabpanel"][aria-label="结构化资料"]')
        panel.get_by_text("技能/能力候选").first.wait_for()
        panel.get_by_text("第 701 章、第 705 章").wait_for()
        panel.get_by_text("待人工审核").first.wait_for()
        self.assertEqual(panel.get_by_text("未知", exact=True).count(), 1)
        panel.get_by_text("0", exact=True).wait_for()
        panel.get_by_text("9007199254740993", exact=True).wait_for()
        panel.get_by_text("演示人物", exact=True).first.wait_for()
        panel.get_by_text("机械师", exact=True).first.wait_for()
        panel.get_by_text("图纸解析", exact=True).first.wait_for()
        visible = panel.inner_text()
        self.assertNotIn("asset-real-main", visible)
        self.assertNotIn("row_sha256", visible)
        self._shot(page, "02-structured-detail.png")

        # real evidence: one pilot source_reference + one staging source_evidence asset;
        # the missing reference is not displayed as evidence.
        page.get_by_role("tab", name="来源与证据").click()
        ev_panel = page.locator('[role="tabpanel"][aria-label="来源与证据"]')
        ev_panel.get_by_text("3 条", exact=False).first.wait_for()
        ev_panel.get_by_role("button", name="展开来源与证据").click()
        ev_panel.get_by_text("《超神机械师》第1章", exact=True).wait_for()
        ev_panel.get_by_text("测试引用原文", exact=True).wait_for()
        ev_panel.get_by_text("来源定位：第1章第2段", exact=True).first.wait_for()
        ev_panel.get_by_text("《超神机械师》第701章", exact=True).wait_for()
        ev_panel.get_by_text("真实来源证据原文。", exact=True).wait_for()
        ev_panel.get_by_text("未解析引用（不计为证据）", exact=False).wait_for()
        ev_panel.get_by_text("EV-MISSING", exact=False).first.wait_for()
        self.assertEqual(page.locator(".review-evidence").count(), 2)
        self._shot(page, "03-evidence-expanded.png")

        # original vs candidate diff and history
        page.get_by_role("tab", name="原始与修订").click()
        v_panel = page.locator('[role="tabpanel"][aria-label="原始与修订"]')
        v_panel.get_by_text("原始技能", exact=True).wait_for()
        v_panel.get_by_text("真实候选", exact=True).wait_for()
        v_panel.get_by_text("删除", exact=True).wait_for()
        v_panel.get_by_role("button", name="原始资料", exact=True).click()
        self.assertIn("原始技能", v_panel.locator("pre").first.inner_text())
        self.assertNotIn("真实候选", v_panel.locator("pre").first.inner_text())
        v_panel.get_by_role("button", name="历史版本", exact=True).click()
        v_panel.get_by_text("#1", exact=True).wait_for()
        v_panel.get_by_text("#2", exact=True).wait_for()
        v_panel.get_by_role("button", name="字段差异", exact=True).click()
        self._shot(page, "04-original-candidate-diff.png")

        # review edit + confirmation + save
        page.get_by_role("tab", name="审核编辑").click()
        r_panel = page.locator('[role="tabpanel"][aria-label="审核编辑"]')
        page.get_by_label("审核状态", exact=True).select_option("accepted")
        page.get_by_label("审核原因", exact=True).fill("真实浏览器审核通过")
        rows = page.locator(".review-editor .inlineform")
        desc_row = None
        for i in range(rows.count()):
            inp = rows.nth(i).locator('input[aria-label="字段名"]')
            if inp.count() and inp.input_value() == "description":
                desc_row = rows.nth(i)
                break
        self.assertIsNotNone(desc_row)
        desc_row.locator('textarea[aria-label="字段值"]').fill("浏览器实际编辑")
        page.locator(".review-detail-head").get_by_text("有未保存修改", exact=False).wait_for()
        r_panel.get_by_role("button", name="保存审核…").click()
        dialog = page.get_by_role("dialog", name="确认保存审核")
        dialog.wait_for()
        dialog.get_by_text("真实浏览器审核通过", exact=False).wait_for()
        self._shot(page, "05-confirm-save.png")
        dialog.get_by_role("button", name="确认提交").click()
        page.get_by_text("审核已保存：修订 v3 · 状态 已接受", exact=False).wait_for()
        page.locator(".review-detail-head").get_by_text("v3", exact=False).wait_for()

        # verify real backend state; original payload unchanged, revisions accumulate
        status, body = _http_json(self.temp_base, "/api/v2/staging/assets/asset-real-main")
        self.assertEqual(status, 200)
        asset = body["asset"]
        self.assertEqual(asset["revision"], 3)
        self.assertEqual(asset["disposition"], "accepted")
        self.assertEqual(asset["reason"], "真实浏览器审核通过")
        self.assertEqual(asset["candidate"]["description"], "浏览器实际编辑")
        self.assertEqual(asset["candidate"]["big_number"], "9007199254740993")
        self.assertEqual(asset["original_payload"], {"name": "原始技能", "level": 5, "old_field": "保留"})
        status, revs = _http_json(self.temp_base, "/api/v2/staging/assets/asset-real-main/revisions")
        self.assertEqual(status, 200)
        self.assertEqual([r["revision"] for r in revs["revisions"]], [1, 2, 3])
        self.assertEqual(revs["revisions"][2]["candidate"]["description"], "浏览器实际编辑")
        assert not errors, errors

    def test_02_real_409_conflict_preserves_edits_and_formal_is_read_only(self):
        page, errors = self._browser()
        self._open_workbench(page, self.temp_base, "冲突候选")
        page.get_by_role("tab", name="审核编辑").click()
        r_panel = page.locator('[role="tabpanel"][aria-label="审核编辑"]')
        page.get_by_label("审核状态", exact=True).select_option("needs_review")
        page.get_by_label("审核原因", exact=True).fill("我的真实修改")
        rows = page.locator(".review-editor .inlineform")
        desc_row = None
        for i in range(rows.count()):
            inp = rows.nth(i).locator('input[aria-label="字段名"]')
            if inp.count() and inp.input_value() == "description":
                desc_row = rows.nth(i)
                break
        self.assertIsNotNone(desc_row)
        desc_row.locator('textarea[aria-label="字段值"]').fill("我的真实候选描述")
        r_panel.get_by_role("button", name="保存审核…").click()
        page.get_by_role("dialog", name="确认保存审核").wait_for()

        # another editor updates the same asset while the browser confirmation is open
        status, body = _http_json(
            self.temp_base, "/api/v2/staging/assets/asset-real-conflict",
            {"expected_revision": 1, "candidate": {"name": "并发他人修订", "description": "他人在服务器上的描述", "level": 3},
             "disposition": "needs_review", "reason": "并发更新"}, "PATCH")
        self.assertEqual(status, 200, body)
        self.assertEqual(body["revision"], 2)

        # browser confirmation still sends expected_revision=1 -> real 409, no overwrite
        page.get_by_role("dialog", name="确认保存审核").get_by_role("button", name="确认提交").click()
        page.get_by_text("版本冲突", exact=False).first.wait_for()
        conflict = r_panel.locator(".review-conflict")
        conflict.wait_for()
        conflict.get_by_text("未自动覆盖其他修订", exact=False).wait_for()
        conflict.get_by_text("并发他人修订", exact=False).first.wait_for()
        conflict.get_by_text("我的真实候选描述", exact=False).first.wait_for()
        self.assertEqual(
            desc_row.locator('textarea[aria-label="字段值"]').input_value(), "我的真实候选描述")
        status, body = _http_json(self.temp_base, "/api/v2/staging/assets/asset-real-conflict")
        self.assertEqual(body["asset"]["revision"], 2)
        self.assertEqual(body["asset"]["candidate"]["name"], "并发他人修订")
        self._shot(page, "06-conflict-409.png")

        # explicit second submit against latest server revision creates the next revision
        r_panel.get_by_role("button", name="保存审核…").click()
        dialog = page.get_by_role("dialog", name="确认保存审核")
        dialog.get_by_text("基于服务器修订 v2 提交", exact=False).wait_for()
        dialog.get_by_role("button", name="确认提交").click()
        page.get_by_text("审核已保存：修订 v3 · 状态 待人工审核", exact=False).wait_for()
        status, body = _http_json(self.temp_base, "/api/v2/staging/assets/asset-real-conflict")
        self.assertEqual(status, 200)
        self.assertEqual(body["asset"]["revision"], 3)
        self.assertEqual(body["asset"]["candidate"]["description"], "我的真实候选描述")
        self.assertEqual(body["asset"]["reason"], "我的真实修改")
        status, revs = _http_json(self.temp_base, "/api/v2/staging/assets/asset-real-conflict/revisions")
        self.assertEqual([r["revision"] for r in revs["revisions"]], [1, 2, 3])
        self.assertEqual(revs["revisions"][1]["candidate"]["name"], "并发他人修订")

        # real formal-mode server: read-only UI and backend 403
        self._open_workbench(page, self.formal_base, "真实候选")
        page.get_by_text("正式环境（只读）", exact=False).wait_for()
        page.get_by_role("tab", name="审核编辑").click()
        f_panel = page.locator('[role="tabpanel"][aria-label="审核编辑"]')
        f_panel.get_by_text("当前为正式环境，审核写入已禁用", exact=False).first.wait_for()
        self.assertEqual(f_panel.get_by_role("button", name="保存审核…").count(), 0)
        self.assertTrue(page.get_by_label("审核状态", exact=True).is_disabled())
        self.assertTrue(page.get_by_label("审核原因", exact=True).is_disabled())
        self._shot(page, "07-formal-readonly.png")
        status, body = _http_json(
            self.formal_base, "/api/v2/staging/assets/asset-real-main",
            {"expected_revision": 2, "candidate": {"name": "非法写"}, "disposition": "accepted", "reason": "x"}, "PATCH")
        self.assertEqual(status, 403, body)
        status, body = _http_json(self.formal_base, "/api/v2/staging/assets/asset-real-main")
        self.assertEqual(body["asset"]["revision"], 2)
        self.assertEqual(body["asset"]["candidate"]["name"], "真实候选")
        assert not errors, errors


if __name__ == "__main__":
    unittest.main(verbosity=2)
