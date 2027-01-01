"""Browser interaction tests for the Schema 9 catalog frontend.

The real FastAPI server is started on port 18082 with a throwaway HMS_DATA_DIR
(so it serves frontend/dist and the legacy /api endpoints). Every /api/v2 call
is intercepted with Playwright page.route and answered with contract-shaped mock
data, which lets us deterministically exercise pagination, search, filters,
structured detail, evidence drill-down, the staging editor, 409 conflicts and
the formal-mode read-only behaviour without touching the real database.
"""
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
PORT = int(os.environ.get("HMS_UI_PORT", "18082"))
BASE = f"http://127.0.0.1:{PORT}"
CHROMIUM = os.environ.get("CHROMIUM_PATH")
SERVER: "subprocess.Popen | None" = None
TEMP_DIR: "tempfile.TemporaryDirectory | None" = None


def _entity(i, etype="character", cont="cont-main", name=None):
    return {
        "id": f"ent-{i:02d}", "entity_type": etype,
        "name": name or f"实体{i:02d}", "description": f"描述{i:02d}",
        "source_type": "canon", "canon_status": "verified", "status": "active",
        "current_version": 1, "metadata": {"k": i}, "created_at": "2026-01-01T00:00:00",
        "updated_at": "2026-01-01T00:00:00", "continuity_id": cont, "identity_status": "confirmed",
    }


def build_state(mode="temp", empty_entities=False):
    entities = [] if empty_entities else [
        _entity(1, "character", "cont-main", "阿尔法"),
        _entity(2, "character", "cont-main", "贝塔"),
        _entity(3, "profession", "cont-main", "战士"),
        _entity(4, "skill", "cont-other", "搜索目标"),
    ] + [_entity(i, "item", "cont-other") for i in range(5, 26)]
    return {
        "schema": {"architecture": "HMS-SCHEMA-002", "schema_version": 9, "mode": mode,
                   "catalog_tables": 16, "staging_enabled": True, "db_identity": "mock"},
        "continuities": [{"id": "cont-main", "name": "主线", "kind": "canon", "parent_id": None},
                         {"id": "cont-other", "name": "支线", "kind": "fanwork", "parent_id": None}],
        "entities": entities,
        "observations": {"ent-01": [
            {"id": "obs-1", "subject_entity_id": "ent-01", "predicate_key": "level",
             "value_kind": "number", "value_status": "known", "value": 83, "unit": "级",
             "assertion_kind": "canon_explicit", "review_status": "verified", "chapter": 232, "context": {}},
            {"id": "obs-2", "subject_entity_id": "ent-01", "predicate_key": "gender",
             "value_kind": "text", "value_status": "unknown", "value": None, "unit": None,
             "assertion_kind": "inference", "review_status": "unreviewed", "chapter": None, "context": {}},
            {"id": "obs-3", "subject_entity_id": "ent-01", "predicate_key": "stamina",
             "value_kind": "number", "value_status": "explicit_zero", "value": 0, "unit": None,
             "assertion_kind": "canon_explicit", "review_status": "verified", "chapter": 232, "context": {}},
        ]},
        "obs_sources": {"obs-1": [
            {"source_id": "src-1", "work_title": "原著正文", "chapter": 232, "locator_short": "p.12",
             "verification_status": "verified", "evidence_role": "supports", "field_path": "$"},
        ]},
        "sources": {"src-1": {"source": {"id": "src-1", "title": "原著正文", "source_type": "canon", "location": "vol1"},
                              "context": {"document_title": "第一卷", "edition": "初版", "locator_short": "p.12"},
                              "chapters": [{"number": 232, "title": "觉醒", "start_offset": 100, "end_offset": 200, "index_version": 1}]}},
        "relations": {"ent-01": [
            {"id": "rel-1", "source_entity_id": "ent-01", "target_entity_id": "faction-x",
             "relation_type": "所属", "direction": "directed", "metadata": {}, "document_id": None,
             "first_chapter": 1, "last_chapter": 232, "assertion_kind": "canon_explicit",
             "review_status": "verified", "target_name": "某势力", "source_name": "阿尔法",
             "sources": [{"source_id": "src-1", "work_title": "原著正文", "evidence_role": "supports"}]},
        ]},
        "staging": [
            {"asset_id": "asset-1", "kind": "candidate", "local_id": "local-1", "unit": "unit-a",
             "revision": 2, "disposition": "unreviewed", "reason": None,
             "candidate": {"name": "候选人物", "level": 83, "meta": {"trait": "brave"}},
             "original_payload": {"name": "原始人物", "level": 83}, "chapters": [], "source_refs": [],
             "reference_candidates": [], "locator": {}},
            {"asset_id": "asset-2", "kind": "candidate", "local_id": "local-2", "unit": "unit-b",
             "revision": 1, "disposition": "accepted", "reason": "已核验",
             "candidate": {"name": "已接受"}, "original_payload": {}, "chapters": [], "source_refs": [],
             "reference_candidates": [], "locator": {}},
        ],
        "revision": {"asset-1": 2, "asset-2": 1},
        "revisions": {
            "asset-1": [
                {"revision": 1, "candidate": {"name": "候选人物", "level": 83}, "disposition": "unreviewed",
                 "reason": None, "edited_by": "fixture", "edited_at": "2026-12-31T00:00:00+00:00"},
                {"revision": 2, "candidate": {"name": "候选人物", "level": 83, "meta": {"trait": "brave"}},
                 "disposition": "unreviewed", "reason": None, "edited_by": "api", "edited_at": "2026-12-31T00:01:00+00:00"},
            ],
            "asset-2": [
                {"revision": 1, "candidate": {"name": "已接受"}, "disposition": "accepted",
                 "reason": "已核验", "edited_by": "api", "edited_at": "2026-12-31T00:00:00+00:00"},
            ],
        },
        "narrative": {"ent-01": []},
        "fail_obs_sources": {},
        "conflict_once": True,
    }


def _staging_asset(asset_id, local_id, candidate, revision=1, disposition="unreviewed", reason=None, unit="u"):
    return {"asset_id": asset_id, "kind": "candidate", "local_id": local_id, "unit": unit,
            "revision": revision, "disposition": disposition, "reason": reason,
            "candidate": candidate, "original_payload": {}, "chapters": [],
            "source_refs": [], "reference_candidates": [], "locator": {}}


