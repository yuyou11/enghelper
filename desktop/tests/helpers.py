"""Shared test helpers."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent  # desktop/
REPO_ROOT = ROOT.parent                        # repository root
SERVER_DIR = REPO_ROOT / "server"
DB_PATH = REPO_ROOT / "data" / "ecdict.db"
FUZZY_PATH = REPO_ROOT / "data" / "fuzzy.bin"
OCR_MODEL_DIR = REPO_ROOT / "data" / "ocr" / "ppocr"
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

IS_WINDOWS = os.name == "nt"
posix_only = unittest.skipIf(IS_WINDOWS, "POSIX file permissions / absolute paths")


def temp_dir(prefix: str = "enghelper-test-") -> tempfile.TemporaryDirectory:
    """Temporary directory that survives Windows' open-file locking.

    SQLite keeps ``sync.db`` open until the last connection is garbage
    collected; on Windows that blocks ``rmtree`` and would turn every server
    test teardown into a PermissionError.  Ignoring cleanup errors keeps the
    tests green and only leaves a directory in %TEMP% behind.
    """
    return tempfile.TemporaryDirectory(prefix=prefix, ignore_cleanup_errors=True)


class FakeResponse:
    def __init__(self, payload=None, status_code=200, text=None):
        self._payload = payload
        self.status_code = status_code
        self.text = text if text is not None else ("" if payload is None else str(payload))
        self.reason = "OK"

    def json(self):
        if self._payload is None:
            raise ValueError("no json")
        return self._payload


class FakeSession:
    """Records calls and returns queued responses per HTTP verb."""

    def __init__(self):
        self.calls: list[dict] = []
        self.post_queue: list[FakeResponse] = []
        self.get_queue: list[FakeResponse] = []
        self.post_handler = None
        self.get_handler = None

    def post(self, url, **kwargs):
        self.calls.append({"method": "POST", "url": url, **kwargs})
        if self.post_handler is not None:
            return self.post_handler(url, kwargs)
        if not self.post_queue:
            raise AssertionError(f"unexpected POST {url}")
        return self.post_queue.pop(0)

    def get(self, url, **kwargs):
        self.calls.append({"method": "GET", "url": url, **kwargs})
        if self.get_handler is not None:
            return self.get_handler(url, kwargs)
        if not self.get_queue:
            raise AssertionError(f"unexpected GET {url}")
        return self.get_queue.pop(0)
