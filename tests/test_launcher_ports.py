"""Unit tests for launcher.py fixed-port selection and fail-fast binding.

These do not start a real server: they exercise the pure env->port mapping and
the bind_listener conflict path directly, keeping preview/entry scripts intact.
"""
import os
import socket
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import launcher  # noqa: E402  (project-root module)


class LauncherPortTests(unittest.TestCase):
    def test_env_to_port_mapping_derived_from_mode(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(launcher.selected_port("shared"), ("formal", 8000))
            self.assertEqual(launcher.selected_port("custom"), ("temp", 18082))

    def test_explicit_hms_environment_overrides_mode(self):
        with patch.dict(os.environ, {"HMS_ENVIRONMENT": "temp"}):
            self.assertEqual(launcher.selected_port("shared"), ("temp", 18082))
        with patch.dict(os.environ, {"HMS_ENVIRONMENT": "formal"}):
            self.assertEqual(launcher.selected_port("custom"), ("formal", 8000))
        with patch.dict(os.environ, {"HMS_ENVIRONMENT": "  Temp  "}):
            self.assertEqual(launcher.selected_environment("shared"), "temp")

    def test_unknown_hms_environment_falls_back_to_mode(self):
        with patch.dict(os.environ, {"HMS_ENVIRONMENT": "bogus"}):
            self.assertEqual(launcher.selected_port("shared"), ("formal", 8000))
            self.assertEqual(launcher.selected_port("custom"), ("temp", 18082))

    def test_bind_fails_fast_with_chinese_message_when_port_in_use(self):
        holder = socket.socket()
        holder.bind(("127.0.0.1", 0))
        port = holder.getsockname()[1]
        try:
            with socket.socket() as listener:
                with self.assertRaises(SystemExit) as cm:
                    launcher.bind_listener(listener, port)
            message = str(cm.exception)
            self.assertIn(str(port), message)
            self.assertIn("占用", message)
        finally:
            holder.close()

    def test_formal_and_temp_ports_are_distinct_and_fixed(self):
        self.assertEqual(launcher.FORMAL_PORT, 8000)
        self.assertEqual(launcher.TEMP_PORT, 18082)
        self.assertNotEqual(launcher.FORMAL_PORT, launcher.TEMP_PORT)

    def test_start_scripts_advertise_expected_environment(self):
        formal = (ROOT / "start.bat").read_text(encoding="utf-8")
        temp = (ROOT / "start_temp.bat").read_text(encoding="utf-8")
        self.assertIn("HMS_ENVIRONMENT=formal", formal)
        self.assertIn("HMS_ENVIRONMENT=temp", temp)
        self.assertIn("launcher.py", formal)
        self.assertIn("launcher.py", temp)


if __name__ == "__main__":
    unittest.main(verbosity=2)
