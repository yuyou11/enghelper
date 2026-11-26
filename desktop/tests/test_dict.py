"""Cloud dictionary: lookup, search, delta changes and admin CRUD."""

from __future__ import annotations

import hashlib
import json
import sqlite3
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

try:
    from helpers import DB_PATH, ROOT, SERVER_DIR
except ImportError:
    from tests.helpers import DB_PATH, ROOT, SERVER_DIR

if str(SERVER_DIR) not in sys.path:
    sys.path.insert(0, str(SERVER_DIR))

try:
    import enghelper_sync as sync_server
except ImportError:  # pragma: no cover
    sync_server = None

BASE_DB = DB_PATH
TOKEN = "dict-test-token"
INVITE = "TESTCODE12"
ADMIN_INVITE = "ADMINCODE12"
INVITE_HASH = hashlib.sha256(INVITE.encode("utf-8")).hexdigest()
ADMIN_INVITE_HASH = hashlib.sha256(ADMIN_INVITE.encode("utf-8")).hexdigest()


def read_json(response):
    return json.loads(response.read().decode("utf-8") or "{}")


@unittest.skipIf(sync_server is None, "server module missing")
class DictStoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.overlay = Path(self.tmp.name) / "overlay.db"
        self.store = sync_server.DictStore(
            BASE_DB if BASE_DB.exists() else Path(self.tmp.name) / "missing.db",
            self.overlay,
            admin_token=TOKEN,
        )

    def tearDown(self) -> None:
        self.tmp.cleanup()

    # -- admin auth -------------------------------------------------------
    def test_admin_token(self) -> None:
        with self.assertRaises(sync_server.ApiError) as ctx:
            self.store.check_admin("")
        self.assertEqual(ctx.exception.status, 401)
        with self.assertRaises(sync_server.ApiError):
            self.store.check_admin("wrong")
        self.store.check_admin(TOKEN)

    def test_disabled_admin_when_no_token(self) -> None:
        store = sync_server.DictStore(
            Path(self.tmp.name) / "missing.db",
            Path(self.tmp.name) / "overlay2.db",
            admin_token="",
        )
        with self.assertRaises(sync_server.ApiError) as ctx:
            store.check_admin("anything")
        self.assertEqual(ctx.exception.status, 503)

    # -- overlay writes ---------------------------------------------------
    def test_upsert_partial_update_and_delete(self) -> None:
        self.store.upsert(
            [{"word": "CloudWord", "phonetic": "kl", "translation": "云端", "tag": "zk"}]
        )
        found = self.store.lookup("cloudword")
        self.assertTrue(found["found"])
        self.assertEqual(found["entry"]["word"], "CloudWord")
        self.assertEqual(found["entry"]["phonetic"], "kl")

        # Translation-only update keeps the other fields.
        self.store.upsert([{"word": "cloudword", "translation": "云端（改）"}])
        updated = self.store.lookup("cloudword")["entry"]
        self.assertEqual(updated["translation"], "云端（改）")
        self.assertEqual(updated["phonetic"], "kl")
        self.assertEqual(updated["tag"], "zk")

        deleted = self.store.delete(["cloudword"])
        self.assertEqual(deleted["count"], 1)
        gone = self.store.lookup("cloudword")
        self.assertFalse(gone["found"])
        self.assertTrue(gone["deleted"])
        self.assertEqual(self.store.meta()["entries"], 0)

        # Restoring clears the tombstone.
        self.store.upsert([{"word": "cloudword", "translation": "回来啦"}])
        self.assertTrue(self.store.lookup("cloudword")["found"])

    def test_exact_only_lookup_skips_lemma_fallback(self) -> None:
        # "abandonning" is not a head word; the normal lookup reduces it to
        # "abandon", while the exact-only path (used by the mobile OCR flow)
        # must not return a different spelling.
        loose = self.store.lookup("abandonning")
        self.assertTrue(loose["found"])
        self.assertEqual(loose["entry"]["word"], "abandon")

        exact = self.store.lookup("abandonning", allow_lemma=False)
        self.assertFalse(exact["found"])

        batch = self.store.lookup_many(["abandonning", "abandon"], exact=True)
        self.assertNotIn("abandonning", batch["results"])
        self.assertIn("abandon", batch["results"])
        self.assertEqual(batch["results"]["abandon"]["word"], "abandon")

    def test_changes_pagination_and_cursor(self) -> None:
        self.store.upsert([{"word": f"batch{i}", "translation": str(i)} for i in range(5)])
        first = self.store.changes(0, 2)
        self.assertTrue(first["has_more"])
        self.assertEqual(len(first["changes"]), 2)
        second = self.store.changes(first["cursor"], 2)
        self.assertTrue(second["has_more"])
        self.assertGreater(second["cursor"], first["cursor"])
        rest = self.store.changes(second["cursor"], 2)
        self.assertFalse(rest["has_more"])
        self.assertEqual(rest["version"], self.store.meta()["version"])
        revs = [c["rev"] for c in first["changes"] + second["changes"] + rest["changes"]]
        self.assertEqual(revs, sorted(revs))
        self.assertEqual(len(revs), 5)

    def test_invalid_entries_rejected(self) -> None:
        with self.assertRaises(sync_server.ApiError):
            self.store.upsert([])
        with self.assertRaises(sync_server.ApiError):
            self.store.upsert([{"word": ""}])
        with self.assertRaises(sync_server.ApiError):
            self.store.delete([])

    # -- read against the real ECDICT -------------------------------------
    @unittest.skipUnless(BASE_DB.exists(), "data/ecdict.db missing")
    def test_lookup_and_lemma(self) -> None:
        exact = self.store.lookup("abracadabra")
        self.assertTrue(exact["found"])
        self.assertEqual(exact["entry"]["word"], "abracadabra")
        self.assertIn("咒语", exact["entry"]["translation"])

        mixed = self.store.lookup("Abracadabra")
        self.assertTrue(mixed["found"])

        lemma = self.store.lookup("abracadabras")
        self.assertTrue(lemma["found"])
        self.assertEqual(lemma["entry"]["word"], "abracadabra")
        self.assertEqual(lemma["matched"], "abracadabras")

        miss = self.store.lookup("qxzzvbnm")
        self.assertFalse(miss["found"])
        self.assertFalse(miss["deleted"])

    @unittest.skipUnless(BASE_DB.exists(), "data/ecdict.db missing")
    def test_search_modes_and_tombstone(self) -> None:
        prefix = self.store.search("abraca", "prefix")
        self.assertIn("abracadabra", [item["word"] for item in prefix["results"]])
        self.assertNotIn("abracadabras", [item["word"] for item in prefix["results"]])

        contains = self.store.search("cada", "contains")
        self.assertTrue(contains["results"])

        chinese = self.store.search("酿造学", "zh")
        self.assertIn("zymurgy", [item["word"] for item in chinese["results"]])

        self.store.delete(["abracadabra"])
        self.assertEqual(self.store.search("abraca", "prefix")["results"], [])
        self.assertTrue(self.store.lookup("abracadabra")["deleted"])
        self.store.upsert([{"word": "abracadabra", "translation": "恢复"}])
        self.assertTrue(self.store.lookup("abracadabra")["found"])


