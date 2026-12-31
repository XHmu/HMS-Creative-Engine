import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from backend.app import main
from backend.app.services import storage


class StagingPreviewApiTests(unittest.TestCase):
    def test_read_only_preview_filters_and_returns_conflict_details(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as directory:
            database = Path(directory) / "staging.db"
            with sqlite3.connect(database) as connection:
                connection.executescript(
                    """
                    CREATE TABLE staging_assets (
                        asset_id TEXT, kind TEXT, local_id TEXT, unit TEXT, row_sha256 TEXT,
                        original_payload_json TEXT
                    );
                    CREATE TABLE staging_asset_revisions (
                        asset_id TEXT, revision INTEGER, payload_json TEXT,
                        disposition TEXT, reason TEXT, actor TEXT, created_at TEXT
                    );
                    PRAGMA user_version=9;
                    INSERT INTO staging_assets VALUES ('a1','ability_candidate','skill-1','001','sha1','{"name":"Skill 1"}');
                    INSERT INTO staging_assets VALUES ('c1','conflict','skill-1','001','sha2','{"conflict_with":"a1"}');
                    INSERT INTO staging_asset_revisions VALUES ('a1',1,'{}','unreviewed','待审核','test','2026-01-01');
                    INSERT INTO staging_asset_revisions VALUES ('c1',1,'{}','needs_review','重复 local_id','test','2026-01-01');
                    CREATE TABLE staging_issues (id TEXT, asset_id TEXT, issue_code TEXT, severity TEXT, created_at TEXT, details_json TEXT);
                    INSERT INTO staging_issues VALUES ('i1','c1','duplicate_local_id','blocking','2026-01-02','{"field":"local_id"}');
                    CREATE TABLE staging_issue_revisions (issue_id TEXT, revision INTEGER, status TEXT, reason TEXT, edited_at TEXT, edited_by TEXT);
                    INSERT INTO staging_issue_revisions VALUES ('i1',1,'open','待处理','2026-01-02','test');
                    """
                )
            with patch.object(main, "connect", lambda: storage.connect(database)):
                payload = main.staging_preview(kind="conflict")
                self.assertTrue(payload["available"])
                self.assertEqual(payload["total"], 1)
                self.assertEqual(len(payload["items"]), 1)
                self.assertEqual(payload["items"][0]["disposition"], "needs_review")
                self.assertEqual(payload["items"][0]["reason"], "重复 local_id")
                self.assertEqual(payload["items"][0]["details"]["conflict_with"], "a1")
                self.assertEqual(payload["status_counts"], {"needs_review": 1})
                self.assertEqual(payload["conflict_count"], 1)
                self.assertEqual(payload["conflict_reasons"][0], {"reason": "重复 local_id", "count": 1})
                self.assertEqual(payload["kind_counts"], {"conflict": 1})
                self.assertEqual(payload["batch_counts"], {"001": 1})
                self.assertEqual(payload["audit_summary"]["read_only"], True)
                self.assertEqual(payload["audit_summary"]["asset_count"], 1)
                self.assertEqual(payload["audit_summary"]["issue_count"], 1)
                self.assertEqual(payload["issues"][0]["issue_code"], "duplicate_local_id")
                self.assertEqual(payload["issues"][0]["status"], "open")
                self.assertEqual(payload["issue_status_counts"], {"open": 1})
                self.assertEqual(payload["issue_pages"], 1)
                issue_batch = main.staging_preview(issue_batch="001")
                self.assertEqual(issue_batch["audit_summary"]["issue_count"], 1)
                combined = main.staging_preview(issue_batch="001", issue_severity="blocking", issue_status="open")
                self.assertEqual(combined["audit_summary"]["issue_count"], 1)
                self.assertEqual(combined["issues"][0]["status"], "open")
                self.assertEqual(combined["issues"][0]["severity"], "blocking")
                filtered = main.staging_preview(disposition="unreviewed")
                self.assertEqual(len(filtered["items"]), 1)
                self.assertEqual(filtered["items"][0]["asset_id"], "a1")
                summary = main.staging_preview()
                self.assertEqual(summary["status_counts"], {"needs_review": 1, "unreviewed": 1})
                self.assertEqual(summary["conflict_count"], 1)
                self.assertEqual(summary["kind_counts"], {"ability_candidate": 1, "conflict": 1})
                exported = main.staging_export(batch="001")
                self.assertEqual(exported["count"], 2)
                self.assertTrue(exported["read_only"])
                csv_export = main.staging_export(batch="001", format="csv")
                self.assertIn("text/csv", csv_export.media_type)
                self.assertIn("row_type", csv_export.body.decode("utf-8-sig").splitlines()[0])
                self.assertIn("issue,c1", csv_export.body.decode("utf-8-sig"))
                report = main.staging_audit_report(issue_batch="001", issue_severity="blocking", issue_status="open")
                self.assertTrue(report["read_only"])
                self.assertEqual(report["report_type"], "schema002-staging-audit")
                self.assertEqual(report["audit_summary"]["issue_count"], 1)
                paged = main.staging_preview(page=2, page_size=1, sort="kind")
                self.assertEqual(paged["page"], 2)
                self.assertEqual(paged["pages"], 2)
                self.assertEqual(len(paged["items"]), 1)

            with sqlite3.connect(database) as connection:
                self.assertEqual(connection.execute("SELECT count(*) FROM staging_assets").fetchone()[0], 2)

    def test_export_and_audit_report_include_all_filtered_issues(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as directory:
            database = Path(directory) / "staging.db"
            with sqlite3.connect(database) as connection:
                connection.executescript(
                    """
                    CREATE TABLE staging_assets (asset_id TEXT, kind TEXT, local_id TEXT, unit TEXT, row_sha256 TEXT, original_payload_json TEXT);
                    CREATE TABLE staging_asset_revisions (asset_id TEXT, revision INTEGER, payload_json TEXT, disposition TEXT, reason TEXT, actor TEXT, created_at TEXT);
                    CREATE TABLE staging_issues (id TEXT, asset_id TEXT, issue_code TEXT, severity TEXT, created_at TEXT, details_json TEXT);
                    CREATE TABLE staging_issue_revisions (issue_id TEXT, revision INTEGER, status TEXT, reason TEXT, edited_at TEXT, edited_by TEXT);
                    PRAGMA user_version=9;
                    """
                )
                for index in range(205):
                    asset_id = f"a{index}"
                    connection.execute("INSERT INTO staging_assets VALUES (?,?,?,?,?,?)", (asset_id, "conflict", f"skill-{index}", "001", f"sha{index}", "{}"))
                    connection.execute("INSERT INTO staging_asset_revisions VALUES (?,?,?,?,?,?,?)", (asset_id, 1, "{}", "needs_review", "duplicate", "test", "2026-01-01"))
                    connection.execute("INSERT INTO staging_issues VALUES (?,?,?,?,?,?)", (f"i{index}", asset_id, "duplicate_local_id", "warning", "2026-01-02", "{}"))
                    connection.execute("INSERT INTO staging_issue_revisions VALUES (?,?,?,?,?,?)", (f"i{index}", 1, "open", "", "2026-01-02", "test"))
                connection.commit()
            with patch.object(main, "connect", lambda: storage.connect(database)):
                exported = main.staging_export(issue_status="open")
                self.assertEqual(exported["issue_count"], 205)
                self.assertEqual(exported["issue_exported_count"], 205)
                self.assertEqual(len(exported["issues"]), 205)
                report = main.staging_audit_report(issue_status="open")
                self.assertEqual(report["audit_summary"]["issue_count"], 205)
                self.assertEqual(report["audit_summary"]["issue_exported_count"], 205)
                self.assertEqual(len(report["issues"]), 205)


if __name__ == "__main__":
    unittest.main()
