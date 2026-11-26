"""Local account store tests (invite code, password hashing, avatar)."""

from __future__ import annotations

import hashlib
import json
import os
import stat
import unittest
from pathlib import Path

try:
    from helpers import ROOT, temp_dir  # noqa: F401 - keeps sys.path consistent
except ImportError:
    from tests.helpers import ROOT, temp_dir  # noqa: F401

from enghelper.account import (
    MAX_AVATAR_CHARS,
    AccountError,
    AccountStore,
    derive_password,
    invite_matches,
    normalize_invite,
)

INVITE = "TESTCODE12"
INVITE_HASH = hashlib.sha256(INVITE.encode("utf-8")).hexdigest()


class AccountStoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = temp_dir()
        self.path = Path(self.tmp.name) / "data" / "account.json"
        self.store = AccountStore(self.path, invite_hash=INVITE_HASH)

    def tearDown(self):
        self.tmp.cleanup()

    def test_register_accepts_chinese_username(self):
        account = self.store.register("张三", "secret1", INVITE)
        self.assertEqual(account.username, "张三")
        self.assertTrue(self.store.is_logged_in())

    def test_register_persists_hashed_password_and_session(self):
        account = self.store.register("alice", "secret1", INVITE)
        self.assertEqual(account.username, "alice")
        self.assertTrue(self.store.is_logged_in())
        self.assertEqual(account.password_algo, "pbkdf2")
        self.assertNotIn("secret1", account.password_hash)
        self.assertEqual(len(account.password_salt), 32)
        if os.name == "posix":  # 0600 is a POSIX concept; Windows only has the read-only bit
            self.assertEqual(stat.S_IMODE(os.stat(self.path).st_mode), 0o600)

        reloaded = AccountStore(self.path, invite_hash=INVITE_HASH)
        self.assertTrue(reloaded.is_logged_in())
        self.assertEqual(reloaded.account.username, "alice")

    def test_invite_is_normalised(self):
        self.assertEqual(normalize_invite(" test-code 12 "), "TESTCODE12")
        self.assertTrue(invite_matches("test-code 12", INVITE_HASH))
        self.assertFalse(invite_matches("WRONGCODE1", INVITE_HASH))

    def test_register_rejects_bad_input(self):
        with self.assertRaises(AccountError):
            self.store.register("a", "secret1", INVITE)
        with self.assertRaises(AccountError):
            self.store.register("alice", "123", INVITE)
        with self.assertRaises(AccountError):
            self.store.register("alice", "secret1", "   ")
        self.assertIsNone(self.store.account)
        with self.assertRaises(AccountError):
            self.store.register("alice", "secret1", "")
        self.store.register("alice", "secret1", INVITE)
        with self.assertRaises(AccountError):
            self.store.register("bob", "secret1", INVITE)

    def test_login_logout_cycle(self):
        self.store.register("alice", "secret1", INVITE)
        self.store.logout()
        self.assertFalse(self.store.is_logged_in())
        self.assertEqual(self.store.status_text(), "alice · 未登录")
        with self.assertRaises(AccountError):
            self.store.login("alice", "wrong")
        with self.assertRaises(AccountError):
            self.store.login("bob", "secret1")
        self.store.login("ALICE", "secret1")
        self.assertTrue(self.store.is_logged_in())
        self.assertTrue(self.store.account.last_login_at)

    def test_avatar_emoji_and_image_data_url(self):
        self.store.register("alice", "secret1", INVITE)
        self.store.set_avatar("🦊")
        self.assertEqual(AccountStore(self.path, invite_hash=INVITE_HASH).account.avatar, "🦊")
        data_url = "data:image/jpeg;base64,AAAA"
        self.store.set_avatar(data_url)
        self.assertEqual(self.store.account.avatar, data_url)
        self.store.set_avatar("")
        self.assertEqual(self.store.account.avatar, "")
        with self.assertRaises(AccountError):
            self.store.set_avatar("x" * (MAX_AVATAR_CHARS + 1))

    def test_delete_removes_everything(self):
        self.store.register("alice", "secret1", INVITE)
        self.store.set_avatar("🐼")
        self.store.delete()
        self.assertIsNone(self.store.account)
        self.assertFalse(self.store.is_logged_in())
        data = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(data, {"account": None, "session": None})

    def test_avatar_requires_account(self):
        with self.assertRaises(AccountError):
            self.store.set_avatar("🦊")

    def test_adopt_cloud_profile(self):
        account = self.store.adopt_cloud(
            {
                "username": "alice",
                "avatar": "🦊",
                "avatar_updated_at": "2026-11-17 20:00:00",
                "created_at": "2026-11-17 19:00:00",
            }
        )
        self.assertEqual(account.username, "alice")
        self.assertEqual(account.avatar, "🦊")
        self.assertEqual(account.avatar_updated_at, "2026-11-17 20:00:00")
        self.assertEqual(account.password_hash, "")
        self.assertFalse(account.is_admin)
        self.assertTrue(self.store.is_logged_in())
        reloaded = AccountStore(self.path, invite_hash=INVITE_HASH)
        self.assertEqual(reloaded.account.avatar, "🦊")

    def test_admin_flag_round_trip(self):
        account = self.store.adopt_cloud(
            {"username": "shark", "avatar": "🦊", "is_admin": True}
        )
        self.assertTrue(account.is_admin)
        reloaded = AccountStore(self.path, invite_hash=INVITE_HASH)
        self.assertTrue(reloaded.account.is_admin)
        self.assertTrue(self.store.set_admin(False))
        self.assertFalse(self.store.set_admin(False))
        self.assertFalse(AccountStore(self.path, invite_hash=INVITE_HASH).account.is_admin)

    def test_fallback_hash_is_deterministic(self):
        first = derive_password("secret1", "salt", "sha256")
        second = derive_password("secret1", "salt", "sha256")
        self.assertEqual(first, second)
        self.assertNotEqual(first, derive_password("secret2", "salt", "sha256"))


if __name__ == "__main__":
    unittest.main()
