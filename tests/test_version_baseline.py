"""Targeted tests for HMS-VERSION-001: unified version and baseline mechanism."""
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backend.app.core import config  # noqa: E402


class VersionSourceTests(unittest.TestCase):
    def test_version_file_is_single_source(self):
        raw = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
        self.assertRegex(raw, r"^\d+\.\d+\.\d+(-dev)?$")
        self.assertEqual(config.VERSION, raw)
        self.assertEqual(json.loads((ROOT / "BASELINE.json").read_text(encoding="utf-8"))["development_version"], raw)

    def test_health_reports_runtime_version_source_and_environment(self):
        from fastapi.testclient import TestClient
        from backend.app import main
        from backend.app.services import storage
        from unittest.mock import patch

        with tempfile.TemporaryDirectory() as tmp:
            data = Path(tmp).resolve()
            db = data / "hms.db"
            with patch.dict(os.environ, {"HMS_DATA_DIR": str(data)}), patch.multiple(
                main, DATA=data, DB=db, BACKUPS=data / "backups", DATA_MODE="custom",
                connect=lambda path=db: storage.connect(path),
            ):
                with TestClient(main.app) as client:
                    payload = client.get("/api/health").json()
        self.assertEqual(payload["version"], config.VERSION)
        self.assertEqual(payload["version_source"], "VERSION")
        self.assertIn("source_revision", payload)
        self.assertIn("source_dirty", payload)
        self.assertIn("source_id", payload)
        self.assertIn("mode", payload)
        self.assertIn("environment", payload)
        self.assertIn("data_dir", payload)
        self.assertEqual(payload["mode"], payload["environment"])
        head = subprocess.run(
            ["git", "-C", str(ROOT), "rev-parse", "HEAD"],
            capture_output=True, text=True, encoding="utf-8",
        )
        if head.returncode == 0 and head.stdout.strip():
            self.assertEqual(payload["source_revision"], head.stdout.strip())
            self.assertIsInstance(payload["source_dirty"], bool)
            self.assertTrue(payload["source_id"].startswith(payload["source_revision"]))
        else:
            self.assertEqual(payload["source_id"], "unknown")

    def test_frontend_reads_version_from_health_instead_of_hardcoding(self):
        source = (ROOT / "frontend/src/App.tsx").read_text(encoding="utf-8")
        self.assertNotIn("0.7.0-dev", source)
        self.assertIn("storageInfo?.version", source)
        self.assertIn("storageInfo?.source_id", source)

    def test_baseline_declares_required_fields_and_real_commit(self):
        baseline = json.loads((ROOT / "BASELINE.json").read_text(encoding="utf-8"))
        for key in (
            "authoritative_branch", "confirmed_baseline_commit", "latest_accepted_product_version",
            "development_version", "schema_requirements", "baseline_updated_at",
        ):
            self.assertIn(key, baseline)
        self.assertRegex(baseline["confirmed_baseline_commit"], r"^[0-9a-f]{40}$")
        self.assertEqual(baseline["schema_requirements"]["formal"], 8)
        self.assertEqual(baseline["schema_requirements"]["temp"], 9)
        self.assertFalse(baseline["schema_requirements"]["formal_schema9_upgrade_authorized"])
        exists = subprocess.run(
            ["git", "-C", str(ROOT), "cat-file", "-e", baseline["confirmed_baseline_commit"] + "^{commit}"],
            capture_output=True, text=True,
        )
        self.assertEqual(exists.returncode, 0, "confirmed baseline commit must exist in local history")


class BaselineCheckToolTests(unittest.TestCase):
    def _make_repo(self, tmp):
        repo = Path(tmp)
        env = dict(os.environ, GIT_AUTHOR_NAME="HMS Test", GIT_AUTHOR_EMAIL="hms@example.invalid",
                   GIT_COMMITTER_NAME="HMS Test", GIT_COMMITTER_EMAIL="hms@example.invalid")
        for args in (
            ["init", "-q"],
            ["checkout", "-q", "-b", "dev/sample"],
        ):
            subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, env=env)
        (repo / "VERSION").write_text("1.2.3-dev\n", encoding="utf-8")
        (repo / "README.md").write_text("sample\n", encoding="utf-8")
        subprocess.run(["git", "-C", str(repo), "add", "VERSION", "README.md"], check=True, capture_output=True, env=env)
        subprocess.run(["git", "-C", str(repo), "commit", "-q", "-m", "init"], check=True, capture_output=True, env=env)
        head = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], check=True, capture_output=True, text=True).stdout.strip()
        baseline = {
            "authoritative_branch": "dev/sample",
            "confirmed_baseline_commit": head,
            "latest_accepted_product_version": "1.2.2",
            "development_version": "1.2.3-dev",
            "schema_requirements": {"formal": 8, "temp": 9},
            "baseline_updated_at": "2027-01-02",
            "pending_candidates": [],
        }
        (repo / "BASELINE.json").write_text(json.dumps(baseline, ensure_ascii=False), encoding="utf-8")
        return repo, head, env

    def _run(self, repo, *args):
        env = dict(os.environ, PYTHONIOENCODING="utf-8")
        return subprocess.run(
            [sys.executable, str(ROOT / "tools/baseline_check.py"), "--workspace", str(repo), *args],
            capture_output=True, text=True, encoding="utf-8", env=env,
        )

    def test_expected_baseline_matches_head_and_branch(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo, head, _ = self._make_repo(tmp)
            for expected in (head, head[:7], "dev/sample"):
                done = self._run(repo, "--expected", expected)
                self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
                self.assertIn("当前任务指定基线已匹配", done.stdout)
            data = json.loads(self._run(repo, "--expected", head, "--json").stdout)
            self.assertTrue(data["ok"])
            self.assertEqual(data["head"], head)

    def test_expected_baseline_mismatch_fails_with_message(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo, _, _ = self._make_repo(tmp)
            done = self._run(repo, "--expected", "deadbeefdeadbeef")
            self.assertEqual(done.returncode, 2)
            self.assertIn("当前任务指定基线不一致", done.stdout)

    def test_dirty_workspace_is_reported_and_not_modified(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo, head, _ = self._make_repo(tmp)
            (repo / "untracked.txt").write_text("draft\n", encoding="utf-8")
            before = subprocess.run(
                ["git", "-C", str(repo), "status", "--porcelain"], capture_output=True, text=True
            ).stdout
            done = self._run(repo, "--expected", head)
            self.assertEqual(done.returncode, 0)
            self.assertIn("未提交文件", done.stdout)
            after = subprocess.run(
                ["git", "-C", str(repo), "status", "--porcelain"], capture_output=True, text=True
            ).stdout
            self.assertEqual(before, after)

    def test_check_env_invokes_baseline_tool_and_accepts_expected(self):
        script = (ROOT / "scripts/check-env.ps1").read_text(encoding="utf-8")
        self.assertIn("baseline_check.py", script)
        self.assertIn("ExpectedBaseline", script)


if __name__ == "__main__":
    unittest.main()
