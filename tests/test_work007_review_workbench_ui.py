"""Playwright UI tests for the independent staging review workbench (HMS-WORK-007).

The real FastAPI server on an isolated port serves frontend/dist; every /api/v2
request is intercepted so the A–D requirements (structured detail, original vs
candidate revisions, evidence display, review editing + 409 conflicts, formal
read-only) can be exercised deterministically without touching any real database.
"""
import copy
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlparse, parse_qs
from urllib.request import urlopen

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
PORT = int(os.environ.get("HMS_WORK007_UI_PORT", "18120"))
BASE = f"http://127.0.0.1:{PORT}"
CHROMIUM = os.environ.get("CHROMIUM_PATH")
SERVER = None
TEMP_DIR = None


def _asset(asset_id, local_id, kind, candidate, original, *, unit="0001-0050", revision=2,
           disposition="unreviewed", reason=None, chapters=None, source_refs=None,
           reference_candidates=None, locator=None):
    return {
        "asset_id": asset_id, "package_sha256": "a" * 64, "unit": unit, "kind": kind,
        "local_id": local_id, "row_sha256": "b" * 64, "revision": revision,
        "disposition": disposition, "reason": reason,
        "candidate": candidate, "original_payload": original,
        "chapters": chapters or [], "source_refs": source_refs or [],
        "reference_candidates": reference_candidates or [], "locator": locator or {},
    }


def build_state(mode="temp"):
    asset_main = _asset(
        "asset-han-skill", "SKILL-001", "ability_candidate",
        {"name": "机械师进阶", "description": "候选描述", "level": 5, "score": 0,
         "unknown_field": None, "character_name": "韩萧", "profession_name": "机械师",
         "skill_name": "图纸解析", "quality": "精良", "big_number": "9007199254740993"},
        {"name": "原始技能", "level": 5, "old_field": "保留"},
        revision=2, disposition="needs_review", reason="初次审核待核实",
        chapters=[701, 705], source_refs=["src-pilot-1", "EV-701-001", "EV-MISSING"],
        reference_candidates=[{"source_id": "EV-701-001", "target_asset_id": "asset-ev-1", "status": "local_unique"}],
        locator={"archive": "archive.zip", "member": "data/facts.jsonl", "line": 12, "row_sha256": "c" * 64},
    )
    asset_simple = _asset(
        "asset-simple", "CAND-002", "candidate",
        {"name": "简单候选", "description": None}, {"name": "原始简单"},
        unit="unit-b", revision=1, disposition="accepted", reason="已核验", chapters=[12],
    )
    evidence = _asset(
        "asset-ev-1", "EV-701-001", "source_evidence",
        {"evidence_id": "EV-701-001", "evidence_text": "韩萧解析了图纸，习得新技能。",
         "source_title": "《超神机械师》第701章", "source_locator": "第701章第3段",
         "chapter_number": 701, "verification_status": "verified", "source_type": "novel_text"},
        {"evidence_id": "EV-701-001"},
        unit="0701-0825", revision=1, chapters=[701],
    )
    assets = [asset_main, asset_simple, evidence]
    revisions = {
        "asset-han-skill": [
            {"revision": 1, "candidate": {"name": "原始技能", "level": 5, "old_field": "保留"},
             "disposition": "unreviewed", "reason": None, "edited_by": "fixture",
             "edited_at": "2026-12-31T00:00:00+00:00"},
            {"revision": 2, "candidate": copy.deepcopy(asset_main["candidate"]),
             "disposition": "needs_review", "reason": "初次审核待核实", "edited_by": "api",
             "edited_at": "2026-12-31T00:05:00+00:00"},
        ],
        "asset-simple": [
            {"revision": 1, "candidate": {"name": "简单候选", "description": None},
             "disposition": "accepted", "reason": "已核验", "edited_by": "api",
             "edited_at": "2026-12-31T00:00:00+00:00"},
        ],
        "asset-ev-1": [
            {"revision": 1, "candidate": copy.deepcopy(evidence["candidate"]),
             "disposition": "unreviewed", "reason": None, "edited_by": "fixture",
             "edited_at": "2026-12-31T00:00:00+00:00"},
        ],
    }
    return {
        "schema": {"architecture": "HMS-SCHEMA-002", "schema_version": 9, "mode": mode,
                   "catalog_tables": 16, "staging_enabled": True, "db_identity": "mock"},
        "staging": assets,
        "revisions": revisions,
        "sources": {
            "src-pilot-1": {
                "source": {"id": "src-pilot-1", "title": "《超神机械师》第1章", "source_type": "canon",
                           "chapter_number": 1, "location": "卷1", "quote": "原文引用测试", "chapter_title": "穿越"},
                "context": {"locator_short": "p.12", "verification_status": "verified",
                            "document_title": "第一卷", "edition": "初版"},
                "chapters": [{"number": 1, "title": "穿越", "start_offset": 0, "end_offset": 100}],
            },
        },
        "conflict_once": False,
        "requests": [],
    }


ENTITY_TYPE_CATEGORY = {
    "character": "character", "profession": "profession", "skill": "skill", "ability": "ability",
    "equipment": "equipment", "item": "item", "race": "race", "organization": "organization",
    "faction": "faction", "location": "location", "creature": "creature", "technology": "technology",
    "quest": "quest", "mechanism": "mechanism", "concept": "concept",
    "civilization": "civilization", "blueprint": "blueprint",
}


