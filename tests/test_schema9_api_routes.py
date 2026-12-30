import unittest
import sqlite3
import json
from contextlib import contextmanager
from unittest.mock import patch

from backend.app import main
from pydantic import ValidationError
from starlette.requests import Request


class Schema9ApiRouteTests(unittest.TestCase):
    def test_schema9_http_errors_use_contract_envelope(self):
        request = Request({"type": "http", "path": "/api/v2/entities/missing", "headers": []})
        response = main.http_error(request, main.HTTPException(status_code=404, detail="missing"))
        self.assertEqual(response.status_code, 404)
        self.assertEqual(json.loads(response.body), {"code": 404, "message": "missing", "details": {}})

    def test_entity_query_pagination_bounds_are_normalized(self):
        connection = sqlite3.connect(":memory:")
        connection.row_factory = sqlite3.Row
        connection.executescript("""
            PRAGMA user_version=9;
            CREATE TABLE entities (id TEXT PRIMARY KEY, entity_type TEXT, name TEXT, status TEXT, current_version INTEGER);
            CREATE TABLE entity_context (entity_id TEXT, continuity_id TEXT, identity_status TEXT);
        """)
        @contextmanager
        def transaction():
            yield connection
        with patch.object(main, "transaction", transaction):
            result = main.list_entities_v2(limit=500, offset=-3)
        self.assertEqual(result["limit"], 200)
        self.assertEqual(result["offset"], 0)

    def test_observation_query_pagination_bounds_are_normalized(self):
        connection = sqlite3.connect(":memory:")
        connection.row_factory = sqlite3.Row
        connection.executescript("""
            PRAGMA user_version=9;
            CREATE TABLE observations (id TEXT, subject_entity_id TEXT, predicate_key TEXT, review_status TEXT, value_json TEXT, context_json TEXT, document_id TEXT, chapter INTEGER, sequence_in_chapter INTEGER);
        """)
        @contextmanager
        def transaction():
            yield connection
        with patch.object(main, "transaction", transaction):
            result = main.list_observations_v2("entity-1", limit=500, offset=-4)
        self.assertEqual(result["limit"], 200)
        self.assertEqual(result["offset"], 0)

    def test_staging_query_pagination_bounds_are_normalized(self):
        connection = sqlite3.connect(":memory:")
        connection.row_factory = sqlite3.Row
        connection.executescript("""
            PRAGMA user_version=9;
            CREATE TABLE staging_assets (asset_id TEXT, kind TEXT, local_id TEXT, unit TEXT, row_sha256 TEXT, original_payload_json TEXT);
            CREATE TABLE staging_asset_revisions (asset_id TEXT, revision INTEGER, candidate_json TEXT, disposition TEXT, reason TEXT, edited_by TEXT, edited_at TEXT);
        """)
        @contextmanager
        def transaction():
            yield connection
        with patch.object(main, "transaction", transaction):
            result = main.list_staging_assets_v2(limit=500, offset=-3)
        self.assertEqual(result["page_size"], 100)
        self.assertEqual(result["page"], 1)

    def test_narrative_event_query_pagination_bounds_are_normalized(self):
        connection = sqlite3.connect(":memory:")
        connection.row_factory = sqlite3.Row
        connection.executescript("""
            PRAGMA user_version=9;
            CREATE TABLE entities (id TEXT PRIMARY KEY);
            CREATE TABLE narrative_events (id TEXT, created_at TEXT);
            CREATE TABLE narrative_event_participants (event_id TEXT, entity_id TEXT, role TEXT);
            INSERT INTO entities VALUES ('entity-1');
        """)
        @contextmanager
        def transaction():
            yield connection
        with patch.object(main, "transaction", transaction):
            result = main.list_narrative_events_v2("entity-1", limit=500, offset=-2)
        self.assertEqual(result["limit"], 200)
        self.assertEqual(result["offset"], 0)

    def test_staging_query_disposition_filter_uses_latest_revision(self):
        connection = sqlite3.connect(":memory:")
        connection.row_factory = sqlite3.Row
        connection.executescript("""
            PRAGMA user_version=9;
            CREATE TABLE staging_assets (asset_id TEXT, kind TEXT, local_id TEXT, unit TEXT, row_sha256 TEXT, original_payload_json TEXT);
            CREATE TABLE staging_asset_revisions (asset_id TEXT, revision INTEGER, candidate_json TEXT, disposition TEXT, reason TEXT, edited_by TEXT, edited_at TEXT);
            INSERT INTO staging_assets VALUES ('asset-1','candidate','local-1','unit-1','sha','{}');
            INSERT INTO staging_asset_revisions VALUES ('asset-1',1,'{}','unreviewed',NULL,'test','now');
            INSERT INTO staging_asset_revisions VALUES ('asset-1',2,'{}','accepted','reason','test','now');
        """)
        @contextmanager
        def transaction():
            yield connection
        with patch.object(main, "transaction", transaction):
            accepted = main.list_staging_assets_v2(disposition="accepted")
            pending = main.list_staging_assets_v2(disposition="unreviewed")
        self.assertEqual(accepted["total"], 1)
        self.assertEqual(accepted["items"][0]["revision"], 2)
        self.assertEqual(pending["total"], 0)

    def test_staging_asset_detail_returns_latest_revision(self):
        connection = sqlite3.connect(":memory:")
        connection.row_factory = sqlite3.Row
        connection.executescript("""
            PRAGMA user_version=9;
            CREATE TABLE staging_assets (asset_id TEXT, kind TEXT, local_id TEXT, unit TEXT, row_sha256 TEXT, original_payload_json TEXT);
            CREATE TABLE staging_asset_revisions (asset_id TEXT, revision INTEGER, candidate_json TEXT, disposition TEXT, reason TEXT, edited_by TEXT, edited_at TEXT);
            INSERT INTO staging_assets VALUES ('asset-1','candidate','local-1','unit-1','sha','{}');
            INSERT INTO staging_asset_revisions VALUES ('asset-1',1,'{"old":true}','unreviewed',NULL,'test','now');
            INSERT INTO staging_asset_revisions VALUES ('asset-1',2,'{"new":true}','accepted','reason','test','now');
        """)
        @contextmanager
        def transaction():
            yield connection
        with patch.object(main, "transaction", transaction):
            detail = main.get_staging_asset_v2("asset-1")
        self.assertEqual(detail["asset"]["revision"], 2)
        self.assertEqual(detail["asset"]["candidate"]["new"], True)

    def test_staging_asset_detail_missing_asset_is_404(self):
        connection = sqlite3.connect(":memory:")
        connection.row_factory = sqlite3.Row
        connection.executescript("""
            PRAGMA user_version=9;
            CREATE TABLE staging_assets (asset_id TEXT, kind TEXT, local_id TEXT, unit TEXT, row_sha256 TEXT, original_payload_json TEXT);
            CREATE TABLE staging_asset_revisions (asset_id TEXT, revision INTEGER, candidate_json TEXT, disposition TEXT, reason TEXT, edited_by TEXT, edited_at TEXT);
        """)
        @contextmanager
        def transaction():
            yield connection
        with patch.object(main, "transaction", transaction):
            with self.assertRaises(main.HTTPException) as raised:
                main.get_staging_asset_v2("missing")
        self.assertEqual(raised.exception.status_code, 404)

    def test_staging_query_unit_filter(self):
        connection = sqlite3.connect(":memory:")
        connection.row_factory = sqlite3.Row
        connection.executescript("""
            PRAGMA user_version=9;
            CREATE TABLE staging_assets (asset_id TEXT, kind TEXT, local_id TEXT, unit TEXT, row_sha256 TEXT, original_payload_json TEXT);
            CREATE TABLE staging_asset_revisions (asset_id TEXT, revision INTEGER, candidate_json TEXT, disposition TEXT, reason TEXT, edited_by TEXT, edited_at TEXT);
            INSERT INTO staging_assets VALUES ('asset-1','candidate','local-1','unit-a','sha','{}');
            INSERT INTO staging_assets VALUES ('asset-2','candidate','local-2','unit-b','sha','{}');
            INSERT INTO staging_asset_revisions VALUES ('asset-1',1,'{}','unreviewed',NULL,'test','now');
            INSERT INTO staging_asset_revisions VALUES ('asset-2',1,'{}','unreviewed',NULL,'test','now');
            INSERT INTO staging_asset_revisions VALUES ('asset-2',2,'{}','accepted','reason','test','now');
        """)
        @contextmanager
        def transaction():
            yield connection
        with patch.object(main, "transaction", transaction):
            result = main.list_staging_assets_v2(unit="unit-b")
        self.assertEqual(result["total"], 1)
        self.assertEqual(result["items"][0]["asset_id"], "asset-2")
        with patch.object(main, "transaction", transaction):
            combined = main.list_staging_assets_v2(unit="unit-b", disposition="accepted")
        self.assertEqual(combined["total"], 1)

    def test_observation_sources_missing_observation_is_404(self):
        connection = sqlite3.connect(":memory:")
        connection.row_factory = sqlite3.Row
        connection.executescript("""
            PRAGMA user_version=9;
            CREATE TABLE observations (id TEXT PRIMARY KEY);
            CREATE TABLE observation_sources (observation_id TEXT, source_id TEXT, field_path TEXT, evidence_role TEXT);
            CREATE TABLE source_references (id TEXT PRIMARY KEY, title TEXT, chapter_number INTEGER, location TEXT);
        """)
        @contextmanager
        def transaction():
            yield connection
        with patch.object(main, "transaction", transaction):
            with self.assertRaises(main.HTTPException) as raised:
                main.observation_sources_v2("missing")
        self.assertEqual(raised.exception.status_code, 404)

    def test_source_detail_missing_source_is_404(self):
        connection = sqlite3.connect(":memory:")
        connection.row_factory = sqlite3.Row
        connection.executescript("""
            PRAGMA user_version=9;
            CREATE TABLE source_references (id TEXT PRIMARY KEY, title TEXT);
        """)
        @contextmanager
        def transaction():
            yield connection
        with patch.object(main, "transaction", transaction):
            with self.assertRaises(main.HTTPException) as raised:
                main.get_source_v2("missing")
        self.assertEqual(raised.exception.status_code, 404)

    def test_narrative_events_missing_entity_is_404(self):
        connection = sqlite3.connect(":memory:")
        connection.row_factory = sqlite3.Row
        connection.executescript("""
            PRAGMA user_version=9;
            CREATE TABLE entities (id TEXT PRIMARY KEY);
            CREATE TABLE narrative_events (id TEXT, created_at TEXT);
            CREATE TABLE narrative_event_participants (event_id TEXT, entity_id TEXT, role TEXT);
        """)
        @contextmanager
        def transaction():
            yield connection
        with patch.object(main, "transaction", transaction):
            with self.assertRaises(main.HTTPException) as raised:
                main.list_narrative_events_v2("missing")
        self.assertEqual(raised.exception.status_code, 404)

    def test_narrative_possessions_missing_character_is_404(self):
        connection = sqlite3.connect(":memory:")
        connection.row_factory = sqlite3.Row
        connection.executescript("""
            PRAGMA user_version=9;
            CREATE TABLE entities (id TEXT PRIMARY KEY, entity_type TEXT);
            CREATE TABLE narrative_possessions (id TEXT, character_id TEXT);
            CREATE TABLE possession_observations (id TEXT, character_id TEXT);
        """)
        @contextmanager
        def transaction():
            yield connection
        with patch.object(main, "transaction", transaction):
            with self.assertRaises(main.HTTPException) as raised:
                main.list_narrative_possessions_v2("missing")
        self.assertEqual(raised.exception.status_code, 404)

    def test_entity_query_filters_by_continuity_type_and_name(self):
        connection = sqlite3.connect(":memory:")
        connection.row_factory = sqlite3.Row
        connection.executescript("""
            PRAGMA user_version=9;
            CREATE TABLE entities (id TEXT PRIMARY KEY, entity_type TEXT, name TEXT, status TEXT, current_version INTEGER);
            CREATE TABLE entity_context (entity_id TEXT, continuity_id TEXT, identity_status TEXT);
            INSERT INTO entities VALUES ('entity-1','character','Alice','active',1);
            INSERT INTO entities VALUES ('entity-2','character','Bob','active',1);
            INSERT INTO entity_context VALUES ('entity-1','cont-a','candidate');
            INSERT INTO entity_context VALUES ('entity-2','cont-a','candidate');
        """)
        @contextmanager
        def transaction():
            yield connection
        with patch.object(main, "transaction", transaction):
            result = main.list_entities_v2(continuity_id="cont-a", entity_type="character", q="Ali")
            paged = main.list_entities_v2(continuity_id="cont-a", entity_type="character", limit=1, offset=1)
        self.assertEqual(result["total"], 1)
        self.assertEqual(result["items"][0]["id"], "entity-1")
        self.assertEqual(paged["total"], 2)
        self.assertEqual(paged["items"][0]["id"], "entity-2")

    def test_staging_patch_revision_is_non_negative_and_closed_fields(self):
        with self.assertRaises(ValidationError):
            main.StagingAssetPatch(expected_revision=-1, candidate={}, disposition="unreviewed")
        with self.assertRaises(ValidationError):
            main.StagingAssetPatch(expected_revision=0, candidate={}, disposition="unreviewed", extra_field=True)
        with self.assertRaises(ValidationError):
            main.ObservationSourceLink(source_id="", evidence_role="supports")
        with self.assertRaises(ValidationError):
            main.ObservationSourceLink(source_id="source-1", field_path="", evidence_role="supports")
        with self.assertRaises(ValidationError):
            main.ObservationSourceLink(source_id="source/invalid", evidence_role="supports")

    def test_staging_patch_rejects_stale_cas_revision(self):
        connection = sqlite3.connect(":memory:")
        connection.row_factory = sqlite3.Row
        connection.executescript("""
            PRAGMA user_version=9;
            CREATE TABLE staging_assets (asset_id TEXT PRIMARY KEY);
            CREATE TABLE staging_asset_revisions (asset_id TEXT, revision INTEGER, candidate_json TEXT, disposition TEXT, reason TEXT, edited_by TEXT, edited_at TEXT);
            INSERT INTO staging_assets VALUES ('asset-1');
            INSERT INTO staging_asset_revisions VALUES ('asset-1', 2, '{}', 'unreviewed', NULL, 'test', 'now');
        """)
        @contextmanager
        def transaction():
            yield connection
        payload = main.StagingAssetPatch(expected_revision=1, candidate={}, disposition="unreviewed")
        with patch.object(main, "transaction", transaction), patch.object(main, "runtime_environment", lambda: "temp"):
            with self.assertRaises(main.HTTPException) as raised:
                main.patch_staging_asset_v2("asset-1", payload)
        self.assertEqual(raised.exception.status_code, 409)

    def test_staging_patch_advances_revision_on_matching_cas(self):
        connection = sqlite3.connect(":memory:")
        connection.row_factory = sqlite3.Row
        connection.executescript("""
            PRAGMA user_version=9;
            CREATE TABLE staging_assets (asset_id TEXT PRIMARY KEY);
            CREATE TABLE staging_asset_revisions (asset_id TEXT, revision INTEGER, candidate_json TEXT, disposition TEXT, reason TEXT, edited_by TEXT, edited_at TEXT);
            INSERT INTO staging_assets VALUES ('asset-2');
            INSERT INTO staging_asset_revisions VALUES ('asset-2', 2, '{}', 'unreviewed', NULL, 'test', 'now');
        """)
        @contextmanager
        def transaction():
            yield connection
        payload = main.StagingAssetPatch(expected_revision=2, candidate={"name": "accepted"}, disposition="accepted", reason="verified source")
        with patch.object(main, "transaction", transaction), patch.object(main, "runtime_environment", lambda: "temp"):
            result = main.patch_staging_asset_v2("asset-2", payload)
        self.assertEqual(result["revision"], 3)
        self.assertEqual(connection.execute("SELECT disposition FROM staging_asset_revisions WHERE asset_id=? AND revision=3", ("asset-2",)).fetchone()[0], "accepted")

    def test_staging_patch_rejects_terminal_disposition_without_reason(self):
        connection = sqlite3.connect(":memory:")
        connection.row_factory = sqlite3.Row
        connection.executescript("""
            PRAGMA user_version=9;
            CREATE TABLE staging_assets (asset_id TEXT PRIMARY KEY);
            CREATE TABLE staging_asset_revisions (asset_id TEXT, revision INTEGER, candidate_json TEXT, disposition TEXT, reason TEXT, edited_by TEXT, edited_at TEXT);
            INSERT INTO staging_assets VALUES ('asset-3');
        """)
        @contextmanager
        def transaction():
            yield connection
        payload = main.StagingAssetPatch(expected_revision=0, candidate={}, disposition="rejected", reason=" ")
        with patch.object(main, "transaction", transaction), patch.object(main, "runtime_environment", lambda: "temp"):
            with self.assertRaises(main.HTTPException) as raised:
                main.patch_staging_asset_v2("asset-3", payload)
        self.assertEqual(raised.exception.status_code, 400)

    def test_observation_same_id_with_different_content_is_conflict(self):
        connection = sqlite3.connect(":memory:")
        connection.row_factory = sqlite3.Row
        connection.executescript("""
            PRAGMA user_version=9;
            CREATE TABLE entities (id TEXT PRIMARY KEY);
            CREATE TABLE source_references (id TEXT PRIMARY KEY, title TEXT);
            CREATE TABLE observations (id TEXT PRIMARY KEY, subject_entity_id TEXT, predicate_key TEXT, value_kind TEXT, value_status TEXT, value_json TEXT, object_entity_id TEXT, unit TEXT, context_json TEXT, document_id TEXT, chapter INTEGER, sequence_in_chapter INTEGER, story_time_text TEXT, assertion_kind TEXT, review_status TEXT, supersedes_id TEXT, created_at TEXT);
            CREATE TABLE observation_sources (observation_id TEXT, source_id TEXT, field_path TEXT, evidence_role TEXT);
            INSERT INTO entities VALUES ('entity-1');
            INSERT INTO source_references VALUES ('source-1','Source');
            INSERT INTO observations VALUES ('obs-1','entity-1','level','number','known','1',NULL,NULL,'{}',NULL,NULL,NULL,NULL,'inference','unreviewed',NULL,'now');
            INSERT INTO observation_sources VALUES ('obs-1','source-1','$','supports');
        """)
        @contextmanager
        def transaction():
            yield connection
        payload = main.ObservationCreate(id="obs-1", subject_entity_id="entity-1", predicate_key="level", value_kind="number", value_status="known", value=2, assertion_kind="inference", review_status="unreviewed", sources=[main.ObservationSourceLink(source_id="source-1", evidence_role="supports")])
        with patch.object(main, "transaction", transaction), patch.object(main, "runtime_environment", lambda: "temp"):
            with self.assertRaises(main.HTTPException) as raised:
                main.create_observation(payload)
        self.assertEqual(raised.exception.status_code, 409)

    def test_observation_rejects_duplicate_evidence_links(self):
        connection = sqlite3.connect(":memory:")
        connection.row_factory = sqlite3.Row
        connection.executescript("""
            PRAGMA user_version=9;
            CREATE TABLE entities (id TEXT PRIMARY KEY);
            CREATE TABLE source_references (id TEXT PRIMARY KEY, title TEXT);
            CREATE TABLE observations (id TEXT PRIMARY KEY, subject_entity_id TEXT, predicate_key TEXT, value_kind TEXT, value_status TEXT, value_json TEXT, object_entity_id TEXT, unit TEXT, context_json TEXT, document_id TEXT, chapter INTEGER, sequence_in_chapter INTEGER, story_time_text TEXT, assertion_kind TEXT, review_status TEXT, supersedes_id TEXT, created_at TEXT);
            CREATE TABLE observation_sources (observation_id TEXT, source_id TEXT, field_path TEXT, evidence_role TEXT);
            INSERT INTO entities VALUES ('entity-1');
            INSERT INTO source_references VALUES ('source-1','Source');
        """)
        @contextmanager
        def transaction():
            yield connection
        source = main.ObservationSourceLink(source_id="source-1", evidence_role="supports")
        payload = main.ObservationCreate(id="obs-1", subject_entity_id="entity-1", predicate_key="level", value_kind="number", value_status="known", value=1, assertion_kind="inference", review_status="unreviewed", sources=[source, source])
        with patch.object(main, "transaction", transaction), patch.object(main, "runtime_environment", lambda: "temp"):
            with self.assertRaises(main.HTTPException) as raised:
                main.create_observation(payload)
        self.assertEqual(raised.exception.status_code, 409)

    def test_observation_rejects_missing_evidence_source(self):
        connection = sqlite3.connect(":memory:")
        connection.row_factory = sqlite3.Row
        connection.executescript("""
            PRAGMA user_version=9;
            CREATE TABLE entities (id TEXT PRIMARY KEY);
            CREATE TABLE source_references (id TEXT PRIMARY KEY, title TEXT);
            CREATE TABLE observations (id TEXT PRIMARY KEY, subject_entity_id TEXT, predicate_key TEXT, value_kind TEXT, value_status TEXT, value_json TEXT, object_entity_id TEXT, unit TEXT, context_json TEXT, document_id TEXT, chapter INTEGER, sequence_in_chapter INTEGER, story_time_text TEXT, assertion_kind TEXT, review_status TEXT, supersedes_id TEXT, created_at TEXT);
            CREATE TABLE observation_sources (observation_id TEXT, source_id TEXT, field_path TEXT, evidence_role TEXT);
            INSERT INTO entities VALUES ('entity-1');
        """)
        @contextmanager
        def transaction():
            yield connection
        payload = main.ObservationCreate(id="obs-2", subject_entity_id="entity-1", predicate_key="level", value_kind="number", value_status="known", value=1, assertion_kind="inference", review_status="unreviewed", sources=[main.ObservationSourceLink(source_id="source-404", evidence_role="supports")])
        with patch.object(main, "transaction", transaction), patch.object(main, "runtime_environment", lambda: "temp"):
            with self.assertRaises(main.HTTPException) as raised:
                main.create_observation(payload)
        self.assertEqual(raised.exception.status_code, 409)

    def test_schema9_business_handlers_are_exposed(self):
        routes = {
            (route.path, method)
            for route in main.app.routes
            if hasattr(route, "methods")
            for method in route.methods
        }
        expected = {
            ("/api/v2/continuities", "POST"),
            ("/api/v2/continuities/{continuity_id}", "GET"),
            ("/api/v2/observations", "POST"),
            ("/api/v2/observations/{entity_id}", "GET"),
            ("/api/v2/entities/{entity_id}/observations", "GET"),
            ("/api/v2/observations/{observation_id}/sources", "GET"),
            ("/api/v2/entities", "GET"),
            ("/api/v2/entities/{entity_id}", "GET"),
            ("/api/v2/entities/{entity_id}/relations", "GET"),
            ("/api/v2/entities/{entity_id}/narrative-events", "GET"),
            ("/api/v2/entities/{character_id}/possessions", "GET"),
            ("/api/v2/characters/{entity_id}/narrative-events", "GET"),
            ("/api/v2/characters/{character_id}/narrative-possessions", "GET"),
            ("/api/v2/sources/{source_id}", "GET"),
            ("/api/v2/staging/assets", "GET"),
            ("/api/v2/staging/assets/{asset_id}", "GET"),
            ("/api/v2/staging/assets/{asset_id}", "PATCH"),
        }
        self.assertTrue(expected.issubset(routes), sorted(expected - routes))


if __name__ == "__main__":
    unittest.main()
