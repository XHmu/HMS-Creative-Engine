"""Workspace path isolation for temp/preview launch entries."""
import hashlib
import json
import os
import socket
import subprocess
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.request import urlopen

from backend.app.core.config import PROJECT_ROOT, VERSION, shared_data_dir, workspace_dev_data_dir
from backend.app.services import environment as env_service

ROOT = Path(__file__).resolve().parents[1]
WORKSPACE_SLOTS = {
    "Source": "Integration",
    "Development-TRAE": "TRAE",
    "Development-Codex": "Codex",
    "Development-CodeBuddy": "CodeBuddy",
}
TEMP_PORT = 18082


def _formal_fingerprint():
    db = shared_data_dir() / "hms.db"
    st = db.stat()
    return db.stat().st_size, st.st_mtime_ns, hashlib.sha256(db.read_bytes()).hexdigest()


def _port_free(port):
    with socket.socket() as s:
        return s.connect_ex(("127.0.0.1", port)) != 0


class TemporaryEntryTests(unittest.TestCase):
    def test_temp_entry_uses_workspace_dev_data_dir(self):
        content = (ROOT / "start_temp.bat").read_text(encoding="utf-8")
        self.assertIn("HMS_ENVIRONMENT=temp", content)
        self.assertIn("launcher.py --dev-data-dir", content)
        self.assertIn("launcher.py", content)
        self.assertIn("workspace_dev_data_dir",
                      (ROOT / "launcher.py").read_text(encoding="utf-8"))
        for slot in WORKSPACE_SLOTS.values():
            self.assertNotIn(slot, content)
        self.assertNotIn("call start.bat", content.lower())
        self.assertNotIn("\\data\\hms.db", content.lower())
        self.assertNotIn("prepare_shared_data.py", content)

    def test_preview_matches_temp_environment(self):
        content = (ROOT / "preview.bat").read_text(encoding="utf-8")
        self.assertIn("call start_temp.bat", content.lower())
        self.assertNotIn("call start.bat", content.lower())
        self.assertNotIn("HMS_ENVIRONMENT=formal", content)
        self.assertNotIn("HMS_DATA_DIR=", content)

    def test_workspace_dev_data_dir_is_isolated(self):
        parent = ROOT.parent
        dirs = {}
        for name, slot in WORKSPACE_SLOTS.items():
            got = workspace_dev_data_dir(parent / name)
            self.assertEqual(got, (parent / "Runtime" / "DevData" / slot).resolve())
            self.assertEqual(shared_data_dir(parent / name), (parent / "data").resolve())
            dirs[name] = got
        self.assertEqual(len(set(dirs.values())), len(dirs))

    def test_environment_expected_data_dir_uses_workspace_helper(self):
        with patch.object(env_service, "PROJECT_ROOT", ROOT), patch.dict(os.environ, {}, clear=True):
            self.assertEqual(env_service.expected_data_dir("temp"),
                             workspace_dev_data_dir(ROOT))
            self.assertEqual(env_service.expected_data_dir("formal"), shared_data_dir())

    @unittest.skipUnless(os.environ.get("HMS_TEST_BAT_COLD_START") == "1",
                         "opt-in: requires exclusive use of port 18082")
    def test_bat_cold_start_uses_isolated_database(self):
        """Real BAT cold start for both temp and preview entries; never starts formal."""
        self.assertTrue(_port_free(TEMP_PORT), f"端口 {TEMP_PORT} 被占用，无法执行 BAT 冷启动")
        before = _formal_fingerprint()
        expected = workspace_dev_data_dir(ROOT)
        for bat in ("start_temp.bat", "preview.bat"):
            with self.subTest(bat=bat):
                log = ROOT.parent / "Runtime" / "TestTemp" / f"CodeBuddy-{bat}.log"
                log.parent.mkdir(parents=True, exist_ok=True)
                env = {**os.environ, "PYTHONUTF8": "1",
                       "BROWSER": r"C:\Windows\System32\where.exe"}
                with log.open("w", encoding="utf-8") as fh:
                    proc = subprocess.Popen(["cmd.exe", "/c", bat], cwd=ROOT,
                                            env=env, stdout=fh, stderr=subprocess.STDOUT)
                    try:
                        health = None
                        for _ in range(200):
                            if proc.poll() is not None:
                                self.fail(f"{bat} 提前退出 (code {proc.returncode})，见 {log}")
                            try:
                                with urlopen(f"http://127.0.0.1:{TEMP_PORT}/api/health", timeout=1) as r:
                                    health = json.load(r)
                                break
                            except OSError:
                                time.sleep(.3)
                        self.assertIsNotNone(health, f"{bat} 未在预期时间内就绪，见 {log}")
                        self.assertEqual(health["status"], "ok")
                        self.assertEqual(health["version"], VERSION)
                        self.assertEqual(health["mode"], "temp")
                        self.assertEqual(health["data_mode"], "custom")
                        self.assertEqual(Path(health["data_dir"]).resolve(), expected)
                        self.assertNotEqual(Path(health["data_dir"]).resolve(), shared_data_dir())
                        with urlopen(f"http://127.0.0.1:{TEMP_PORT}/api/environment/entries", timeout=2) as r:
                            entries = json.load(r)
                        self.assertEqual(entries["current"], "temp")
                        by_key = {e["key"]: e for e in entries["entries"]}
                        self.assertEqual(Path(by_key["temp"]["data_dir"]).resolve(), expected)
                        self.assertEqual(Path(by_key["formal"]["data_dir"]).resolve(),
                                         shared_data_dir())
                    finally:
                        subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)],
                                       capture_output=True, check=False)
                        proc.wait(timeout=10)
                        for _ in range(50):
                            if _port_free(TEMP_PORT):
                                break
                            time.sleep(.2)
        self.assertEqual(_formal_fingerprint(), before, "正式数据库被修改")


if __name__ == "__main__":
    unittest.main(verbosity=2)
