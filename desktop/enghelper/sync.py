"""Sync client, on-disk sync state and delta helpers.

The wire protocol is intentionally small:

* ``POST /api/v1/sync/push`` accepts only changed rows (plus tombstones).
* ``GET  /api/v1/sync/pull?since=<rev>`` returns changed rows in pages.
* The server resolves conflicts last-write-wins per row using ``updated_at``.

Wordbooks and the account avatar are synchronised.  API keys, OCR secrets
and local settings never leave the device.
"""

from __future__ import annotations

import gzip
import hashlib
import json
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable
from urllib.parse import urlparse

import requests

from .config import atomic_write_json
from .wordbook import Wordbook

SYNC_VERSION = 1
PULL_LIMIT = 300


def now_iso() -> str:
    return datetime.now().replace(microsecond=0).isoformat(sep=" ")


class SyncError(RuntimeError):
    """Network or protocol failure with optional HTTP status/code."""

    def __init__(self, message: str, *, status: int | None = None, code: str = "") -> None:
        super().__init__(message)
        self.status = status
        self.code = code


def normalize_server_url(url: str) -> str:
    text = str(url or "").strip().rstrip("/")
    if not text:
        raise SyncError("请填写同步服务器地址")
    if "://" not in text:
        text = "https://" + text
    parsed = urlparse(text)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise SyncError("同步服务器地址格式不正确，例如 https://sync.example.com")
    return text


@dataclass
class SyncState:
    server_url: str = ""
    username: str = ""
    token: str = ""
    enabled: bool = False
    device_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    cursor: int = 0
    last_sync: str = ""
    snapshot: dict[str, Any] = field(default_factory=dict)
    remote_avatar: str = ""
    remote_avatar_updated_at: str = ""

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "SyncState":
        state = cls()
        state.server_url = str(data.get("server_url") or "")
        state.username = str(data.get("username") or "")
        state.token = str(data.get("token") or "")
        state.enabled = bool(data.get("enabled"))
        state.device_id = str(data.get("device_id") or uuid.uuid4().hex)
        try:
            state.cursor = max(0, int(data.get("cursor") or 0))
        except (TypeError, ValueError):
            state.cursor = 0
        state.last_sync = str(data.get("last_sync") or "")
        snapshot = data.get("snapshot")
        state.snapshot = snapshot if isinstance(snapshot, dict) else {}
        state.remote_avatar = str(data.get("remote_avatar") or "")
        state.remote_avatar_updated_at = str(data.get("remote_avatar_updated_at") or "")
        return state

    def to_dict(self) -> dict[str, Any]:
        return {
            "version": SYNC_VERSION,
            "server_url": self.server_url,
            "username": self.username,
            "token": self.token,
            "enabled": self.enabled,
            "device_id": self.device_id,
            "cursor": self.cursor,
            "last_sync": self.last_sync,
            "snapshot": self.snapshot,
            "remote_avatar": self.remote_avatar,
            "remote_avatar_updated_at": self.remote_avatar_updated_at,
        }


class SyncStore:
    """Reads/writes ``sync.json`` (mode 0600, next to config.json)."""

    def __init__(self, path: Path | str) -> None:
        self.path = Path(path)
        self.state = SyncState()
        self.load_error = ""
        self._load()

    def _load(self) -> None:
        if not self.path.exists():
            return
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            self.load_error = f"无法读取同步状态 {self.path.name}: {exc}"
            return
        if isinstance(raw, dict):
            self.state = SyncState.from_dict(raw)

    def save(self) -> None:
        atomic_write_json(self.path, self.state.to_dict(), mode=0o600)

    def reset_for(self, server_url: str, username: str) -> None:
        """A different server/account must start with a clean cursor."""
        if server_url != self.state.server_url or username != self.state.username:
            self.state.cursor = 0
            self.state.snapshot = {}
            self.state.last_sync = ""
            self.state.remote_avatar = ""
            self.state.remote_avatar_updated_at = ""

    def clear_credentials(self) -> None:
        self.state.token = ""
        self.state.enabled = False
        self.state.cursor = 0
        self.state.snapshot = {}
        self.state.last_sync = ""
        self.state.remote_avatar = ""
        self.state.remote_avatar_updated_at = ""
        self.state.server_url = ""
        self.state.username = ""


