"""Shared by the tests: loads the app and keeps it away from this install's own files."""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent

# Test the copy that this computer would run. test_files.py checks that the two copies match.
sys.path.insert(0, str(ROOT / ("MacOS" if sys.platform == "darwin" else "Windows")))

import auto_rideon as ar  # noqa: E402


class _AppIsolation:
    """Gives each test a fresh Status, a silent log, and a temporary folder for the app's files.

    Windows/ can be a live install, so a test must never read or write its real identity.json."""

    def setUp(self):
        super().setUp()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = tmp.name
        self.status = ar.Status()
        for name, value in {
            "IDENTITY_FILE": os.path.join(self.tmp, "identity.json"),
            "SETTINGS_FILE": os.path.join(self.tmp, "gui_settings.txt"),
            "LOG_PATH": os.path.join(self.tmp, "auto_rideon.log"),
            "STATUS": self.status,
            "log": lambda *parts, **options: None,
        }.items():
            patcher = mock.patch.object(ar, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)


class AppTestCase(_AppIsolation, unittest.TestCase):
    pass


class AsyncAppTestCase(_AppIsolation, unittest.IsolatedAsyncioTestCase):
    pass
