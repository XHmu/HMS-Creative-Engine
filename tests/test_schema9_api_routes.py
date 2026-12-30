import unittest

from backend.app import main
from pydantic import ValidationError


class Schema9ApiRouteTests(unittest.TestCase):
    def test_staging_patch_revision_is_non_negative_and_closed_fields(self):
        with self.assertRaises(ValidationError):
            main.StagingAssetPatch(expected_revision=-1, candidate={}, disposition="unreviewed")
        with self.assertRaises(ValidationError):
            main.StagingAssetPatch(expected_revision=0, candidate={}, disposition="unreviewed", extra_field=True)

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
