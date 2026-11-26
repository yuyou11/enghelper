"""Configuration loading, merging and persistence tests."""

from __future__ import annotations

import json
import os
import stat
import tempfile
import unittest
from pathlib import Path

try:
    from helpers import REPO_ROOT
except ImportError:
    from tests.helpers import REPO_ROOT

from enghelper.config import Config, ConfigError, safe_filename


class ConfigTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "config.json"

    def tearDown(self):
        self.tmp.cleanup()

    def test_creates_file_with_restricted_permissions(self):
        config = Config(self.path)
        self.assertTrue(self.path.exists())
        self.assertEqual(stat.S_IMODE(os.stat(self.path).st_mode), 0o600)
        self.assertEqual(config.get("ai.active_provider"), "deepseek")

    def test_missing_sections_fall_back_to_defaults(self):
        self.path.write_text(json.dumps({"ai": {"providers": {"deepseek": {"api_key": "sk-test"}}}}))
        config = Config(self.path)
        self.assertEqual(config.get("ai.providers.deepseek.api_key"), "sk-test")
        # untouched preset fields survive the merge
        self.assertEqual(config.get("ai.providers.deepseek.model"), "deepseek-chat")
        self.assertIn("opencode_go", config.providers())
        self.assertEqual(config.providers()["opencode_go"]["label"], "OpenCode Go")

    def test_save_roundtrip(self):
        config = Config(self.path)
        config.set("ocr.api_key", "key-123")
        config.set("current_wordbook", "我的词库")
        config.set("ai.active_provider", "custom")
        config.set("ai.providers.custom.chat_base_url", "http://localhost:8000/v1")
        config.save()
        reloaded = Config(self.path)
        self.assertEqual(reloaded.get("ocr.api_key"), "key-123")
        self.assertEqual(reloaded.active_provider()["chat_base_url"], "http://localhost:8000/v1")
        self.assertEqual(reloaded.get("current_wordbook"), "我的词库")

    def test_active_provider_falls_back_when_unknown(self):
        config = Config(self.path)
        config.set("ai.active_provider", "missing")
        self.assertEqual(config.active_provider_key(), "deepseek")

    def test_default_ocr_credentials_are_empty(self):
        config = Config(self.path)
        for key in ("ocr.app_id", "ocr.api_key", "ocr.secret_key"):
            self.assertEqual(config.get(key), "", key)

    def test_paths_resolve_relative_to_project(self):
        config = Config(self.path)
        self.assertEqual(config.ecdict_db, REPO_ROOT / "data" / "ecdict.db")
        config.set("wordbook_dir", "/tmp/books")
        self.assertEqual(config.wordbook_dir, Path("/tmp/books"))

    def test_invalid_json_raises(self):
        self.path.write_text("{not json")
        with self.assertRaises(ConfigError):
            Config(self.path)

    def test_safe_filename(self):
        self.assertEqual(safe_filename("四级/六级 核心"), "四级_六级 核心")
        self.assertEqual(safe_filename("  "), "wordbook")
        self.assertNotIn("/", safe_filename("a/b"))


if __name__ == "__main__":
    unittest.main()
