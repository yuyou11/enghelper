#!/usr/bin/env python3
"""EngHelper sync server — one file, standard library only.

Design goals
------------
* Run on a tiny VPS: SQLite + ThreadingHTTPServer, no framework, no Redis.
* Low bandwidth: the client sends only changed entries, request/response bodies
  are gzipped when useful, and pulls are paginated.
* Same account on every device: username/password (PBKDF2-SHA256) + bearer
  tokens.  Registration still requires the author's invite code, exactly like
  the Android app.
* Last-write-wins per entry by the client's ``updated_at`` timestamp, with
  tombstones so deletions propagate.

Deploy behind nginx/Caddy with TLS; see server/README.md.  This process itself
speaks plain HTTP and should usually bind to 127.0.0.1.
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import hmac
import json
import math
import os
import re
import secrets
import sqlite3
import ssl
import sys
import threading
import time
from collections import defaultdict, deque
from contextlib import closing
from datetime import datetime
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

INVITE_HASH = os.environ.get(
    "ENGHELPER_INVITE_HASH",
    "d3ac4022e4cb04497b4ee83549154f3de8339e7e0b31b9f8fa4f68bca9b98d3e",
)
#: Separate invite code that creates administrator accounts.  Empty disables
#: administrator self-registration; existing administrators keep working.
ADMIN_INVITE_HASH = os.environ.get("ENGHELPER_ADMIN_INVITE_HASH", "").strip().lower()
#: Invite kinds an administrator can generate / rotate from the app.
INVITE_KINDS = {"user": "普通用户", "admin": "管理员"}
INVITE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
INVITE_RANDOM_LENGTH = 12
USERNAME_RE = re.compile(r"^[A-Za-z0-9_\u4e00-\u9fff]{2,20}$")
PBKDF2_ITERATIONS = 120_000
MAX_BODY_BYTES = 8 * 1024 * 1024
DEFAULT_PULL_LIMIT = 300
MAX_PULL_LIMIT = 1000
MAX_ENTRIES_PER_PUSH = 20_000
MAX_BOOKS_PER_PUSH = 500
MAX_AVATAR_CHARS = 600_000
TOKEN_BYTES = 32
MAX_CHECKIN_DAYS = 1200
CHECKIN_DAY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
MAX_CHECKIN_COUNT = 100_000

# -- cloud dictionary ------------------------------------------------------
DICT_MAX_WORD = 120
DICT_MAX_QUERY = 80
DICT_MAX_BATCH = 100
DICT_MAX_CHANGES = 500
DICT_MAX_WRITE_BATCH = 5000
DICT_MAX_DELETE_BATCH = 500
DICT_EDGE_CHARS = ' .,;:!?"“”'
DICT_SUFFIX_RULES = (
    ("ies", "y"), ("ied", "y"), ("ier", "y"), ("iest", "y"),
    ("ing", ""), ("ing", "e"), ("ed", ""), ("ed", "e"),
    ("es", ""), ("s", ""), ("ly", ""), ("ily", "y"),
    ("er", ""), ("er", "e"), ("est", ""), ("est", "e"),
    ("ably", "able"), ("ibly", "ible"), ("ally", "al"),
)
DICT_BASE_COLUMNS = (
    "word, phonetic, translation, tag, exchange, frq, bnc"
)
DICT_ADMIN_COLUMNS = (
    "word, phonetic, translation, definition, pos, tag, exchange, "
    "collins, oxford, bnc, frq"
)

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE COLLATE NOCASE,
    password_hash TEXT NOT NULL,
    password_salt TEXT NOT NULL,
    created_at TEXT NOT NULL,
    is_admin INTEGER NOT NULL DEFAULT 0,
    rev INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS tokens (
    token_hash TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at TEXT NOT NULL,
    last_used TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS books (
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    book_id TEXT NOT NULL,
    name TEXT NOT NULL DEFAULT '',
    deleted INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL,
    rev INTEGER NOT NULL,
    PRIMARY KEY (user_id, book_id)
);
CREATE TABLE IF NOT EXISTS entries (
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    book_id TEXT NOT NULL,
    word_key TEXT NOT NULL,
    payload TEXT,
    deleted INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL,
    rev INTEGER NOT NULL,
    PRIMARY KEY (user_id, book_id, word_key)
);
CREATE TABLE IF NOT EXISTS profiles (
    user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    avatar TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL,
    rev INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_books_rev ON books(user_id, rev);
CREATE INDEX IF NOT EXISTS idx_entries_rev ON entries(user_id, rev);
CREATE TABLE IF NOT EXISTS checkins (
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    day TEXT NOT NULL,
    word_count INTEGER NOT NULL DEFAULT 0,
    book TEXT NOT NULL DEFAULT '',
    at TEXT NOT NULL DEFAULT '',
    perfect INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (user_id, day)
);
CREATE INDEX IF NOT EXISTS idx_profiles_rev ON profiles(user_id, rev);
CREATE TABLE IF NOT EXISTS invites (
    kind TEXT PRIMARY KEY,
    code_hash TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    updated_by TEXT NOT NULL DEFAULT ''
);
"""

DICT_SCHEMA = """
CREATE TABLE IF NOT EXISTS dict_meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS dict_entries (
    word TEXT PRIMARY KEY COLLATE NOCASE,
    word_display TEXT NOT NULL,
    phonetic TEXT NOT NULL DEFAULT '',
    translation TEXT NOT NULL DEFAULT '',
    tag TEXT NOT NULL DEFAULT '',
    exchange TEXT NOT NULL DEFAULT '',
    definition TEXT NOT NULL DEFAULT '',
    pos TEXT NOT NULL DEFAULT '',
    collins INTEGER NOT NULL DEFAULT 0,
    oxford INTEGER NOT NULL DEFAULT 0,
    bnc INTEGER NOT NULL DEFAULT 0,
    frq INTEGER NOT NULL DEFAULT 0,
    deleted INTEGER NOT NULL DEFAULT 0,
    rev INTEGER NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_dict_entries_rev ON dict_entries(rev);
"""


def now_iso() -> str:
    return datetime.now().replace(microsecond=0).isoformat(sep=" ")


def sha256_hex(text: str) -> str:
    return hashlib.sha256(str(text).encode("utf-8")).hexdigest()


def hash_token(token: str) -> str:
    return sha256_hex(token)


def derive_password(password: str, salt: str) -> str:
    return hashlib.pbkdf2_hmac(
        "sha256",
        str(password).encode("utf-8"),
        str(salt).encode("utf-8"),
        PBKDF2_ITERATIONS,
        dklen=32,
    ).hex()


def normalize_invite(code: str) -> str:
    return re.sub(r"[\s-]", "", str(code or "")).upper()


def invite_is_admin(invite: str) -> bool:
    """Return True for the administrator invite; raise for an invalid one."""
    digest = sha256_hex(normalize_invite(invite))
    if ADMIN_INVITE_HASH and hmac.compare_digest(digest, ADMIN_INVITE_HASH):
        return True
    if hmac.compare_digest(digest, INVITE_HASH):
        return False
    raise ApiError(403, "bad_invite", "口令不正确")


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


def _json(data: Any) -> bytes:
    return json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def _clean_text(value: Any, limit: int) -> str:
    text = str(value or "").strip()
    return text[:limit]


def _clean_timestamp(value: Any) -> str:
    text = str(value or "").strip()[:32]
    return text or now_iso()


def _entry_key(word: Any) -> str:
    return str(word or "").strip().lower()[:120]


# -- dictionary helpers ----------------------------------------------------


def normalize_dict_word(value: Any) -> str:
    """Same edge-case cleaning as the mobile client (cleanWord)."""
    text = str(value or "").strip().replace("’", "'").replace("‘", "'")
    text = re.sub(r"\s+", " ", text)
    return text.strip(DICT_EDGE_CHARS)


def normalize_dict_query(value: Any) -> str:
    """Search queries keep inner punctuation (Chinese glosses, phrases)."""
    text = str(value or "").strip()
    text = re.sub(r"\s+", " ", text)
    return text.strip()[:DICT_MAX_QUERY]


def _has_cjk(text: str) -> bool:
    return bool(re.search(r"[\u3400-\u9fff]", text or ""))


def _lemma_candidates(word: str) -> list[str]:
    result: list[str] = []
    seen: set[str] = set()

    def push(candidate: str) -> None:
        if candidate and len(candidate) >= 2 and candidate not in seen:
            seen.add(candidate)
            result.append(candidate)

    for suffix, replacement in DICT_SUFFIX_RULES:
        if not word.endswith(suffix):
            continue
        if suffix == "s" and word.endswith("ss"):
            continue
        stem = word[: -len(suffix)] + replacement
        push(stem)
        if (
            len(stem) >= 3
            and stem[-1] == stem[-2]
            and stem[-1] not in "aeiou"
        ):
            push(stem[:-1])
        if suffix in ("ing", "ed") and stem and stem[-1] not in "aeiouy":
            push(stem + "e")
    return result


def _prefix_end(text: str) -> str | None:
    if not text:
        return None
    code = ord(text[-1])
    if code >= 0x10FFFF:
        return None
    return text[:-1] + chr(code + 1)


