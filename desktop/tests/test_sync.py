"""Sync protocol, delta logic and server integration tests."""

from __future__ import annotations

import hashlib
import http.client
import json
import sys
import tempfile
import threading
import unittest
from pathlib import Path

try:
    from helpers import SERVER_DIR, temp_dir
except ImportError:
    from tests.helpers import SERVER_DIR, temp_dir

from enghelper.sync import (
    SyncClient,
    SyncError,
    SyncStore,
    book_snapshot,
    collect_changes,
    entry_fingerprint,
    collect_profile_change,
    entry_payload,
    normalize_server_url,
)
from enghelper.wordbook import Wordbook, WordEntry


def make_book(name: str = "测试词库", entries=None, book_id: str = "book-1") -> Wordbook:
    tmp = Path(tempfile.mkdtemp()) / f"{name}.json"
    data = {
        "format": "enghelper.wordbook",
        "version": 1,
        "id": book_id,
        "name": name,
        "created_at": "2026-01-01 00:00:00",
        "entries": [entry.to_dict() for entry in (entries or [])],
    }
    return Wordbook(tmp, data)


class ClientProtocolTests(unittest.TestCase):
    def test_large_push_is_gzipped(self):
        import gzip

        try:
            from helpers import FakeResponse, FakeSession
        except ImportError:
            from tests.helpers import FakeResponse, FakeSession

        session = FakeSession()
        session.post_queue = [FakeResponse({"rev": 3, "accepted": {"books": 0, "entries": 1}})]
        client = SyncClient("https://sync.example.com", "token", session=session)
        payload = {"word": "x", "translation": "很长的释义" * 200}
        client.push([], [{"book_id": "b", "word": "x", "payload": payload, "updated_at": "2026-01-01 00:00:00"}], "d")
        call = session.calls[0]
        self.assertEqual(call["headers"]["Content-Encoding"], "gzip")
        self.assertTrue(call["headers"]["Authorization"].startswith("Bearer "))
        body = json.loads(gzip.decompress(call["data"]).decode("utf-8"))
        self.assertEqual(body["device_id"], "d")
        self.assertEqual(len(body["entries"]), 1)

    def test_error_payload_is_readable(self):
        try:
            from helpers import FakeResponse, FakeSession
        except ImportError:
            from tests.helpers import FakeResponse, FakeSession

        session = FakeSession()
        session.post_queue = [FakeResponse({"error": "口令不正确", "code": "bad_invite"}, status_code=403)]
        with self.assertRaises(SyncError) as ctx:
            SyncClient("https://sync.example.com", session=session).register("alice", "secret1", "NO")
        self.assertIn("口令不正确", str(ctx.exception))
        self.assertEqual(ctx.exception.status, 403)


