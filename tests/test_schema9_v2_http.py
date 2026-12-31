"""Real HTTP integration tests for the Schema 9 /api/v2 surface.

Unlike test_schema9_api_routes.py (which calls handler functions directly with a
patched transaction), this module drives the real FastAPI app through
fastapi.testclient so routing, Pydantic validation (extra=forbid -> 422), the
/api/v2 error envelope, CAS 409s, the temp/formal environment guard, the new
revisions endpoint and the batch filter are exercised over an actual HTTP
request/response cycle.

The database is a throwaway Schema 9 copy built from the read-only Schema 8
fixture via tools.migrate_schema9_temp.copy_and_migrate; it lives in a fresh
HMS_DATA_DIR and is discarded afterwards. The formal/real production database
is never touched.
"""
import json
import sqlite3
import tempfile
import unittest
import uuid
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.app import main
from backend.app.services import storage
from tools.migrate_schema9_temp import copy_and_migrate

SOURCE = Path(__file__).resolve().parents[1].parent / "Staging" / "batches" / "pilot-001-100" / "data" / "hms.db"


def _insert_staging(db, package_sha, asset_id, unit, kind, local_id, original=None):
    db.execute(
        "INSERT INTO staging_assets(asset_id,package_sha256,unit,kind,local_id,chapters_json,"
        "source_refs_json,reference_candidates_json,locator_json,original_payload_json,row_sha256) "
        "VALUES(?,?,?,?,?,?,?,?,?,?,?)",
        (asset_id, package_sha, unit, kind, local_id, "[]", "[]", "[]", "{}",
         json.dumps(original or {}, ensure_ascii=False), "b" * 64),
    )