def make_staging_state(assets, mode="temp", conflict_once=False):
    base = build_state(mode=mode)
    base["staging"] = assets
    base["revision"] = {a["asset_id"]: a.get("revision", 0) for a in assets}
    base["revisions"] = {
        a["asset_id"]: [{"revision": a.get("revision", 1), "candidate": a.get("candidate", {}),
                         "disposition": a.get("disposition", "unreviewed"), "reason": a.get("reason"),
                         "edited_by": "fixture", "edited_at": "2026-12-31T00:00:00+00:00"}]
        for a in assets
    }
    base["conflict_once"] = conflict_once
    return base


def make_handler(state, force_schema_status=None, delays=None):
    def handler(route, request):
        url = urlparse(request.url)
        path = url.path
        qs = parse_qs(url.query)
        method = request.method
        segs = [s for s in path.split("/") if s]  # ['api','v2',...]
        body = {}
        if method in ("POST", "PATCH") and request.post_data:
            try: body = json.loads(request.post_data)
            except Exception: body = {}
        status = 200
        try:
            if path == "/api/v2/schema":
                if force_schema_status is not None:
                    status = force_schema_status; payload = {"code": status, "message": "schema not ready", "details": {}}
                else:
                    payload = state["schema"]
            elif path == "/api/v2/continuities":
                payload = state["continuities"]
            elif path == "/api/v2/catalog/facets":
                ents = state["entities"]
                def _pairs(d):
                    arr = [{"key": k, "count": v} for k, v in d.items() if v]
                    arr.sort(key=lambda x: (-x["count"], x["key"]))
                    return arr
                by_type, by_cont, by_id = {}, {}, {}
                for e in ents:
                    by_type[e["entity_type"]] = by_type.get(e["entity_type"], 0) + 1
                    cid = e.get("continuity_id") or "__none__"
                    by_cont[cid] = by_cont.get(cid, 0) + 1
                    ids = e.get("identity_status") or "__none__"
                    by_id[ids] = by_id.get(ids, 0) + 1
                cont_map = {c["id"]: c for c in state["continuities"]}
                by_cont_arr = []
                for cid, cnt in by_cont.items():
                    c = cont_map.get(cid)
                    by_cont_arr.append({"id": cid, "name": c["name"] if c else "未归属",
                                        "kind": c["kind"] if c else None, "count": cnt})
                by_cont_arr.sort(key=lambda x: x["name"])
                staging = state["staging"]
                by_disp, by_kind = {}, {}
                for a in staging:
                    dk = a.get("disposition") or "__none__"
                    by_disp[dk] = by_disp.get(dk, 0) + 1
                    by_kind[a["kind"]] = by_kind.get(a["kind"], 0) + 1
                by_rs, obs_total = {}, 0
                for v in state["observations"].values():
                    for o in v:
                        obs_total += 1
                        by_rs[o["review_status"]] = by_rs.get(o["review_status"], 0) + 1
                payload = {"schema_version": 9,
                    "entities": {"total": len(ents), "by_type": _pairs(by_type),
                                 "by_continuity": by_cont_arr, "by_identity": _pairs(by_id)},
                    "staging": {"total": len(staging), "by_disposition": _pairs(by_disp), "by_kind": _pairs(by_kind)},
                    "observations": {"total": obs_total, "by_review_status": _pairs(by_rs)}}
            elif path == "/api/v2/observations":
                items = []
                for v in state["observations"].values():
                    items.extend(v)
                if qs.get("review_status"):
                    items = [o for o in items if o["review_status"] == qs["review_status"][0]]
                total = len(items)
                limit = int(qs.get("limit", ["50"])[0]); offset = int(qs.get("offset", ["0"])[0])
                payload = {"items": items[offset:offset + limit], "total": total, "limit": limit, "offset": offset}
            elif path == "/api/v2/entities" and segs[-1] == "entities":
                items = state["entities"]
                if qs.get("q"):
                    q = qs["q"][0].lower(); items = [e for e in items if q in (e["id"] + e["name"]).lower()]
                if qs.get("entity_type"): items = [e for e in items if e["entity_type"] == qs["entity_type"][0]]
                if qs.get("continuity_id"): items = [e for e in items if e["continuity_id"] == qs["continuity_id"][0]]
                total = len(items)
                limit = int(qs.get("limit", ["20"])[0]); offset = int(qs.get("offset", ["0"])[0])
                payload = {"items": items[offset:offset + limit], "total": total, "limit": limit, "offset": offset}
            elif path.startswith("/api/v2/entities/"):
                eid = segs[3]
                if len(segs) == 4:
                    payload = next((e for e in state["entities"] if e["id"] == eid), None)
                    if payload is None: status = 404; payload = {"code": 404, "message": "missing", "details": {}}
                elif len(segs) == 5 and segs[4] == "observations":
                    items = state["observations"].get(eid, []); limit = int(qs.get("limit", ["50"])[0]); offset = int(qs.get("offset", ["0"])[0])
                    payload = {"items": items[offset:offset + limit], "total": len(items), "limit": limit, "offset": offset}
                elif len(segs) == 5 and segs[4] == "relations":
                    items = state["relations"].get(eid, []); payload = {"items": items, "total": len(items)}
                elif len(segs) == 5 and segs[4] == "narrative-events":
                    items = state.get("narrative", {}).get(eid, [])
                    limit = int(qs.get("limit", ["50"])[0]); offset = int(qs.get("offset", ["0"])[0])
                    payload = {"items": items[offset:offset + limit], "total": len(items), "limit": limit, "offset": offset}
                elif len(segs) == 5 and segs[4] == "possessions":
                    payload = {"instances": [], "observations": []}
                else:
                    status = 404; payload = {"code": 404, "message": "not found", "details": {}}
            elif path.startswith("/api/v2/observations/") and len(segs) == 5 and segs[4] == "sources":
                oid = segs[3]
                if state.get("fail_obs_sources", {}).get(oid):
                    status = 500; payload = {"code": 500, "message": "证据来源加载失败（模拟）", "details": {}}
                else:
                    payload = state["obs_sources"].get(oid, [])
            elif path.startswith("/api/v2/sources/") and len(segs) == 4:
                sid = segs[3]; payload = state["sources"].get(sid)
                if payload is None: status = 404; payload = {"code": 404, "message": "missing", "details": {}}
            elif path == "/api/v2/staging/assets" and method == "GET":
                items = state["staging"]
                if qs.get("kind"): items = [a for a in items if a["kind"] == qs["kind"][0]]
                if qs.get("unit"): items = [a for a in items if a["unit"] == qs["unit"][0]]
                if qs.get("disposition"): items = [a for a in items if a["disposition"] == qs["disposition"][0]]
                if qs.get("q"):
                    q = qs["q"][0].lower(); items = [a for a in items if q in (a["asset_id"] + a.get("local_id", "")).lower()]
                total = len(items)
                limit = int(qs.get("limit", ["50"])[0]); offset = int(qs.get("offset", ["0"])[0])
                payload = {"items": items[offset:offset + limit], "total": total, "page": offset // limit + 1, "page_size": limit}
            elif path.startswith("/api/v2/staging/assets/") and len(segs) == 5:
                aid = segs[4]
                asset = next((a for a in state["staging"] if a["asset_id"] == aid), None)
                if method == "GET":
                    if asset is None: status = 404; payload = {"code": 404, "message": "missing", "details": {}}
                    else: payload = {"asset": asset}
                elif method == "PATCH":
                    if state["schema"]["mode"] != "temp":
                        status = 403; payload = {"code": 403, "message": "formal mode forbids writes", "details": {}}
                    else:
                        cur = state["revision"].get(aid, 0)
                        if state["conflict_once"]:
                            state["conflict_once"] = False
                            state["revision"][aid] = cur + 1
                            if asset: asset["revision"] = cur + 1
                            status = 409; payload = {"code": 409, "message": "revision conflict", "details": {}}
                        elif cur != body.get("expected_revision"):
                            status = 409; payload = {"code": 409, "message": "revision conflict", "details": {}}
                        else:
                            disp = body.get("disposition", "unreviewed")
                            if disp != "unreviewed" and not (body.get("reason") or "").strip():
                                status = 400; payload = {"code": 400, "message": "reason required", "details": {}}
                            else:
                                state["revision"][aid] = cur + 1
                                if asset:
                                    asset["revision"] = cur + 1; asset["disposition"] = disp; asset["reason"] = body.get("reason")
                                    asset["candidate"] = body.get("candidate", {})
                                state.setdefault("revisions", {}).setdefault(aid, [])
                                state["revisions"][aid].append({"revision": cur + 1, "candidate": body.get("candidate", {}),
                                                                 "disposition": disp, "reason": body.get("reason"),
                                                                 "edited_by": "api", "edited_at": "2026-12-31T00:02:00+00:00"})
                                payload = {"asset_id": aid, "revision": cur + 1, "disposition": disp}
                else:
                    status = 405; payload = {"code": 405, "message": "method not allowed", "details": {}}
            elif path.startswith("/api/v2/staging/assets/") and len(segs) == 6 and segs[5] == "revisions":
                aid = segs[4]
                items = state.get("revisions", {}).get(aid, [])
                payload = {"asset_id": aid, "revisions": items, "total": len(items)}
            else:
                status = 404; payload = {"code": 404, "message": "not found", "details": {}}
        except Exception as exc:  # pragma: no cover - diagnostic
            status = 500; payload = {"code": 500, "message": str(exc), "details": {}}
        if delays:
            for pat, ms in delays.items():
                if pat in path:
                    time.sleep(ms / 1000)
                    break
        route.fulfill(status=status, content_type="application/json; charset=utf-8",
                      body=json.dumps(payload, ensure_ascii=False).encode("utf-8"))
    return handler


def new_page(browser):
    page = browser.new_page()
    page.set_default_timeout(8000)
    return page


def go_catalog(page):
    page.goto(BASE)
    page.get_by_role("button", name="Schema 9 目录").click()


class Schema9CatalogUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        global SERVER, TEMP_DIR
        with socket.socket() as sock:
            if sock.connect_ex(("127.0.0.1", PORT)) == 0:
                raise RuntimeError(f"请先释放 {PORT} 端口")
        TEMP_DIR = tempfile.TemporaryDirectory()
        env = {**os.environ, "HMS_DATA_DIR": TEMP_DIR.name, "PYTHONUTF8": "1",
               "PLAYWRIGHT_BROWSERS_PATH": os.environ.get("PLAYWRIGHT_BROWSERS_PATH", "")}
        SERVER = subprocess.Popen([sys.executable, "-B", "-m", "uvicorn", "tests._schema9_catalog_server:app",
                                   "--host", "127.0.0.1", "--port", str(PORT)], cwd=ROOT, env=env)
        for _ in range(100):
            if SERVER.poll() is not None:
                raise RuntimeError("测试服务启动失败")
            try:
                with urlopen(BASE + "/api/health", timeout=.5) as r:
                    health = json.load(r)
            except OSError:
                time.sleep(.1); continue
            assert health["data_mode"] == "custom"
            assert Path(health["data_dir"]).resolve() == Path(TEMP_DIR.name).resolve()
            break
        else:
            raise RuntimeError("测试服务未就绪")

    @classmethod
    def tearDownClass(cls):
        global SERVER, TEMP_DIR
        if SERVER is not None:
            SERVER.terminate()
            try: SERVER.wait(timeout=10)
            except Exception: SERVER.kill()
            SERVER = None
        if TEMP_DIR is not None:
            try: TEMP_DIR.cleanup()
            except Exception: pass
            TEMP_DIR = None

    @contextmanager
    def _open(self, state, force_schema_status=None, delays=None, init_script=None):
        with sync_playwright() as p:
            browser = p.chromium.launch(executable_path=CHROMIUM)
            page = new_page(browser)
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            if init_script:
                page.add_init_script(init_script)
            page.route("**/api/v2/**", make_handler(state, force_schema_status, delays=delays))
            go_catalog(page)
            yield page, errors
            browser.close()

    def _open_staging(self, page, local_id):
        page.get_by_role("row").filter(has_text=local_id).get_by_role("button", name="查看").click()
        page.get_by_text("候选字段（可编辑）", exact=False).wait_for()

    def _field_row(self, page, name):
        rows = page.locator(".inlineform")
        for i in range(rows.count()):
            inp = rows.nth(i).locator('input[aria-label="字段名"]')
            if inp.count() and inp.input_value() == name:
                return rows.nth(i)
        raise AssertionError(f"field row not found for name={name}")

    def test_overview_pagination_and_next_page(self):
        state = build_state()
        with self._open(state) as (page, errors):
            page.locator("section.box").get_by_text("临时环境", exact=False).wait_for()
            page.get_by_text("目录 16 表", exact=False).wait_for()
            page.get_by_text("实体 20/25", exact=False).wait_for()
            page.get_by_role("button", name="下一页").first.click()
            page.get_by_text("实体 5/25", exact=False).wait_for()
            page.get_by_text("第 2/2 页", exact=False).wait_for()
            assert not errors, errors

    def test_search_debounce_filters_server_side(self):
        state = build_state()
        with self._open(state) as (page, errors):
            page.get_by_text("第 1/2 页", exact=False).wait_for()
            page.get_by_placeholder("名称或 ID").fill("搜索目标")
            page.wait_for_timeout(500)
            page.get_by_text("实体 1/1", exact=False).wait_for()
            page.get_by_role("row").filter(has_text="搜索目标").wait_for()
            assert not errors, errors

    def test_entity_type_and_continuity_filters(self):
        state = build_state()
        with self._open(state) as (page, errors):
            page.get_by_label("实体类型").select_option(label="人物")
            page.get_by_text("实体 2/2", exact=False).wait_for()
            page.get_by_label("连续性").select_option(label="支线（二创）")
            page.get_by_text("实体 0/0", exact=False).wait_for()
            assert not errors, errors

    def test_structured_detail_and_unknown_value_display(self):
        state = build_state()
        with self._open(state) as (page, errors):
            page.get_by_role("row").filter(has_text="阿尔法").get_by_role("button", name="查看详情").click()
            page.get_by_text("类型：人物（character）", exact=False).wait_for()
            page.get_by_text("连续性：主线", exact=True).wait_for()
            page.get_by_text("身份状态：已确认", exact=True).wait_for()
            # observations: known 83, unknown -> 未知 (not 0/null), explicit_zero -> 0
            page.get_by_text("等级", exact=False).wait_for()
            page.get_by_role("cell", name="83").wait_for()
            unknown_cells = page.get_by_role("cell", name="未知")
            assert unknown_cells.count() >= 1
            page.locator("details", has_text="观察记录 3").get_by_text("0", exact=True).wait_for()
            # relations rendered with Chinese labels
            page.get_by_text("关系 1", exact=True).wait_for()
            page.get_by_text("所属", exact=False).wait_for()
            assert not errors, errors

    def test_evidence_drilldown_hidden_on_plain_list(self):
        state = build_state()
        with self._open(state) as (page, errors):
            # plain entity list must not surface evidence wording
            assert "证据" not in page.locator(".box").first.inner_text()
            page.get_by_role("row").filter(has_text="阿尔法").get_by_role("button", name="查看详情").click()
            page.get_by_text("观察记录 3", exact=False).wait_for()
            page.get_by_role("button", name="证据").first.click()
            page.get_by_text("原著正文", exact=False).wait_for()
            page.get_by_text("已核验", exact=False).wait_for()
            page.get_by_role("button", name="来源详情").click()
            page.get_by_text("文档：第一卷", exact=False).wait_for()
            page.get_by_text("觉醒", exact=True).wait_for()
            assert not errors, errors

    def test_staging_editor_required_reason_and_conflict(self):
        state = build_state()
        with self._open(state) as (page, errors):
            page.get_by_text("临时审核资产 2", exact=False).wait_for()
            page.get_by_role("row").filter(has_text="local-1").get_by_role("button", name="查看").click()
            page.get_by_text("候选字段（可编辑）", exact=False).wait_for()
            # terminal disposition without reason -> client-side error
            page.get_by_role("button", name="接受", exact=True).click()
            page.get_by_text("审核（待人工审核/接受/重复/拒绝/不支持）必须填写原因。", exact=False).wait_for()
            page.get_by_label("审核原因", exact=True).fill("来源已核验")
            # first submit triggers a simulated 409 conflict and auto-reloads latest revision
            page.get_by_role("button", name="接受", exact=True).click()
            page.get_by_text("修订冲突", exact=False).wait_for()
            page.get_by_text("修订 3", exact=False).wait_for()
            # second submit succeeds
            page.get_by_label("审核原因", exact=True).fill("来源已核验")
            page.get_by_role("button", name="接受", exact=True).click()
            page.get_by_text("审核已提交", exact=False).wait_for()
            page.get_by_text("修订 4", exact=False).wait_for()
            page.get_by_text("当前状态 已接受", exact=False).wait_for()
            assert not errors, errors

    def test_needs_review_requires_reason(self):
        # CHECK-aligned: needs_review (like every non-unreviewed disposition) requires a reason
        state = make_staging_state([_staging_asset("asset-nr", "local-nr", {"name": "x"})], conflict_once=False)
        with self._open(state) as (page, errors):
            page.get_by_text("临时审核资产 1", exact=False).wait_for()
            self._open_staging(page, "local-nr")
            page.get_by_role("button", name="待人工审核").click()
            page.get_by_text("审核（待人工审核/接受/重复/拒绝/不支持）必须填写原因。", exact=False).wait_for()
            assert page.get_by_text("审核已提交", exact=False).count() == 0
            page.get_by_label("审核原因", exact=True).fill("需复核")
            page.get_by_role("button", name="待人工审核").click()
            page.get_by_text("审核已提交", exact=False).wait_for()
            page.get_by_text("修订 2", exact=False).wait_for()
            page.get_by_text("当前状态 待人工审核", exact=False).wait_for()
            assert not errors, errors

    def test_consecutive_review_restores_saving_button(self):
        assets = [_staging_asset(f"asset-{i}", f"local-{i}", {"name": f"候选{i}"}, unit=f"u{i}") for i in range(1, 4)]
        state = make_staging_state(assets, conflict_once=False)
        with self._open(state) as (page, errors):
            page.get_by_text("临时审核资产 3", exact=False).wait_for()
            for i in range(1, 4):
                self._open_staging(page, f"local-{i}")
                page.get_by_label("审核原因", exact=True).fill(f"已核验 {i}")
                accept = page.get_by_role("button", name="接受", exact=True)
                assert not accept.is_disabled()
                accept.click()
                page.get_by_text("审核已提交", exact=False).wait_for()
                assert not accept.is_disabled(), f"accept button stuck disabled after review #{i}"
                page.get_by_role("button", name="关闭").first.click()
            assert not errors, errors

    def test_candidate_field_types_preserved_on_edit(self):
        cand = {"code": "00123", "flag": "true", "nil": "null", "dec": "12.3400",
                "big": "9007199254740993", "plain": "456"}
        state = make_staging_state([_staging_asset("asset-t", "local-t", cand)], conflict_once=False)
        with self._open(state) as (page, errors):
            self._open_staging(page, "local-t")
            for k, raw in cand.items():
                row = self._field_row(page, k)
                assert row.locator('select[aria-label="字段类型"]').input_value() == "text", k
                assert row.locator('input[aria-label="字段值"]').input_value() == raw, k
            self._field_row(page, "code").locator('input[aria-label="字段值"]').fill("00456")
            page.get_by_label("审核原因", exact=True).fill("需复核")
            page.get_by_role("button", name="待人工审核").click()
            page.get_by_text("审核已提交", exact=False).wait_for()
            row = self._field_row(page, "code")
            assert row.locator('select[aria-label="字段类型"]').input_value() == "text"
            assert row.locator('input[aria-label="字段值"]').input_value() == "00456"
            big = self._field_row(page, "big")
            assert big.locator('select[aria-label="字段类型"]').input_value() == "text"
            assert big.locator('input[aria-label="字段值"]').input_value() == "9007199254740993"
            assert not errors, errors

    def test_explicit_type_switch_conversion_and_error(self):
        cand = {"big": "9007199254740993", "num": "83"}
        state = make_staging_state([_staging_asset("asset-ty", "local-ty", cand)], conflict_once=False)
        with self._open(state) as (page, errors):
            self._open_staging(page, "local-ty")
            row = self._field_row(page, "big")
            row.locator('select[aria-label="字段类型"]').select_option("number")
            page.get_by_text("改用文本类型保留原文", exact=False).wait_for()
            page.get_by_label("审核原因", exact=True).fill("x")
            page.get_by_role("button", name="接受", exact=True).click()
            page.get_by_text("候选字段存在错误", exact=False).wait_for()
            row.locator('select[aria-label="字段类型"]').select_option("text")
            page.get_by_text("候选字段存在错误", exact=False).wait_for(state="hidden")
            rown = self._field_row(page, "num")
            rown.locator('select[aria-label="字段类型"]').select_option("number")
            assert rown.locator('select[aria-label="字段类型"]').input_value() == "number"
            page.get_by_role("button", name="待人工审核").click()
            page.get_by_text("审核已提交", exact=False).wait_for()
            assert self._field_row(page, "num").locator('select[aria-label="字段类型"]').input_value() == "number"
            assert not errors, errors

    def test_big_integer_and_nested_json_roundtrip(self):
        # HMS-WORK-001: a numeric integer beyond JS Number.MAX_SAFE_INTEGER and a
        # nested object/JSON-string must survive browser parse → edit form → save
        # → re-read with exact digits and structure. Native JSON.parse would
        # corrupt 9007199254740993 → 9007199254740992; the lossless codec must not.
        big = 9007199254740993
        cand = {"long_id": big, "meta": {"trait": {"tags": [1, 2]}},
                "json_string": "{\"tags\":[1,2]}"}
        state = make_staging_state([_staging_asset("asset-rt", "local-rt", cand)], conflict_once=False)
        with self._open(state) as (page, errors):
            self._open_staging(page, "local-rt")
            long_row = self._field_row(page, "long_id")
            assert long_row.locator('select[aria-label="字段类型"]').input_value() == "number"
            assert long_row.locator('input[aria-label="字段值"]').input_value() == str(big)
            meta_row = self._field_row(page, "meta")
            assert meta_row.locator('select[aria-label="字段类型"]').input_value() == "json"
            assert '"tags"' in meta_row.locator("textarea").input_value()
            js_row = self._field_row(page, "json_string")
            assert js_row.locator('select[aria-label="字段类型"]').input_value() == "text"
            assert js_row.locator('input[aria-label="字段值"]').input_value() == '{"tags":[1,2]}'
            page.get_by_label("审核原因", exact=True).fill("roundtrip")
            page.get_by_role("button", name="待人工审核").click()
            page.get_by_text("审核已提交", exact=False).wait_for()
            assert self._field_row(page, "long_id").locator('input[aria-label="字段值"]').input_value() == str(big)
            assert '"tags"' in self._field_row(page, "meta").locator("textarea").input_value()
            assert self._field_row(page, "json_string").locator('input[aria-label="字段值"]').input_value() == '{"tags":[1,2]}'
            assert not errors, errors

    def test_rename_key_conflict_blocks_and_preserves_fields(self):
        cand = {"a": "va", "b": "vb"}
        state = make_staging_state([_staging_asset("asset-rk", "local-rk", cand)], conflict_once=False)
        with self._open(state) as (page, errors):
            self._open_staging(page, "local-rk")
            rows = page.locator(".inlineform")
            rows.nth(0).locator('input[aria-label="字段名"]').fill("b")
            page.get_by_text("已存在", exact=False).wait_for()
            assert rows.nth(0).locator('input[aria-label="字段值"]').input_value() == "va"
            assert rows.nth(1).locator('input[aria-label="字段名"]').input_value() == "b"
            assert rows.nth(1).locator('input[aria-label="字段值"]').input_value() == "vb"
            page.get_by_label("审核原因", exact=True).fill("x")
            page.get_by_role("button", name="接受", exact=True).click()
            page.get_by_text("候选字段存在错误", exact=False).wait_for()
            rows.nth(0).locator('input[aria-label="字段名"]').fill("a")
            page.get_by_text("候选字段存在错误", exact=False).wait_for(state="hidden")
            page.get_by_role("button", name="待人工审核").click()
            page.get_by_text("审核已提交", exact=False).wait_for()
            assert not errors, errors

    def test_out_of_order_entity_detail_does_not_mix_data(self):
        # ent-01 detail response is delayed; opening ent-02 immediately after must
        # let ent-02 win, and the late ent-01 response must not overwrite it.
        state = build_state()
        with self._open(state, delays={"/api/v2/entities/ent-01": 600}) as (page, errors):
            page.get_by_text("第 1/2 页", exact=False).wait_for()
            page.get_by_role("row").filter(has_text="阿尔法").get_by_role("button", name="查看详情").click()
            page.wait_for_timeout(80)
            page.get_by_role("row").filter(has_text="贝塔").get_by_role("button", name="查看详情").click()
            page.get_by_text("类型：人物（character）", exact=False).wait_for()
            page.wait_for_timeout(750)  # let the delayed ent-01 response land
            summary = page.locator("details", has_text="观察 0").locator("summary").first.inner_text()
            assert "贝塔" in summary and "阿尔法" not in summary, summary
            assert page.get_by_text("等级", exact=False).count() == 0
            assert not errors, errors

    def test_evidence_empty_vs_error_distinction(self):
        state = build_state()
        state["fail_obs_sources"] = {"obs-2": True}
        with self._open(state) as (page, errors):
            page.get_by_role("row").filter(has_text="阿尔法").get_by_role("button", name="查看详情").click()
            page.get_by_text("观察记录 3", exact=False).wait_for()
            btns = page.get_by_role("button", name="证据")
            btns.nth(1).click()
            page.get_by_text("证据来源加载失败", exact=False).wait_for()
            assert page.get_by_text("该观察未关联来源。", exact=False).count() == 0
            btns.nth(2).click()
            page.get_by_text("该观察未关联来源。", exact=False).wait_for()
            assert page.get_by_text("证据来源加载失败", exact=False).count() == 0
            assert not errors, errors

    def test_observation_and_narrative_pagination_with_real_total(self):
        state = build_state()
        state["observations"]["ent-01"] = [
            {"id": f"obs-{i}", "subject_entity_id": "ent-01", "predicate_key": "level",
             "value_kind": "number", "value_status": "known", "value": i, "unit": None,
             "assertion_kind": "canon_explicit", "review_status": "verified", "chapter": i, "context": {}}
            for i in range(250)
        ]
        state["narrative"] = {"ent-01": [
            {"id": f"ne-{i}", "event_type": "battle", "chapter": i, "participants": [], "created_at": "2026-01-01"}
            for i in range(60)
        ]}
        with self._open(state) as (page, errors):
            page.get_by_role("row").filter(has_text="阿尔法").get_by_role("button", name="查看详情").click()
            page.get_by_text("观察记录 250", exact=False).wait_for()
            obs = page.locator("xpath=//details[summary[normalize-space()='观察记录 250']]")
            obs.get_by_text("第 1–200 条 / 共 250 条", exact=False).wait_for()
            obs.get_by_role("button", name="下一页").click()
            obs.get_by_text("第 201–250 条 / 共 250 条", exact=False).wait_for()
            page.get_by_text("叙事事件 60", exact=False).wait_for()
            narr = page.locator("xpath=//details[summary[normalize-space()='叙事事件 60']]")
            narr.locator("summary").click()
            narr.get_by_text("第 1–50 条 / 共 60 条", exact=False).wait_for()
            narr.get_by_role("button", name="下一页").click()
            narr.get_by_text("第 51–60 条 / 共 60 条", exact=False).wait_for()
            assert not errors, errors

    def test_409_conflict_preserves_uncommitted_edits(self):
        state = make_staging_state([_staging_asset("asset-c", "local-c", {"name": "原始候选", "level": 10})], conflict_once=True)
        with self._open(state) as (page, errors):
            page.get_by_text("临时审核资产 1", exact=False).wait_for()
            self._open_staging(page, "local-c")
            self._field_row(page, "name").locator('input[aria-label="字段值"]').fill("未提交修改")
            page.get_by_label("审核原因", exact=True).fill("冲突保留")
            page.get_by_role("button", name="接受", exact=True).click()
            page.get_by_text("修订冲突", exact=False).wait_for()
            page.get_by_text("修订 2", exact=False).wait_for()
            assert self._field_row(page, "name").locator('input[aria-label="字段值"]').input_value() == "未提交修改"
            page.get_by_role("button", name="接受", exact=True).click()
            page.get_by_text("审核已提交", exact=False).wait_for()
            page.get_by_text("修订 3", exact=False).wait_for()
            assert not errors, errors

    def test_revision_history_displays_all_revisions(self):
        state = build_state()
        state["conflict_once"] = False
        with self._open(state) as (page, errors):
            page.get_by_text("临时审核资产 2", exact=False).wait_for()
            self._open_staging(page, "local-1")
            page.get_by_text("修订历史 2", exact=False).wait_for()
            page.get_by_text("#2", exact=True).wait_for()
            page.get_by_text("展开", exact=True).first.click()
            page.get_by_label("审核原因", exact=True).fill("新增修订")
            page.get_by_role("button", name="待人工审核").click()
            page.get_by_text("审核已提交", exact=False).wait_for()
            page.get_by_text("修订历史 3", exact=False).wait_for()
            page.get_by_text("#3", exact=True).wait_for()
            assert not errors, errors

    def test_no_revision_staging_asset_can_be_reviewed(self):
        state = make_staging_state([_staging_asset("asset-zero", "local-zero", {"name": "无修订"}, revision=0)])
        state["staging"][0]["revision"] = None
        state["revision"]["asset-zero"] = 0
        state["revisions"]["asset-zero"] = []
        with self._open(state) as (page, errors):
            page.get_by_text("临时审核资产 1", exact=False).wait_for()
            self._open_staging(page, "local-zero")
            page.get_by_label("审核原因", exact=True).fill("首次审核")
            page.get_by_role("button", name="接受", exact=True).click()
            page.get_by_text("审核已提交", exact=False).wait_for()
            page.get_by_text("修订 1", exact=False).wait_for()
            assert not errors, errors

    def test_source_detail_error_visible_and_cleared_when_switching_observation(self):
        state = build_state()
        state["obs_sources"]["obs-3"] = [
            {"source_id": "src-missing", "work_title": "缺失来源", "chapter": 1, "locator_short": "",
             "verification_status": "unverified", "evidence_role": "supports", "field_path": "$"},
        ]
        with self._open(state) as (page, errors):
            page.get_by_role("row").filter(has_text="阿尔法").get_by_role("button", name="查看详情").click()
            page.get_by_text("观察记录 3", exact=False).wait_for()
            buttons = page.get_by_role("button", name="证据")
            buttons.nth(0).click()
            page.get_by_text("原著正文", exact=False).wait_for()
            page.get_by_role("button", name="来源详情").click()
            page.get_by_text("文档：第一卷", exact=False).wait_for()
            buttons.nth(1).click()
            page.get_by_text("该观察未关联来源。", exact=False).wait_for()
            assert page.get_by_text("来源详情", exact=True).count() == 0
            buttons.nth(2).click()
            page.get_by_text("缺失来源", exact=False).wait_for()
            page.get_by_role("button", name="来源详情").click()
            page.get_by_text("来源详情加载失败", exact=False).wait_for()
            assert not errors, errors

    def test_formal_mode_hides_review_controls(self):
        state = build_state(mode="formal")
        with self._open(state) as (page, errors):
            page.get_by_text("正式环境", exact=False).wait_for()
            page.get_by_role("row").filter(has_text="local-1").get_by_role("button", name="查看").click()
            page.get_by_text("候选字段（只读）", exact=False).wait_for()
            page.get_by_text("当前为正式环境，审核写入已禁用", exact=False).wait_for()
            assert page.get_by_role("button", name="接受", exact=True).count() == 0
            assert page.get_by_role("button", name="拒绝", exact=True).count() == 0
            assert not errors, errors

    @contextmanager
    def _open_settings(self, schema, s9):
        with sync_playwright() as p:
            browser = p.chromium.launch(executable_path=CHROMIUM)
            page = new_page(browser)
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.route("**/api/v2/schema", lambda route: route.fulfill(
                status=200, content_type="application/json; charset=utf-8",
                body=json.dumps(schema, ensure_ascii=False).encode("utf-8")))
            page.route("**/api/schema9/status", lambda route: route.fulfill(
                status=200, content_type="application/json; charset=utf-8",
                body=json.dumps(s9, ensure_ascii=False).encode("utf-8")))
            page.goto(BASE)
            page.get_by_role("button", name="系统设置").click()
            yield page, errors
            browser.close()

    def test_settings_env_status_formal_v8_awaits_approval(self):
        schema = {"architecture": "HMS-SCHEMA-002", "schema_version": 8, "mode": "formal",
                  "catalog_tables": 16, "staging_enabled": False, "db_identity": "deadbeefcafebabe"}
        s9 = {"schema_version": 8,
              "formal_target": {"table_count": 54, "ready": False, "missing_tables": ["continuities", "observations"]},
              "temporary_target": {"table_count": 62, "ready": True, "missing_tables": []},
              "actual_table_count": 28, "staging_tables_present": []}
        with self._open_settings(schema, s9) as (page, errors):
            page.get_by_text("正式环境（只读，审核写入已禁用）", exact=False).wait_for()
            page.get_by_text("数据库标识 deadbeefcafebabe", exact=False).wait_for()
            page.get_by_text("缺失：continuities、observations", exact=False).wait_for()
            page.get_by_text("Schema 9 升级需等待批准", exact=False).wait_for()
            page.get_by_text("正式环境不会自动迁移", exact=False).wait_for()
            # current page origin is shown read-only
            page.get_by_text("当前页面地址：" + BASE, exact=False).wait_for()
            # the other (temp) environment's fixed address + startup script is hinted.
            # scope the URL to its own paragraph: when the UI test port equals 18082 the
            # "当前页面地址" line also renders 18082, so an unscoped get_by_text would hit
            # Playwright strict mode (2 matches). Product behaviour is correct; only the
            # test selector must be disambiguated.
            page.get_by_text("临时环境地址", exact=False).wait_for()
            page.locator("p").filter(has_text="临时环境地址").get_by_text("http://127.0.0.1:18082").wait_for()
            page.get_by_text("start_temp.bat", exact=False).wait_for()
            page.get_by_text("一次只连接一个后端", exact=False).wait_for()
            page.get_by_text("本页不提供启动环境、迁移或写入控件。", exact=False).wait_for()
            assert page.get_by_role("button", name="切换环境").count() == 0
            assert page.get_by_role("button", name="启动目标环境").count() == 0
            assert page.get_by_role("button", name="迁移").count() == 0
            assert not errors, errors

    def test_settings_env_status_temp_mode_is_writable(self):
        schema = {"architecture": "HMS-SCHEMA-002", "schema_version": 9, "mode": "temp",
                  "catalog_tables": 16, "staging_enabled": True, "db_identity": "tempfeedcafe"}
        s9 = {"schema_version": 9,
              "formal_target": {"table_count": 54, "ready": True, "missing_tables": []},
              "temporary_target": {"table_count": 62, "ready": True, "missing_tables": []},
              "actual_table_count": 62, "staging_tables_present": ["staging_assets"]}
        with self._open_settings(schema, s9) as (page, errors):
            page.get_by_text("临时环境（可写）", exact=False).wait_for()
            page.get_by_text("正式目录就绪：是", exact=False).wait_for()
            page.get_by_text("临时目录就绪：是", exact=False).wait_for()
            page.get_by_text("当前页面地址：" + BASE, exact=False).wait_for()
            # the other (formal) environment's fixed address + startup script is hinted.
            # scope the URL to its own paragraph so it stays unique even if HMS_UI_PORT=8000.
            page.get_by_text("正式环境地址", exact=False).wait_for()
            page.locator("p").filter(has_text="正式环境地址").get_by_text("http://127.0.0.1:8000").wait_for()
            page.get_by_text("start.bat", exact=False).wait_for()
            page.get_by_text("一次只连接一个后端", exact=False).wait_for()
            assert page.get_by_text("Schema 9 升级需等待批准", exact=False).count() == 0
            assert not errors, errors

    def test_empty_and_unready_states(self):
        with sync_playwright() as p:
            browser = p.chromium.launch(executable_path=CHROMIUM)
            # empty entity list
            page = new_page(browser); errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.route("**/api/v2/**", make_handler(build_state(empty_entities=True)))
            go_catalog(page)
            page.get_by_text("没有匹配的实体。", exact=False).wait_for()
            assert not errors, errors
            page.close()
            # schema 503
            page = new_page(browser); errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.route("**/api/v2/**", make_handler(build_state(), force_schema_status=503))
            go_catalog(page)
            page.get_by_text("Schema 9 未就绪", exact=False).wait_for()
            assert not errors, errors
            browser.close()

    def test_formal_schema8_shows_disabled_notice_without_schema9_requests(self):
        # HMS-RELEASE-001 C1: formal Schema 8 must show the "not yet enabled"
        # notice instead of hitting Schema 9 endpoints and surfacing 503 errors.
        state = build_state(mode="formal")
        state["schema"] = dict(state["schema"], schema_version=8, staging_enabled=False)
        with sync_playwright() as p:
            browser = p.chromium.launch(executable_path=CHROMIUM)
            page = new_page(browser); errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            requests = []
            base_handler = make_handler(state)
            def counting_handler(route, request):
                requests.append(urlparse(request.url).path)
                base_handler(route, request)
            page.route("**/api/v2/**", counting_handler)
            go_catalog(page)
            page.get_by_text("新版资料目录尚未启用", exact=False).wait_for()
            page.get_by_text("请使用临时环境查看全书候选资料", exact=False).wait_for()
            schema9_calls = [r for r in requests
                             if r.startswith("/api/v2/entities") or r.startswith("/api/v2/staging")
                             or r == "/api/v2/continuities" or r == "/api/v2/catalog/facets"]
            assert not schema9_calls, schema9_calls
            assert not errors, errors
            browser.close()


    def test_category_browser_facets_filter_entities_and_staging(self):
        state = build_state()
        with self._open(state) as (page, errors):
            page.get_by_text("分类浏览与计数", exact=False).wait_for()
            page.get_by_role("button", name=re.compile(r"人物\s*2")).wait_for()
            page.get_by_role("button", name=re.compile(r"物品\s*21")).wait_for()
            page.get_by_text(re.compile(r"已核实\s*2")).wait_for()
            page.get_by_role("button", name=re.compile(r"人物\s*2")).click()
            page.get_by_text("实体 2/2", exact=False).wait_for()
            self.assertEqual(page.get_by_label("实体类型").input_value(), "character")
            page.get_by_role("button", name="清除实体筛选").click()
            page.get_by_text("实体 20/25", exact=False).wait_for()
            page.get_by_role("button", name=re.compile(r"已接受\s*1")).click()
            page.get_by_text("临时审核资产 1", exact=False).wait_for()
            self.assertEqual(page.get_by_role("row").filter(has_text="local-2").count(), 1)
            self.assertEqual(page.get_by_role("row").filter(has_text="local-1").count(), 0)
            assert not errors, errors

    def test_category_chip_scrolls_entity_list_into_view(self):
        # Contract §2.4: clicking a facet category sets the filter and scrolls
        # the entity list into the viewport (not just resets the page offset).
        state = build_state()
        init = (
            "window.__scrollCalls=[];"
            "const _orig=Element.prototype.scrollIntoView;"
            "Element.prototype.scrollIntoView=function(o){"
            "window.__scrollCalls.push({tag:this.tagName,cls:this.className});"
            "return _orig?_orig.call(this,o):undefined;};"
        )
        with self._open(state, init_script=init) as (page, errors):
            page.get_by_text("分类浏览与计数", exact=False).wait_for()
            page.get_by_role("button", name=re.compile(r"人物\s*2")).click()
            page.get_by_text("实体 2/2", exact=False).wait_for()
            calls = page.evaluate("window.__scrollCalls")
            self.assertTrue(
                any(isinstance(c, dict) and "tablewrap" in str(c.get("cls", "")) for c in calls),
                calls,
            )
            assert not errors, errors

    def test_category_observation_chip_drills_down_to_global_list(self):
        state = build_state()
        base = state["observations"]["ent-01"]
        for i in range(25):
            base.append({"id": f"obs-v-{i}", "subject_entity_id": "ent-01", "predicate_key": "level",
                         "value_kind": "number", "value_status": "known", "value": 10 + i, "unit": "级",
                         "assertion_kind": "canon_explicit", "review_status": "verified", "chapter": 10 + i, "context": {}})
        with self._open(state) as (page, errors):
            page.get_by_text("分类浏览与计数", exact=False).wait_for()
            # the verified review-status chip is clickable and drills into the global list
            page.get_by_role("button", name=re.compile(r"已核实\s*27")).click()
            page.get_by_text(re.compile(r"观察记录 · 已核实.*共 27")).wait_for()
            obs_panel = page.locator("details").filter(has_text=re.compile(r"观察记录 · 已核实"))
            # pagination reflects the real total, not the page size
            obs_panel.get_by_text("第 1–20 条 / 共 27 条", exact=False).wait_for()
            # predicate label fallback + decoded values render
            obs_panel.get_by_text("等级", exact=False).first.wait_for()
            obs_panel.get_by_text("体力", exact=False).first.wait_for()
            obs_panel.get_by_text("83", exact=False).first.wait_for()
            # evidence drill-down reuses /api/v2/observations/{id}/sources
            obs_panel.get_by_role("button", name="证据").first.click()
            obs_panel.get_by_text("原著正文", exact=False).wait_for()
            obs_panel.get_by_text("p.12", exact=False).wait_for()
            # next page keeps the real total (scoped to the observation panel pager)
            obs_panel.get_by_role("button", name="下一页").click()
            obs_panel.get_by_text("第 21–27 条 / 共 27 条", exact=False).wait_for()
            # clearing the filter removes the drill-down panel
            obs_panel.get_by_role("button", name="清除观察筛选").click()
            page.get_by_text(re.compile(r"观察记录 · 已核实")).wait_for(state="detached")
            assert not errors, errors


if __name__ == "__main__":
    unittest.main(verbosity=2)
