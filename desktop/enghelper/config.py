"""Application configuration stored in a single JSON file.

Secrets (API keys) live only in ``config.json`` which is git-ignored and
written with mode 0600.  ``config.example.json`` is the tracked template.
"""

from __future__ import annotations

import copy
import json
import os
import re
import tempfile
from pathlib import Path
from typing import Any


def _project_root() -> Path:
    """Repository root for a source checkout, the code root otherwise.

    Sources live in ``<repo>/desktop/enghelper`` while ``data/`` and
    ``config.json`` stay at the repository root.  Installed builds get their
    paths from the environment (see packaging/enghelper), so the fallback only
    keeps the package directory self-contained.
    """
    code_root = Path(__file__).resolve().parent.parent
    repo_root = code_root.parent
    if (repo_root / "data").is_dir() or (repo_root / "mobile").is_dir():
        return repo_root
    return code_root


PROJECT_ROOT = _project_root()


def _env_path(name: str, fallback: Path) -> Path:
    raw = os.environ.get(name, "").strip()
    return Path(raw).expanduser() if raw else fallback


# The DEB launcher points these at the user's XDG directories and at the
# read-only dictionary under /usr/share.  A plain checkout keeps the old
# project-relative behaviour.
CONFIG_PATH = _env_path("ENGHELPER_CONFIG", PROJECT_ROOT / "config.json")
DATA_ROOT = _env_path("ENGHELPER_DATA_DIR", PROJECT_ROOT)
DEFAULT_ECDICT = os.environ.get("ENGHELPER_ECDICT", "").strip() or "data/ecdict.db"
DEFAULT_OCR_DIR = (
    os.environ.get("ENGHELPER_OCR_DIR", "").strip() or "data/ocr/ppocr"
)
DEFAULT_PHRASES_DIR = (
    os.environ.get("ENGHELPER_PHRASES_DIR", "").strip() or "data/phrases"
)

DEFAULT_PROVIDER = {
    "label": "",
    "chat_base_url": "",
    "models_url": "",
    "api_key": "",
    "model": "",
    "extra_headers": {},
}

DEFAULT_PROVIDERS: dict[str, dict[str, Any]] = {
    "deepseek": {
        "label": "DeepSeek",
        "chat_base_url": "https://api.deepseek.com/v1",
        "models_url": "https://api.deepseek.com/v1/models",
        "api_key": "",
        "model": "deepseek-chat",
        "extra_headers": {},
    },
    "opencode_go": {
        "label": "OpenCode Go",
        "chat_base_url": "https://opencode.ai/inference/go/openai/v1",
        "models_url": "https://opencode.ai/inference/go/v1/models",
        "api_key": "",
        "model": "deepseek-v4.1-flash",
        "extra_headers": {"x-opencode-session": ""},
    },
    "custom": {
        "label": "自定义 (OpenAI 兼容)",
        "chat_base_url": "",
        "models_url": "",
        "api_key": "",
        "model": "",
        "extra_headers": {},
    },
}

DEFAULTS: dict[str, Any] = {
    "ecdict_db": DEFAULT_ECDICT,
    "wordbook_dir": "data/wordbooks",
    "phrases_dir": DEFAULT_PHRASES_DIR,
    "account_file": "data/account.json",
    "sync_file": "data/sync.json",
    "current_wordbook": "",
    "ocr": {
        # Local PP-OCRv6_tiny recognition is the default engine (same as Android).
        # Cloud (Baidu) OCR stays disabled unless the user opts in.
        "engine": "local",
        "cloud_enabled": False,
        "local": {
            "model_dir": DEFAULT_OCR_DIR,
            "threads": 4,
        },
        "app_id": "",
        "api_key": "",
        "secret_key": "",
        "mode": "handwriting",
        "detect_direction": True,
        "timeout": 45,
    },
    "ai": {
        "active_provider": "deepseek",
        "timeout": 120,
        "proxy": "",
        "system_prompt": "",
        "translate_direction": "en2zh",
        "providers": copy.deepcopy(DEFAULT_PROVIDERS),
    },
    "ui": {
        "filter_stopwords": True,
        "window_geometry": "",
        "last_dir": "",
    },
}


