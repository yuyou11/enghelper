"""Application context shared by every tab: config, dictionary and wordbooks."""

from __future__ import annotations

from typing import Iterable

from PyQt6.QtCore import QObject, pyqtSignal

from ..account import AccountStore
from ..config import Config
from ..dictdb import DictDB
from ..sync_engine import SyncEngine
from ..wordbook import WordEntry, Wordbook, WordbookError, WordbookStore

SOURCE_LOOKUP = "查词"
SOURCE_OCR = "手写识别"
SOURCE_MANUAL = "手动"
SOURCE_TRANSLATE = "AI 翻译"


class AppContext(QObject):
    """Owns long-lived state and emits change notifications."""

    books_changed = pyqtSignal()
    current_changed = pyqtSignal(str)
    book_updated = pyqtSignal()
    settings_changed = pyqtSignal()
    account_changed = pyqtSignal()

    def __init__(self, config: Config) -> None:
        super().__init__()
        self.config = config
        self.store = WordbookStore(config.wordbook_dir)
        self.account = AccountStore(config.account_path)
        self._dict: DictDB | None = None
        self._phrases = None
        self.ensure_current_book()
        self.sync = SyncEngine(self)

    # -- dictionary ------------------------------------------------------
    def dictdb(self) -> DictDB:
        if self._dict is None:
            self._dict = DictDB(self.config.ecdict_db)
        return self._dict

    def phrase_index(self):
        """Loaded OCR phrase lexicon (empty when the generated files are absent)."""
        if self._phrases is None:
            from ..phrases import PhraseIndex

            directory = self.config.phrases_dir
            self._phrases = PhraseIndex.load(
                directory / "phrases.json", directory / "lemmas.json"
            )
        return self._phrases

    def close(self) -> None:
        self.sync.shutdown()
        if self._dict is not None:
            self._dict.close()
            self._dict = None
        self._phrases = None

    # -- wordbooks -------------------------------------------------------
    def current_name(self) -> str:
        return str(self.config.get("current_wordbook") or "")

    def current_book(self) -> Wordbook | None:
        name = self.current_name()
        return self.store.get(name) if name else None

    def ensure_current_book(self) -> Wordbook | None:
        names = self.store.names()
        current = self.current_name()
        if current and current in self.store:
            return self.store.get(current)
        if names:
            self.set_current(names[0], save=True)
            return self.store.get(names[0])
        book = self.store.create("默认词库")
        self.set_current(book.name, save=True)
        self.books_changed.emit()
        return book

    def set_current(self, name: str, *, save: bool = True) -> None:
        if name not in self.store:
            raise WordbookError(f"单词库 {name!r} 不存在")
        self.config.set("current_wordbook", name)
        if save:
            self.config.save()
        self.current_changed.emit(name)

    def refresh_books(self) -> None:
        self.store.reload()
        self.ensure_current_book()
        self.books_changed.emit()

    def add_entries(self, rows: Iterable[dict], source: str) -> tuple[list[str], list[str]]:
        """Add candidate rows (dicts) to the current wordbook. Returns (added, skipped)."""
        book = self.ensure_current_book()
        if book is None:
            raise WordbookError("当前没有可用的单词库")
        entries = [
            WordEntry(
                word=str(row.get("word") or "").strip(),
                phonetic=str(row.get("phonetic") or ""),
                translation=str(row.get("translation") or ""),
                definition=str(row.get("definition") or ""),
                tag=str(row.get("tag") or ""),
                source=str(row.get("source") or source),
                note=str(row.get("note") or ""),
            )
            for row in rows
            if str(row.get("word") or "").strip()
        ]
        added, skipped = book.add_many(entries)
        if added:
            book.save()
            self.book_updated.emit()
        return [entry.word for entry in added], skipped

    def reload_from_config(self) -> None:
        """Apply paths/provider changes without tearing down sync or the UI."""
        if self._dict is not None:
            self._dict.close()
            self._dict = None
        self._phrases = None
        desired = self.config.wordbook_dir
        if self.store.directory != desired:
            self.store = WordbookStore(desired)
        self.ensure_current_book()
        self.books_changed.emit()
        self.settings_changed.emit()