class SyncClient:
    """Thin HTTP client for the EngHelper sync server."""

    def __init__(
        self,
        server_url: str,
        token: str = "",
        *,
        timeout: float = 45.0,
        session: requests.Session | None = None,
        verify: bool | str = True,
    ) -> None:
        self.base_url = normalize_server_url(server_url)
        self.token = token
        self.timeout = timeout
        self.session = session or requests.Session()
        self.verify = verify

    # -- plumbing ---------------------------------------------------------
    def _headers(self, *, auth: bool) -> dict[str, str]:
        headers = {
            "Accept": "application/json",
            "User-Agent": "EngHelper-Desktop/1.0",
        }
        if auth:
            if not self.token:
                raise SyncError("尚未连接同步账号")
            headers["Authorization"] = f"Bearer {self.token}"
        return headers

    def _decode(self, response: Any) -> dict[str, Any]:
        if response.status_code >= 400:
            message = f"HTTP {response.status_code}"
            code = ""
            try:
                data = response.json()
            except ValueError:
                data = None
            if isinstance(data, dict):
                message = str(data.get("error") or message)
                code = str(data.get("code") or "")
            raise SyncError(message, status=response.status_code, code=code)
        if not getattr(response, "content", b"x"):
            return {}
        try:
            data = response.json()
        except ValueError as exc:
            raise SyncError("服务器返回了非 JSON 内容") from exc
        if not isinstance(data, dict):
            raise SyncError("服务器返回格式不正确")
        return data

    def _post(self, path: str, payload: dict[str, Any], *, auth: bool) -> dict[str, Any]:
        headers = self._headers(auth=auth)
        raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        if len(raw) > 1024:
            raw = gzip.compress(raw, compresslevel=6)
            headers["Content-Encoding"] = "gzip"
        headers["Content-Type"] = "application/json"
        try:
            response = self.session.post(
                self.base_url + path,
                headers=headers,
                data=raw,
                timeout=(10, self.timeout),
                verify=self.verify,
            )
        except requests.RequestException as exc:
            raise SyncError(f"网络请求失败：{exc}") from exc
        return self._decode(response)

    def _get(
        self, path: str, params: dict[str, Any], *, auth: bool = True
    ) -> dict[str, Any]:
        headers = self._headers(auth=auth)
        try:
            response = self.session.get(
                self.base_url + path,
                headers=headers,
                params=params,
                timeout=(10, self.timeout),
                verify=self.verify,
            )
        except requests.RequestException as exc:
            raise SyncError(f"网络请求失败：{exc}") from exc
        return self._decode(response)

    # -- account ----------------------------------------------------------
    def register(self, username: str, password: str, invite: str) -> dict[str, Any]:
        data = self._post(
            "/api/v1/register",
            {"username": username, "password": password, "invite": invite},
            auth=False,
        )
        self.token = str(data.get("token") or "")
        return data

    def login(self, username: str, password: str) -> dict[str, Any]:
        data = self._post("/api/v1/login", {"username": username, "password": password}, auth=False)
        self.token = str(data.get("token") or "")
        return data

    def logout(self) -> None:
        try:
            self._post("/api/v1/logout", {}, auth=True)
        except SyncError:
            pass
        self.token = ""

    def me(self) -> dict[str, Any]:
        return self._get("/api/v1/me", {})

    def checkins(self) -> dict[str, Any]:
        """Read the account's check-in calendar: ``{"YYYY-MM-DD": {...}}``."""
        data = self._get("/api/v1/checkins", {})
        days = data.get("days")
        return days if isinstance(days, dict) else {}

    def push_checkins(self, days: dict[str, Any]) -> dict[str, Any]:
        """Upload check-in records (used by the phone; kept for tests here)."""
        data = self._post("/api/v1/checkins", {"days": days}, auth=True)
        result = data.get("days")
        return result if isinstance(result, dict) else {}

    # -- cloud dictionary (administrator) --------------------------------
    def dict_search(
        self, query: str, mode: str = "prefix", limit: int = 80
    ) -> dict[str, Any]:
        """Public cloud-dictionary search, including administrator changes."""
        return self._get(
            "/api/v1/dict/search",
            {"q": query, "mode": mode, "limit": int(limit)},
            auth=False,
        )

    def dict_admin_entry(self, word: str) -> dict[str, Any]:
        return self._get("/api/v1/dict/admin/entry", {"word": word})

    def dict_save(
        self, entries: list[dict[str, Any]], *, replace: bool = True
    ) -> dict[str, Any]:
        return self._post(
            "/api/v1/dict/entries",
            {"entries": entries, "replace": bool(replace)},
            auth=True,
        )

    def invites(self) -> dict[str, Any]:
        """Current registration passphrases (metadata only, never the code)."""
        return self._get("/api/v1/admin/invites", {})

    def rotate_invite(self, kind: str, code: str = "") -> dict[str, Any]:
        """Generate (empty code) or set a new passphrase; returns it once."""
        payload: dict[str, Any] = {"kind": kind}
        if str(code or "").strip():
            payload["code"] = str(code).strip()
        return self._post("/api/v1/admin/invites", payload, auth=True)

    def delete_account(self) -> None:
        self._post("/api/v1/account/delete", {}, auth=True)

    # -- sync -------------------------------------------------------------
    def push(
        self,
        books: list[dict[str, Any]],
        entries: list[dict[str, Any]],
        device_id: str,
        profile: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        payload = {"device_id": device_id, "books": books, "entries": entries}
        if profile is not None:
            payload["profile"] = profile
        return self._post("/api/v1/sync/push", payload, auth=True)

    def pull(self, since: int, limit: int = PULL_LIMIT) -> dict[str, Any]:
        data = self._get("/api/v1/sync/pull", {"since": max(0, int(since)), "limit": int(limit)})
        changes = data.get("changes")
        if not isinstance(changes, list):
            raise SyncError("服务器返回的 changes 不是数组")
        return data


# -- delta helpers ---------------------------------------------------------
PAYLOAD_FIELDS = (
    "word",
    "phonetic",
    "translation",
    "definition",
    "tag",
    "source",
    "note",
    "added_at",
    "updated_at",
    "mastered",
)


def entry_payload(entry: Any) -> dict[str, Any]:
    return {name: getattr(entry, name, "") for name in PAYLOAD_FIELDS}


def entry_fingerprint(payload: dict[str, Any]) -> str:
    """Hash the fields that matter; timestamps alone do not trigger uploads."""
    stable = {key: value for key, value in payload.items() if key != "updated_at"}
    raw = json.dumps(stable, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()


def avatar_fingerprint(avatar: str) -> str:
    return hashlib.sha1(str(avatar or "").encode("utf-8")).hexdigest()


def collect_profile_change(account: Any, snapshot: dict[str, Any]) -> tuple[dict[str, Any] | None, dict[str, Any] | None, int]:
    """Diff the local account avatar against the last synced profile.

    Returns ``(profile_row, snapshot_entry, changed)``.  When there is no
    local account the previous snapshot entry is preserved and nothing is
    uploaded.
    """
    previous = snapshot.get("profile") if isinstance(snapshot, dict) else None
    previous = previous if isinstance(previous, dict) else None
    if account is None:
        return None, previous, 0
    avatar = str(getattr(account, "avatar", "") or "")
    updated_at = str(
        getattr(account, "avatar_updated_at", "") or getattr(account, "updated_at", "") or now_iso()
    )
    current = {"fingerprint": avatar_fingerprint(avatar), "updated_at": updated_at}
    if previous is not None and previous.get("fingerprint") == current["fingerprint"]:
        return None, current, 0
    if previous is None and not avatar:
        return None, current, 0
    return {"avatar": avatar, "updated_at": updated_at}, current, 1


def book_snapshot(book: Wordbook) -> dict[str, Any]:
    return {
        "name": book.name,
        "entries": {entry.key: entry_fingerprint(entry_payload(entry)) for entry in book.entries},
    }


def collect_changes(
    books: Iterable[Wordbook],
    snapshot: dict[str, Any],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, Any], int]:
    """Diff current books against the last synced snapshot.

    Returns ``(book_rows, entry_rows, new_snapshot, changed_count)``.
    """
    previous = snapshot.get("books") if isinstance(snapshot, dict) else None
    previous = previous if isinstance(previous, dict) else {}
    current = {book.id: book for book in books}
    book_rows: list[dict[str, Any]] = []
    entry_rows: list[dict[str, Any]] = []
    new_snapshot: dict[str, Any] = {"books": {}}
    stamp = now_iso()

    for book_id, book in current.items():
        prev = previous.get(book_id) if isinstance(previous.get(book_id), dict) else {}
        prev_entries = prev.get("entries") if isinstance(prev.get("entries"), dict) else {}
        if not prev or prev.get("name") != book.name:
            book_rows.append(
                {
                    "id": book.id,
                    "name": book.name,
                    "deleted": False,
                    "updated_at": stamp,
                }
            )
        entries: dict[str, str] = {}
        for entry in book.entries:
            payload = entry_payload(entry)
            fingerprint = entry_fingerprint(payload)
            entries[entry.key] = fingerprint
            if prev_entries.get(entry.key) == fingerprint:
                continue
            entry_rows.append(
                {
                    "book_id": book.id,
                    "word": entry.word,
                    "deleted": False,
                    "updated_at": entry.updated_at or stamp,
                    "payload": payload,
                }
            )
        for key in sorted(set(prev_entries) - set(entries)):
            entry_rows.append(
                {
                    "book_id": book_id,
                    "word": key,
                    "deleted": True,
                    "updated_at": stamp,
                    "payload": None,
                }
            )
        new_snapshot["books"][book_id] = {"name": book.name, "entries": entries}

    for book_id, prev in previous.items():
        if book_id in current or not isinstance(prev, dict):
            continue
        book_rows.append(
            {
                "id": book_id,
                "name": str(prev.get("name") or ""),
                "deleted": True,
                "updated_at": stamp,
            }
        )

    return book_rows, entry_rows, new_snapshot, len(book_rows) + len(entry_rows)
