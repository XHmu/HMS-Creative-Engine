"""Real end-to-end acceptance for the staging→formal promotion preview + approval gate.

Runs the *real* FastAPI server against a throwaway Schema 9 database (independent
HMS_DATA_DIR) and drives the *real* frontend in Chromium. Also starts a real
Schema 8 server to exercise the non-Schema-9 blocker. The formal/production
database D:\\Documents\\HMS-Creative-Engine\\data\\hms.db is never opened or
written; its size/mtime are asserted unchanged across the whole run.

Acceptance coverage (模块C 验收清单 1–7):
  1. accepted+reason -> 待批准/可晋升；needs_review/rejected/etc -> 阻塞；
     accepted 空白 reason 异常数据 -> 阻塞。
  2. 同一 asset revision 变化 -> 409 冲突，UI 保留选择状态并提示重新读取。
  3. 来源证据缺失/不可解析 -> 阻塞。
  4. 目标 Schema 不兼容（非 Schema 9）-> 阻塞（503 / unavailable）。
  5. 重复预演幂等只读：temp 库无新 revision、mtime/size 不变。
  6. 原始 payload 前后不变（sha256 稳定）。
  7. 预演/审批门禁 UI 只读展示：待批准、阻塞原因、diff、离线执行指引；
     无直接正式写入控件。
数据安全专项：正式库 hms.db size/mtime 全程不变；未改 staging 锁定结构。
Screenshots default to the runtime dir (HMS_E2E_SCREENSHOTS=1 才写 docs)。
"""
import hashlib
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
from contextlib import closing
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from playwright.sync_api import sync_playwright
from tools.migrate_schema9_temp import copy_and_migrate

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT.parent / "Staging" / "batches" / "pilot-001-100" / "data" / "hms.db"
FORMAL_DB = Path(r"D:\Documents\HMS-Creative-Engine\data\hms.db")
TEMP_PORT = int(os.environ.get("HMS_E2E_PROMO_TEMP_PORT", "18094"))
SCHEMA8_PORT = int(os.environ.get("HMS_E2E_PROMO_SCHEMA8_PORT", "18095"))
CHROMIUM = os.environ.get("CHROMIUM_PATH")
_DOCS_SHOTS = ROOT / "docs" / "review" / "HMS-PARALLEL-004" / "screenshots"
if os.environ.get("HMS_E2E_SCREENSHOTS"):
    SHOTS = _DOCS_SHOTS
else:
    SHOTS = Path(os.environ.get("HMS_E2E_SHOT_DIR",
        str(Path.home() / "orca" / "runtime" / "hms-trae-schema9" / "promo-e2e-screenshots")))

SERVERS = {}
TMP_DIRS = []


def _port_free(port):
    with socket.socket() as s:
        return s.connect_ex(("127.0.0.1", port)) != 0