class DeltaTests(unittest.TestCase):
    def test_server_url_normalisation(self):
        self.assertEqual(normalize_server_url("sync.example.com/"), "https://sync.example.com")
        self.assertEqual(normalize_server_url("http://127.0.0.1:8080/"), "http://127.0.0.1:8080")
        with self.assertRaises(SyncError):
            normalize_server_url("")
        with self.assertRaises(SyncError):
            normalize_server_url("ftp://example.com")

    def test_state_roundtrip_and_store_permissions(self):
        tmp = temp_dir()
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name) / "sync.json"
        store = SyncStore(path)
        store.state.server_url = "https://sync.example.com"
        store.state.username = "alice"
        store.state.token = "tok"
        store.state.enabled = True
        store.state.cursor = 12
        store.save()
        loaded = SyncStore(path)
        self.assertEqual(loaded.state.username, "alice")
        self.assertTrue(loaded.state.enabled)
        self.assertEqual(loaded.state.cursor, 12)
        if sys.platform != "win32":  # 0600 is a POSIX concept
            self.assertEqual(oct(path.stat().st_mode & 0o777), "0o600")

    def test_snapshot_roundtrip(self):
        entry = WordEntry(word="abandon", translation="放弃", updated_at="2026-01-01 00:00:00")
        book = make_book(entries=[entry])
        snapshot = {"books": {book.id: book_snapshot(book)}}
        books, entries, new_snapshot, count = collect_changes([book], snapshot)
        self.assertEqual((books, entries, count), ([], [], 0))
        self.assertEqual(new_snapshot, snapshot)

    def test_new_book_and_entry_are_uploaded(self):
        entry = WordEntry(word="abandon", translation="放弃", updated_at="2026-01-01 00:00:00")
        book = make_book(entries=[entry])
        books, entries, snapshot, count = collect_changes([book], {})
        self.assertEqual(count, 2)
        self.assertEqual(books[0]["id"], "book-1")
        self.assertEqual(entries[0]["word"], "abandon")
        self.assertFalse(entries[0]["deleted"])
        self.assertIn("book-1", snapshot["books"])

    def test_changed_and_deleted_entries(self):
        entry = WordEntry(word="abandon", translation="放弃", updated_at="2026-01-01 00:00:00")
        book = make_book(entries=[entry])
        _, _, snapshot, _ = collect_changes([book], {})

        stored = book.get_entry("abandon")
        stored.mastered = True
        stored.touch()
        stored.updated_at = "2026-01-02 00:00:00"
        book.add(WordEntry(word="benefit", translation="益处", updated_at="2026-01-02 00:00:00"))
        books, entries, new_snapshot, count = collect_changes([book], snapshot)
        words = sorted(row["word"] for row in entries)
        self.assertEqual(words, ["abandon", "benefit"])
        self.assertEqual(count, 2)
        self.assertNotIn("book-1", {row["id"] for row in books})

        book.remove("benefit")
        _, entries, _, count = collect_changes([book], new_snapshot)
        self.assertEqual(count, 1)
        self.assertEqual(entries[0]["word"], "benefit")
        self.assertTrue(entries[0]["deleted"])

    def test_rename_and_delete_book(self):
        entry = WordEntry(word="abandon", updated_at="2026-01-01 00:00:00")
        book = make_book(entries=[entry])
        _, _, snapshot, _ = collect_changes([book], {})
        book.name = "新名字"
        books, _, _, _ = collect_changes([book], snapshot)
        self.assertEqual(books[0]["name"], "新名字")
        self.assertFalse(books[0]["deleted"])

        books, _, new_snapshot, _ = collect_changes([], snapshot)
        self.assertTrue(books[0]["deleted"])
        self.assertNotIn("book-1", new_snapshot["books"])

    def test_profile_diff_uses_avatar_timestamp(self):
        from enghelper.account import Account

        account = Account(username="alice", avatar="🦊", avatar_updated_at="2026-01-01 10:00:00")
        row, snapshot, count = collect_profile_change(account, {})
        self.assertEqual(count, 1)
        self.assertEqual(row["avatar"], "🦊")
        again = collect_profile_change(account, {"profile": snapshot})
        self.assertEqual((again[0], again[2]), (None, 0))
        account.avatar = "🐼"
        account.avatar_updated_at = "2026-01-01 11:00:00"
        row, snapshot, count = collect_profile_change(account, {"profile": snapshot})
        self.assertEqual((row["avatar"], count), ("🐼", 1))

    def test_fingerprint_ignores_timestamp_but_tracks_content(self):
        payload = entry_payload(WordEntry(word="abandon", translation="放弃"))
        same = dict(payload, updated_at="2099-01-01 00:00:00")
        changed = dict(payload, translation="抛弃")
        self.assertEqual(entry_fingerprint(payload), entry_fingerprint(same))
        self.assertNotEqual(entry_fingerprint(payload), entry_fingerprint(changed))


# -- sync server -----------------------------------------------------------
if str(SERVER_DIR) not in sys.path:
    sys.path.insert(0, str(SERVER_DIR))
try:
    import enghelper_sync as sync_server
except ImportError:  # pragma: no cover
    sync_server = None

INVITE = "TESTCODE12"
INVITE_HASH = hashlib.sha256(INVITE.encode("utf-8")).hexdigest()
ADMIN_INVITE = "ADMINCODE12"
ADMIN_INVITE_HASH = hashlib.sha256(ADMIN_INVITE.encode("utf-8")).hexdigest()


class ServerHarness:
    def __init__(self) -> None:
        self.tmp = temp_dir()
        self.db = Path(self.tmp.name) / "sync.db"
        self.server = sync_server.make_server("127.0.0.1", 0, self.db)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.url = f"http://127.0.0.1:{self.port}"

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.tmp.cleanup()