def _like_escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _chinese_score(entry: dict[str, Any], query: str) -> float:
    text = str(entry.get("translation") or "")
    index = text.find(query)
    if index < 0:
        return 0.0
    score = 0.0
    before = text[max(0, index - 6) : index]
    after = text[index + len(query) : index + len(query) + 1]
    if re.search(r"(?:^|[;；,，、。\s])\s*[a-z]{1,6}\.\s*$", before, re.I):
        score += 12  # right after a part-of-speech marker
    elif index == 0 or re.search(r"[;；,，、。\s（(【\[]$", before):
        score += 6
    if not after or re.search(r"[\s,，;；、。：:）)\]】]", after):
        score += 3
    score += max(0, 9 - len(text) // 18)
    if entry.get("tag"):
        score += 3
    rank = int(entry.get("rank") or 0)
    if rank > 0:
        score += max(0.0, 22.0 - math.log10(rank) * 4.5)
    return score


def _entry_rank(entry: dict[str, Any]) -> int:
    rank = int(entry.get("rank") or 0)
    return rank if rank > 0 else 10**9


class DictStore:
    """Read-only full ECDICT plus a small writable overlay.

    Lookups prefer the overlay, so admins can add, override or tombstone
    entries without touching the 110 MB base database.  Every write bumps a
    monotonically increasing revision; clients pull only revisions newer than
    their cursor instead of re-importing the whole dictionary.
    """

    DELETED = object()

    def __init__(
        self,
        base_path: Path | str,
        overlay_path: Path | str | None = None,
        admin_token: str = "",
    ) -> None:
        self.base_path = Path(base_path)
        if overlay_path:
            self.overlay_path = Path(overlay_path)
        else:
            self.overlay_path = self.base_path.with_name(
                self.base_path.name + ".overlay.db"
            )
        self.overlay_path.parent.mkdir(parents=True, exist_ok=True)
        self._admin_hash = sha256_hex(admin_token) if admin_token else ""
        self._write_lock = threading.Lock()
        with closing(self._overlay()) as conn:
            conn.executescript(DICT_SCHEMA)
            conn.execute(
                "INSERT OR IGNORE INTO dict_meta(key, value) VALUES ('version', '0')"
            )
            conn.commit()
        self.base_available = self.base_path.is_file()
        self._base_count = 0
        if self.base_available:
            try:
                with closing(self._base()) as conn:
                    self._base_count = int(
                        conn.execute("SELECT COUNT(*) FROM stardict").fetchone()[0]
                    )
            except sqlite3.Error as exc:
                self.base_available = False
                sys.stderr.write(f"dict: base database unavailable: {exc}\n")
        self._version = 0
        self._overlay_count = 0
        self._updated_at = ""
        self._refresh_meta()

    # -- connections ------------------------------------------------------
    def _overlay(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.overlay_path), timeout=10)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA busy_timeout=8000")
        return conn

    def _base(self) -> sqlite3.Connection:
        if not self.base_available:
            raise ApiError(503, "dict_unavailable", "云端词典尚未就绪")
        conn = sqlite3.connect(
            f"file:{self.base_path}?mode=ro", uri=True, timeout=10
        )
        conn.row_factory = sqlite3.Row
        return conn

    @staticmethod
    def _version_of(conn: sqlite3.Connection) -> int:
        row = conn.execute(
            "SELECT value FROM dict_meta WHERE key = 'version'"
        ).fetchone()
        return int(row["value"]) if row else 0

    def _refresh_meta(self) -> None:
        try:
            with closing(self._overlay()) as conn:
                self._version = self._version_of(conn)
                row = conn.execute(
                    "SELECT COUNT(*) AS n, MAX(updated_at) AS t "
                    "FROM dict_entries WHERE deleted = 0"
                ).fetchone()
                self._overlay_count = int(row["n"])
                self._updated_at = str(row["t"] or "")
        except sqlite3.Error as exc:
            sys.stderr.write(f"dict: meta refresh failed: {exc}\n")

    # -- payloads ---------------------------------------------------------
    @staticmethod
    def _entry_from_base(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "word": str(row["word"] or ""),
            "phonetic": str(row["phonetic"] or ""),
            "translation": str(row["translation"] or ""),
            "tag": str(row["tag"] or ""),
            "exchange": str(row["exchange"] or ""),
            "rank": int(row["frq"] or 0) or int(row["bnc"] or 0),
        }

    @staticmethod
    def _entry_from_overlay(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "word": str(row["word_display"] or row["word"] or ""),
            "phonetic": str(row["phonetic"] or ""),
            "translation": str(row["translation"] or ""),
            "tag": str(row["tag"] or ""),
            "exchange": str(row["exchange"] or ""),
            "rank": int(row["frq"] or 0) or int(row["bnc"] or 0),
        }

    @staticmethod
    def _admin_entry_from_base(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "word": str(row["word"] or ""),
            "phonetic": str(row["phonetic"] or ""),
            "translation": str(row["translation"] or ""),
            "definition": str(row["definition"] or ""),
            "pos": str(row["pos"] or ""),
            "tag": str(row["tag"] or ""),
            "exchange": str(row["exchange"] or ""),
            "collins": int(row["collins"] or 0),
            "oxford": int(row["oxford"] or 0),
            "bnc": int(row["bnc"] or 0),
            "frq": int(row["frq"] or 0),
            "rank": int(row["frq"] or 0) or int(row["bnc"] or 0),
        }

    @staticmethod
    def _admin_entry_from_overlay(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "word": str(row["word_display"] or row["word"] or ""),
            "phonetic": str(row["phonetic"] or ""),
            "translation": str(row["translation"] or ""),
            "definition": str(row["definition"] or ""),
            "pos": str(row["pos"] or ""),
            "tag": str(row["tag"] or ""),
            "exchange": str(row["exchange"] or ""),
            "collins": int(row["collins"] or 0),
            "oxford": int(row["oxford"] or 0),
            "bnc": int(row["bnc"] or 0),
            "frq": int(row["frq"] or 0),
            "rank": int(row["frq"] or 0) or int(row["bnc"] or 0),
        }

    # -- reads ------------------------------------------------------------
    def meta(self) -> dict[str, Any]:
        self._refresh_meta()
        return {
            "version": self._version,
            "base_available": self.base_available,
            "base_count": self._base_count,
            "entries": self._overlay_count,
            "updated_at": self._updated_at,
        }

    def health(self) -> dict[str, Any]:
        try:
            with closing(self._overlay()) as conn:
                version = self._version_of(conn)
        except sqlite3.Error:
            version = 0
        return {
            "version": version,
            "base_available": self.base_available,
            "base_count": self._base_count,
            "entries": self._overlay_count,
        }

    def _lookup_exact(
        self, word: str
    ) -> tuple[object, dict[str, Any] | None]:
        with closing(self._overlay()) as conn:
            row = conn.execute(
                "SELECT * FROM dict_entries WHERE word = ?", (word,)
            ).fetchone()
        if row is not None:
            if row["deleted"]:
                return self.DELETED, None
            return True, self._entry_from_overlay(row)
        if not self.base_available:
            return None, None
        with closing(self._base()) as conn:
            row = conn.execute(
                f"SELECT {DICT_BASE_COLUMNS} FROM stardict "
                "WHERE word = ? COLLATE NOCASE",
                (word,),
            ).fetchone()
        if row is None:
            return None, None
        return True, self._entry_from_base(row)

    def lookup(self, raw: Any, *, allow_lemma: bool = True) -> dict[str, Any]:
        query = normalize_dict_word(raw)
        if not query:
            raise ApiError(400, "bad_word", "查询词不能为空")
        if len(query) > DICT_MAX_WORD:
            raise ApiError(400, "word_too_long", "查询词过长")
        with closing(self._overlay()) as conn:
            version = self._version_of(conn)
        status, entry = self._lookup_exact(query)
        if status is self.DELETED:
            return {
                "found": False,
                "deleted": True,
                "word": query,
                "version": version,
            }
        if entry is not None:
            return {
                "found": True,
                "entry": entry,
                "matched": query.lower(),
                "version": version,
            }
        if not allow_lemma:
            return {
                "found": False,
                "deleted": False,
                "word": query,
                "version": version,
            }
        for candidate in _lemma_candidates(query.lower()):
            status, entry = self._lookup_exact(candidate)
            if status is self.DELETED:
                continue  # tombstoned candidate, keep trying shorter stems
            if entry is not None:
                return {
                    "found": True,
                    "entry": entry,
                    "matched": query.lower(),
                    "version": version,
                }
        if not self.base_available:
            raise ApiError(503, "dict_unavailable", "云端词典基础库未就绪")
        return {
            "found": False,
            "deleted": False,
            "word": query,
            "version": version,
        }

    def lookup_many(self, words: Any, *, exact: bool = False) -> dict[str, Any]:
        if not isinstance(words, list):
            raise ApiError(400, "bad_words", "words 必须是数组")
        if len(words) > DICT_MAX_BATCH:
            raise ApiError(413, "too_many_words", f"一次最多查询 {DICT_MAX_BATCH} 个词")
        results: dict[str, Any] = {}
        missing: list[str] = []
        deleted: list[str] = []
        for raw in words:
            try:
                query = normalize_dict_word(raw)
            except Exception:  # noqa: BLE001 - tolerate odd client input
                continue
            if not query or len(query) > DICT_MAX_WORD:
                continue
            key = query.lower()
            if key in results or key in missing or key in deleted:
                continue
            result = self.lookup(query, allow_lemma=not exact)
            if result.get("found"):
                results[key] = result["entry"]
            elif result.get("deleted"):
                deleted.append(key)
            else:
                missing.append(key)
        return {
            "version": self._version,
            "results": results,
            "missing": missing,
            "deleted": deleted,
        }

    def admin_entry(self, raw: Any) -> dict[str, Any]:
        """Full record for the admin editor, including all overlay fields."""
        query = normalize_dict_word(raw)
        if not query:
            raise ApiError(400, "bad_word", "查询词不能为空")
        if len(query) > DICT_MAX_WORD:
            raise ApiError(400, "word_too_long", "查询词过长")
        with closing(self._overlay()) as conn:
            version = self._version_of(conn)
            row = conn.execute(
                "SELECT * FROM dict_entries WHERE word = ?", (query.lower(),)
            ).fetchone()
        if row is not None:
            if row["deleted"]:
                return {
                    "found": False,
                    "deleted": True,
                    "word": query,
                    "version": version,
                }
            return {
                "found": True,
                "source": "overlay",
                "entry": self._admin_entry_from_overlay(row),
                "version": version,
            }
        if not self.base_available:
            raise ApiError(503, "dict_unavailable", "云端词典基础库未就绪")
        with closing(self._base()) as conn:
            row = conn.execute(
                f"SELECT {DICT_ADMIN_COLUMNS} FROM stardict "
                "WHERE word = ? COLLATE NOCASE",
                (query,),
            ).fetchone()
        if row is None:
            return {
                "found": False,
                "deleted": False,
                "word": query,
                "version": version,
            }
        return {
            "found": True,
            "source": "base",
            "entry": self._admin_entry_from_base(row),
            "version": version,
        }

    def search(
        self, raw: Any, mode: str = "auto", limit: int = 80
    ) -> dict[str, Any]:
        query = normalize_dict_query(raw)
        if not query:
            raise ApiError(400, "bad_query", "查询内容不能为空")
        mode = str(mode or "auto").lower()
        if mode not in ("auto", "exact", "prefix", "contains", "zh"):
            raise ApiError(400, "bad_mode", "不支持的查询模式")
        if mode == "auto":
            mode = "zh" if _has_cjk(query) else "prefix"
        try:
            limit = max(1, min(200, int(limit)))
        except (TypeError, ValueError):
            limit = 80

        with closing(self._overlay()) as conn:
            version = self._version_of(conn)
            overlay_rows = conn.execute(
                "SELECT * FROM dict_entries"
            ).fetchall()
        deleted = {
            str(row["word"]).lower()
            for row in overlay_rows
            if row["deleted"]
        }
        overlay_entries = [
            self._entry_from_overlay(row)
            for row in overlay_rows
            if not row["deleted"]
        ]

        if mode == "exact":
            result = self.lookup(query)
            entries = [result["entry"]] if result.get("found") else []
            return {
                "version": version,
                "mode": mode,
                "results": entries,
                "truncated": False,
            }

        lowered = query.lower()
        base_limit = max(limit * 3, 80)

        def matches(entry: dict[str, Any]) -> bool:
            if mode == "prefix":
                return entry["word"].lower().startswith(lowered)
            if mode == "contains":
                return lowered in entry["word"].lower()
            return query in entry["translation"]

        selected_overlay = [entry for entry in overlay_entries if matches(entry)]

        base_entries: list[dict[str, Any]] = []
        if self.base_available:
            with closing(self._base()) as conn:
                if mode == "prefix":
                    start = lowered
                    end = _prefix_end(start)
                    if end is None:
                        rows = conn.execute(
                            f"SELECT {DICT_BASE_COLUMNS} FROM stardict "
                            "WHERE word LIKE ? ESCAPE '\\' "
                            "ORDER BY CASE WHEN frq > 0 THEN frq ELSE 9999999 END, "
                            "length(word), word LIMIT ?",
                            (_like_escape(query) + "%", base_limit),
                        ).fetchall()
                    else:
                        rows = conn.execute(
                            f"SELECT {DICT_BASE_COLUMNS} FROM stardict "
                            "WHERE word >= ? AND word < ? "
                            "ORDER BY CASE WHEN frq > 0 THEN frq ELSE 9999999 END, "
                            "length(word), word LIMIT ?",
                            (start, end, base_limit),
                        ).fetchall()
                elif mode == "contains":
                    pattern = "%" + _like_escape(query) + "%"
                    rows = conn.execute(
                        f"SELECT {DICT_BASE_COLUMNS} FROM stardict "
                        "WHERE word LIKE ? ESCAPE '\\' "
                        "ORDER BY CASE WHEN frq > 0 THEN frq ELSE 9999999 END, "
                        "length(word), word LIMIT ?",
                        (pattern, base_limit),
                    ).fetchall()
                else:
                    pattern = "%" + _like_escape(query) + "%"
                    rows = conn.execute(
                        f"SELECT {DICT_BASE_COLUMNS} FROM stardict "
                        "WHERE translation LIKE ? ESCAPE '\\' "
                        "ORDER BY CASE WHEN frq > 0 THEN frq ELSE 9999999 END, "
                        "length(word), word LIMIT ?",
                        (pattern, base_limit),
                    ).fetchall()
            base_entries = [self._entry_from_base(row) for row in rows]

        merged: list[dict[str, Any]] = []
        seen: set[str] = set()
        for entry in selected_overlay:
            key = entry["word"].lower()
            if key in deleted or key in seen:
                continue
            seen.add(key)
            merged.append(entry)
        for entry in base_entries:
            key = entry["word"].lower()
            if key in deleted or key in seen:
                continue
            seen.add(key)
            merged.append(entry)

        if mode == "zh":
            merged.sort(
                key=lambda entry: (
                    -_chinese_score(entry, query),
                    _entry_rank(entry),
                    len(entry["word"]),
                    entry["word"].lower(),
                )
            )
        else:
            merged.sort(
                key=lambda entry: (
                    _entry_rank(entry),
                    len(entry["word"]),
                    entry["word"].lower(),
                )
            )
        truncated = len(merged) > limit
        if not merged and not self.base_available:
            raise ApiError(503, "dict_unavailable", "云端词典基础库未就绪")
        return {
            "version": version,
            "mode": mode,
            "results": merged[:limit],
            "truncated": truncated,
        }

    def changes(self, since: Any, limit: Any = 500) -> dict[str, Any]:
        try:
            since = max(0, int(since or 0))
            limit = max(1, min(DICT_MAX_CHANGES, int(limit or DICT_MAX_CHANGES)))
        except (TypeError, ValueError) as exc:
            raise ApiError(400, "bad_query", "参数格式错误") from exc
        with closing(self._overlay()) as conn:
            head = self._version_of(conn)
            rows = conn.execute(
                "SELECT * FROM dict_entries WHERE rev > ? ORDER BY rev ASC LIMIT ?",
                (since, limit + 1),
            ).fetchall()
        has_more = len(rows) > limit
        rows = rows[:limit]
        changes: list[dict[str, Any]] = []
        for row in rows:
            item = {
                "word": row["word_display"] or row["word"],
                "rev": int(row["rev"]),
                "updated_at": row["updated_at"],
                "deleted": bool(row["deleted"]),
            }
            if not row["deleted"]:
                item["entry"] = self._entry_from_overlay(row)
            changes.append(item)
        cursor = int(rows[-1]["rev"]) if rows else max(since, head)
        return {
            "version": head,
            "cursor": cursor,
            "changes": changes,
            "has_more": has_more,
        }

    # -- admin writes -----------------------------------------------------
    def check_admin(self, token: str) -> None:
        if not self._admin_hash:
            raise ApiError(503, "admin_disabled", "云端词典管理接口未启用")
        if not token or not hmac.compare_digest(sha256_hex(token), self._admin_hash):
            raise ApiError(401, "admin_unauthorized", "管理员令牌无效")

    @staticmethod
    def _clean_field(value: Any, limit: int) -> str:
        return re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", str(value or "")).strip()[:limit]

    @staticmethod
    def _to_int(value: Any) -> int:
        try:
            return int(value or 0)
        except (TypeError, ValueError) as exc:
            raise ApiError(400, "bad_number", "频次/星级字段必须是数字") from exc

    def _stored_record(
        self, conn: sqlite3.Connection, key: str
    ) -> dict[str, Any] | None:
        """Existing overlay row, else the base row: used to keep fields that a
        partial update did not send (e.g. update translation only)."""
        row = conn.execute(
            "SELECT * FROM dict_entries WHERE word = ?", (key,)
        ).fetchone()
        if row is not None and not row["deleted"]:
            return dict(row)
        if not self.base_available:
            return None
        with closing(self._base()) as base:
            row = base.execute(
                "SELECT word, phonetic, translation, tag, exchange, definition, "
                "pos, collins, oxford, bnc, frq FROM stardict "
                "WHERE word = ? COLLATE NOCASE",
                (key,),
            ).fetchone()
        return dict(row) if row is not None else None

    def _prepare_entries(self, entries: Any) -> list[dict[str, Any]]:
        if not isinstance(entries, list) or not entries:
            raise ApiError(400, "bad_entries", "entries 必须是非空数组")
        if len(entries) > DICT_MAX_WRITE_BATCH:
            raise ApiError(413, "too_many_entries", f"一次最多写入 {DICT_MAX_WRITE_BATCH} 条")
        prepared: list[dict[str, Any]] = []
        for raw in entries:
            if not isinstance(raw, dict):
                raise ApiError(400, "bad_entries", "entries 的每一项必须是对象")
            word = normalize_dict_word(raw.get("word"))
            if not word:
                raise ApiError(400, "bad_word", "词条缺少 word")
            if len(word) > DICT_MAX_WORD:
                raise ApiError(400, "word_too_long", f"词条过长：{word[:20]}…")
            prepared.append(
                {
                    "word": word,
                    "key": word.lower(),
                    "phonetic": self._clean_field(raw.get("phonetic"), 200),
                    "translation": self._clean_field(raw.get("translation"), 8000),
                    "tag": self._clean_field(raw.get("tag"), 120),
                    "exchange": self._clean_field(raw.get("exchange"), 500),
                    "definition": self._clean_field(raw.get("definition"), 20000),
                    "pos": self._clean_field(raw.get("pos"), 120),
                    "collins": self._to_int(raw.get("collins")),
                    "oxford": self._to_int(raw.get("oxford")),
                    "bnc": self._to_int(raw.get("bnc")),
                    "frq": self._to_int(raw.get("frq")),
                }
            )
        return prepared

    def upsert(self, entries: Any, replace: bool = False) -> dict[str, Any]:
        prepared = self._prepare_entries(entries)
        with self._write_lock, closing(self._overlay()) as conn:
            try:
                conn.execute("BEGIN IMMEDIATE")
                version = self._version_of(conn)
                stamp = now_iso()
                stored_cache: dict[str, dict[str, Any] | None] = {}
                for item in prepared:
                    if not replace and any(
                        not item[field]
                        for field in (
                            "phonetic", "translation", "tag", "exchange",
                            "definition", "pos", "collins", "oxford", "bnc", "frq",
                        )
                    ):
                        if item["key"] not in stored_cache:
                            stored_cache[item["key"]] = self._stored_record(conn, item["key"])
                        record = stored_cache[item["key"]]
                        if record:
                            for field in ("phonetic", "translation", "tag", "exchange", "definition", "pos"):
                                if not item[field]:
                                    item[field] = str(record.get(field) or "")
                            for field in ("collins", "oxford", "bnc", "frq"):
                                if not item[field]:
                                    item[field] = int(record.get(field) or 0)
                    version += 1
                    conn.execute(
                        """
                        INSERT INTO dict_entries (
                            word, word_display, phonetic, translation, tag, exchange,
                            definition, pos, collins, oxford, bnc, frq,
                            deleted, rev, updated_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?)
                        ON CONFLICT(word) DO UPDATE SET
                            word_display = excluded.word_display,
                            phonetic = excluded.phonetic,
                            translation = excluded.translation,
                            tag = excluded.tag,
                            exchange = excluded.exchange,
                            definition = excluded.definition,
                            pos = excluded.pos,
                            collins = excluded.collins,
                            oxford = excluded.oxford,
                            bnc = excluded.bnc,
                            frq = excluded.frq,
                            deleted = 0,
                            rev = excluded.rev,
                            updated_at = excluded.updated_at
                        """,
                        (
                            item["key"],
                            item["word"],
                            item["phonetic"],
                            item["translation"],
                            item["tag"],
                            item["exchange"],
                            item["definition"],
                            item["pos"],
                            item["collins"],
                            item["oxford"],
                            item["bnc"],
                            item["frq"],
                            version,
                            stamp,
                        ),
                    )
                conn.execute(
                    "UPDATE dict_meta SET value = ? WHERE key = 'version'",
                    (str(version),),
                )
                conn.commit()
            except Exception:
                conn.rollback()
                raise
        self._refresh_meta()
        return {
            "version": version,
            "count": len(prepared),
            "words": [item["word"] for item in prepared][:200],
        }

    def delete(self, words: Any) -> dict[str, Any]:
        if not isinstance(words, list) or not words:
            raise ApiError(400, "bad_words", "words 必须是非空数组")
        if len(words) > DICT_MAX_DELETE_BATCH:
            raise ApiError(413, "too_many_words", f"一次最多删除 {DICT_MAX_DELETE_BATCH} 个词")
        cleaned: list[str] = []
        seen: set[str] = set()
        for raw in words:
            word = normalize_dict_word(raw)
            if not word or word.lower() in seen:
                continue
            seen.add(word.lower())
            cleaned.append(word)
        if not cleaned:
            raise ApiError(400, "bad_words", "没有有效的单词")
        with self._write_lock, closing(self._overlay()) as conn:
            try:
                conn.execute("BEGIN IMMEDIATE")
                version = self._version_of(conn)
                stamp = now_iso()
                for word in cleaned:
                    version += 1
                    key = word.lower()
                    exists = conn.execute(
                        "SELECT 1 FROM dict_entries WHERE word = ?", (key,)
                    ).fetchone()
                    if exists:
                        conn.execute(
                            "UPDATE dict_entries SET deleted = 1, rev = ?, "
                            "updated_at = ? WHERE word = ?",
                            (version, stamp, key),
                        )
                    else:
                        conn.execute(
                            "INSERT INTO dict_entries (word, word_display, "
                            "deleted, rev, updated_at) VALUES (?, ?, 1, ?, ?)",
                            (key, word, version, stamp),
                        )
                conn.execute(
                    "UPDATE dict_meta SET value = ? WHERE key = 'version'",
                    (str(version),),
                )
                conn.commit()
            except Exception:
                conn.rollback()
                raise
        self._refresh_meta()
        return {"version": version, "count": len(cleaned), "words": cleaned}