class ConfigError(RuntimeError):
    """Raised when the configuration file cannot be parsed."""


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    """Merge ``override`` into ``base`` recursively (dicts only)."""
    result = copy.deepcopy(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = _deep_merge(result[key], value)
        else:
            result[key] = copy.deepcopy(value)
    return result


def _resolve(path_value: str | os.PathLike[str]) -> Path:
    """Resolve a config path: absolute stays, relative resolves to the data root."""
    path = Path(path_value).expanduser()
    return path if path.is_absolute() else (DATA_ROOT / path)


def atomic_write_json(path: Path, data: Any, mode: int | None = None) -> None:
    """Write JSON atomically, optionally restricting permissions."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=2)
            fh.write("\n")
        if mode is not None:
            os.chmod(tmp_path, mode)
        os.replace(tmp_path, path)
    finally:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)


def safe_filename(name: str) -> str:
    """Turn a human wordbook name into a filesystem-safe stem."""
    stem = re.sub(r"[\\/:*?\"<>|\r\n\t]+", "_", name).strip().strip(".")
    stem = re.sub(r"\s+", " ", stem)
    return stem or "wordbook"


class Config:
    """Typed accessor over ``config.json`` with defaults and dot paths."""

    def __init__(self, path: Path | str | None = None, *, create: bool = True) -> None:
        self.path = Path(path) if path is not None else CONFIG_PATH
        self.data: dict[str, Any] = copy.deepcopy(DEFAULTS)
        self.dirty = False
        if self.path.exists():
            try:
                raw = json.loads(self.path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as exc:
                raise ConfigError(f"无法读取配置文件 {self.path}: {exc}") from exc
            if not isinstance(raw, dict):
                raise ConfigError(f"配置文件 {self.path} 顶层必须是 JSON 对象")
            self.data = _deep_merge(DEFAULTS, raw)
        elif create:
            self.save()

    # -- generic access -------------------------------------------------
    def get(self, dotted: str, default: Any = None) -> Any:
        node: Any = self.data
        for part in dotted.split("."):
            if not isinstance(node, dict) or part not in node:
                return default
            node = node[part]
        return node

    def set(self, dotted: str, value: Any) -> None:
        parts = dotted.split(".")
        node = self.data
        for part in parts[:-1]:
            child = node.get(part)
            if not isinstance(child, dict):
                child = {}
                node[part] = child
            node = child
        node[parts[-1]] = value
        self.dirty = True

    # -- concrete paths --------------------------------------------------
    @property
    def ecdict_db(self) -> Path:
        return _resolve(self.get("ecdict_db", "data/ecdict.db"))

    @property
    def wordbook_dir(self) -> Path:
        return _resolve(self.get("wordbook_dir", "data/wordbooks"))

    @property
    def phrases_dir(self) -> Path:
        """Directory with the generated ``phrases.json`` / ``lemmas.json``.

        Shipped read-only next to the dictionary in packaged builds
        (``ENGHELPER_PHRASES_DIR``); missing files only disable phrase
        candidates, they never block startup.
        """
        return _resolve(self.get("phrases_dir", DEFAULT_PHRASES_DIR))

    @property
    def ocr_model_dir(self) -> Path:
        """Directory holding the local PP-OCR model files.

        Older config files point at the retired PyLaia directory; fall back to
        the shipped default when the configured folder has no PP-OCR files.
        """
        raw = self.get("ocr.local.model_dir", DEFAULT_OCR_DIR)
        candidate = _resolve(raw)
        required = ("det.onnx", "rec.onnx", "ppocr_keys.txt")
        if all((candidate / name).is_file() for name in required):
            return candidate
        fallback = _resolve(DEFAULT_OCR_DIR)
        if all((fallback / name).is_file() for name in required):
            return fallback
        return candidate

    def ocr_engine(self) -> str:
        """Active OCR engine, falling back to the local model when needed."""
        engine = str(self.get("ocr.engine", "local") or "local").lower()
        if engine == "baidu" and not bool(self.get("ocr.cloud_enabled", False)):
            return "local"
        return engine if engine in ("local", "baidu") else "local"

    @property
    def _private_root(self) -> Path:
        # In a DEB install the launcher sets ENGHELPER_DATA_DIR; keeping the
        # account/token files there is cleaner than nesting them in ~/.config.
        return DATA_ROOT if os.environ.get("ENGHELPER_DATA_DIR") else self.path.parent

    @property
    def account_path(self) -> Path:
        """Local account file, resolved next to the config or in the data dir."""
        raw = Path(str(self.get("account_file", "data/account.json"))).expanduser()
        return raw if raw.is_absolute() else (self._private_root / raw)

    @property
    def sync_path(self) -> Path:
        """Sync state/token file, resolved next to the config or in the data dir."""
        raw = Path(str(self.get("sync_file", "data/sync.json"))).expanduser()
        return raw if raw.is_absolute() else (self._private_root / raw)

    # -- providers -------------------------------------------------------
    def providers(self) -> dict[str, dict[str, Any]]:
        merged: dict[str, dict[str, Any]] = {}
        raw = self.get("ai.providers", {}) or {}
        for name, preset in DEFAULT_PROVIDERS.items():
            item = _deep_merge(preset, raw.get(name) if isinstance(raw.get(name), dict) else {})
            merged[name] = item
        # Keep any extra user-defined providers as-is.
        for name, item in raw.items():
            if name not in merged and isinstance(item, dict):
                merged[name] = _deep_merge(DEFAULT_PROVIDER, item)
        return merged

    def active_provider_key(self) -> str:
        key = str(self.get("ai.active_provider", "deepseek") or "deepseek")
        return key if key in self.providers() else "deepseek"

    def active_provider(self) -> dict[str, Any]:
        providers = self.providers()
        return providers[self.active_provider_key()]

    def ocr_settings(self) -> dict[str, Any]:
        return dict(self.get("ocr", {}) or {})

    def save(self) -> None:
        atomic_write_json(self.path, self.data, mode=0o600)
        self.dirty = False