@unittest.skipIf(sync_server is None, "server module missing")
@unittest.skipUnless(BASE_DB.exists(), "data/ecdict.db missing")
class DictHTTPTests(unittest.TestCase):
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

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        token_file = Path(self.tmp.name) / "token"
        token_file.write_text(TOKEN, encoding="utf-8")
        self.overlay = Path(self.tmp.name) / "overlay.db"
        self.server = sync_server.make_server(
            "127.0.0.1",
            0,
            Path(self.tmp.name) / "sync.db",
            dict_db=BASE_DB,
            dict_overlay=self.overlay,
            dict_admin_token_file=token_file,
        )
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.url = f"http://127.0.0.1:{self.port}"

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.tmp.cleanup()

    def request(self, path, method="GET", body=None, headers=None):
        payload = None
        merged = dict(headers or {})
        if body is not None:
            payload = json.dumps(body).encode("utf-8")
            merged["Content-Type"] = "application/json"
        req = urllib.request.Request(
            self.url + path, data=payload, headers=merged, method=method
        )
        try:
            with urllib.request.urlopen(req, timeout=10) as response:
                return response.status, read_json(response)
        except urllib.error.HTTPError as exc:
            return exc.code, read_json(exc)

    def test_health_and_meta_expose_dict(self) -> None:
        status, health = self.request("/health")
        self.assertEqual(status, 200)
        # The shipped dictionary grows when word books are merged in, so compare
        # against the database itself instead of a frozen number.
        with sqlite3.connect(f"file:{BASE_DB}?mode=ro", uri=True) as conn:
            expected = conn.execute("SELECT count(*) FROM stardict").fetchone()[0]
        self.assertEqual(health["dict"]["base_count"], expected)
        status, meta = self.request("/api/v1/dict/meta")
        self.assertEqual(status, 200)
        self.assertEqual(meta["base_available"], True)

    def test_public_lookup_and_search(self) -> None:
        status, data = self.request("/api/v1/dict/lookup?word=aberrational")
        self.assertEqual(status, 200)
        self.assertTrue(data["found"])
        status, data = self.request("/api/v1/dict/lookup?word=qxzzvbnm")
        self.assertEqual(status, 200)
        self.assertFalse(data["found"])
        status, data = self.request("/api/v1/dict/search?q=cada&mode=contains&limit=5")
        self.assertEqual(status, 200)
        self.assertTrue(data["results"])

        # exact=1 must not fall back to a lemma.
        status, data = self.request("/api/v1/dict/lookup?word=abracadabras")
        self.assertEqual(status, 200)
        self.assertTrue(data["found"])
        self.assertEqual(data["entry"]["word"], "abracadabra")
        status, data = self.request("/api/v1/dict/lookup?word=abracadabras&exact=1")
        self.assertEqual(status, 200)
        self.assertFalse(data["found"])
        status, data = self.request(
            "/api/v1/dict/lookup",
            "POST",
            {"words": ["abracadabras", "abracadabra"], "exact": True},
        )
        self.assertEqual(status, 200)
        self.assertNotIn("abracadabras", data["results"])
        self.assertIn("abracadabra", data["results"])

    def test_admin_routes_require_token(self) -> None:
        status, data = self.request(
            "/api/v1/dict/entries", "POST", {"entries": [{"word": "x", "translation": "y"}]}
        )
        self.assertEqual(status, 401)
        self.assertEqual(data["code"], "admin_unauthorized")
        status, data = self.request(
            "/api/v1/dict/entries",
            "POST",
            {"entries": [{"word": "x", "translation": "y"}]},
            {"X-Enghelper-Admin": TOKEN},
        )
        self.assertEqual(status, 200)
        self.assertEqual(data["version"], 1)

    def register(self, username: str, invite: str) -> dict:
        status, data = self.request(
            "/api/v1/register",
            "POST",
            {"username": username, "password": "secret1", "invite": invite},
        )
        self.assertEqual(status, 200)
        return data

    def test_administrator_account_can_write_and_read_full_entry(self) -> None:
        admin = self.register("boss", ADMIN_INVITE)
        normal = self.register("joe", INVITE)
        self.assertTrue(admin["is_admin"])
        self.assertFalse(normal["is_admin"])
        admin_auth = {"Authorization": "Bearer " + admin["token"]}
        normal_auth = {"Authorization": "Bearer " + normal["token"]}

        entry = {
            "word": "admintest",
            "phonetic": "ˈædmɪn",
            "translation": "管理员测试",
            "definition": "an entry written by an administrator",
            "pos": "n.",
            "tag": "cet6",
            "exchange": "s:admintests",
            "collins": 3,
            "oxford": 1,
            "bnc": 12345,
            "frq": 23456,
        }
        status, data = self.request(
            "/api/v1/dict/entries",
            "POST",
            {"entries": [entry], "replace": True},
            admin_auth,
        )
        self.assertEqual(status, 200)
        status, data = self.request("/api/v1/dict/admin/entry?word=admintest", headers=admin_auth)
        self.assertEqual(status, 200)
        self.assertTrue(data["found"])
        self.assertEqual(data["source"], "overlay")
        self.assertEqual(data["entry"]["definition"], entry["definition"])
        self.assertEqual(data["entry"]["collins"], 3)

        # Normal accounts cannot use the administrator APIs.
        status, data = self.request(
            "/api/v1/dict/entries",
            "POST",
            {"entries": [{"word": "nope", "translation": "no"}]},
            normal_auth,
        )
        self.assertEqual(status, 403)
        self.assertEqual(data["code"], "admin_required")
        status, data = self.request("/api/v1/dict/admin/entry?word=admintest", headers=normal_auth)
        self.assertEqual(status, 403)

        # replace=True clears fields explicitly left empty.
        cleared = dict(entry)
        cleared["translation"] = ""
        status, _ = self.request(
            "/api/v1/dict/entries",
            "POST",
            {"entries": [cleared], "replace": True},
            admin_auth,
        )
        self.assertEqual(status, 200)
        status, data = self.request("/api/v1/dict/admin/entry?word=admintest", headers=admin_auth)
        self.assertEqual(status, 200)
        self.assertEqual(data["entry"]["translation"], "")
        self.assertEqual(data["entry"]["phonetic"], entry["phonetic"])

    def test_batch_and_changes(self) -> None:
        status, data = self.request(
            "/api/v1/dict/lookup", "POST", {"words": ["abracadabra", "qxzzvbnm"]}
        )
        self.assertEqual(status, 200)
        self.assertIn("abracadabra", data["results"])
        self.assertIn("qxzzvbnm", data["missing"])
        self.request(
            "/api/v1/dict/entries",
            "POST",
            {"entries": [{"word": "delta", "translation": "增量"}]},
            {"X-Enghelper-Admin": TOKEN},
        )
        status, changes = self.request("/api/v1/dict/changes?since=0&limit=10")
        self.assertEqual(status, 200)
        self.assertEqual(changes["changes"][-1]["entry"]["word"], "delta")
        self.assertEqual(changes["cursor"], changes["version"])


if __name__ == "__main__":
    unittest.main()