class Schema9V2HttpTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.data_dir = Path(cls._tmp.name)
        cls.db = cls.data_dir / "hms.db"
        copy_and_migrate(SOURCE, cls.db)
        with closing(storage.connect(cls.db)) as db:
            pkg = "a" * 64
            db.execute(
                "INSERT INTO staging_packages(sha256,package_name,asset_schema,source_book_sha256,row_count,imported_at) "
                "VALUES(?,?,?,?,?,?)", (pkg, "fixture", "test", None, 6, "2026-12-30T00:00:00+00:00"))
            for aid, unit, lid, orig in [
                ("asset-a1", "batch-alpha", "la1", {"name": "原始A1"}),
                ("asset-a2", "batch-alpha", "la2", {}),
                ("asset-b1", "batch-beta", "lb1", {}),
                ("asset-cas", "batch-alpha", "lcas", {"name": "原始CAS"}),
                ("asset-nan", "batch-alpha", "lnan", {}),
            ]:
                _insert_staging(db, pkg, aid, "batch-alpha" if unit == "batch-alpha" else "batch-beta",
                                "candidate", lid, orig)
            # asset-rev: three revisions (history endpoint)
            _insert_staging(db, pkg, "asset-rev", "batch-alpha", "candidate", "lrev", {})
            db.execute("INSERT INTO staging_asset_revisions VALUES ('asset-rev',1,'{}','unreviewed',NULL,'fixture','t1')")
            db.execute("INSERT INTO staging_asset_revisions VALUES ('asset-rev',2,'{\"name\":\"v2\"}','needs_review','r2','editor2','t2')")
            db.execute("INSERT INTO staging_asset_revisions VALUES ('asset-rev',3,'{\"name\":\"v3\"}','accepted','r3','editor3','t3')")
            for aid in ("asset-a1", "asset-a2", "asset-b1", "asset-cas", "asset-nan"):
                db.execute("INSERT INTO staging_asset_revisions VALUES (?,1,'{\"name\":\"init\"}','unreviewed',NULL,'fixture','t1')", (aid,))
            db.commit()
            cls.entity_id = db.execute("SELECT id FROM entities ORDER BY id LIMIT 1").fetchone()[0]
            cls.source_id = db.execute("SELECT id FROM source_references ORDER BY id LIMIT 1").fetchone()[0]
        cls._patches = [
            patch.object(main, "DATA", cls.data_dir),
            patch.object(main, "DB", cls.db),
            patch.object(main, "BACKUPS", cls.data_dir / "backups"),
            patch.object(main, "DATA_MODE", "custom"),
            patch.object(main, "connect", lambda path=None: storage.connect(cls.db)),
            patch.object(main, "check", lambda connection: None),
            patch.object(main, "repair_legacy", lambda connection: None),
        ]
        for p in cls._patches:
            p.start()
        cls.client = TestClient(main.app)
        cls.client.__enter__()

    @classmethod
    def tearDownClass(cls):
        cls.client.__exit__(None, None, None)
        for p in cls._patches:
            p.stop()
        cls._tmp.cleanup()

    # P1.2 / P1.3: real HTTP contract for reads and environment mode
    def test_schema_endpoint_reports_temp_mode_and_staging(self):
        r = self.client.get("/api/v2/schema")
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertEqual(body["schema_version"], 9)
        self.assertEqual(body["mode"], "temp")
        self.assertTrue(body["staging_enabled"])

    # P1.2: create_continuity over real HTTP + 422 envelope
    def test_post_continuity_real_http_and_422_envelope(self):
        cid = "cont-http-" + uuid.uuid4().hex[:8]
        r = self.client.post("/api/v2/continuities", json={"id": cid, "name": "HTTP 连续性", "kind": "original"})
        self.assertEqual(r.status_code, 201)
        self.assertEqual(r.json()["id"], cid)
        bad = self.client.post("/api/v2/continuities", json={"id": cid, "name": "x", "kind": "original", "extra": True})
        self.assertEqual(bad.status_code, 422)
        env = bad.json()
        self.assertEqual(env["code"], 422)
        self.assertIn("errors", env["details"])

    # P1.2 / P1.5: observation idempotency + 409 conflict over real HTTP
    def test_observation_idempotent_success_then_conflict(self):
        oid = "obs-http-" + uuid.uuid4().hex[:8]
        payload = {"id": oid, "subject_entity_id": self.entity_id, "predicate_key": "character.level",
                   "value_kind": "number", "value_status": "known", "value": 5,
                   "assertion_kind": "inference", "review_status": "unreviewed"}
        first = self.client.post("/api/v2/observations", json=payload)
        self.assertEqual(first.status_code, 201)
        self.assertFalse(first.json()["idempotent"])
        second = self.client.post("/api/v2/observations", json=payload)
        self.assertEqual(second.status_code, 201)
        self.assertTrue(second.json()["idempotent"])
        conflict = self.client.post("/api/v2/observations", json={**payload, "value": 9})
        self.assertEqual(conflict.status_code, 409)
        self.assertEqual(conflict.json()["code"], 409)

    # P1.7: revisions endpoint over real HTTP
    def test_staging_asset_revisions_endpoint(self):
        r = self.client.get("/api/v2/staging/assets/asset-rev/revisions")
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertEqual(body["asset_id"], "asset-rev")
        self.assertEqual(body["total"], 3)
        revisions = body["revisions"]
        self.assertEqual([rev["revision"] for rev in revisions], [1, 2, 3])
        self.assertEqual(revisions[2]["candidate"], {"name": "v3"})
        self.assertEqual(revisions[2]["disposition"], "accepted")
        self.assertEqual(revisions[2]["edited_by"], "editor3")
        missing = self.client.get("/api/v2/staging/assets/does-not-exist/revisions")
        self.assertEqual(missing.status_code, 404)
        self.assertEqual(missing.json()["code"], 404)

    # P1.2 / P1.6: PATCH CAS, reason-required 400 (CHECK-aligned), and non-serializable candidate 400
    def test_staging_patch_cas_terminal_reason_and_candidate_validation(self):
        ok = self.client.patch("/api/v2/staging/assets/asset-cas",
                               json={"expected_revision": 1, "candidate": {"name": "after"},
                                     "disposition": "needs_review", "reason": "需人工复核"})
        self.assertEqual(ok.status_code, 200)
        self.assertEqual(ok.json()["revision"], 2)
        stale = self.client.patch("/api/v2/staging/assets/asset-cas",
                                  json={"expected_revision": 1, "candidate": {},
                                        "disposition": "needs_review", "reason": "x"})
        self.assertEqual(stale.status_code, 409)
        self.assertEqual(stale.json()["code"], 409)
        no_reason_terminal = self.client.patch("/api/v2/staging/assets/asset-a1",
                                               json={"expected_revision": 1, "candidate": {},
                                                     "disposition": "accepted"})
        self.assertEqual(no_reason_terminal.status_code, 400)
        self.assertEqual(no_reason_terminal.json()["code"], 400)
        no_reason_needs_review = self.client.patch("/api/v2/staging/assets/asset-a2",
                                                   json={"expected_revision": 1, "candidate": {},
                                                         "disposition": "needs_review"})
        self.assertEqual(no_reason_needs_review.status_code, 400)
        self.assertEqual(no_reason_needs_review.json()["code"], 400)
        # httpx2 refuses to encode float('nan') via json=, so send raw non-strict JSON
        # (Python's json.loads accepts the NaN literal); the backend must reject it.
        nan = self.client.patch("/api/v2/staging/assets/asset-nan",
                                content='{"expected_revision":1,"candidate":{"x":NaN},'
                                        '"disposition":"needs_review","reason":"x"}',
                                headers={"content-type": "application/json"})
        self.assertEqual(nan.status_code, 400)
        self.assertEqual(nan.json()["code"], 400)

    # P1.8: batch filter is effective and combines with kind/disposition
    def test_staging_batch_filter_real_http(self):
        alpha = self.client.get("/api/v2/staging/assets", params={"batch": "batch-alpha"})
        self.assertEqual(alpha.status_code, 200)
        self.assertEqual(alpha.json()["total"], 5)
        beta = self.client.get("/api/v2/staging/assets", params={"batch": "batch-beta"})
        self.assertEqual(beta.json()["total"], 1)
        accepted = self.client.get("/api/v2/staging/assets",
                                   params={"batch": "batch-alpha", "disposition": "accepted"})
        self.assertEqual(accepted.json()["total"], 1)
        self.assertEqual(accepted.json()["items"][0]["asset_id"], "asset-rev")

    # Regression: numeric query params arrive as strings over real HTTP and must be coerced
    def test_list_endpoints_accept_string_limit_offset(self):
        entities = self.client.get("/api/v2/entities", params={"limit": "2", "offset": "0"})
        self.assertEqual(entities.status_code, 200)
        self.assertEqual(entities.json()["limit"], 2)
        staging = self.client.get("/api/v2/staging/assets", params={"limit": "2", "offset": "0"})
        self.assertEqual(staging.status_code, 200)
        self.assertEqual(staging.json()["page_size"], 2)

    # P1.6: editing does not mutate original_payload; revisions accumulate
    def test_patch_preserves_original_payload_and_accumulates_revisions(self):
        detail_before = self.client.get("/api/v2/staging/assets/asset-a1").json()["asset"]
        self.assertEqual(detail_before["original_payload"], {"name": "原始A1"})
        self.client.patch("/api/v2/staging/assets/asset-a1",
                          json={"expected_revision": 1, "candidate": {"name": "已编辑", "code": "00123"},
                                "disposition": "needs_review", "reason": "编辑后待复核"})
        detail_after = self.client.get("/api/v2/staging/assets/asset-a1").json()["asset"]
        self.assertEqual(detail_after["original_payload"], {"name": "原始A1"})
        revs = self.client.get("/api/v2/staging/assets/asset-a1/revisions").json()["revisions"]
        self.assertEqual([r["revision"] for r in revs], [1, 2])
        self.assertEqual(revs[1]["candidate"], {"name": "已编辑", "code": "00123"})

    # P1.3: formal mode returns 403 for writes but keeps read access
    def test_formal_environment_blocks_writes_over_http(self):
        with patch.object(main, "runtime_environment", lambda: "formal"):
            schema = self.client.get("/api/v2/schema")
            self.assertEqual(schema.json()["mode"], "formal")
            blocked = self.client.patch("/api/v2/staging/assets/asset-a2",
                                        json={"expected_revision": 1, "candidate": {}, "disposition": "needs_review"})
            self.assertEqual(blocked.status_code, 403)
            self.assertEqual(blocked.json()["code"], 403)
            readable = self.client.get("/api/v2/staging/assets", params={"batch": "batch-alpha"})
            self.assertEqual(readable.status_code, 200)

    # P1.1: legacy whole-database import cannot downgrade a Schema 9 database
    def test_legacy_import_rejected_and_schema9_unchanged(self):
        with closing(sqlite3.connect(self.db)) as db:
            before_version = db.execute("PRAGMA user_version").fetchone()[0]
            before_tables = db.execute(
                "SELECT count(*) FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'").fetchone()[0]
        r = self.client.post("/api/import", params={"confirm": "true"},
                             json={"format": "hms-foundation", "version": 7, "tables": {}})
        self.assertEqual(r.status_code, 409)
        with closing(sqlite3.connect(self.db)) as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], before_version)
            after_tables = db.execute(
                "SELECT count(*) FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'").fetchone()[0]
        self.assertEqual(after_tables, before_tables)

    # Module 1: catalog facets read-only aggregate over real HTTP
    def test_catalog_facets_structure_and_counts(self):
        with closing(sqlite3.connect(self.db)) as db:
            exp_total_e = db.execute("SELECT count(*) FROM entities").fetchone()[0]
            exp_total_s = db.execute("SELECT count(*) FROM staging_assets").fetchone()[0]
            exp_total_o = db.execute("SELECT count(*) FROM observations").fetchone()[0]
            exp_disp = {row[0] or "__none__": row[1] for row in db.execute(
                "SELECT r.disposition, count(*) FROM staging_assets a "
                "LEFT JOIN staging_asset_revisions r ON r.asset_id=a.asset_id "
                "AND r.revision=(SELECT max(revision) FROM staging_asset_revisions WHERE asset_id=a.asset_id) "
                "GROUP BY r.disposition")}
        r = self.client.get("/api/v2/catalog/facets")
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertEqual(body["schema_version"], 9)
        self.assertEqual(body["entities"]["total"], exp_total_e)
        self.assertEqual(body["staging"]["total"], exp_total_s)
        self.assertEqual(body["observations"]["total"], exp_total_o)
        # every by_* breakdown sums to its section total
        self.assertEqual(sum(x["count"] for x in body["entities"]["by_type"]), exp_total_e)
        self.assertEqual(sum(x["count"] for x in body["entities"]["by_continuity"]), exp_total_e)
        self.assertEqual(sum(x["count"] for x in body["entities"]["by_identity"]), exp_total_e)
        self.assertEqual(sum(x["count"] for x in body["staging"]["by_disposition"]), exp_total_s)
        self.assertEqual(sum(x["count"] for x in body["staging"]["by_kind"]), exp_total_s)
        self.assertEqual(sum(x["count"] for x in body["observations"]["by_review_status"]), exp_total_o)
        # no zero-count entries anywhere
        for section in body:
            if not isinstance(body[section], dict):
                continue
            for key, val in body[section].items():
                if key.startswith("by_"):
                    self.assertTrue(all(x["count"] > 0 for x in val), f"{section}.{key} has zero-count entry")
        # by_type sorted by count DESC
        counts = [x["count"] for x in body["entities"]["by_type"]]
        self.assertEqual(counts, sorted(counts, reverse=True))
        # by_continuity carries id/name/kind/count
        for c in body["entities"]["by_continuity"]:
            for fld in ("id", "name", "kind", "count"):
                self.assertIn(fld, c)
        # latest-revision disposition matches a direct DB query
        got_disp = {x["key"]: x["count"] for x in body["staging"]["by_disposition"]}
        self.assertEqual(got_disp, exp_disp)
        # fixture invariants: asset-rev latest is accepted; all fixture assets are kind=candidate
        self.assertIn("accepted", got_disp)
        self.assertEqual({x["key"] for x in body["staging"]["by_kind"]}, {"candidate"})

    # Module 1: facets is read-only and stays readable in formal mode
    def test_catalog_facets_readable_in_formal_mode(self):
        with patch.object(main, "runtime_environment", lambda: "formal"):
            r = self.client.get("/api/v2/catalog/facets")
            self.assertEqual(r.status_code, 200)
            self.assertEqual(r.json()["schema_version"], 9)

    # Module 1: non-Schema-9 database returns 503 with v2 envelope
    def test_catalog_facets_503_when_not_schema9(self):
        with patch.object(storage, "version", lambda c: 8):
            r = self.client.get("/api/v2/catalog/facets")
            self.assertEqual(r.status_code, 503)
            self.assertEqual(r.json()["code"], 503)

    # Module 1: entities list supports the new read-only identity_status filter
    def test_entities_filter_by_identity_status(self):
        facets = self.client.get("/api/v2/catalog/facets").json()
        keys = [x["key"] for x in facets["entities"]["by_identity"]]
        self.assertTrue(keys, "fixture should expose at least one identity_status")
        target = keys[0]
        r = self.client.get("/api/v2/entities", params={"identity_status": target, "limit": "200"})
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertGreater(body["total"], 0)
        for e in body["items"]:
            self.assertEqual(e["identity_status"], target)
        expected = next(x["count"] for x in facets["entities"]["by_identity"] if x["key"] == target)
        self.assertEqual(body["total"], expected)
        # combines with entity_type
        if body["items"]:
            et = body["items"][0]["entity_type"]
            combo = self.client.get("/api/v2/entities",
                                    params={"identity_status": target, "entity_type": et, "limit": "200"}).json()
            self.assertLessEqual(combo["total"], body["total"])
            for e in combo["items"]:
                self.assertEqual(e["identity_status"], target)
                self.assertEqual(e["entity_type"], et)
        # omitting the param preserves full-list behaviour
        full = self.client.get("/api/v2/entities", params={"limit": "1"}).json()
        self.assertEqual(full["total"], facets["entities"]["total"])

    # Module 1 Q3-B: global read-only observation list over real HTTP
    def _seed_global_observations(self):
        for i, rs in enumerate(("unreviewed", "verified", "unreviewed")):
            payload = {"id": "obs-seed-" + uuid.uuid4().hex[:10], "subject_entity_id": self.entity_id,
                       "predicate_key": "character.level", "value_kind": "number", "value_status": "known",
                       "value": 5 + i, "assertion_kind": "inference", "review_status": rs}
            if rs == "verified":
                payload["sources"] = [{"source_id": self.source_id, "field_path": "level", "evidence_role": "supports"}]
            r = self.client.post("/api/v2/observations", json=payload)
            self.assertEqual(r.status_code, 201, r.text)

    def test_global_observations_list_structure_filter_and_decode(self):
        self._seed_global_observations()
        facets = self.client.get("/api/v2/catalog/facets").json()
        by_rs = facets["observations"]["by_review_status"]
        self.assertTrue(by_rs, "seed should expose at least one observation review_status")
        target = by_rs[0]["key"]
        expected = by_rs[0]["count"]
        r = self.client.get("/api/v2/observations", params={"review_status": target, "limit": "200"})
        self.assertEqual(r.status_code, 200)
        body = r.json()
        for fld in ("items", "total", "limit", "offset"):
            self.assertIn(fld, body)
        self.assertEqual(body["total"], expected)
        self.assertEqual(body["limit"], 200)
        self.assertEqual(body["offset"], 0)
        self.assertEqual(len(body["items"]), min(200, expected))
        for o in body["items"]:
            self.assertEqual(o["review_status"], target)
            self.assertIn("subject_entity_id", o)
            self.assertIn("predicate_key", o)
            self.assertIn("value", o)
            self.assertIn("context", o)
        # unfiltered total agrees with facets
        full = self.client.get("/api/v2/observations", params={"limit": "1"}).json()
        self.assertEqual(full["total"], facets["observations"]["total"])

    def test_global_observations_pagination_and_boundaries(self):
        self._seed_global_observations()
        all_total = self.client.get("/api/v2/observations", params={"limit": "1"}).json()["total"]
        self.assertGreaterEqual(all_total, 2)
        first = self.client.get("/api/v2/observations", params={"limit": "1", "offset": "0"}).json()
        second = self.client.get("/api/v2/observations", params={"limit": "1", "offset": "1"}).json()
        self.assertEqual(first["total"], all_total)
        self.assertEqual(second["total"], all_total)
        self.assertNotEqual(first["items"][0]["id"], second["items"][0]["id"])
        # boundary clamping: limit<1 -> 1, limit>200 -> 200, offset<0 -> 0
        clamped = self.client.get("/api/v2/observations", params={"limit": "0", "offset": "-5"}).json()
        self.assertEqual(clamped["limit"], 1)
        self.assertEqual(clamped["offset"], 0)
        big = self.client.get("/api/v2/observations", params={"limit": "9999"}).json()
        self.assertEqual(big["limit"], 200)

    def test_global_observations_route_coexists_with_entity_route(self):
        self._seed_global_observations()
        facets = self.client.get("/api/v2/catalog/facets").json()
        target = facets["observations"]["by_review_status"][0]["key"]
        coll = self.client.get("/api/v2/observations", params={"review_status": target, "limit": "1"})
        self.assertEqual(coll.status_code, 200)
        self.assertIn("total", coll.json())
        # entity-scoped route still resolves and does not fall through to the collection
        ent = self.client.get("/api/v2/observations/" + self.entity_id, params={"limit": "1"})
        self.assertEqual(ent.status_code, 200)
        self.assertEqual(ent.json()["limit"], 1)
        # POST on the same path is unaffected
        payload = {"id": "obs-coexist-" + uuid.uuid4().hex[:8], "subject_entity_id": self.entity_id,
                   "predicate_key": "character.level", "value_kind": "number", "value_status": "known",
                   "value": 7, "assertion_kind": "inference", "review_status": "verified",
                   "sources": [{"source_id": self.source_id, "field_path": "level", "evidence_role": "supports"}]}
        created = self.client.post("/api/v2/observations", json=payload)
        self.assertEqual(created.status_code, 201)

    def test_global_observations_readable_in_formal_mode(self):
        self._seed_global_observations()
        with patch.object(main, "runtime_environment", lambda: "formal"):
            r = self.client.get("/api/v2/observations", params={"limit": "1"})
            self.assertEqual(r.status_code, 200)
            self.assertIn("total", r.json())

    def test_global_observations_503_when_not_schema9(self):
        with patch.object(storage, "version", lambda c: 8):
            r = self.client.get("/api/v2/observations")
            self.assertEqual(r.status_code, 503)
            self.assertEqual(r.json()["code"], 503)

    def test_staging_asset_detail_exact_lookup_despite_substring_collision(self):
        with closing(storage.connect(self.db)) as db:
            pkg = "a" * 64
            _insert_staging(db, pkg, "asset-z", "batch-alpha", "candidate", "x", {})
            _insert_staging(db, pkg, "asset-z-extra", "batch-alpha", "candidate", "a", {})
            db.execute("INSERT INTO staging_asset_revisions VALUES (?,?,?,?,?,?,?)",
                       ("asset-z", 1, '{"name":"target"}', "unreviewed", None, "fixture", "t1"))
            db.commit()
        try:
            r = self.client.get("/api/v2/staging/assets/asset-z")
            self.assertEqual(r.status_code, 200)
            self.assertEqual(r.json()["asset"]["asset_id"], "asset-z")
            self.assertEqual(r.json()["asset"]["candidate"], {"name": "target"})
        finally:
            with closing(storage.connect(self.db)) as db:
                db.execute("DELETE FROM staging_asset_revisions WHERE asset_id IN ('asset-z','asset-z-extra')")
                db.execute("DELETE FROM staging_assets WHERE asset_id IN ('asset-z','asset-z-extra')")
                db.commit()

    def test_entities_and_staging_search_treat_wildcards_as_literal_substrings(self):
        with closing(storage.connect(self.db)) as db:
            row = db.execute("SELECT id,name FROM entities ORDER BY id LIMIT 1").fetchone()
            entity_id, old_name = row["id"], row["name"]
            db.execute("UPDATE entities SET name=? WHERE id=?", ("literal%_name", entity_id))
            pkg = "a" * 64
            _insert_staging(db, pkg, "asset-_1", "batch-alpha", "candidate", "l_wild", {})
            db.commit()
        try:
            entities = self.client.get("/api/v2/entities", params={"q": "%_", "limit": 100})
            self.assertEqual(entities.status_code, 200)
            self.assertEqual(entities.json()["total"], 1)
            self.assertEqual(entities.json()["items"][0]["id"], entity_id)
            staging = self.client.get("/api/v2/staging/assets", params={"q": "asset-_1", "limit": 100})
            self.assertEqual(staging.status_code, 200)
            self.assertEqual(staging.json()["total"], 1)
            self.assertEqual(staging.json()["items"][0]["asset_id"], "asset-_1")
        finally:
            with closing(storage.connect(self.db)) as db:
                db.execute("UPDATE entities SET name=? WHERE id=?", (old_name, entity_id))
                db.execute("DELETE FROM staging_assets WHERE asset_id='asset-_1'")
                db.commit()


if __name__ == "__main__":
    unittest.main(verbosity=2)
