"""Invite-code management: administrator-generated 普通/管理员 passphrases."""

from __future__ import annotations

import hashlib
import json
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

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

INVITE = "TESTCODE12"
ADMIN_INVITE = "ADMINCODE12"
INVITE_HASH = hashlib.sha256(INVITE.encode("utf-8")).hexdigest()
ADMIN_INVITE_HASH = hashlib.sha256(ADMIN_INVITE.encode("utf-8")).hexdigest()


def read_json(response):
    return json.loads(response.read().decode("utf-8") or "{}")


@unittest.skipIf(sync_server is None, "server module missing")
class InviteHTTPTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._previous_invite = sync_server.INVITE_HASH
        cls._previous_admin = sync_server.ADMIN_INVITE_HASH
        sync_server.INVITE_HASH = INVITE_HASH
        sync_server.ADMIN_INVITE_HASH = ADMIN_INVITE_HASH

    @classmethod
    def tearDownClass(cls):
        sync_server.INVITE_HASH = cls._previous_invite
        sync_server.ADMIN_INVITE_HASH = cls._previous_admin

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.server = sync_server.make_server(
            "127.0.0.1", 0, Path(self.tmp.name) / "sync.db"
        )
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.url = f"http://127.0.0.1:{self.port}"
        self.admin = self.register("boss", ADMIN_INVITE)
        self.user = self.register("alice", INVITE)

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.tmp.cleanup()

    # -- helpers ----------------------------------------------------------
    def request(self, path, method="GET", body=None, token="", headers=None):
        payload = None
        merged = dict(headers or {})
        if token:
            merged["Authorization"] = "Bearer " + token
        if body is not None:
            payload = json.dumps(body).encode("utf-8")
            merged["Content-Type"] = "application/json"
        request = urllib.request.Request(
            self.url + path, data=payload, headers=merged, method=method
        )
        try:
            with urllib.request.urlopen(request, timeout=10) as response:
                return response.status, read_json(response)
        except urllib.error.HTTPError as exc:
            return exc.code, read_json(exc)

    def register(self, username, invite):
        status, data = self.request(
            "/api/v1/register",
            method="POST",
            body={"username": username, "password": "secret1", "invite": invite},
        )
        self.assertEqual(status, 200, data)
        return data

    def invites(self):
        status, data = self.request(
            "/api/v1/admin/invites", token=self.admin["token"]
        )
        self.assertEqual(status, 200, data)
        return {item["kind"]: item for item in data["invites"]}

    # -- access control ---------------------------------------------------
    def test_requires_an_administrator(self):
        status, data = self.request("/api/v1/admin/invites")
        self.assertEqual(status, 401)
        self.assertEqual(data["code"], "unauthorized")
        status, data = self.request("/api/v1/admin/invites", token=self.user["token"])
        self.assertEqual(status, 403)
        self.assertEqual(data["code"], "admin_required")
        status, data = self.request(
            "/api/v1/admin/invites",
            method="POST",
            body={"kind": "user"},
            token=self.user["token"],
        )
        self.assertEqual(status, 403)

    def test_lists_both_kinds_with_defaults(self):
        invites = self.invites()
        self.assertEqual(set(invites), {"user", "admin"})
        self.assertTrue(invites["user"]["active"])
        self.assertTrue(invites["admin"]["active"])
        self.assertEqual(invites["user"]["source"], "内置")
        self.assertEqual(invites["admin"]["source"], "内置")

    # -- rotation ---------------------------------------------------------
    def test_rotates_the_user_invite(self):
        status, data = self.request(
            "/api/v1/admin/invites",
            method="POST",
            body={"kind": "user", "code": "new-code-123"},
            token=self.admin["token"],
        )
        self.assertEqual(status, 200, data)
        self.assertEqual(data["code"], "NEWCODE123")
        self.assertEqual(data["kind"], "user")
        self.assertEqual(data["updated_by"], "boss")
        self.assertEqual(
            {item["kind"]: item for item in data["invites"]}["user"]["source"],
            "自定义",
        )

        # The new code works, the built-in one no longer does.
        self.register("bob", "NEWCODE123")
        status, data = self.request(
            "/api/v1/register",
            method="POST",
            body={"username": "carol", "password": "secret1", "invite": INVITE},
        )
        self.assertEqual(status, 403)
        self.assertEqual(data["code"], "bad_invite")

    def test_generates_an_admin_invite(self):
        status, data = self.request(
            "/api/v1/admin/invites",
            method="POST",
            body={"kind": "admin"},
            token=self.admin["token"],
        )
        self.assertEqual(status, 200, data)
        code = data["code"]
        self.assertEqual(len(code), 12)
        self.assertTrue(code.isalnum())
        self.assertEqual(data["updated_by"], "boss")

        promoted = self.register("root2", code)
        self.assertTrue(promoted["is_admin"])

        status, data = self.request(
            "/api/v1/register",
            method="POST",
            body={"username": "root3", "password": "secret1", "invite": ADMIN_INVITE},
        )
        self.assertEqual(status, 403)

    def test_validation(self):
        for body, code in (
            ({"kind": "owner"}, "bad_kind"),
            ({"kind": "user", "code": "abc"}, "bad_invite_code"),
            ({"kind": "user", "code": "has space!"}, "bad_invite_code"),
        ):
            status, data = self.request(
                "/api/v1/admin/invites",
                method="POST",
                body=body,
                token=self.admin["token"],
            )
            self.assertEqual(status, 400, data)
            self.assertEqual(data["code"], code)

    def test_invites_are_case_and_separator_insensitive(self):
        # Normalising "adm-in-code-12" yields the built-in admin invite ADMINCODE12.
        status, data = self.request(
            "/api/v1/register",
            method="POST",
            body={
                "username": "sam",
                "password": "secret1",
                "invite": "adm-in-code-12",
            },
        )
        self.assertEqual(status, 200, data)
        self.assertTrue(data["is_admin"])