def _prepare_promo_db(data_dir):
    db = Path(data_dir) / "hms.db"
    copy_and_migrate(SOURCE, db)
    with closing(sqlite3.connect(db)) as c:
        source_id = c.execute("SELECT id FROM source_references ORDER BY id LIMIT 1").fetchone()[0]
        entity_id = c.execute("SELECT id FROM entities ORDER BY id LIMIT 1").fetchone()[0]
        pkg = "e" * 64
        c.execute("INSERT INTO staging_packages(sha256,package_name,asset_schema,source_book_sha256,row_count,imported_at) VALUES(?,?,?,?,?,?)",
                  (pkg, "promo-e2e", "test", None, 7, "2026-12-31T00:00:00+00:00"))
        def asset(aid, lid, orig, srefs, rcands, kind="character"):
            # kind defaults to a registry-registered kind (character) so the
            # phase-4 acceptance criteria (eligibility/evidence/target) keep
            # validating what they were written for; phase-5 missing-kind
            # blocking is exercised by the dedicated HTTP/unit tests.
            c.execute("INSERT INTO staging_assets(asset_id,package_sha256,unit,kind,local_id,chapters_json,source_refs_json,reference_candidates_json,locator_json,original_payload_json,row_sha256) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                      (aid, pkg, "e2e-promo", kind, lid, "[]", json.dumps(srefs, ensure_ascii=False), json.dumps(rcands, ensure_ascii=False), "{}", json.dumps(orig, ensure_ascii=False), "f" * 64))
        def rev(aid, cand, disp, reason):
            c.execute("INSERT INTO staging_asset_revisions(asset_id,revision,candidate_json,disposition,reason,edited_by,edited_at) VALUES(?,?,?,?,?,?,?)",
                      (aid, 1, json.dumps(cand, ensure_ascii=False), disp, reason, "e2e", "2026-12-31T00:00:00+00:00"))
        asset("p-ok", "lok", {"name": "候选OK"}, [], [])
        asset("p-needs", "ln", {"name": "待审"}, [], [])
        asset("p-rejected", "lr", {"name": "被拒"}, [], [])
        asset("p-srcmissing", "lsm", {"name": "缺来源"}, [{"source_id": "src-ghost"}], [])
        asset("p-hassrc", "lhs", {"name": "有来源"}, [{"source_id": source_id}], [])
        asset("p-target", "lt", {"name": "目标实体"}, [{"source_id": source_id}], [])
        asset("p-badreason", "lbr", {"name": "原因空白"}, [], [])
        asset("p-unmapped-kind", "luk", {"name": "未映射种类"}, [{"source_id": source_id}], [], kind="candidate")
        rev("p-ok", {"name": "候选OK"}, "accepted", "已核验")
        rev("p-needs", {"name": "待审"}, "needs_review", "待人工")
        rev("p-rejected", {"name": "被拒"}, "rejected", "不要")
        rev("p-srcmissing", {"name": "缺来源"}, "accepted", "声称有来源")
        rev("p-hassrc", {"name": "有来源"}, "accepted", "已核验来源")
        rev("p-target", {"name": "目标实体"}, "accepted", "已核验目标")
        rev("p-badreason", {"name": "原因空白"}, "accepted", "\t")  # anomaly: tab passes SQLite CHECK
        rev("p-unmapped-kind", {"name": "未映射种类"}, "accepted", "已核验来源")
        c.execute("INSERT INTO staging_entity_resolutions(asset_id,revision,role,position,original_label,target_entity_id,status,reason) VALUES(?,?,?,?,?,?,?,?)",
                  ("p-target", 1, "primary", 0, "目标实体", entity_id, "confirmed", "匹配"))
        c.commit()
    return entity_id, source_id


def _start_server(data_dir, port, mode):
    for p in (TEMP_PORT, SCHEMA8_PORT):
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


def _http_json(base, path, params=None):
    url = base + path
    if params:
        url += "?" + "&".join(f"{k}={__import__('urllib.parse',fromlist=['quote']).quote(str(v))}" for k, v in params.items())
    try:
        with urlopen(url, timeout=8) as r:
            return r.status, json.load(r)
    except HTTPError as e:
        body = e.read().decode("utf-8", "replace")
        try:
            return e.code, json.loads(body)
        except Exception:
            return e.code, body


def _db_stat(path):
    p = Path(path)
    if not p.exists():
        return None
    return (p.stat().st_size, p.stat().st_mtime_ns, hashlib.sha256(p.read_bytes()).hexdigest())


class PromotionGateE2ETests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not CHROMIUM:
            raise unittest.SkipTest("CHROMIUM_PATH 未设置，跳过真实浏览器 e2e")
        SHOTS.mkdir(parents=True, exist_ok=True)
        cls._shot_hashes = []
        cls.formal_before = _db_stat(FORMAL_DB)
        cls.temp_dir = tempfile.TemporaryDirectory()
        cls.schema8_dir = tempfile.TemporaryDirectory()
        TMP_DIRS.extend([cls.temp_dir, cls.schema8_dir])
        cls.entity_id, cls.source_id = _prepare_promo_db(cls.temp_dir.name)
        # schema 8 server (no migration) for criterion 4
        shutil.copy(SOURCE, Path(cls.schema8_dir.name) / "hms.db")
        cls.temp_proc, cls.temp_base = _start_server(cls.temp_dir.name, TEMP_PORT, "temp")
        cls.s8_proc, cls.s8_base = _start_server(cls.schema8_dir.name, SCHEMA8_PORT, "formal")
        SERVERS[TEMP_PORT] = cls.temp_proc
        SERVERS[SCHEMA8_PORT] = cls.s8_proc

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
        cls.formal_after = _db_stat(FORMAL_DB)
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
        type(self)._shot_hashes.append({"name": name, "path": str(path),
                                         "sha256": hashlib.sha256(path.read_bytes()).hexdigest()})

    def _go_promotion(self, page):
        page.goto(self.temp_base)
        page.get_by_role("button", name="晋升预演").click()

    # Criterion 1 + 3 + 6 (HTTP, real backend)
    def test_preview_eligibility_and_evidence_over_http(self):
        st, body = _http_json(self.temp_base, "/api/v2/staging/promotion-preview", {"unit": "e2e-promo"})
        self.assertEqual(st, 200)
        self.assertTrue(body["available"])
        items = {it["asset_id"]: it for it in body["items"]}
        # accepted + reason -> eligible
        self.assertTrue(items["p-ok"]["eligible"])
        self.assertFalse(any(b["category"] == "review_status" for b in items["p-ok"]["blockers"]))
        # needs_review / rejected -> blocked review_status
        for aid in ("p-needs", "p-rejected"):
            self.assertFalse(items[aid]["eligible"])
            self.assertIn("review_status", [b["category"] for b in items[aid]["blockers"]])
        # accepted + blank reason anomaly -> blocked missing
        self.assertFalse(items["p-badreason"]["eligible"])
        self.assertIn("accepted_reason_blank", [b["code"] for b in items["p-badreason"]["blockers"]])
        # criterion 3: unresolvable source -> source_evidence blocker
        self.assertIn("source_evidence", [b["category"] for b in items["p-srcmissing"]["blockers"]])
        self.assertEqual(items["p-srcmissing"]["source_evidence"]["missing"], ["src-ghost"])
        # criterion 6: original payload sha256 stable across calls
        sha1 = items["p-ok"]["original_payload_summary"]["sha256"]
        _, body2 = _http_json(self.temp_base, "/api/v2/staging/promotion-preview", {"asset_id": "p-ok"})
        self.assertEqual(body2["items"][0]["original_payload_summary"]["sha256"], sha1)
        # ready: p-target has source + confirmed target + accepted+reason -> ready
        self.assertTrue(items["p-target"]["eligible"])
        self.assertEqual(items["p-target"]["blockers"], [])
        self.assertEqual(body["summary"]["ready"], 1)

    # Phase 5 (HTTP): unregistered kind -> missing_kind_mapping, decision=blocked
    def test_unregistered_kind_missing_mapping_blocked(self):
        _, body = _http_json(self.temp_base, "/api/v2/staging/promotion-preview", {"unit": "e2e-promo"})
        items = {it["asset_id"]: it for it in body["items"]}
        it = items["p-unmapped-kind"]
        self.assertTrue(it["eligible"])  # accepted + reason, but still blocked
        self.assertIn("missing_kind_mapping", [b["code"] for b in it["blockers"]])
        self.assertEqual(it["review_decision"], "blocked")
        self.assertIn("blocked", it["decision_codes"])
        self.assertFalse(it["mapping"]["defined"])
        self.assertIsNone(it["mapping"]["entity_type"])
        self.assertFalse(it["formal_tables"]["mapping_defined"])

    # Criterion 2 (HTTP): revision change -> 409
    def test_revision_change_conflict_409(self):
        before = _http_json(self.temp_base, "/api/v2/staging/promotion-preview", {"asset_id": "p-ok"})[1]
        rev = before["items"][0]["current"]["revision"]
        # bump revision via real PATCH (temp allows write)
        st, body = _http_json(self.temp_base, "/api/v2/staging/assets/p-ok", None)  # not used
        # do PATCH via urllib
        data = json.dumps({"expected_revision": rev, "candidate": {"name": "编辑后"},
                           "disposition": "accepted", "reason": "修订后"}).encode()
        req = Request(self.temp_base + "/api/v2/staging/assets/p-ok", data=data,
                      headers={"content-type": "application/json"}, method="PATCH")
        with urlopen(req, timeout=8) as r:
            self.assertEqual(r.status, 200)
        # now preview with stale expected_revisions -> 409
        st, body = _http_json(self.temp_base, "/api/v2/staging/promotion-preview",
                              {"asset_id": "p-ok", "expected_revisions": json.dumps({"p-ok": rev})})
        self.assertEqual(st, 409)
        self.assertEqual(body["code"], 409)
        self.assertEqual(body["details"]["conflicts"][0]["asset_id"], "p-ok")

    # Criterion 4: non-Schema-9 -> blocked (503)
    def test_non_schema9_blocked(self):
        st, body = _http_json(self.s8_base, "/api/v2/staging/promotion-preview", {"unit": "x"})
        self.assertEqual(st, 503)
        self.assertEqual(body["code"], 503)
        # health confirms schema 8
        with urlopen(self.s8_base + "/api/health", timeout=5) as r:
            self.assertEqual(json.load(r)["schema_version"], 8)

    # Criterion 5: idempotent read-only, temp DB unchanged across repeated previews
    def test_idempotent_preview_no_side_effects(self):
        db = Path(self.temp_dir.name) / "hms.db"
        with closing(sqlite3.connect(db)) as c:
            before_rev = c.execute("SELECT max(revision) FROM staging_asset_revisions WHERE asset_id='p-ok'").fetchone()[0]
            before_count = c.execute("SELECT count(*) FROM staging_asset_revisions").fetchone()[0]
            before_payload = c.execute("SELECT original_payload_json FROM staging_assets WHERE asset_id='p-ok'").fetchone()[0]
        stat_before = _db_stat(db)
        for _ in range(5):
            st, body = _http_json(self.temp_base, "/api/v2/staging/promotion-preview", {"unit": "e2e-promo"})
            self.assertEqual(st, 200)
            self.assertTrue(body["read_only"])
        with closing(sqlite3.connect(db)) as c:
            after_rev = c.execute("SELECT max(revision) FROM staging_asset_revisions WHERE asset_id='p-ok'").fetchone()[0]
            after_count = c.execute("SELECT count(*) FROM staging_asset_revisions").fetchone()[0]
            after_payload = c.execute("SELECT original_payload_json FROM staging_assets WHERE asset_id='p-ok'").fetchone()[0]
        self.assertEqual(after_rev, before_rev)
        self.assertEqual(after_count, before_count)
        self.assertEqual(after_payload, before_payload)
        self.assertEqual(_db_stat(db), stat_before)

    # Criterion 7 (UI): read-only display, no write controls, offline guidance
    def test_ui_readonly_no_write_controls(self):
        page, errors = self._browser()
        self._go_promotion(page)
        page.get_by_placeholder("batch-a").fill("e2e-promo")
        page.get_by_role("button", name="生成预演").click()
        page.get_by_text("候选总数", exact=False).wait_for()
        self._shot(page, "promo-01-overview.png")
        # Phase 5: mapping registry line + decision summary cards render
        page.locator(".inset").filter(has_text="映射注册表").wait_for()
        for txt in ("就绪（无阻塞）", "待补证据"):
            page.locator(".cards .card").filter(has_text=txt).wait_for()
        # eligible + blocked visible
        page.get_by_text("可晋升（通过审核门槛）", exact=False).wait_for()
        # switch to approval gate view (scope to the 视图 select; option/h3 both contain 待批准项)
        page.locator('label:has-text("视图") select').select_option("gate")
        page.get_by_text("待批准项（可晋升）", exact=False).wait_for()
        self._shot(page, "promo-02-approval-gate.png")
        # offline guidance present ("本轮未实现" appears in both the note <p> and the <pre>)
        page.get_by_text("离线执行指引", exact=False).wait_for()
        page.locator("pre").filter(has_text="promote_staging_to_formal").wait_for()
        self.assertGreaterEqual(page.get_by_text("本轮未实现", exact=False).count(), 1)
        # NO write controls anywhere
        for name in ["执行晋升", "写入正式", "批准并写入", "在线迁移", "确认写入"]:
            self.assertEqual(page.get_by_role("button", name=name).count(), 0, f"found forbidden control: {name}")
        # diff available for p-target detail
        page.locator('label:has-text("视图") select').select_option("preview")
        page.get_by_role("row").filter(has_text="p-target").get_by_role("button", name="查看详情").click()
        page.get_by_text("预演 diff", exact=False).wait_for()
        self._shot(page, "promo-03-diff-readonly.png")
        # Phase 5: unregistered kind detail shows kind-not-mapped blocked decision
        page.get_by_role("row").filter(has_text="p-unmapped-kind").get_by_role("button", name="查看详情").click()
        page.get_by_text("kind 未映射", exact=False).wait_for()
        self._shot(page, "promo-05-unmapped-kind-blocked.png")
        assert not errors, errors

    # Criterion 2 (UI): 409 preserves selection state, offers re-read
    def test_ui_409_conflict_preserves_state(self):
        page, errors = self._browser()
        self._go_promotion(page)
        page.get_by_placeholder("batch-a").fill("e2e-promo")
        page.get_by_role("button", name="生成预演").click()
        page.get_by_text("候选总数", exact=False).wait_for()
        # bump p-needs revision server-side to force staleness
        data = json.dumps({"expected_revision": 1, "candidate": {"name": "x"},
                           "disposition": "needs_review", "reason": "冲突触发"}).encode()
        req = Request(self.temp_base + "/api/v2/staging/assets/p-needs", data=data,
                      headers={"content-type": "application/json"}, method="PATCH")
        with urlopen(req, timeout=8) as r:
            self.assertEqual(r.status, 200)
        # click freshness check -> sends stale expected_revisions captured at load -> 409
        page.get_by_role("button", name="检查新鲜度（CAS）").click()
        page.get_by_text("修订冲突", exact=False).wait_for()
        # selection input preserved (R1: don't discard user input)
        self.assertEqual(page.get_by_placeholder("batch-a").input_value(), "e2e-promo")
        page.get_by_role("button", name="重新读取").click()
        page.get_by_text("候选总数", exact=False).wait_for()
        self._shot(page, "promo-04-conflict-reread.png")
        assert not errors, errors

    # Data-safety: formal production DB untouched across the whole run
    def test_formal_db_untouched(self):
        self.assertIsNotNone(self.formal_before)
        self.assertEqual(_db_stat(FORMAL_DB), self.formal_before,
                         "正式库 hms.db size/mtime/sha256 在测试期间发生变化")


if __name__ == "__main__":
    unittest.main(verbosity=2)
