"""Local-only account with salted password hashing and avatar storage.

This mirrors the Android build's account model: registration needs a
username, a password and an author-provided invite code.  Everything stays
on this machine; the password is never stored, only a PBKDF2 digest.  The
account file is written with mode 0600 and is git-ignored.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import re
import secrets
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from .config import atomic_write_json

#: SHA-256 of the normalised invite code (same value as the Android build).
INVITE_HASH = "d3ac4022e4cb04497b4ee83549154f3de8339e7e0b31b9f8fa4f68bca9b98d3e"

USERNAME_RE = re.compile(r"^[A-Za-z0-9_\u4e00-\u9fff]{2,20}$")
PBKDF2_ITERATIONS = 120_000
FALLBACK_ITERATIONS = 8_000
MAX_AVATAR_CHARS = 400_000

AVATAR_PRESETS = ["🦊", "🐼", "🐧", "🐨", "🦉", "🐯", "🐳", "🌻"]


def now_iso() -> str:
    return datetime.now().replace(microsecond=0).isoformat(sep=" ")


def now_precise() -> str:
    """Microsecond timestamp used for avatar last-write-wins."""
    return datetime.now().isoformat(sep=" ", timespec="microseconds")


def sha256_hex(text: str) -> str:
    return hashlib.sha256(str(text).encode("utf-8")).hexdigest()


def random_salt() -> str:
    return secrets.token_hex(16)


def normalize_invite(code: str) -> str:
    return re.sub(r"[\s-]", "", str(code or "")).upper()


def invite_matches(code: str, invite_hash: str = INVITE_HASH) -> bool:
    return hmac.compare_digest(sha256_hex(normalize_invite(code)), invite_hash)


def derive_password(password: str, salt: str, algo: str = "pbkdf2") -> str:
    """Derive the stored password digest (PBKDF2-SHA256 or iterated SHA-256)."""
    if algo == "pbkdf2":
        return hashlib.pbkdf2_hmac(
            "sha256",
            str(password).encode("utf-8"),
            str(salt).encode("utf-8"),
            PBKDF2_ITERATIONS,
            dklen=32,
        ).hex()
    digest = sha256_hex(f"{salt}:{password}")
    for _ in range(FALLBACK_ITERATIONS):
        digest = sha256_hex(f"{salt}:{digest}")
    return digest


@dataclass
class Account:
    """One local account record."""

    username: str
    password_hash: str = ""
    password_salt: str = ""
    password_algo: str = "pbkdf2"
    avatar: str = ""
    avatar_updated_at: str = ""
    created_at: str = field(default_factory=now_iso)
    updated_at: str = field(default_factory=now_iso)
    last_login_at: str = ""
    is_admin: bool = False

    def __post_init__(self) -> None:
        if not self.avatar_updated_at:
            self.avatar_updated_at = self.updated_at or self.created_at or now_iso()

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Account":
        known = {name for name in cls.__dataclass_fields__}  # type: ignore[attr-defined]
        return cls(**{key: value for key, value in data.items() if key in known})

    def to_dict(self) -> dict[str, Any]:
        return {
            "username": self.username,
            "password_hash": self.password_hash,
            "password_salt": self.password_salt,
            "password_algo": self.password_algo,
            "avatar": self.avatar,
            "avatar_updated_at": self.avatar_updated_at,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "last_login_at": self.last_login_at,
            "is_admin": bool(self.is_admin),
        }

    @property
    def initial(self) -> str:
        name = str(self.username or "?").strip()
        return (name[:1] or "?").upper()


class AccountError(RuntimeError):
    """Raised when a registration/login/avatar action cannot be completed."""


class AccountStore:
    """Reads and writes ``account.json`` next to the configuration file."""

    def __init__(self, path: Path | str, *, invite_hash: str = INVITE_HASH) -> None:
        self.path = Path(path)
        self._invite_hash = invite_hash
        self._account: Account | None = None
        self._session: dict[str, str] | None = None
        self.load_error = ""
        self._load()

    # -- state -------------------------------------------------------------
    @property
    def account(self) -> Account | None:
        return self._account

    @property
    def session(self) -> dict[str, str] | None:
        return self._session

    def is_logged_in(self) -> bool:
        return bool(self._account and self._session and self._session.get("at"))

    def status_text(self) -> str:
        account = self._account
        if account is None:
            return "未登录 · 点击注册"
        if not account.password_hash:
            return "旧版本机资料 · 待设置密码"
        if self.is_logged_in():
            return f"{account.username} · 已登录"
        return f"{account.username} · 未登录"

    # -- persistence -------------------------------------------------------
    def _load(self) -> None:
        if not self.path.exists():
            return
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            self.load_error = f"无法读取账户文件 {self.path.name}: {exc}"
            return
        if not isinstance(raw, dict):
            self.load_error = f"账户文件 {self.path.name} 格式不正确"
            return
        account = raw.get("account")
        if isinstance(account, dict) and str(account.get("username") or "").strip():
            self._account = Account.from_dict(account)
        session = raw.get("session")
        if isinstance(session, dict) and session.get("at"):
            self._session = {"at": str(session["at"])}

    def save(self) -> None:
        atomic_write_json(
            self.path,
            {
                "account": self._account.to_dict() if self._account else None,
                "session": self._session,
            },
            mode=0o600,
        )

    # -- actions -----------------------------------------------------------
    def register(self, username: str, password: str, invite: str) -> Account:
        username = str(username or "").strip()
        password = str(password or "")
        if not USERNAME_RE.match(username):
            raise AccountError("账号需为 2-20 位字母、数字、中文或下划线")
        if len(password) < 6:
            raise AccountError("密码至少 6 位")
        if not str(invite or "").strip():
            raise AccountError("请输入口令")
        if self._account and self._account.password_hash:
            raise AccountError("本机已有账户，请先删除后再重新注册")
        # The cloud server is the only authority on invite codes: administrators
        # can rotate them at any time, so a hash bundled into the client would
        # reject valid codes.  AccountPage registers through SyncClient, which
        # surfaces the server's 403 "口令不正确" verbatim.
        salt = random_salt()
        algo = "pbkdf2"
        existing = self._account
        self._account = Account(
            username=username,
            password_hash=derive_password(password, salt, algo),
            password_salt=salt,
            password_algo=algo,
            avatar=existing.avatar if existing else "",
            created_at=existing.created_at if existing else now_iso(),
            updated_at=now_iso(),
            last_login_at=now_iso(),
        )
        self._session = {"at": now_iso()}
        self.save()
        return self._account

    def login(self, username: str, password: str) -> Account:
        account = self._account
        if account is None or not account.password_hash:
            raise AccountError("本机还没有账户，请先注册")
        username = str(username or "").strip()
        if not username or not password:
            raise AccountError("请输入账号和密码")
        digest = derive_password(password, account.password_salt, account.password_algo)
        if username.lower() != account.username.lower() or not hmac.compare_digest(
            digest, account.password_hash
        ):
            raise AccountError("账号或密码不正确")
        account.last_login_at = now_iso()
        account.updated_at = now_iso()
        self._session = {"at": now_iso()}
        self.save()
        return account

    def logout(self) -> None:
        self._session = None
        self.save()

    def delete(self) -> None:
        self._account = None
        self._session = None
        self.save()

    def set_avatar(self, value: str) -> None:
        account = self._account
        if account is None:
            raise AccountError("还没有账户，无法设置头像")
        value = str(value or "").strip()
        if len(value) > MAX_AVATAR_CHARS:
            raise AccountError("头像文件太大，请换一张小一点的图片")
        account.avatar = value
        account.avatar_updated_at = now_precise()
        account.updated_at = now_iso()
        self.save()

    def adopt_cloud(self, data: dict[str, Any]) -> Account:
        """Replace the local profile with the authoritative cloud profile."""
        existing = self._account
        username = str(data.get("username") or (existing.username if existing else "")).strip()
        if not username:
            raise AccountError("服务器没有返回账号名")
        server_avatar = str(data.get("avatar") or "")
        server_avatar_at = str(data.get("avatar_updated_at") or "")
        if not server_avatar and not server_avatar_at and existing and existing.avatar:
            # Migrating an old local avatar to a brand-new cloud profile.
            avatar = existing.avatar
            avatar_updated_at = existing.avatar_updated_at or now_precise()
        else:
            avatar = server_avatar
            avatar_updated_at = server_avatar_at or now_precise()
        created_at = str(data.get("created_at") or (existing.created_at if existing else now_iso()))
        self._account = Account(
            username=username,
            avatar=avatar,
            avatar_updated_at=avatar_updated_at,
            created_at=created_at,
            updated_at=now_iso(),
            last_login_at=now_iso(),
            is_admin=bool(data.get("is_admin")),
        )
        self._session = {"at": now_iso()}
        self.save()
        return self._account

    def set_admin(self, is_admin: bool) -> bool:
        """Update the cached administrator flag; returns True when it changed."""
        account = self._account
        if account is None or account.is_admin == bool(is_admin):
            return False
        account.is_admin = bool(is_admin)
        account.updated_at = now_iso()
        self.save()
        return True

    def apply_remote_avatar(self, value: str, updated_at: str = "") -> bool:
        """Apply an avatar received from sync without making it look newer."""
        account = self._account
        if account is None:
            return False
        value = str(value or "").strip()
        if len(value) > MAX_AVATAR_CHARS:
            return False
        account.avatar = value
        account.avatar_updated_at = str(updated_at or now_iso())[:32]
        account.updated_at = now_iso()
        self.save()
        return True
