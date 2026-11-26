"""Two-device sync engine tests (offscreen Qt + a throwaway server)."""

from __future__ import annotations

import hashlib
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PyQt6.QtWidgets import QApplication
except ImportError:  # pragma: no cover
    QApplication = None

try:
    from helpers import SERVER_DIR
except ImportError:
    from tests.helpers import SERVER_DIR

if str(SERVER_DIR) not in sys.path:
    sys.path.insert(0, str(SERVER_DIR))
try:
    import enghelper_sync as sync_server
except ImportError:  # pragma: no cover
    sync_server = None

from enghelper.config import Config
from enghelper.sync import SyncClient
from enghelper.wordbook import WordEntry

INVITE = "TESTCODE12"
INVITE_HASH = hashlib.sha256(INVITE.encode("utf-8")).hexdigest()


@unittest.skipIf(QApplication is None, "PyQt6 不可用")
@unittest.skipIf(sync_server is None, "server module missing")
class SyncEngineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls._previous_hash = sync_server.INVITE_HASH
        sync_server.INVITE_HASH = INVITE_HASH
        cls.tmp = tempfile.TemporaryDirectory()
        cls.server = sync_server.make_server("127.0.0.1", 0, Path(cls.tmp.name) / "sync.db")
        cls.url = f"http://127.0.0.1:{cls.server.server_address[1]}"
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.counter = 0

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.tmp.cleanup()
        sync_server.INVITE_HASH = cls._previous_hash

    def setUp(self):
        from enghelper.ui.context import AppContext

        type(self).counter += 1
        self.username = f"user{self.counter}"
        token = SyncClient(self.url).register(self.username, "secret1", INVITE)["token"]
        self.contexts = []
        for tag in ("A", "B"):
            tmp = tempfile.TemporaryDirectory()
            self.addCleanup(tmp.cleanup)
            config = Config(Path(tmp.name) / "config.json")
            config.set("wordbook_dir", str(Path(tmp.name) / "wordbooks"))
            config.save()
            context = AppContext(config)
            context.sync.set_credentials(self.url, self.username, token)
            self.contexts.append(context)
        self.a, self.b = self.contexts

    def tearDown(self):
        for context in self.contexts:
            self._pump(0.3)
            context.close()

    def _pump(self, seconds: float) -> None:
        deadline = time.time() + seconds
        while time.time() < deadline:
            self.app.processEvents()
            time.sleep(0.02)

    def _wait(self, predicate, timeout: float = 12.0) -> bool:
        deadline = time.time() + timeout
        while time.time() < deadline:
            self.app.processEvents()
            if predicate():
                return True
            time.sleep(0.03)
        self.app.processEvents()
        return predicate()

    def _add_word(self, context, word: str) -> None:
        entry = context.dictdb().lookup(word)
        book = context.current_book()
        book.add(WordEntry(word=entry.word, translation=entry.translation, tag=entry.tag, source="查词"))
        book.save()
        context.book_updated.emit()

    def test_sync_is_off_by_default(self):
        self.assertFalse(self.a.sync.state.enabled)
        self.assertEqual(self.a.sync.state.token and True, True)
        self.assertEqual(self.a.sync.status_text(), "已关闭")

    def test_two_devices_converge_both_ways(self):
        self._add_word(self.a, "abandon")
        self.a.sync.set_enabled(True)
        self.assertTrue(self._wait(lambda: not self.a.sync.busy and bool(self.a.sync.state.last_sync)))
        self._pump(0.4)
        self.assertTrue(self._wait(lambda: not self.a.sync.busy))

        self.b.sync.set_enabled(True)
        self.assertTrue(
            self._wait(
                lambda: any(
                    entry.word == "abandon"
                    for book in self.b.store.all_books()
                    for entry in book.entries
                )
            )
        )
        self.assertEqual(len(self.b.store.all_books()), 1, "first sync should adopt the same book")

        # Edit on A, pull on B.
        entry = self.a.current_book().get_entry("abandon")
        entry.mastered = True
        entry.touch()
        self.a.current_book().save()
        self.a.book_updated.emit()
        self.assertTrue(self._wait(lambda: not self.a.sync.busy and "已上传" in self.a.sync._message))
        self.b.sync.sync_now()
        self.assertTrue(
            self._wait(
                lambda: (self.b.current_book().get_entry("abandon") or WordEntry(word="")).mastered
            )
        )

        # Delete on B, pull on A.
        self.b.current_book().remove("abandon")
        self.b.current_book().save()
        self.b.book_updated.emit()
        self.assertTrue(self._wait(lambda: not self.b.sync.busy and "已上传" in self.b.sync._message))
        self.a.sync.sync_now()
        self.assertTrue(self._wait(lambda: self.a.current_book().get_entry("abandon") is None))

    def test_newer_local_entry_survives_initial_pull(self):
        self._add_word(self.a, "abandon")
        self.a.sync.set_enabled(True)
        self.assertTrue(self._wait(lambda: not self.a.sync.busy and bool(self.a.sync.state.last_sync)))
        self._pump(0.4)

        # Device B edited the same word before enabling sync.
        entry = self.b.dictdb().lookup("abandon")
        book = self.b.current_book()
        newer = WordEntry(
            word=entry.word,
            translation="B 端更新",
            updated_at="2099-01-01 00:00:00",
            source="查词",
        )
        book.add(newer)
        book.save()
        self.b.book_updated.emit()

        self.b.sync.set_enabled(True)
        self.assertTrue(self._wait(lambda: not self.b.sync.busy and bool(self.b.sync.state.last_sync)))
        self._pump(0.8)
        self.assertTrue(self._wait(lambda: not self.b.sync.busy))
        stored = self.b.current_book().get_entry("abandon")
        self.assertIsNotNone(stored)
        self.assertEqual(stored.translation, "B 端更新")

        self.a.sync.sync_now()
        self.assertTrue(
            self._wait(
                lambda: (self.a.current_book().get_entry("abandon") or WordEntry(word="")).translation
                == "B 端更新"
            )
        )

    def test_avatar_syncs_across_devices(self):
        # Both test devices need a local account whose avatar can be applied.
        for context in (self.a, self.b):
            context.account._invite_hash = INVITE_HASH  # noqa: SLF001
            context.account.register(self.username, "secret1", INVITE)

        self.a.account.set_avatar("🦊")
        self.a.account_changed.emit()
        self.a.sync.set_enabled(True)
        self.assertTrue(self._wait(lambda: not self.a.sync.busy and bool(self.a.sync.state.last_sync)))
        self._pump(0.5)
        self.assertTrue(self._wait(lambda: not self.a.sync.busy))

        self.b.sync.set_enabled(True)
        self.assertTrue(self._wait(lambda: self.b.account.account.avatar == "🦊"))

        self.b.account.set_avatar("🐼")
        self.b.account_changed.emit()
        self.assertTrue(self._wait(lambda: not self.b.sync.busy and "已上传" in self.b.sync._message))
        self.a.sync.sync_now()
        self.assertTrue(self._wait(lambda: self.a.account.account.avatar == "🐼"))

    def test_remote_book_rename_and_delete(self):
        self._add_word(self.a, "benefit")
        self.a.sync.set_enabled(True)
        self.assertTrue(self._wait(lambda: not self.a.sync.busy and bool(self.a.sync.state.last_sync)))
        self._pump(0.4)
        self.b.sync.set_enabled(True)
        self.assertTrue(self._wait(lambda: any(book.name == "默认词库" for book in self.b.store.all_books())))

        book = self.a.current_book()
        self.a.store.rename(book.name, "四级词库")
        self.a.books_changed.emit()
        self.assertTrue(self._wait(lambda: not self.a.sync.busy))
        self._pump(1.2)
        self.assertTrue(self._wait(lambda: not self.a.sync.busy))
        self.b.sync.sync_now()
        self.assertTrue(self._wait(lambda: any(item.name == "四级词库" for item in self.b.store.all_books())))

        renamed = self.b.store.get("四级词库")
        self.b.store.delete(renamed.name)
        self.b.config.set("current_wordbook", "")
        self.b.config.save()
        self.b.books_changed.emit()
        self.assertTrue(self._wait(lambda: not self.b.sync.busy))
        self._pump(1.2)
        self.assertTrue(self._wait(lambda: not self.b.sync.busy))
        self.a.sync.sync_now()
        self.assertTrue(self._wait(lambda: self.a.store.get("四级词库") is None))


if __name__ == "__main__":
    unittest.main()
