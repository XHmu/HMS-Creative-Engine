import unittest
import sqlite3
from contextlib import contextmanager
from unittest.mock import patch

from backend.app import main
from pydantic import ValidationError


class Schema9ApiRouteTests(unittest.TestCase):
    def test_staging_patch_revision_is_non_negative_and_closed_fields(self):
        with self.assertRaises(ValidationError):
            main.StagingAssetPatch(expected_revision=-1, candidate={}, disposition="unreviewed")
        with self.assertRaises(ValidationError):
            main.StagingAssetPatch(expected_revision=0, candidate={}, disposition="unreviewed", extra_field=True)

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