class Database:
    """Thin SQLite wrapper; every request opens its own connection."""

    def __init__(self, path: Path | str) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        with self._connect() as conn:
            conn.executescript(SCHEMA)
            # Databases created before administrator accounts existed are
            # migrated in place; normal users default to is_admin = 0.
            columns = {
                str(row["name"]) for row in conn.execute("PRAGMA table_info(users)")
            }
            if "is_admin" not in columns:
                conn.execute(
                    "ALTER TABLE users ADD COLUMN is_admin INTEGER NOT NULL DEFAULT 0"
                )
            # Days that ended with every word remembered are flagged so the
            # desktop calendar can paint them green too.
            columns = {
                str(row["name"]) for row in conn.execute("PRAGMA table_info(checkins)")
            }
            if "perfect" not in columns:
                conn.execute(
                    "ALTER TABLE checkins ADD COLUMN perfect INTEGER NOT NULL DEFAULT 0"
                )

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.path), timeout=15)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA busy_timeout=8000")
        conn.execute("PRAGMA foreign_keys=ON")
        return conn

    # -- invites ----------------------------------------------------------
    def resolve_invite_kind(self, invite: str) -> str | None:
        """Return "admin" / "user" for a valid invite, else None.

        A rotated code stored in the database overrides the built-in value for
        its kind; an admin code is checked first so a shared value still grants
        administrator rights only when it was set as the admin invite.
        """
        text = normalize_invite(invite or "")
        if not text:
            return None
        digest = sha256_hex(text)
        with self._connect() as conn:
            stored = {
                str(row["kind"]): str(row["code_hash"])
                for row in conn.execute("SELECT kind, code_hash FROM invites")
            }
        admin_hash = stored.get("admin", ADMIN_INVITE_HASH)
        user_hash = stored.get("user", INVITE_HASH)
        if admin_hash and hmac.compare_digest(digest, admin_hash):
            return "admin"
        if user_hash and hmac.compare_digest(digest, user_hash):
            return "user"
        return None

    def invite_status(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = {
                str(row["kind"]): row
                for row in conn.execute(
                    "SELECT kind, code_hash, updated_at, updated_by FROM invites"
                )
            }
        result: list[dict[str, Any]] = []
        for kind in ("user", "admin"):
            row = rows.get(kind)
            fallback = ADMIN_INVITE_HASH if kind == "admin" else INVITE_HASH
            stored = str(row["code_hash"]) if row is not None else fallback
            result.append({
                "kind": kind,
                "label": INVITE_KINDS[kind],
                "active": bool(stored),
                "source": "自定义" if row is not None else ("内置" if fallback else "未启用"),
                "updated_at": str(row["updated_at"]) if row is not None else "",
                "updated_by": str(row["updated_by"]) if row is not None else "",
                "fingerprint": stored[:8] if stored else "",
            })
        return result

    def rotate_invite(self, kind: Any, code: Any, updated_by: str) -> dict[str, Any]:
        kind = str(kind or "").strip().lower()
        if kind not in INVITE_KINDS:
            raise ApiError(400, "bad_kind", "口令类型必须是 user 或 admin")
        text = normalize_invite(code or "")
        if not re.fullmatch(r"[A-Z0-9]{6,32}", text):
            raise ApiError(400, "bad_invite_code", "口令需为 6-32 位字母或数字")
        digest = sha256_hex(text)
        stamp = now_iso()
        with self._lock, self._connect() as conn:
            conn.execute(
                "INSERT INTO invites(kind, code_hash, updated_at, updated_by)"
                " VALUES(?, ?, ?, ?)"
                " ON CONFLICT(kind) DO UPDATE SET code_hash = excluded.code_hash,"
                " updated_at = excluded.updated_at, updated_by = excluded.updated_by",
                (kind, digest, stamp, updated_by),
            )
        return {
            "kind": kind,
            "label": INVITE_KINDS[kind],
            "code": text,
            "updated_at": stamp,
            "updated_by": updated_by,
        }

    def generate_invite(self, kind: Any, updated_by: str) -> dict[str, Any]:
        code = "".join(secrets.choice(INVITE_ALPHABET) for _ in range(INVITE_RANDOM_LENGTH))
        return self.rotate_invite(kind, code, updated_by)

    # -- accounts ---------------------------------------------------------
    def register(self, username: str, password: str, invite: str) -> dict[str, Any]:
        username = _clean_text(username, 20)
        password = str(password or "")
        if not USERNAME_RE.match(username):
            raise ApiError(400, "bad_username", "账号需为 2-20 位字母、数字、中文或下划线")
        if len(password) < 6:
            raise ApiError(400, "bad_password", "密码至少 6 位")
        kind = self.resolve_invite_kind(invite)
        if kind is None:
            raise ApiError(403, "bad_invite", "口令不正确")
        is_admin = kind == "admin"
        salt = secrets.token_hex(16)
        digest = derive_password(password, salt)
        with self._lock, self._connect() as conn:
            try:
                cursor = conn.execute(
                    "INSERT INTO users(username, password_hash, password_salt,"
                    " created_at, is_admin, rev) VALUES(?, ?, ?, ?, ?, 0)",
                    (username, digest, salt, now_iso(), 1 if is_admin else 0),
                )
            except sqlite3.IntegrityError as exc:
                raise ApiError(409, "user_exists", "账号已存在，请直接登录") from exc
            user_id = int(cursor.lastrowid)
            token = self._new_token(conn, user_id)
            created_at = conn.execute(
                "SELECT created_at FROM users WHERE id = ?", (user_id,)
            ).fetchone()["created_at"]
        return {
            "token": token,
            "username": username,
            "rev": 0,
            "created_at": created_at,
            "avatar": "",
            "avatar_updated_at": "",
            "is_admin": is_admin,
        }

    def login(self, username: str, password: str) -> dict[str, Any]:
        username = _clean_text(username, 20)
        with self._connect() as conn:
            row = conn.execute(
                "SELECT id, username, password_hash, password_salt, is_admin, rev"
                " FROM users WHERE username = ? COLLATE NOCASE",
                (username,),
            ).fetchone()
            if row is None:
                raise ApiError(401, "bad_credentials", "账号或密码不正确")
            digest = derive_password(password, row["password_salt"])
            if not hmac.compare_digest(digest, row["password_hash"]):
                raise ApiError(401, "bad_credentials", "账号或密码不正确")
            token = self._new_token(conn, int(row["id"]))
            created_at = conn.execute(
                "SELECT created_at FROM users WHERE id = ?", (row["id"],)
            ).fetchone()["created_at"]
            profile = conn.execute(
                "SELECT avatar, updated_at FROM profiles WHERE user_id = ?", (row["id"],)
            ).fetchone()
        return {
            "token": token,
            "username": row["username"],
            "rev": int(row["rev"]),
            "created_at": created_at,
            "avatar": profile["avatar"] if profile else "",
            "avatar_updated_at": profile["updated_at"] if profile else "",
            "is_admin": bool(row["is_admin"]),
        }

    def _new_token(self, conn: sqlite3.Connection, user_id: int) -> str:
        token = secrets.token_urlsafe(TOKEN_BYTES)
        stamp = now_iso()
        conn.execute(
            "INSERT INTO tokens(token_hash, user_id, created_at, last_used) VALUES(?, ?, ?, ?)",
            (hash_token(token), user_id, stamp, stamp),
        )
        return token

    def user_for_token(self, token: str) -> sqlite3.Row:
        if not token:
            raise ApiError(401, "unauthorized", "缺少登录凭证")
        with self._connect() as conn:
            row = conn.execute(
                "SELECT u.id, u.username, u.is_admin, u.rev, t.token_hash FROM tokens t"
                " JOIN users u ON u.id = t.user_id WHERE t.token_hash = ?",
                (hash_token(token),),
            ).fetchone()
            if row is None:
                raise ApiError(401, "unauthorized", "登录已失效，请重新登录")
            conn.execute(
                "UPDATE tokens SET last_used = ? WHERE token_hash = ?",
                (now_iso(), row["token_hash"]),
            )
        return row

    def logout(self, token: str) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM tokens WHERE token_hash = ?", (hash_token(token),))

    def me(self, user_id: int) -> dict[str, Any]:
        with self._connect() as conn:
            user = conn.execute(
                "SELECT username, created_at, is_admin, rev FROM users WHERE id = ?",
                (user_id,),
            ).fetchone()
            profile = conn.execute(
                "SELECT avatar, updated_at FROM profiles WHERE user_id = ?", (user_id,)
            ).fetchone()
        if user is None:
            raise ApiError(401, "unauthorized", "用户不存在")
        return {
            "username": user["username"],
            "created_at": user["created_at"],
            "rev": int(user["rev"]),
            "avatar": profile["avatar"] if profile else "",
            "avatar_updated_at": profile["updated_at"] if profile else "",
            "is_admin": bool(user["is_admin"]),
        }

    def delete_account(self, user_id: int) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM users WHERE id = ?", (user_id,))

    # -- check-in records --------------------------------------------------
    def checkins(self, user_id: int) -> dict[str, Any]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT day, word_count, book, at, perfect FROM checkins"
                " WHERE user_id = ? ORDER BY day",
                (user_id,),
            ).fetchall()
        return {
            "days": {
                row["day"]: {
                    "count": int(row["word_count"]),
                    "book": row["book"],
                    "at": row["at"],
                    "perfect": bool(row["perfect"]),
                }
                for row in rows
            }
        }

    def push_checkins(self, user_id: int, days: Any) -> dict[str, Any]:
        if days is None:
            return self.checkins(user_id)
        if not isinstance(days, dict):
            raise ApiError(400, "bad_payload", "days 必须是对象")
        if len(days) > MAX_CHECKIN_DAYS:
            raise ApiError(413, "too_many_rows", "打卡记录过多，请分批上传")
        cleaned: list[tuple[str, int, str, str, int]] = []
        for key, value in days.items():
            day = _clean_text(key, 10)
            if not CHECKIN_DAY_RE.match(day):
                continue
            try:
                datetime.strptime(day, "%Y-%m-%d")
            except ValueError:
                continue
            if not isinstance(value, dict):
                continue
            try:
                count = int(value.get("count") or 0)
            except (TypeError, ValueError):
                count = 0
            count = max(0, min(MAX_CHECKIN_COUNT, count))
            at = _clean_text(value.get("at"), 32)
            book = _clean_text(value.get("book"), 120)
            perfect = 1 if value.get("perfect") is True else 0
            cleaned.append((day, count, book, at, perfect))
        if not cleaned:
            return self.checkins(user_id)
        stamp = now_iso()
        with self._connect() as conn:
            conn.executemany(
                "INSERT INTO checkins(user_id, day, word_count, book, at, perfect, updated_at)"
                " VALUES(?, ?, ?, ?, ?, ?, ?)"
                " ON CONFLICT(user_id, day) DO UPDATE SET"
                "   book = CASE WHEN excluded.word_count >= checkins.word_count"
                "               THEN excluded.book ELSE checkins.book END,"
                "   at = CASE WHEN excluded.at > checkins.at"
                "             THEN excluded.at ELSE checkins.at END,"
                "   word_count = MAX(checkins.word_count, excluded.word_count),"
                "   perfect = CASE WHEN excluded.at >= checkins.at"
                "                 THEN excluded.perfect ELSE checkins.perfect END,"
                "   updated_at = excluded.updated_at",
                [
                    (user_id, day, count, book, at, perfect, stamp)
                    for day, count, book, at, perfect in cleaned
                ],
            )
        return self.checkins(user_id)

    # -- sync -------------------------------------------------------------
    def push(self, user_id: int, payload: dict[str, Any]) -> dict[str, Any]:
        books = payload.get("books") or []
        entries = payload.get("entries") or []
        if not isinstance(books, list) or not isinstance(entries, list):
            raise ApiError(400, "bad_payload", "books/entries 必须是数组")
        if len(books) > MAX_BOOKS_PER_PUSH or len(entries) > MAX_ENTRIES_PER_PUSH:
            raise ApiError(413, "too_many_rows", "单次同步条目过多，请分批上传")

        accepted_books = 0
        accepted_entries = 0
        accepted_profile = 0
        profile = payload.get("profile")
        conn = self._connect()
        conn.isolation_level = None
        try:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT rev FROM users WHERE id = ?", (user_id,)).fetchone()
            if row is None:
                raise ApiError(401, "unauthorized", "用户不存在")
            rev = int(row["rev"])
            for book in books:
                if not isinstance(book, dict):
                    continue
                book_id = _clean_text(book.get("id"), 64)
                if not book_id:
                    continue
                name = _clean_text(book.get("name"), 120)
                deleted = 1 if book.get("deleted") else 0
                updated_at = _clean_timestamp(book.get("updated_at"))
                existing = conn.execute(
                    "SELECT name, updated_at FROM books WHERE user_id = ? AND book_id = ?",
                    (user_id, book_id),
                ).fetchone()
                if existing is not None and updated_at < existing["updated_at"]:
                    continue
                if deleted and not name and existing is not None:
                    name = existing["name"]
                if existing is None and not name:
                    name = "单词库"
                rev += 1
                conn.execute(
                    "INSERT INTO books(user_id, book_id, name, deleted, updated_at, rev)"
                    " VALUES(?, ?, ?, ?, ?, ?)"
                    " ON CONFLICT(user_id, book_id) DO UPDATE SET"
                    " name = excluded.name, deleted = excluded.deleted,"
                    " updated_at = excluded.updated_at, rev = excluded.rev",
                    (user_id, book_id, name, deleted, updated_at, rev),
                )
                accepted_books += 1

            for entry in entries:
                if not isinstance(entry, dict):
                    continue
                book_id = _clean_text(entry.get("book_id"), 64)
                word_key = _entry_key(entry.get("word"))
                if not book_id or not word_key:
                    continue
                deleted = 1 if entry.get("deleted") else 0
                updated_at = _clean_timestamp(entry.get("updated_at"))
                body = entry.get("payload")
                if deleted:
                    body = None
                elif not isinstance(body, dict):
                    continue
                existing = conn.execute(
                    "SELECT updated_at FROM entries WHERE user_id = ? AND book_id = ? AND word_key = ?",
                    (user_id, book_id, word_key),
                ).fetchone()
                if existing is not None and updated_at < existing["updated_at"]:
                    continue
                rev += 1
                conn.execute(
                    "INSERT INTO entries(user_id, book_id, word_key, payload, deleted, updated_at, rev)"
                    " VALUES(?, ?, ?, ?, ?, ?, ?)"
                    " ON CONFLICT(user_id, book_id, word_key) DO UPDATE SET"
                    " payload = excluded.payload, deleted = excluded.deleted,"
                    " updated_at = excluded.updated_at, rev = excluded.rev",
                    (
                        user_id,
                        book_id,
                        word_key,
                        json.dumps(body, ensure_ascii=False, separators=(",", ":")) if body is not None else None,
                        deleted,
                        updated_at,
                        rev,
                    ),
                )
                accepted_entries += 1

            if isinstance(profile, dict):
                avatar = str(profile.get("avatar") or "")[:MAX_AVATAR_CHARS]
                updated_at = _clean_timestamp(profile.get("updated_at"))
                existing = conn.execute(
                    "SELECT updated_at FROM profiles WHERE user_id = ?", (user_id,)
                ).fetchone()
                if existing is None or updated_at >= existing["updated_at"]:
                    rev += 1
                    conn.execute(
                        "INSERT INTO profiles(user_id, avatar, updated_at, rev)"
                        " VALUES(?, ?, ?, ?)"
                        " ON CONFLICT(user_id) DO UPDATE SET"
                        " avatar = excluded.avatar, updated_at = excluded.updated_at,"
                        " rev = excluded.rev",
                        (user_id, avatar, updated_at, rev),
                    )
                    accepted_profile = 1

            conn.execute("UPDATE users SET rev = ? WHERE id = ?", (rev, user_id))
            conn.execute("COMMIT")
        except Exception:
            try:
                conn.execute("ROLLBACK")
            except sqlite3.Error:
                pass
            raise
        finally:
            conn.close()
        return {
            "rev": rev,
            "accepted": {
                "books": accepted_books,
                "entries": accepted_entries,
                "profile": accepted_profile,
            },
        }

    def pull(self, user_id: int, since: int, limit: int) -> dict[str, Any]:
        since = max(0, int(since))
        limit = max(1, min(MAX_PULL_LIMIT, int(limit)))
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT rev, 'book' AS kind, book_id, name, deleted, updated_at, NULL AS payload
                FROM books WHERE user_id = ? AND rev > ?
                UNION ALL
                SELECT rev, 'entry' AS kind, book_id, word_key AS name, deleted, updated_at, payload
                FROM entries WHERE user_id = ? AND rev > ?
                UNION ALL
                SELECT rev, 'profile' AS kind, '' AS book_id, '' AS name, 0 AS deleted,
                       updated_at, avatar AS payload
                FROM profiles WHERE user_id = ? AND rev > ?
                ORDER BY rev ASC
                LIMIT ?
                """,
                (user_id, since, user_id, since, user_id, since, limit + 1),
            ).fetchall()
            state = conn.execute("SELECT rev FROM users WHERE id = ?", (user_id,)).fetchone()
            current_rev = int(state["rev"]) if state else since

        has_more = len(rows) > limit
        rows = rows[:limit]
        changes: list[dict[str, Any]] = []
        for row in rows:
            if row["kind"] == "book":
                changes.append(
                    {
                        "type": "book",
                        "rev": int(row["rev"]),
                        "id": row["book_id"],
                        "name": row["name"],
                        "deleted": bool(row["deleted"]),
                        "updated_at": row["updated_at"],
                    }
                )
            elif row["kind"] == "profile":
                changes.append(
                    {
                        "type": "profile",
                        "rev": int(row["rev"]),
                        "avatar": row["payload"] or "",
                        "updated_at": row["updated_at"],
                    }
                )
            else:
                body = None
                if row["payload"]:
                    try:
                        body = json.loads(row["payload"])
                    except json.JSONDecodeError:
                        body = None
                changes.append(
                    {
                        "type": "entry",
                        "rev": int(row["rev"]),
                        "book_id": row["book_id"],
                        "word": row["name"],
                        "deleted": bool(row["deleted"]),
                        "updated_at": row["updated_at"],
                        "payload": body,
                    }
                )
        # The cursor must be the last row actually returned, otherwise a
        # truncated page would make the client skip rows that share the same
        # revision window.
        next_rev = changes[-1]["rev"] if changes else max(since, current_rev)
        return {"rev": next_rev, "changes": changes, "has_more": has_more}


class RateLimiter:
    """Small in-memory guard for register/login attempts."""

    def __init__(self, limit: int = 30, window: float = 60.0) -> None:
        self.limit = limit
        self.window = window
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def allow(self, key: str) -> bool:
        now = time.monotonic()
        with self._lock:
            bucket = self._hits[key]
            while bucket and now - bucket[0] > self.window:
                bucket.popleft()
            if len(bucket) >= self.limit:
                return False
            bucket.append(now)
            return True


class SyncApp:
    def __init__(
        self, db: Database, dict_store: DictStore | None = None
    ) -> None:
        self.db = db
        self.dict = dict_store
        self.limiter = RateLimiter()
        self.dict_limiter = RateLimiter(limit=240, window=60.0)
        self.dict_search_limiter = RateLimiter(limit=45, window=60.0)
        self.dict_write_limiter = RateLimiter(limit=120, window=60.0)
        self.admin_limiter = RateLimiter(limit=30, window=60.0)

    # -- request handlers -------------------------------------------------
    def health(self) -> dict[str, Any]:
        payload = {"ok": True, "service": "enghelper-sync", "time": now_iso()}
        if self.dict is not None:
            payload["dict"] = self.dict.health()
        return payload

    # -- cloud dictionary -------------------------------------------------
    def _require_dict(self) -> DictStore:
        if self.dict is None:
            raise ApiError(503, "dict_unavailable", "云端词典尚未启用")
        return self.dict

    def dict_meta(self, client: str) -> dict[str, Any]:
        store = self._require_dict()
        if not self.dict_limiter.allow("dict-meta:" + client):
            raise ApiError(429, "rate_limited", "请求过于频繁，请稍后再试")
        return store.meta()

    def dict_lookup(self, word: Any, client: str, exact: bool = False) -> dict[str, Any]:
        store = self._require_dict()
        if not self.dict_limiter.allow("dict-lookup:" + client):
            raise ApiError(429, "rate_limited", "查询过于频繁，请稍后再试")
        return store.lookup(word, allow_lemma=not exact)

    def dict_lookup_many(self, body: dict[str, Any], client: str) -> dict[str, Any]:
        store = self._require_dict()
        if not self.dict_limiter.allow("dict-batch:" + client):
            raise ApiError(429, "rate_limited", "查询过于频繁，请稍后再试")
        return store.lookup_many(body.get("words"), exact=bool(body.get("exact")))

    def dict_search(
        self, query: Any, mode: Any, limit: Any, client: str
    ) -> dict[str, Any]:
        store = self._require_dict()
        if not self.dict_search_limiter.allow("dict-search:" + client):
            raise ApiError(429, "rate_limited", "搜索过于频繁，请稍后再试")
        return store.search(query, str(mode or "auto"), int(limit or 80))

    def dict_changes(self, since: Any, limit: Any, client: str) -> dict[str, Any]:
        store = self._require_dict()
        if not self.dict_limiter.allow("dict-changes:" + client):
            raise ApiError(429, "rate_limited", "请求过于频繁，请稍后再试")
        return store.changes(since, limit)

    def _require_dict_admin(
        self, admin_token: str = "", account_token: str = ""
    ) -> None:
        """Accept either the legacy admin token or an administrator account."""
        store = self._require_dict()
        if admin_token:
            store.check_admin(admin_token)
            return
        if not account_token:
            raise ApiError(401, "admin_unauthorized", "需要管理员账号或管理员令牌")
        row = self.db.user_for_token(account_token)
        if not int(row["is_admin"]):
            raise ApiError(403, "admin_required", "当前账号不是管理员")

    def dict_put(
        self,
        token: str,
        body: dict[str, Any],
        client: str,
        account_token: str = "",
    ) -> dict[str, Any]:
        store = self._require_dict()
        self._require_dict_admin(token, account_token)
        if not self.dict_write_limiter.allow("dict-write:" + client):
            raise ApiError(429, "rate_limited", "写入过于频繁，请稍后再试")
        return store.upsert(body.get("entries"), replace=bool(body.get("replace")))

    def dict_delete(
        self,
        token: str,
        body: dict[str, Any],
        client: str,
        account_token: str = "",
    ) -> dict[str, Any]:
        store = self._require_dict()
        self._require_dict_admin(token, account_token)
        if not self.dict_write_limiter.allow("dict-delete:" + client):
            raise ApiError(429, "rate_limited", "写入过于频繁，请稍后再试")
        return store.delete(body.get("words"))

    def dict_admin_entry(
        self,
        word: Any,
        token: str,
        client: str,
        account_token: str = "",
    ) -> dict[str, Any]:
        store = self._require_dict()
        self._require_dict_admin(token, account_token)
        if not self.dict_limiter.allow("dict-admin-entry:" + client):
            raise ApiError(429, "rate_limited", "查询过于频繁，请稍后再试")
        return store.admin_entry(word)

    # -- invite management (administrator) --------------------------------
    def _require_admin(
        self, admin_token: str = "", account_token: str = ""
    ) -> sqlite3.Row | None:
        """Accept the legacy dictionary admin token or an administrator account."""
        if admin_token:
            store = self._require_dict()
            store.check_admin(admin_token)
            return None
        if not account_token:
            raise ApiError(401, "unauthorized", "需要管理员账号登录")
        row = self.db.user_for_token(account_token)
        if not int(row["is_admin"]):
            raise ApiError(403, "admin_required", "当前账号不是管理员")
        return row

    def admin_invites(self, account_token: str = "", admin_token: str = "") -> dict[str, Any]:
        self._require_admin(admin_token, account_token)
        return {"invites": self.db.invite_status()}

    def admin_rotate_invite(
        self,
        body: dict[str, Any],
        client: str,
        account_token: str = "",
        admin_token: str = "",
    ) -> dict[str, Any]:
        row = self._require_admin(admin_token, account_token)
        if not self.admin_limiter.allow("admin-invite:" + client):
            raise ApiError(429, "rate_limited", "操作过于频繁，请稍后再试")
        actor = str(row["username"]) if row is not None else "admin-token"
        kind = body.get("kind")
        code = body.get("code")
        if code is None or str(code).strip() == "":
            result = self.db.generate_invite(kind, actor)
        else:
            result = self.db.rotate_invite(kind, code, actor)
        result["invites"] = self.db.invite_status()
        return result

    def register(self, body: dict[str, Any]) -> dict[str, Any]:
        return self.db.register(body.get("username"), body.get("password"), body.get("invite"))

    def login(self, body: dict[str, Any]) -> dict[str, Any]:
        return self.db.login(body.get("username"), body.get("password"))

    def me(self, token: str) -> dict[str, Any]:
        row = self.db.user_for_token(token)
        return self.db.me(int(row["id"]))

    def delete_account(self, token: str) -> dict[str, Any]:
        row = self.db.user_for_token(token)
        self.db.delete_account(int(row["id"]))
        return {"ok": True}

    def logout(self, token: str) -> dict[str, Any]:
        self.db.logout(token)
        return {"ok": True}

    def push(self, token: str, body: dict[str, Any]) -> dict[str, Any]:
        row = self.db.user_for_token(token)
        body["device_id"] = _clean_text(body.get("device_id"), 64)
        return self.db.push(int(row["id"]), body)

    def pull(self, token: str, since: int, limit: int) -> dict[str, Any]:
        row = self.db.user_for_token(token)
        return self.db.pull(int(row["id"]), since, limit)

    def checkins(self, token: str) -> dict[str, Any]:
        row = self.db.user_for_token(token)
        return self.db.checkins(int(row["id"]))

    def push_checkins(self, token: str, body: dict[str, Any]) -> dict[str, Any]:
        row = self.db.user_for_token(token)
        return self.db.push_checkins(int(row["id"]), body.get("days"))


class Handler(BaseHTTPRequestHandler):
    server_version = "EngHelperSync/1.0"
    protocol_version = "HTTP/1.1"

    # -- plumbing ---------------------------------------------------------
    @property
    def app(self) -> SyncApp:
        return self.server.app  # type: ignore[attr-defined]

    def log_message(self, fmt: str, *args: Any) -> None:
        sys.stderr.write("%s %s\n" % (self.log_date_time_string(), fmt % args))

    def _send(self, status: int, payload: dict[str, Any]) -> None:
        body = _json(payload)
        encoding = ""
        if len(body) > 512 and "gzip" in (self.headers.get("Accept-Encoding") or "").lower():
            body = gzip.compress(body, compresslevel=6)
            encoding = "gzip"
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "Authorization, Content-Type, Content-Encoding, X-Enghelper-Admin")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("X-Content-Type-Options", "nosniff")
        if encoding:
            self.send_header("Content-Encoding", encoding)
        self.end_headers()
        self.wfile.write(body)

    def _error(self, exc: ApiError) -> None:
        self._send(exc.status, {"error": exc.message, "code": exc.code})

    def _token(self) -> str:
        header = self.headers.get("Authorization") or ""
        if not header.lower().startswith("bearer "):
            raise ApiError(401, "unauthorized", "缺少登录凭证")
        return header[7:].strip()

    def _optional_token(self) -> str:
        header = self.headers.get("Authorization") or ""
        if not header.lower().startswith("bearer "):
            return ""
        return header[7:].strip()

    def _admin_token(self) -> str:
        return (self.headers.get("X-Enghelper-Admin") or "").strip()

    @staticmethod
    def _query_value(query: dict[str, list[str]], name: str, default: str = "") -> str:
        return (query.get(name) or [default])[0]

    def _body(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length") or 0)
        if length < 0 or length > MAX_BODY_BYTES:
            raise ApiError(413, "body_too_large", "请求体过大")
        raw = self.rfile.read(length) if length else b""
        if (self.headers.get("Content-Encoding") or "").lower() == "gzip":
            try:
                raw = gzip.decompress(raw)
            except OSError as exc:
                raise ApiError(400, "bad_gzip", "gzip 解压失败") from exc
            if len(raw) > MAX_BODY_BYTES:
                raise ApiError(413, "body_too_large", "解压后的请求体过大")
        if not raw:
            return {}
        try:
            data = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ApiError(400, "bad_json", "JSON 格式错误") from exc
        if not isinstance(data, dict):
            raise ApiError(400, "bad_json", "请求体必须是 JSON 对象")
        return data

    def _client_ip(self) -> str:
        forwarded = (self.headers.get("X-Forwarded-For") or "").split(",")[0].strip()
        return forwarded or self.client_address[0]

    # -- routes -----------------------------------------------------------
    def do_OPTIONS(self) -> None:  # noqa: N802
        self.send_response(HTTPStatus.NO_CONTENT)
        self.send_header("Content-Length", "0")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "Authorization, Content-Type, Content-Encoding, X-Enghelper-Admin")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.end_headers()

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        path = parsed.path.rstrip("/") or "/"
        query = parse_qs(parsed.query)
        try:
            if path == "/health":
                self._send(200, self.app.health())
                return
            if path == "/api/v1/dict/meta":
                self._send(200, self.app.dict_meta(self._client_ip()))
                return
            if path == "/api/v1/dict/lookup":
                word = self._query_value(query, "word")
                exact = self._query_value(query, "exact", "").lower() in ("1", "true", "yes")
                self._send(200, self.app.dict_lookup(word, self._client_ip(), exact))
                return
            if path == "/api/v1/dict/search":
                self._send(
                    200,
                    self.app.dict_search(
                        self._query_value(query, "q"),
                        self._query_value(query, "mode", "auto"),
                        self._query_value(query, "limit", "80"),
                        self._client_ip(),
                    ),
                )
                return
            if path == "/api/v1/dict/admin/entry":
                self._send(
                    200,
                    self.app.dict_admin_entry(
                        self._query_value(query, "word"),
                        self._admin_token(),
                        self._client_ip(),
                        self._optional_token(),
                    ),
                )
                return
            if path == "/api/v1/admin/invites":
                self._send(
                    200,
                    self.app.admin_invites(self._optional_token(), self._admin_token()),
                )
                return
            if path == "/api/v1/dict/changes":
                self._send(
                    200,
                    self.app.dict_changes(
                        self._query_value(query, "since", "0"),
                        self._query_value(query, "limit", str(DICT_MAX_CHANGES)),
                        self._client_ip(),
                    ),
                )
                return
            if path == "/api/v1/me":
                self._send(200, self.app.me(self._token()))
                return
            if path == "/api/v1/sync/pull":
                since = int(self._query_value(query, "since", "0") or 0)
                limit = int(self._query_value(query, "limit", str(DEFAULT_PULL_LIMIT)))
                self._send(200, self.app.pull(self._token(), since, limit))
                return
            if path == "/api/v1/checkins":
                self._send(200, self.app.checkins(self._token()))
                return
            raise ApiError(404, "not_found", "接口不存在")
        except ApiError as exc:
            self._error(exc)
        except ValueError:
            self._send(400, {"error": "参数格式错误", "code": "bad_query"})
        except Exception as exc:  # noqa: BLE001 - never leak a traceback to clients
            self.log_message("internal error: %s", exc)
            self._send(500, {"error": "服务器内部错误", "code": "internal"})

    def do_POST(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        path = parsed.path.rstrip("/") or "/"
        try:
            # Consume the body exactly once for *every* POST, including
            # logout/delete/unknown routes.  Leaving "{}" in the socket makes
            # the next keep-alive request start with "{}POST ..." and the
            # client sees an HTML 501 instead of JSON.
            body = self._body()
            if path == "/api/v1/dict/lookup":
                self._send(
                    200,
                    self.app.dict_lookup_many(body, self._client_ip()),
                )
                return
            if path == "/api/v1/dict/entries":
                self._send(
                    200,
                    self.app.dict_put(
                        self._admin_token(),
                        body,
                        self._client_ip(),
                        self._optional_token(),
                    ),
                )
                return
            if path == "/api/v1/dict/delete":
                self._send(
                    200,
                    self.app.dict_delete(
                        self._admin_token(),
                        body,
                        self._client_ip(),
                        self._optional_token(),
                    ),
                )
                return
            if path == "/api/v1/admin/invites":
                self._send(
                    200,
                    self.app.admin_rotate_invite(
                        body,
                        self._client_ip(),
                        self._optional_token(),
                        self._admin_token(),
                    ),
                )
                return
            if path == "/api/v1/register":
                if not self.app.limiter.allow("register:" + self._client_ip()):
                    raise ApiError(429, "rate_limited", "请求过于频繁，请稍后再试")
                self._send(200, self.app.register(body))
                return
            if path == "/api/v1/login":
                if not self.app.limiter.allow("login:" + self._client_ip()):
                    raise ApiError(429, "rate_limited", "请求过于频繁，请稍后再试")
                self._send(200, self.app.login(body))
                return
            if path == "/api/v1/logout":
                self._send(200, self.app.logout(self._token()))
                return
            if path == "/api/v1/account/delete":
                self._send(200, self.app.delete_account(self._token()))
                return
            if path == "/api/v1/sync/push":
                self._send(200, self.app.push(self._token(), body))
                return
            if path == "/api/v1/checkins":
                self._send(200, self.app.push_checkins(self._token(), body))
                return
            raise ApiError(404, "not_found", "接口不存在")
        except ApiError as exc:
            self._error(exc)
        except Exception as exc:  # noqa: BLE001
            self.log_message("internal error: %s", exc)
            self._send(500, {"error": "服务器内部错误", "code": "internal"})


class SyncHTTPServer(ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request: Any, client_address: Any) -> None:
        import sys

        exc = sys.exc_info()[1]
        if isinstance(exc, ConnectionResetError):
            return  # mobile/desktop dropped an idle keep-alive socket
        super().handle_error(request, client_address)


def load_admin_token(token_file: Path | str | None) -> str:
    if token_file:
        path = Path(token_file)
        if path.is_file():
            try:
                return path.read_text(encoding="utf-8").strip()
            except OSError as exc:
                sys.stderr.write(f"dict: cannot read admin token file: {exc}\n")
    return os.environ.get("ENGHELPER_DICT_ADMIN_TOKEN", "").strip()


def _tls_context(cert: Path | str, key: Path | str) -> ssl.SSLContext:
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.load_cert_chain(str(cert), str(key))
    return context


def make_server(
    host: str,
    port: int,
    db_path: Path | str,
    *,
    tls_cert: Path | str | None = None,
    tls_key: Path | str | None = None,
    tls_alt_cert: Path | str | None = None,
    tls_alt_key: Path | str | None = None,
    tls_alt_names: str = "",
    dict_db: Path | str | None = None,
    dict_overlay: Path | str | None = None,
    dict_admin_token_file: Path | str | None = None,
) -> ThreadingHTTPServer:
    dict_store = None
    if dict_db:
        dict_store = DictStore(
            dict_db,
            dict_overlay,
            admin_token=load_admin_token(dict_admin_token_file),
        )
        info = dict_store.meta()
        sys.stderr.write(
            f"dict: base={dict_store.base_path} overlay={dict_store.overlay_path} "
            f"version={info['version']} entries={info['entries']}\n"
        )
    app = SyncApp(Database(db_path), dict_store)
    httpd = SyncHTTPServer((host, port), Handler)
    httpd.daemon_threads = True
    httpd.app = app  # type: ignore[attr-defined]
    if tls_cert and tls_key:
        context = _tls_context(tls_cert, tls_key)
        alt_names = {n.strip().lower() for n in str(tls_alt_names).split(",") if n.strip()}
        if tls_alt_cert and tls_alt_key and alt_names:
            # Keep the old certificate as the default (legacy clients connect to
            # the bare IP and send no SNI); switch to the domain certificate
            # only when the client names one of the configured hosts.
            alt_context = _tls_context(tls_alt_cert, tls_alt_key)

            def _pick_cert(sslobj, server_name, _context):
                if server_name and server_name.lower() in alt_names:
                    sslobj.context = alt_context
                return None

            context.sni_callback = _pick_cert
        httpd.socket = context.wrap_socket(httpd.socket, server_side=True)
    return httpd


def main(argv: list[str] | None = None) -> int:
    global ADMIN_INVITE_HASH, INVITE_HASH
    parser = argparse.ArgumentParser(description="EngHelper 同步服务端")
    parser.add_argument("--host", default=os.environ.get("ENGHELPER_SYNC_HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("ENGHELPER_SYNC_PORT", "8787")))
    parser.add_argument("--db", default=os.environ.get("ENGHELPER_SYNC_DB", "enghelper-sync.db"))
    parser.add_argument("--invite-hash", default=INVITE_HASH, help="覆盖内置口令哈希（测试/自建时使用）")
    parser.add_argument(
        "--admin-invite-hash",
        default=ADMIN_INVITE_HASH,
        help="管理员口令哈希；使用该口令注册的账号自动成为管理员",
    )
    parser.add_argument("--tls-cert", default=os.environ.get("ENGHELPER_TLS_CERT", ""))
    parser.add_argument("--tls-key", default=os.environ.get("ENGHELPER_TLS_KEY", ""))
    parser.add_argument(
        "--tls-alt-cert",
        default=os.environ.get("ENGHELPER_TLS_ALT_CERT", ""),
        help="按 SNI 切换的第二张证书（域名连接使用）",
    )
    parser.add_argument("--tls-alt-key", default=os.environ.get("ENGHELPER_TLS_ALT_KEY", ""))
    parser.add_argument(
        "--tls-alt-name",
        default=os.environ.get("ENGHELPER_TLS_ALT_NAME", ""),
        help="使用第二张证书的 SNI 主机名，逗号分隔",
    )
    parser.add_argument(
        "--dict-db",
        default=os.environ.get("ENGHELPER_DICT_DB", ""),
        help="完整 ECDICT SQLite（只读）；不填则不启用云端词典",
    )
    parser.add_argument(
        "--dict-overlay",
        default=os.environ.get("ENGHELPER_DICT_OVERLAY", ""),
        help="云端词典覆盖/墓碑库；默认放在 --dict-db 旁边",
    )
    parser.add_argument(
        "--dict-admin-token-file",
        default=os.environ.get("ENGHELPER_DICT_ADMIN_TOKEN_FILE", ""),
        help="管理员令牌文件（用于远程增删改）",
    )
    args = parser.parse_args(argv)
    INVITE_HASH = args.invite_hash
    ADMIN_INVITE_HASH = str(args.admin_invite_hash or "").strip().lower()

    httpd = make_server(
        args.host,
        args.port,
        args.db,
        tls_cert=args.tls_cert or None,
        tls_key=args.tls_key or None,
        tls_alt_cert=args.tls_alt_cert or None,
        tls_alt_key=args.tls_alt_key or None,
        tls_alt_names=args.tls_alt_name,
        dict_db=args.dict_db or None,
        dict_overlay=args.dict_overlay or None,
        dict_admin_token_file=args.dict_admin_token_file or None,
    )
    scheme = "https" if args.tls_cert else "http"
    print(f"EngHelper sync server listening on {scheme}://{args.host}:{args.port}  db={args.db}", flush=True)
    try:
        httpd.serve_forever(poll_interval=0.5)
    except KeyboardInterrupt:
        print("\nbye", flush=True)
    finally:
        httpd.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