def business_category(asset):
    kind = asset.get("kind") or ""
    payload = asset.get("original_payload") if isinstance(asset.get("original_payload"), dict) else {}
    inner = payload.get("payload") if isinstance(payload.get("payload"), dict) else {}
    if kind in ("entity_candidate", "item_candidate", "item_instance_candidate"):
        ek = inner.get("entity_kind")
        if isinstance(ek, str) and ek.strip():
            return ek.strip()
        et = inner.get("entity_type")
        et_norm = et.strip().lower() if isinstance(et, str) else ""
        if kind == "entity_candidate":
            return ENTITY_TYPE_CATEGORY.get(et_norm, "entity_candidate")
        return ENTITY_TYPE_CATEGORY.get(et_norm, "item") if et_norm in ("equipment", "item") else "item"
    if kind == "profession_candidate":
        return "profession"
    if kind in ("ability_candidate", "ability_instance_candidate"):
        return "ability"
    if kind == "character_snapshot":
        return "character"
    if kind in ("growth_event", "acquisition_candidate"):
        return "growth"
    if kind in ("fact_observation", "raw_record", "source_evidence", "mechanism_observation"):
        return "observation"
    if kind in ("review_issue", "conflict"):
        return "review"
    if kind.startswith("legacy_"):
        return "legacy"
    return kind


