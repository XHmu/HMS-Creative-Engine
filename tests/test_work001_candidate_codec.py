"""HMS-WORK-001 regression: candidate codec must preserve nested JSON and big
integers across read/edit/save, and must fail loudly instead of silently
dropping or corrupting data.

Backend surface is exercised over real HTTP (fastapi TestClient) on a
throwaway Schema 9 copy, mirroring tests/test_schema9_v2_http.py but with its
own isolated fixture so it never collides with that module's mutating tests.
The frontend lossy JSON.parse path is covered separately by
tests/test_lossless_json.mjs; these tests lock the backend contract so a future
change cannot reintroduce precision loss or double-escaping server-side.
"""
import json
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.app import main
from backend.app.services import storage
from tools.migrate_schema9_temp import copy_and_migrate

SOURCE = Path(__file__).resolve().parents[1].parent / "Staging" / "batches" / "pilot-001-100" / "data" / "hms.db"

BIG = 2**63 - 1  # 9223372036854775807, well beyond JS Number.MAX_SAFE_INTEGER (2^53-1)
BIG_PLUS = BIG + 1


def _insert_staging(db, package_sha, asset_id, unit, kind, local_id, original=None):
    db.execute(
        "INSERT INTO staging_assets(asset_id,package_sha256,unit,kind,local_id,chapters_json,"
        "source_refs_json,reference_candidates_json,locator_json,original_payload_json,row_sha256) "
        "VALUES(?,?,?,?,?,?,?,?,?,?,?)",
        (asset_id, package_sha, unit, kind, local_id, "[]", "[]", "[]", "{}",
         json.dumps(original or {}, ensure_ascii=False), "b" * 64),
    )


class CandidateCodecTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.data_dir = Path(cls._tmp.name)
        cls.db = cls.data_dir / "hms.db"
        copy_and_migrate(SOURCE, cls.db)
        with closing(storage.connect(cls.db)) as db:
            pkg = "c" * 64
            db.execute(
                "INSERT INTO staging_packages(sha256,package_name,asset_schema,source_book_sha256,row_count,imported_at) "
                "VALUES(?,?,?,?,?,?)", (pkg, "codec-fixture", "test", None, 3, "2026-12-30T00:00:00+00:00"))
            for aid, lid, orig in [
                ("codec-big", "lbig", {"name": "原始BIG"}),
                ("codec-nest", "lnest", {"name": "原始NEST"}),
                ("codec-fail", "lfail", {}),
            ]:
                _insert_staging(db, pkg, aid, "batch-codec", "candidate", lid, orig)
                db.execute("INSERT INTO staging_asset_revisions VALUES (?,1,'{}','unreviewed',NULL,'fixture','t1')", (aid,))
            db.commit()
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

    def _latest(self, asset_id):
        return self.client.get(f"/api/v2/staging/assets/{asset_id}").json()["asset"]

    def _patch(self, asset_id, candidate, expected_revision, disposition="needs_review", reason="codec test"):
        return self.client.patch(
            f"/api/v2/staging/assets/{asset_id}",
            json={"expected_revision": expected_revision, "candidate": candidate,
                  "disposition": disposition, "reason": reason},
        )

    def test_candidate_roundtrip_preserves_big_integers(self):
        asset = "codec-big"
        before = self._latest(asset)
        candidate = {"long_id": BIG, "nested": {"code": BIG}, "list": [BIG, BIG_PLUS]}
        r = self._patch(asset, candidate, before["revision"] or 0)
        self.assertEqual(r.status_code, 200, r.text)
        got = self._latest(asset)["candidate"]
        self.assertEqual(got["long_id"], BIG)
        self.assertEqual(got["nested"]["code"], BIG)
        self.assertEqual(got["list"], [BIG, BIG_PLUS])
        with closing(storage.connect(self.db)) as db:
            raw = db.execute(
                "SELECT candidate_json FROM staging_asset_revisions WHERE asset_id=? "
                "ORDER BY revision DESC LIMIT 1", (asset,)).fetchone()[0]
        self.assertEqual(json.loads(raw), candidate)
        self.assertIn(str(BIG), raw)

    def test_candidate_roundtrip_preserves_nested_json_and_json_strings(self):
        asset = "codec-nest"
        before = self._latest(asset)
        candidate = {
            "obj": {"a": {"b": [1, 2, {"c": "x"}]}},
            "json_string": "{\"tags\":[1,2],\"meta\":{\"k\":\"v\"}}",
            "mixed": [{"x": 1}, "{\"y\":2}"],
            "unicode": "嵌套「JSON」字符串",
        }
        r = self._patch(asset, candidate, before["revision"] or 0)
        self.assertEqual(r.status_code, 200, r.text)
        got = self._latest(asset)["candidate"]
        self.assertEqual(got, candidate)
        with closing(storage.connect(self.db)) as db:
            raw = db.execute(
                "SELECT candidate_json FROM staging_asset_revisions WHERE asset_id=? "
                "ORDER BY revision DESC LIMIT 1", (asset,)).fetchone()[0]
        self.assertEqual(json.loads(raw), candidate)

    def test_invalid_candidate_fails_loudly_and_does_not_overwrite(self):
        asset = "codec-fail"
        before = self._latest(asset)
        good = {"keep": "value"}
        ok = self._patch(asset, good, before["revision"] or 0)
        self.assertEqual(ok.status_code, 200, ok.text)
        rev_after_good = self._latest(asset)["revision"]
        bad = self.client.patch(
            f"/api/v2/staging/assets/{asset}",
            content='{"expected_revision":' + str(rev_after_good) + ',"candidate":{"x":NaN},'
                    '"disposition":"needs_review","reason":"x"}',
            headers={"content-type": "application/json"})
        self.assertEqual(bad.status_code, 400, bad.text)
        with closing(storage.connect(self.db)) as db:
            rows = db.execute(
                "SELECT revision, candidate_json FROM staging_asset_revisions WHERE asset_id=? "
                "ORDER BY revision DESC LIMIT 2", (asset,)).fetchall()
        self.assertEqual(rows[0]["revision"], rev_after_good)
        self.assertEqual(json.loads(rows[0]["candidate_json"]), good)

    def test_revisions_endpoint_preserves_big_integers(self):
        asset = "codec-big"
        before = self._latest(asset)
        candidate = {"serial": BIG}
        r = self._patch(asset, candidate, before["revision"] or 0)
        self.assertEqual(r.status_code, 200, r.text)
        new_rev = r.json()["revision"]
        revs = self.client.get(f"/api/v2/staging/assets/{asset}/revisions").json()["revisions"]
        latest = next(x for x in revs if x["revision"] == new_rev)
        self.assertEqual(latest["candidate"]["serial"], BIG)


if __name__ == "__main__":
    unittest.main(verbosity=2)