@unittest.skipIf(sync_server is None, "server module missing")
class ServerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._previous_hash = sync_server.INVITE_HASH
        cls._previous_admin_hash = sync_server.ADMIN_INVITE_HASH
        sync_server.INVITE_HASH = INVITE_HASH
        sync_server.ADMIN_INVITE_HASH = ADMIN_INVITE_HASH

    @classmethod
    def tearDownClass(cls):
        sync_server.INVITE_HASH = cls._previous_hash
        sync_server.ADMIN_INVITE_HASH = cls._previous_admin_hash

    def setUp(self):
        self.harness = ServerHarness()
        self.addCleanup(self.harness.close)
        self.client = SyncClient(self.harness.url)

    def test_checkins_push_and_fetch(self):
        reg = self.client.register("ckalice", "secret1", INVITE)
        client = SyncClient(self.harness.url, reg["token"])
        self.assertEqual(client.checkins(), {})
        merged = client.push_checkins(
            {
                "2026-11-25": {"count": 30, "book": "四级核心", "at": "2026-11-25 20:00:00"},
                "2026-11-26": {"count": 18, "book": "考研", "at": "2026-11-26 09:00:00"},
                "2026-02-31": {"count": 9},
                "not-a-day": {"count": 1},
            }
        )
        self.assertEqual(sorted(merged), ["2026-11-25", "2026-11-26"])
        self.assertEqual(merged["2026-11-25"]["count"], 30)
        # A smaller count never lowers the stored one.
        again = client.push_checkins(
            {"2026-11-25": {"count": 5, "book": "旧", "at": "2026-11-25 21:00:00"}}
        )
        self.assertEqual(again["2026-11-25"]["count"], 30)
        # A larger count wins and keeps the newest timestamp.
        bigger = client.push_checkins(
            {"2026-11-25": {"count": 44, "book": "考研", "at": "2026-11-25 22:00:00"}}
        )
        self.assertEqual(bigger["2026-11-25"]["count"], 44)
        self.assertEqual(bigger["2026-11-25"]["book"], "考研")
        self.assertEqual(bigger["2026-11-25"]["at"], "2026-11-25 22:00:00")
        self.assertEqual(client.checkins()["2026-11-26"]["count"], 18)

    def test_checkins_require_a_token(self):
        anonymous = SyncClient(self.harness.url)
        with self.assertRaises(SyncError):
            anonymous.checkins()

    def test_register_login_and_auth(self):
        data = self.client.register("alice", "secret1", INVITE)
        self.assertTrue(data["token"])
        self.assertEqual(data["username"], "alice")
        self.assertFalse(data["is_admin"])
        with self.assertRaises(SyncError) as ctx:
            SyncClient(self.harness.url).register("alice", "secret1", INVITE)
        self.assertEqual(ctx.exception.status, 409)

        other = SyncClient(self.harness.url)
        data = other.login("ALICE", "secret1")
        self.assertTrue(data["token"])
        self.assertFalse(data["is_admin"])
        self.assertEqual(other.me()["username"], "alice")
        self.assertFalse(other.me()["is_admin"])
        with self.assertRaises(SyncError) as ctx:
            SyncClient(self.harness.url).login("alice", "wrong")
        self.assertEqual(ctx.exception.status, 401)

    def test_admin_invite_creates_administrator(self):
        admin = self.client.register("rooty", "secret1", ADMIN_INVITE)
        self.assertTrue(admin["is_admin"])
        client = SyncClient(self.harness.url, admin["token"])
        self.assertTrue(client.me()["is_admin"])
        login = SyncClient(self.harness.url).login("rooty", "secret1")
        self.assertTrue(login["is_admin"])
        with self.assertRaises(SyncError):
            SyncClient(self.harness.url).register("nope", "secret1", "WRONGCODE1")

    def test_push_pull_and_last_write_wins(self):
        token = self.client.register("bob", "secret1", INVITE)["token"]
        client = SyncClient(self.harness.url, token)
        result = client.push(
            [{"id": "b1", "name": "默认", "deleted": False, "updated_at": "2026-01-01 00:00:00"}],
            [
                {
                    "book_id": "b1",
                    "word": "abandon",
                    "deleted": False,
                    "updated_at": "2026-01-01 00:00:01",
                    "payload": {"word": "abandon", "translation": "放弃"},
                }
            ],
            "device-1",
        )
        self.assertEqual(result["accepted"], {"books": 1, "entries": 1, "profile": 0})

        pulled = client.pull(0)
        self.assertEqual(len(pulled["changes"]), 2)
        self.assertFalse(pulled["has_more"])

        # A stale edit must not overwrite the newer row.
        client.push(
            [],
            [
                {
                    "book_id": "b1",
                    "word": "abandon",
                    "deleted": False,
                    "updated_at": "2025-12-31 00:00:00",
                    "payload": {"word": "abandon", "translation": "旧"},
                }
            ],
            "device-2",
        )
        again = client.pull(pulled["rev"])
        self.assertEqual(again["changes"], [])

        # Tombstones are regular rows.
        client.push(
            [],
            [{"book_id": "b1", "word": "abandon", "deleted": True, "updated_at": "2026-01-02 00:00:00"}],
            "device-1",
        )
        deleted = client.pull(pulled["rev"])
        self.assertEqual(len(deleted["changes"]), 1)
        self.assertTrue(deleted["changes"][0]["deleted"])
        self.assertIsNone(deleted["changes"][0]["payload"])

    def test_avatar_profile_push_and_pull(self):
        token = self.client.register("dave", "secret1", INVITE)["token"]
        client = SyncClient(self.harness.url, token)
        result = client.push([], [], "device-1", {"avatar": "🦊", "updated_at": "2026-01-01 00:00:00"})
        self.assertEqual(result["accepted"]["profile"], 1)
        pulled = client.pull(0)
        self.assertEqual(len(pulled["changes"]), 1)
        profile = pulled["changes"][0]
        self.assertEqual(profile["type"], "profile")
        self.assertEqual(profile["avatar"], "🦊")

        # An older avatar must not overwrite a newer one.
        client.push([], [], "device-2", {"avatar": "🐼", "updated_at": "2025-12-31 00:00:00"})
        self.assertEqual(client.pull(pulled["rev"])["changes"], [])

        me = client.me()
        self.assertEqual(me["avatar"], "🦊")

        # Clearing the avatar is a regular update.
        client.push([], [], "device-1", {"avatar": "", "updated_at": "2026-01-02 00:00:00"})
        cleared = client.pull(pulled["rev"])["changes"]
        self.assertEqual(len(cleared), 1)
        self.assertEqual(cleared[0]["avatar"], "")

    def test_account_delete_removes_credentials(self):
        token = self.client.register("erin", "secret1", INVITE)["token"]
        client = SyncClient(self.harness.url, token)
        self.assertEqual(client.me()["username"], "erin")
        client.delete_account()
        with self.assertRaises(SyncError):
            client.me()
        with self.assertRaises(SyncError):
            SyncClient(self.harness.url).login("erin", "secret1")

    def test_keep_alive_after_logout(self):
        token = self.client.register("frank", "secret1", INVITE)["token"]
        conn = http.client.HTTPConnection("127.0.0.1", self.harness.port, timeout=5)
        try:
            conn.request(
                "POST",
                "/api/v1/logout",
                body="{}",
                headers={"Content-Type": "application/json", "Authorization": "Bearer " + token},
            )
            response = conn.getresponse()
            self.assertEqual(response.status, 200)
            response.read()
            conn.request(
                "POST",
                "/api/v1/login",
                body=json.dumps({"username": "frank", "password": "secret1"}),
                headers={"Content-Type": "application/json"},
            )
            response = conn.getresponse()
            data = json.loads(response.read())
            self.assertEqual(response.status, 200)
            self.assertEqual(data["username"], "frank")
        finally:
            conn.close()

    def test_pagination(self):
        token = self.client.register("carol", "secret1", INVITE)["token"]
        client = SyncClient(self.harness.url, token)
        client.push(
            [{"id": "b1", "name": "词库", "deleted": False, "updated_at": "2026-01-01 00:00:00"}],
            [
                {
                    "book_id": "b1",
                    "word": f"word{index}",
                    "deleted": False,
                    "updated_at": "2026-01-01 00:00:01",
                    "payload": {"word": f"word{index}"},
                }
                for index in range(7)
            ],
            "device",
        )
        seen = []
        cursor = 0
        pages = 0
        while True:
            data = client.pull(cursor, 2)
            seen.extend(data["changes"])
            cursor = data["rev"]
            pages += 1
            if not data["has_more"]:
                break
            self.assertLess(pages, 10)
        self.assertEqual(len(seen), 8)
        self.assertEqual(len({row["rev"] for row in seen}), 8)


if __name__ == "__main__":
    unittest.main()