def make_handler(state):
    def handler(route, request):
        url = urlparse(request.url)
        path = url.path
        qs = parse_qs(url.query)
        method = request.method
        segs = [s for s in path.split("/") if s]
        body = {}
        if method in ("POST", "PATCH") and request.post_data:
            try:
                body = json.loads(request.post_data)
            except Exception:
                body = {}
        status = 200
        try:
            if path == "/api/v2/schema":
                payload = state["schema"]
            elif path == "/api/v2/catalog/facets":
                by_disp, by_kind, by_biz, by_unit = {}, {}, {}, {}
                for a in state["staging"]:
                    dk = a.get("disposition") or "unreviewed"
                    by_disp[dk] = by_disp.get(dk, 0) + 1
                    by_kind[a["kind"]] = by_kind.get(a["kind"], 0) + 1
                    bk = business_category(a)
                    by_biz[bk] = by_biz.get(bk, 0) + 1
                    unit = a.get("unit")
                    if unit:
                        by_unit[unit] = by_unit.get(unit, 0) + 1
                pairs = lambda d: sorted([{"key": k, "count": v} for k, v in d.items()], key=lambda x: (-x["count"], x["key"]))
                payload = {"schema_version": 9,
                           "entities": {"total": 0, "by_type": [], "by_continuity": [], "by_identity": []},
                           "staging": {"total": len(state["staging"]), "by_disposition": pairs(by_disp),
                                       "by_kind": pairs(by_kind), "by_business_category": pairs(by_biz),
                                       "by_unit": pairs(by_unit)},
                           "observations": {"total": 0, "by_review_status": []}}
            elif path == "/api/v2/continuities":
                payload = []
            elif path == "/api/v2/entities":
                payload = {"items": [], "total": 0, "limit": 20, "offset": 0}
            elif path == "/api/v2/staging/assets" and method == "GET":
                items = list(state["staging"])
                if qs.get("kind"):
                    items = [a for a in items if a["kind"] == qs["kind"][0]]
                if qs.get("unit"):
                    items = [a for a in items if a["unit"] == qs["unit"][0]]
                if qs.get("disposition"):
                    items = [a for a in items if a.get("disposition") == qs["disposition"][0]]
                if qs.get("business_category"):
                    items = [a for a in items if business_category(a) == qs["business_category"][0]]
                if qs.get("chapter"):
                    chapter = qs["chapter"][0]
                    items = [a for a in items if any(str(c) == chapter for c in (a.get("chapters") or []))]
                if qs.get("q"):
                    q = qs["q"][0].lower()
                    items = [a for a in items if q in (a["asset_id"] + a.get("local_id", "")).lower()]
                items.sort(key=lambda a: (a["kind"], a.get("local_id") or ""))
                total = len(items)
                limit = int(qs.get("limit", ["20"])[0])
                offset = int(qs.get("offset", ["0"])[0])
                payload = {"items": items[offset:offset + limit], "total": total,
                           "page": offset // limit + 1, "page_size": limit}
            elif path.startswith("/api/v2/staging/assets/") and len(segs) == 5:
                aid = segs[4]
                asset = next((a for a in state["staging"] if a["asset_id"] == aid), None)
                if method == "GET":
                    if asset is None:
                        status = 404
                        payload = {"code": 404, "message": "资源不存在", "details": {}}
                    else:
                        payload = {"asset": asset}
                elif method == "PATCH":
                    state["requests"].append({"method": "PATCH", "asset_id": aid, "body": copy.deepcopy(body)})
                    if state["schema"]["mode"] != "temp":
                        status = 403
                        payload = {"code": 403, "message": "正式环境禁止修改临时资产", "details": {}}
                    elif asset is None:
                        status = 404
                        payload = {"code": 404, "message": "资源不存在", "details": {}}
                    else:
                        cur = int(asset.get("revision") or 0)
                        if state["conflict_once"]:
                            state["conflict_once"] = False
                            other = {"name": "他人修订", "description": "服务器最新", "level": 9}
                            asset["revision"] = cur + 1
                            asset["candidate"] = other
                            asset["disposition"] = "needs_review"
                            asset["reason"] = "其他审核员更新"
                            state["revisions"][aid].append({
                                "revision": cur + 1, "candidate": copy.deepcopy(other),
                                "disposition": "needs_review", "reason": "其他审核员更新",
                                "edited_by": "other", "edited_at": "2026-12-31T00:06:00+00:00"})
                            status = 409
                            payload = {"code": 409, "message": "暂存资产版本冲突", "details": {}}
                        elif cur != body.get("expected_revision"):
                            status = 409
                            payload = {"code": 409, "message": "暂存资产版本冲突", "details": {}}
                        else:
                            disp = body.get("disposition", "unreviewed")
                            if disp != "unreviewed" and not (body.get("reason") or "").strip():
                                status = 400
                                payload = {"code": 400, "message": "Reviewed staging disposition requires reason", "details": {}}
                            else:
                                new_rev = cur + 1
                                asset["revision"] = new_rev
                                asset["disposition"] = disp
                                asset["reason"] = body.get("reason")
                                asset["candidate"] = copy.deepcopy(body.get("candidate", {}))
                                state["revisions"][aid].append({
                                    "revision": new_rev, "candidate": copy.deepcopy(body.get("candidate", {})),
                                    "disposition": disp, "reason": body.get("reason"), "edited_by": "api",
                                    "edited_at": "2026-12-31T00:10:00+00:00"})
                                payload = {"asset_id": aid, "revision": new_rev, "disposition": disp}
                else:
                    status = 405
                    payload = {"code": 405, "message": "method not allowed", "details": {}}
            elif path.startswith("/api/v2/staging/assets/") and len(segs) == 6 and segs[5] == "revisions":
                aid = segs[4]
                items = state["revisions"].get(aid, [])
                payload = {"asset_id": aid, "revisions": items, "total": len(items)}
            elif path.startswith("/api/v2/sources/") and len(segs) == 4:
                sid = segs[3]
                payload = state["sources"].get(sid)
                if payload is None:
                    status = 404
                    payload = {"code": 404, "message": "资源不存在", "details": {}}
            else:
                status = 404
                payload = {"code": 404, "message": "not found", "details": {}}
        except Exception as exc:  # diagnostic
            status = 500
            payload = {"code": 500, "message": str(exc), "details": {}}
        route.fulfill(status=status, content_type="application/json; charset=utf-8",
                      body=json.dumps(payload, ensure_ascii=False).encode("utf-8"))
    return handler


class Work007ReviewWorkbenchUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        global SERVER, TEMP_DIR
        with socket.socket() as sock:
            if sock.connect_ex(("127.0.0.1", PORT)) == 0:
                raise RuntimeError(f"请先释放 {PORT} 端口")
        TEMP_DIR = tempfile.TemporaryDirectory()
        env = {**os.environ, "HMS_DATA_DIR": TEMP_DIR.name, "PYTHONUTF8": "1",
               "HMS_UI_PORT": str(PORT),
               "PLAYWRIGHT_BROWSERS_PATH": os.environ.get("PLAYWRIGHT_BROWSERS_PATH", "")}
        SERVER = subprocess.Popen([sys.executable, "-B", "-m", "uvicorn", "tests._schema9_catalog_server:app",
                                   "--host", "127.0.0.1", "--port", str(PORT)], cwd=ROOT, env=env)
        for _ in range(120):
            if SERVER.poll() is not None:
                raise RuntimeError("测试服务启动失败")
            try:
                with urlopen(BASE + "/api/health", timeout=.5) as r:
                    health = json.load(r)
            except OSError:
                time.sleep(.1)
                continue
            assert health["data_mode"] == "custom"
            break
        else:
            raise RuntimeError("测试服务未就绪")

    @classmethod
    def tearDownClass(cls):
        global SERVER, TEMP_DIR
        if SERVER is not None:
            SERVER.terminate()
            try:
                SERVER.wait(timeout=10)
            except Exception:
                SERVER.kill()
            SERVER = None
        if TEMP_DIR is not None:
            try:
                TEMP_DIR.cleanup()
            except Exception:
                pass
            TEMP_DIR = None

    @contextmanager
    def _open(self, state):
        with sync_playwright() as p:
            browser = p.chromium.launch(executable_path=CHROMIUM)
            page = browser.new_page()
            page.set_default_timeout(8000)
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.route("**/api/v2/**", make_handler(state))
            page.goto(BASE)
            page.get_by_role("button", name="资料审核", exact=True).click()
            page.locator("section.review-workbench").wait_for()
            yield page, errors
            browser.close()

    @contextmanager
    def _open_catalog(self, state):
        with sync_playwright() as p:
            browser = p.chromium.launch(executable_path=CHROMIUM)
            page = browser.new_page()
            page.set_default_timeout(8000)
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.route("**/api/v2/**", make_handler(state))
            page.goto(BASE)
            page.get_by_role("button", name="Schema 9 目录", exact=True).click()
            page.get_by_role("heading", name="Schema 9 资料目录").wait_for()
            yield page, errors
            browser.close()

    def _open_asset(self, page, row_text):
        page.get_by_role("row").filter(has_text=row_text).get_by_role("button", name="审核 / 查看").click()
        page.locator(".review-detail").wait_for()

    def _tab(self, page, name):
        page.get_by_role("tab", name=name).click()

    def _editor_row(self, page, name):
        rows = page.locator(".review-editor .inlineform")
        for i in range(rows.count()):
            inp = rows.nth(i).locator('input[aria-label="字段名"]')
            if inp.count() and inp.input_value() == name:
                return rows.nth(i)
        raise AssertionError(f"field row not found: {name}")

    def test_list_filters_and_structured_detail_hides_technical_fields(self):
        state = build_state()
        with self._open(state) as (page, errors):
            page.get_by_text("临时环境（可写审核）", exact=False).wait_for()
            page.get_by_role("row").filter(has_text="技能/能力候选").first.wait_for()
            # filter by kind -> only asset-han-skill
            page.get_by_label("资料分类").select_option("ability_candidate")
            page.get_by_text("共 1 条审核资料", exact=False).wait_for()
            self.assertEqual(page.get_by_role("row").filter(has_text="CAND-002").count(), 0)
            page.get_by_label("资料分类").select_option("")
            page.get_by_text("共 3 条审核资料", exact=False).wait_for()
            # filter by disposition
            page.get_by_label("列表审核状态").select_option("accepted")
            page.get_by_text("共 1 条审核资料", exact=False).wait_for()
            page.get_by_role("row").filter(has_text="简单候选").wait_for()
            page.get_by_label("列表审核状态").select_option("")
            # filter by batch/unit
            page.get_by_label("批次单元").fill("0701-0825")
            page.get_by_text("共 1 条审核资料", exact=False).wait_for()
            page.get_by_role("row").filter(has_text="EV-701-001").wait_for()
            page.get_by_label("批次单元").fill("")
            page.get_by_text("共 3 条审核资料", exact=False).wait_for()
            # search by local_id
            page.get_by_placeholder("资产 ID 或 local_id").fill("SKILL-001")
            page.wait_for_timeout(500)
            page.get_by_text("共 1 条审核资料", exact=False).wait_for()
            page.get_by_placeholder("资产 ID 或 local_id").fill("")
            page.wait_for_timeout(500)
            page.get_by_text("共 3 条审核资料", exact=False).wait_for()

            self._open_asset(page, "机械师进阶")
            panel = page.locator('[role="tabpanel"][aria-label="结构化资料"]')
            panel.get_by_text("机械师进阶").first.wait_for()
            panel.get_by_text("技能/能力候选").first.wait_for()
            panel.get_by_text("第 701 章、第 705 章").wait_for()
            panel.get_by_text("待人工审核").first.wait_for()
            # known business fields and unknown vs 0
            self.assertEqual(panel.get_by_text("未知", exact=True).count(), 1)
            panel.get_by_text("0", exact=True).wait_for()
            panel.get_by_text("9007199254740993", exact=True).wait_for()
            # associations
            panel.get_by_text("韩萧", exact=True).first.wait_for()
            panel.get_by_text("机械师", exact=True).first.wait_for()
            panel.get_by_text("图纸解析", exact=True).first.wait_for()
            # technical fields / internal IDs hidden by default
            visible = panel.inner_text()
            self.assertNotIn("asset-han-skill", visible)
            self.assertNotIn("row_sha256", visible)
            self.assertNotIn("source_refs", visible)
            # expand technical section -> visible
            panel.get_by_text("内部标识、原始 JSON 与技术字段", exact=False).click()
            panel.get_by_text("asset-han-skill", exact=True).first.wait_for()
            assert not errors, errors

    def test_original_candidate_diff_history_and_unsaved_prompt(self):
        state = build_state()
        with self._open(state) as (page, errors):
            self._open_asset(page, "机械师进阶")
            self._tab(page, "原始与修订")
            panel = page.locator('[role="tabpanel"][aria-label="原始与修订"]')
            panel.get_by_text("字段差异：原始资料（只读） → 当前候选修订", exact=False).wait_for()
            panel.get_by_text("原始技能", exact=True).wait_for()
            panel.get_by_text("机械师进阶", exact=True).wait_for()
            panel.get_by_text("删除", exact=True).wait_for()
            panel.get_by_text("修改", exact=True).first.wait_for()
            # original view read-only
            panel.get_by_role("button", name="原始资料", exact=True).click()
            panel.get_by_role("heading", name="原始资料（只读，不可修改）").wait_for()
            original_text = panel.locator("pre").first.inner_text()
            self.assertIn("原始技能", original_text)
            self.assertNotIn("机械师进阶", original_text)
            # current candidate view
            panel.get_by_role("button", name="当前候选修订", exact=True).click()
            panel.get_by_role("heading", name="当前候选修订", exact=False).wait_for()
            self.assertIn("机械师进阶", panel.locator("pre").first.inner_text())
            # historical revision view
            panel.get_by_role("button", name="历史版本", exact=True).click()
            panel.get_by_text("#1", exact=True).wait_for()
            panel.get_by_text("#2", exact=True).wait_for()
            panel.get_by_role("row").filter(has_text="#2").get_by_role("button", name="查看此版本").click()
            panel.get_by_role("heading", name="历史版本 #2").wait_for()
            hist_text = panel.locator(".review-history-view pre").inner_text()
            self.assertIn("机械师进阶", hist_text)
            # unsaved prompt in editor and diff
            self._tab(page, "审核编辑")
            row = self._editor_row(page, "description")
            row.locator('textarea[aria-label="字段值"]').fill("已修改未保存")
            page.locator(".review-detail-head").get_by_text("有未保存修改", exact=False).wait_for()
            page.get_by_role("tab", name="原始与修订").click()
            panel = page.locator('[role="tabpanel"][aria-label="原始与修订"]')
            panel.get_by_text("当前候选包含未保存修改", exact=False).wait_for()
            panel.get_by_role("button", name="字段差异", exact=True).click()
            panel.get_by_text("已修改未保存", exact=True).wait_for()
            # switching asset while dirty asks for confirmation; dismiss keeps detail
            page.once("dialog", lambda d: d.dismiss())
            page.get_by_role("row").filter(has_text="简单候选").get_by_role("button", name="审核 / 查看").click()
            page.locator(".review-detail-head").get_by_text("机械师进阶", exact=False).wait_for()
            page.once("dialog", lambda d: d.accept())
            page.get_by_role("row").filter(has_text="简单候选").get_by_role("button", name="审核 / 查看").click()
            page.locator(".review-detail-head").get_by_text("简单候选", exact=False).wait_for()
            assert not errors, errors

    def test_evidence_display_concise_and_unresolved_not_shown_as_evidence(self):
        state = build_state()
        with self._open(state) as (page, errors):
            self._open_asset(page, "机械师进阶")
            self._tab(page, "来源与证据")
            panel = page.locator('[role="tabpanel"][aria-label="来源与证据"]')
            panel.get_by_text("3 条", exact=False).first.wait_for()
            # collapsed until user explicitly asks to expand
            self.assertEqual(page.locator(".review-evidence").count(), 0)
            panel.get_by_role("button", name="展开来源与证据").click()
            panel.get_by_text("《超神机械师》第1章", exact=True).wait_for()
            panel.get_by_text("原文引用测试", exact=True).wait_for()
            panel.get_by_text("来源定位：p.12", exact=True).wait_for()
            panel.get_by_text("核验状态：已核验", exact=True).first.wait_for()
            panel.get_by_text("《超神机械师》第701章", exact=True).wait_for()
            panel.get_by_text("韩萧解析了图纸，习得新技能。", exact=True).wait_for()
            panel.get_by_text("来源定位：第701章第3段", exact=True).wait_for()
            # only two real evidence records; the missing ref is listed separately
            self.assertEqual(page.locator(".review-evidence").count(), 2)
            panel.get_by_text("未解析引用（不计为证据）", exact=False).wait_for()
            panel.get_by_text("EV-MISSING", exact=False).first.wait_for()
            # complex evidence fields are default-collapsed
            details = panel.locator("details").filter(has_text="证据详细字段")
            self.assertEqual(details.count(), 2)
            self.assertIsNone(details.first.get_attribute("open"))
            assert not errors, errors

    def test_review_edit_validation_confirm_and_save_success(self):
        state = build_state()
        with self._open(state) as (page, errors):
            self._open_asset(page, "机械师进阶")
            self._tab(page, "审核编辑")
            panel = page.locator('[role="tabpanel"][aria-label="审核编辑"]')
            # missing reason blocks submit before confirmation
            page.get_by_label("审核状态", exact=True).select_option("accepted")
            page.get_by_label("审核原因", exact=True).fill("")
            panel.get_by_role("button", name=re.compile("保存审核")).click()
            page.get_by_text("审核原因必填", exact=False).wait_for()
            self.assertEqual(page.locator('[role="dialog"]').count(), 0)
            self.assertEqual(len(state["requests"]), 0)
            # edit candidate fields; types/values preserved
            page.get_by_label("审核原因", exact=True).fill("已核对来源")
            self._editor_row(page, "level").locator('input[aria-label="字段值"]').fill("6")
            self._editor_row(page, "description").locator('textarea[aria-label="字段值"]').fill("已编辑描述")
            panel.get_by_role("button", name=re.compile("保存审核")).click()
            dialog = page.get_by_role("dialog", name="确认保存审核")
            dialog.wait_for()
            dialog.get_by_text("已接受", exact=False).wait_for()
            dialog.get_by_text("已核对来源", exact=False).wait_for()
            dialog.get_by_text("2 处", exact=False).wait_for()
            # cancel does not send PATCH and keeps edits
            dialog.get_by_role("button", name="取消").click()
            self.assertEqual(len(state["requests"]), 0)
            self.assertEqual(self._editor_row(page, "description").locator('textarea[aria-label="字段值"]').input_value(), "已编辑描述")
            # confirm sends PATCH exactly once with expected_revision=2
            panel.get_by_role("button", name=re.compile("保存审核")).click()
            page.get_by_role("dialog", name="确认保存审核").get_by_role("button", name="确认提交").click()
            page.get_by_text("审核已保存：修订 v3 · 状态 已接受", exact=False).wait_for()
            self.assertEqual(len(state["requests"]), 1)
            sent = state["requests"][0]
            self.assertEqual(sent["asset_id"], "asset-han-skill")
            self.assertEqual(sent["body"]["expected_revision"], 2)
            self.assertEqual(sent["body"]["disposition"], "accepted")
            self.assertEqual(sent["body"]["reason"], "已核对来源")
            self.assertEqual(sent["body"]["candidate"]["level"], 6)
            self.assertEqual(sent["body"]["candidate"]["description"], "已编辑描述")
            self.assertEqual(sent["body"]["candidate"]["big_number"], "9007199254740993")
            self.assertEqual(sent["body"]["candidate"]["score"], 0)
            # original payload unchanged in mock backend; UI refreshed to new revision
            main = next(a for a in state["staging"] if a["asset_id"] == "asset-han-skill")
            self.assertEqual(main["original_payload"], {"name": "原始技能", "level": 5, "old_field": "保留"})
            page.locator(".review-detail-head").get_by_text("已接受", exact=False).wait_for()
            page.locator(".review-detail-head").get_by_text("v3", exact=False).wait_for()
            self.assertEqual(page.locator(".review-dirty-banner").count(), 0)
            # list row refreshed too
            page.get_by_role("row").filter(has_text="机械师进阶").get_by_text("已接受", exact=False).wait_for()
            # history now includes #3
            self._tab(page, "原始与修订")
            panel2 = page.locator('[role="tabpanel"][aria-label="原始与修订"]')
            panel2.get_by_role("button", name="历史版本", exact=True).click()
            panel2.get_by_text("#3", exact=True).wait_for()
            assert not errors, errors

    def test_review_409_conflict_preserves_edits_and_does_not_overwrite(self):
        state = build_state()
        state["conflict_once"] = True
        with self._open(state) as (page, errors):
            self._open_asset(page, "机械师进阶")
            self._tab(page, "审核编辑")
            panel = page.locator('[role="tabpanel"][aria-label="审核编辑"]')
            page.get_by_label("审核状态", exact=True).select_option("accepted")
            page.get_by_label("审核原因", exact=True).fill("我的审核原因")
            self._editor_row(page, "description").locator('textarea[aria-label="字段值"]').fill("我的修改")
            panel.get_by_role("button", name=re.compile("保存审核")).click()
            page.get_by_role("dialog", name="确认保存审核").get_by_role("button", name="确认提交").click()
            page.get_by_text("版本冲突", exact=False).first.wait_for()
            conflict_box = panel.locator(".review-conflict")
            conflict_box.wait_for()
            conflict_box.get_by_text("未自动覆盖其他修订", exact=False).wait_for()
            conflict_box.get_by_text("v2", exact=False).first.wait_for()
            conflict_box.get_by_text("v3", exact=False).first.wait_for()
            # edits preserved, server latest shown in conflict diff, no silent overwrite
            self.assertEqual(self._editor_row(page, "description").locator('textarea[aria-label="字段值"]').input_value(), "我的修改")
            conflict_box.get_by_text("我的修改", exact=False).first.wait_for()
            conflict_box.get_by_text("他人修订", exact=False).first.wait_for()
            self.assertEqual(page.locator(".review-dirty-banner").count() >= 1, True)
            main = next(a for a in state["staging"] if a["asset_id"] == "asset-han-skill")
            self.assertEqual(main["revision"], 3)
            self.assertEqual(main["candidate"]["name"], "他人修订")
            self.assertEqual(len(state["requests"]), 1)  # the rejected 409 attempt only
            self.assertNotIn("审核已保存", page.locator(".review-detail").inner_text())
            # explicit second confirm resubmits against latest revision v3
            panel.get_by_role("button", name=re.compile("保存审核")).click()
            dialog = page.get_by_role("dialog", name="确认保存审核")
            dialog.get_by_text("基于服务器修订 v3 提交", exact=False).wait_for()
            dialog.get_by_role("button", name="确认提交").click()
            page.get_by_text("审核已保存：修订 v4 · 状态 已接受", exact=False).wait_for()
            self.assertEqual(len(state["requests"]), 2)
            self.assertEqual(state["requests"][1]["body"]["expected_revision"], 3)
            self.assertEqual(state["requests"][1]["body"]["candidate"]["description"], "我的修改")
            self.assertEqual(state["requests"][1]["body"]["reason"], "我的审核原因")
            self.assertEqual(len(state["revisions"]["asset-han-skill"]), 4)
            self.assertEqual(state["revisions"]["asset-han-skill"][-1]["candidate"]["description"], "我的修改")
            self.assertEqual(page.locator(".review-conflict").count(), 0)
            assert not errors, errors

    def test_business_category_and_chapter_filters(self):
        state = build_state()
        with self._open(state) as (page, errors):
            page.get_by_text("共 3 条审核资料", exact=False).wait_for()
            page.get_by_label("业务分类").select_option("ability")
            page.get_by_text("共 1 条审核资料", exact=False).wait_for()
            page.get_by_role("row").filter(has_text="机械师进阶").wait_for()
            self.assertEqual(page.get_by_role("row").filter(has_text="CAND-002").count(), 0)
            page.get_by_label("业务分类").select_option("")
            page.get_by_text("共 3 条审核资料", exact=False).wait_for()
            page.get_by_label("章节").fill("705")
            page.get_by_text("共 1 条审核资料", exact=False).wait_for()
            page.get_by_role("row").filter(has_text="机械师进阶").wait_for()
            page.get_by_label("章节").fill("701")
            page.get_by_text("共 2 条审核资料", exact=False).wait_for()
            page.get_by_label("章节").fill("")
            page.get_by_text("共 3 条审核资料", exact=False).wait_for()
            # existing filters remain present
            self.assertEqual(page.get_by_label("资料分类").count(), 1)
            self.assertEqual(page.get_by_label("列表审核状态").count(), 1)
            self.assertEqual(page.get_by_label("批次单元").count(), 1)
            assert not errors, errors

    def test_catalog_entry_opens_same_asset_in_review_workbench(self):
        state = build_state()
        with self._open_catalog(state) as (page, errors):
            page.get_by_text("临时审核资产 3", exact=False).wait_for()
            page.get_by_role("row").filter(has_text="SKILL-001").get_by_role("button", name="查看").click()
            page.get_by_role("button", name="进入资料审核").wait_for()
            # catalog detail is read-only: no candidate editor or review buttons remain
            self.assertEqual(page.get_by_role("button", name="接受", exact=True).count(), 0)
            self.assertEqual(page.locator('input[aria-label="字段名"]').count(), 0)
            page.get_by_role("button", name="进入资料审核").click()
            page.locator("section.review-workbench").wait_for()
            page.locator(".review-detail-head").get_by_text("机械师进阶", exact=False).wait_for()
            panel = page.locator('[role="tabpanel"][aria-label="结构化资料"]')
            panel.get_by_text("机械师进阶").first.wait_for()
            self.assertEqual(len(state["requests"]), 0)
            assert not errors, errors

    def test_payload_business_fields_expand_nested_and_preserve_all_values(self):
        state = build_state()
        payload_candidate = {
            "asset_id": "asset-payload", "unit": "u-payload", "kind": "entity_candidate",
            "payload": {
                "entity_id": "ENT-PAYLOAD", "entity_kind": "character", "raw_name": "原始名",
                "description": "原始描述", "chapter_number": 701, "score": 0,
                "unknown_value": None, "flags": True, "tags": ["a", "b"], "meta": {"x": 1},
                "big_number": 9007199254740993,
            },
        }
        payload_asset = _asset(
            "asset-payload", "PAYLOAD-001", "entity_candidate",
            copy.deepcopy(payload_candidate), copy.deepcopy(payload_candidate),
            unit="u-payload", revision=1, disposition="unreviewed", chapters=[701],
        )
        state["staging"].append(payload_asset)
        state["revisions"]["asset-payload"] = [{
            "revision": 1, "candidate": copy.deepcopy(payload_candidate), "disposition": "unreviewed",
            "reason": None, "edited_by": "fixture", "edited_at": "2026-12-31T00:00:00+00:00",
        }]
        with self._open(state) as (page, errors):
            page.get_by_text("共 4 条审核资料", exact=False).wait_for()
            self._open_asset(page, "原始名")
            self._tab(page, "审核编辑")
            panel = page.locator('[role="tabpanel"][aria-label="审核编辑"]')
            # payload wrapper is expanded into its business fields, not a top-level payload row
            business_names = [
                page.locator(".review-editor > .inlineform input[aria-label=\"字段名\"]").nth(i).input_value()
                for i in range(page.locator(".review-editor > .inlineform input[aria-label=\"字段名\"]").count())
            ]
            self.assertNotIn("payload", business_names)
            for field in ("entity_kind", "raw_name", "description", "chapter_number", "score", "unknown_value", "flags", "tags", "meta", "big_number"):
                row = self._editor_row(page, field)
                self.assertTrue(row.count() > 0, field)
            desc_row = self._editor_row(page, "description")
            self.assertEqual(desc_row.locator("textarea").input_value(), "原始描述")
            self.assertEqual(desc_row.locator('select[aria-label="字段类型"]').input_value(), "text")
            self.assertEqual(self._editor_row(page, "chapter_number").locator('select[aria-label="字段类型"]').input_value(), "number")
            self.assertEqual(self._editor_row(page, "chapter_number").locator('input[aria-label="字段值"]').input_value(), "701")
            self.assertEqual(self._editor_row(page, "score").locator('select[aria-label="字段类型"]').input_value(), "number")
            self.assertEqual(self._editor_row(page, "score").locator('input[aria-label="字段值"]').input_value(), "0")
            self.assertEqual(self._editor_row(page, "big_number").locator('select[aria-label="字段类型"]').input_value(), "number")
            self.assertEqual(self._editor_row(page, "big_number").locator('input[aria-label="字段值"]').input_value(), "9007199254740993")
            self.assertEqual(self._editor_row(page, "unknown_value").locator('select[aria-label="字段类型"]').input_value(), "null")
            self.assertEqual(self._editor_row(page, "unknown_value").locator('input[aria-label="字段值"]').input_value(), "null")
            self.assertEqual(self._editor_row(page, "flags").locator('select[aria-label="字段类型"]').input_value(), "boolean")
            self.assertEqual(self._editor_row(page, "flags").locator('input[aria-label="字段值"]').input_value(), "true")
            self.assertEqual(self._editor_row(page, "tags").locator('select[aria-label="字段类型"]').input_value(), "json")
            self.assertEqual(self._editor_row(page, "meta").locator('select[aria-label="字段类型"]').input_value(), "json")
            # technical nested identifier is collapsed by default
            tech = page.locator(".review-editor details.review-tech")
            self.assertIsNone(tech.get_attribute("open"))
            tech.get_by_text("内部标识与技术字段", exact=False).click()
            self.assertEqual(self._editor_row(page, "entity_id").locator('input[aria-label="字段值"]').input_value(), "ENT-PAYLOAD")
            # edit nested fields; types and precision preserved; unknown/null/bool/array/object untouched
            desc_row.locator('textarea[aria-label="字段值"]').fill("更新描述")
            self._editor_row(page, "chapter_number").locator('input[aria-label="字段值"]').fill("702")
            self._editor_row(page, "big_number").locator('input[aria-label="字段值"]').fill("9007199254740995")
            page.get_by_label("审核状态", exact=True).select_option("accepted")
            page.get_by_label("审核原因", exact=True).fill("payload 字段编辑")
            panel.get_by_role("button", name=re.compile("保存审核")).click()
            dialog = page.get_by_role("dialog", name="确认保存审核")
            dialog.wait_for()
            dialog.get_by_role("button", name="确认提交").click()
            page.get_by_text("审核已保存：修订 v2 · 状态 已接受", exact=False).wait_for()
            self.assertEqual(len(state["requests"]), 1)
            sent = state["requests"][0]["body"]["candidate"]
            # wrapper structure preserved; payload fields stay nested and unmodified fields retained
            self.assertEqual(sent["asset_id"], "asset-payload")
            self.assertEqual(sent["unit"], "u-payload")
            self.assertEqual(sent["kind"], "entity_candidate")
            self.assertNotIn("description", sent)
            self.assertNotIn("chapter_number", sent)
            self.assertNotIn("big_number", sent)
            payload = sent["payload"]
            self.assertEqual(payload["entity_id"], "ENT-PAYLOAD")
            self.assertEqual(payload["entity_kind"], "character")
            self.assertEqual(payload["raw_name"], "原始名")
            self.assertEqual(payload["description"], "更新描述")
            self.assertEqual(payload["chapter_number"], 702)
            self.assertEqual(payload["big_number"], 9007199254740995)
            self.assertEqual(payload["score"], 0)
            self.assertIsNone(payload["unknown_value"])
            self.assertIs(payload["flags"], True)
            self.assertEqual(payload["tags"], ["a", "b"])
            self.assertEqual(payload["meta"], {"x": 1})
            self.assertEqual(payload_asset["original_payload"], payload_candidate)
            assert not errors, errors

    def test_unsaved_review_edit_blocks_navigation_until_confirmed(self):
        state = build_state()
        with self._open(state) as (page, errors):
            self._open_asset(page, "机械师进阶")
            self._tab(page, "审核编辑")
            desc = self._editor_row(page, "description").locator('textarea[aria-label="字段值"]')
            desc.fill("未保存描述")
            page.locator(".review-detail-head").get_by_text("有未保存修改", exact=False).wait_for()
            # cancel navigation: stay on review page and keep edit
            page.once("dialog", lambda d: d.dismiss())
            page.get_by_role("button", name="总览", exact=True).click()
            page.locator("section.review-workbench").wait_for()
            self.assertEqual(self._editor_row(page, "description").locator('textarea[aria-label="字段值"]').input_value(), "未保存描述")
            # confirm navigation: discard unsaved edit and switch page
            page.once("dialog", lambda d: d.accept())
            page.get_by_role("button", name="总览", exact=True).click()
            page.get_by_text("创作资料工作台", exact=False).first.wait_for()
            # clean review page switches without confirmation
            unexpected = []
            page.on("dialog", lambda d: (unexpected.append(d.message), d.accept()))
            page.get_by_role("button", name="资料审核", exact=True).click()
            page.locator("section.review-workbench").wait_for()
            self._open_asset(page, "简单候选")
            page.get_by_role("button", name="总览", exact=True).click()
            page.get_by_text("创作资料工作台", exact=False).first.wait_for()
            self.assertEqual(unexpected, [])
            assert not errors, errors

    def test_formal_mode_is_read_only(self):
        state = build_state(mode="formal")
        with self._open(state) as (page, errors):
            page.get_by_text("正式环境（只读）", exact=False).wait_for()
            self._open_asset(page, "机械师进阶")
            self._tab(page, "审核编辑")
            panel = page.locator('[role="tabpanel"][aria-label="审核编辑"]')
            panel.get_by_text("当前为正式环境，审核写入已禁用", exact=False).first.wait_for()
            self.assertEqual(panel.get_by_role("button", name=re.compile("保存审核")).count(), 0)
            self.assertEqual(panel.get_by_role("button", name="确认提交").count(), 0)
            self.assertTrue(page.get_by_label("审核状态", exact=True).is_disabled())
            self.assertTrue(page.get_by_label("审核原因", exact=True).is_disabled())
            self.assertTrue(self._editor_row(page, "description").locator('textarea[aria-label="字段值"]').is_disabled())
            # read-only original/evidence still available
            self._tab(page, "来源与证据")
            page.get_by_role("button", name="展开来源与证据").click()
            page.get_by_text("原文引用测试", exact=True).wait_for()
            self.assertEqual(len(state["requests"]), 0)
            assert not errors, errors


if __name__ == "__main__":
    unittest.main(verbosity=2)
