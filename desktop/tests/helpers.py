"""Shared test helpers."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent  # desktop/
REPO_ROOT = ROOT.parent                        # repository root
SERVER_DIR = REPO_ROOT / "server"
DB_PATH = REPO_ROOT / "data" / "ecdict.db"
OCR_MODEL_DIR = REPO_ROOT / "data" / "ocr" / "ppocr"
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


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
