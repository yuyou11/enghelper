"""Personal wordbooks: one portable JSON file per wordbook."""

from __future__ import annotations

import copy
import csv
import json
import os
import tempfile
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable

from .config import safe_filename

FORMAT = "enghelper.wordbook"
VERSION = 1


def now_iso() -> str:
    return datetime.now().replace(microsecond=0).isoformat(sep=" ")


@dataclass
class WordEntry:
    """A single word in a personal wordbook."""

    word: str
    phonetic: str = ""
    translation: str = ""
    definition: str = ""
    tag: str = ""
    source: str = "手动"
    note: str = ""
    added_at: str = field(default_factory=now_iso)
    updated_at: str = ""
    mastered: bool = False

    def __post_init__(self) -> None:
        # Older wordbooks only had added_at; treat it as the last change.
        if not self.updated_at:
            self.updated_at = self.added_at

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "WordEntry":
        known = {field_name for field_name in cls.__dataclass_fields__}  # type: ignore[attr-defined]
        values = {key: value for key, value in data.items() if key in known}
        if not values.get("updated_at"):
            values["updated_at"] = values.get("added_at") or now_iso()
        return cls(**values)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    def touch(self) -> None:
        """Mark this entry as changed at the current second."""
        self.updated_at = now_iso()

    @property
    def key(self) -> str:
        return self.word.strip().lower()


class WordbookError(RuntimeError):
    """Raised for invalid or unreadable wordbook files."""


class Wordbook:
    """A JSON-backed wordbook with an in-memory index."""

    def __init__(self, path: Path, data: dict[str, Any]) -> None:
        self.path = path
        self.id: str = str(data.get("id") or uuid.uuid4().hex)
        self.created_at: str = str(data.get("created_at") or now_iso())
        self.name: str = str(data.get("name") or path.stem)
        self.entries: list[WordEntry] = []
        self._index: dict[str, int] = {}
        for item in data.get("entries", []):
            if not isinstance(item, dict) or not str(item.get("word", "")).strip():
                continue
            entry = WordEntry.from_dict(item)
            self._index.setdefault(entry.key, len(self.entries))
            self.entries.append(entry)

    # -- serialisation ---------------------------------------------------
    def to_dict(self) -> dict[str, Any]:
        return {
            "format": FORMAT,
            "version": VERSION,
            "id": self.id,
            "name": self.name,
            "created_at": self.created_at,
            "updated_at": now_iso(),
            "entries": [entry.to_dict() for entry in self.entries],
        }

    def save(self, path: Path | None = None) -> None:
        target = path or self.path
        target.parent.mkdir(parents=True, exist_ok=True)
        atomic_write(target, self.to_dict())

    # -- editing ---------------------------------------------------------
    def __len__(self) -> int:
        return len(self.entries)

    def has(self, word: str) -> bool:
        return word.strip().lower() in self._index

    def get_entry(self, word: str) -> WordEntry | None:
        index = self._index.get(word.strip().lower())
        return self.entries[index] if index is not None else None

    def add(self, entry: WordEntry, *, overwrite: bool = False) -> bool:
        """Add one entry. Returns False when the word already exists."""
        if not entry.updated_at:
            entry.touch()
        key = entry.key
        if key in self._index:
            if not overwrite:
                return False
            self.entries[self._index[key]] = entry
            return True
        self._index[key] = len(self.entries)
        self.entries.append(entry)
        return True

    def add_many(
        self, entries: Iterable[WordEntry], *, overwrite: bool = False
    ) -> tuple[list[WordEntry], list[str]]:
        added: list[WordEntry] = []
        skipped: list[str] = []
        for entry in entries:
            if self.add(entry, overwrite=overwrite):
                added.append(entry)
            else:
                skipped.append(entry.word)
        return added, skipped

    def remove(self, word: str) -> bool:
        key = word.strip().lower()
        index = self._index.pop(key, None)
        if index is None:
            return False
        self.entries.pop(index)
        self._reindex()
        return True

    def set_mastered(self, word: str, mastered: bool = True) -> bool:
        index = self._index.get(word.strip().lower())
        if index is None:
            return False
        entry = self.entries[index]
        entry.mastered = mastered
        entry.touch()
        return True

    def _reindex(self) -> None:
        self._index = {entry.key: index for index, entry in enumerate(self.entries)}

    # -- statistics ------------------------------------------------------
    def stats(self) -> dict[str, int]:
        mastered = sum(1 for entry in self.entries if entry.mastered)
        return {"total": len(self.entries), "mastered": mastered, "learning": len(self.entries) - mastered}

    def filter(self, text: str, state: str = "all") -> list[WordEntry]:
        needle = (text or "").strip().lower()
        result: list[WordEntry] = []
        for entry in self.entries:
            if state == "mastered" and not entry.mastered:
                continue
            if state == "learning" and entry.mastered:
                continue
            if needle and needle not in entry.word.lower() and needle not in entry.translation.lower():
                continue
            result.append(entry)
        return result


def atomic_write(path: Path, data: dict[str, Any]) -> None:
    fd, tmp_name = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(data, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
        os.replace(tmp_path, path)
    finally:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)


def _parse_wordbook_file(path: Path) -> dict[str, Any]:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise WordbookError(f"无法读取单词库 {path.name}: {exc}") from exc
    if not isinstance(raw, dict) or not isinstance(raw.get("entries", []), list):
        raise WordbookError(f"{path.name} 不是有效的单词库文件")
    fmt = raw.get("format")
    if fmt and fmt != FORMAT:
        raise WordbookError(f"{path.name} 的格式标记为 {fmt!r}，不是 EngHelper 单词库")
    return raw


class WordbookStore:
    """Manages every wordbook file inside one directory."""

    def __init__(self, directory: Path | str) -> None:
        self.directory = Path(directory)
        self.directory.mkdir(parents=True, exist_ok=True)
        self._books: dict[str, Wordbook] = {}
        self._by_id: dict[str, Wordbook] = {}
        self.errors: list[str] = []
        self.reload()

    # -- discovery -------------------------------------------------------
    def reload(self) -> list[Wordbook]:
        self._books.clear()
        self._by_id.clear()
        self.errors.clear()
        for path in sorted(self.directory.glob("*.json")):
            try:
                data = _parse_wordbook_file(path)
            except WordbookError as exc:
                self.errors.append(str(exc))
                continue
            name = str(data.get("name") or path.stem)
            # Name collisions cannot happen via create(); fall back to stem.
            if name in self._books:
                name = path.stem
            book = Wordbook(path, data)
            if book.id in self._by_id:
                # Duplicated files (manual copies) must not share an identity.
                book.id = uuid.uuid4().hex
                book.save()
            elif not data.get("id"):
                # Persist a stable identity for existing wordbooks exactly once.
                book.save()
            self._books[name] = book
            self._by_id[book.id] = book
        return list(self._books.values())

    def names(self) -> list[str]:
        return sorted(self._books)

    def get(self, name: str) -> Wordbook | None:
        return self._books.get(name)

    def get_by_id(self, book_id: str) -> Wordbook | None:
        return self._by_id.get(str(book_id or ""))

    def all_books(self) -> list[Wordbook]:
        return list(self._books.values())

    def __contains__(self, name: object) -> bool:
        return name in self._books

    def __len__(self) -> int:
        return len(self._books)

    # -- creation / import ----------------------------------------------
    def unique_name(self, base: str) -> str:
        name = base.strip() or "单词库"
        if name not in self._books:
            return name
        index = 2
        while f"{name} ({index})" in self._books:
            index += 1
        return f"{name} ({index})"

    def create(
        self,
        name: str,
        *,
        entries: Iterable[WordEntry] | None = None,
        book_id: str | None = None,
    ) -> Wordbook:
        clean = name.strip()
        if not clean:
            raise WordbookError("单词库名称不能为空")
        if clean in self._books:
            raise WordbookError(f"单词库 {clean!r} 已存在")
        if book_id and book_id in self._by_id:
            raise WordbookError(f"单词库 id {book_id!r} 已存在")
        stem = safe_filename(clean)
        path = self.directory / f"{stem}.json"
        counter = 2
        while path.exists():
            path = self.directory / f"{stem} ({counter}).json"
            counter += 1
        book = Wordbook(
            path,
            {
                "format": FORMAT,
                "version": VERSION,
                "id": book_id or uuid.uuid4().hex,
                "name": clean,
                "created_at": now_iso(),
                "entries": [entry.to_dict() for entry in (entries or [])],
            },
        )
        book.save()
        self._books[clean] = book
        self._by_id[book.id] = book
        return book

    def split_unmastered(self, name: str, new_name: str | None = None) -> Wordbook:
        """Move every unmastered entry of ``name`` into a new wordbook."""
        book = self.get(name)
        if book is None:
            raise WordbookError(f"单词库 {name!r} 不存在")
        unmastered = [entry for entry in book.entries if not entry.mastered]
        if not unmastered:
            raise WordbookError("当前词库没有未掌握单词")
        target_name = self.unique_name(new_name or f"{name} · 未掌握")
        target = self.create(
            target_name,
            entries=[WordEntry.from_dict(entry.to_dict()) for entry in unmastered],
        )
        for entry in unmastered:
            book.remove(entry.word)
        book.save()
        return target

    def import_file(self, source: Path | str) -> Wordbook:
        path = Path(source)
        data = _parse_wordbook_file(path)
        requested = str(data.get("name") or path.stem)
        name = self.unique_name(requested)
        book = self.create(name, entries=[WordEntry.from_dict(item) for item in data.get("entries", [])])
        return book

    def delete(self, name: str) -> bool:
        book = self._books.pop(name, None)
        if book is None:
            return False
        self._by_id.pop(book.id, None)
        book.path.unlink(missing_ok=True)
        return True

    def rename(self, old: str, new: str) -> Wordbook:
        book = self._books.get(old)
        if book is None:
            raise WordbookError(f"单词库 {old!r} 不存在")
        new = new.strip()
        if not new:
            raise WordbookError("新名称不能为空")
        if new != old and new in self._books:
            raise WordbookError(f"单词库 {new!r} 已存在")
        if new == old:
            return book
        new_stem = safe_filename(new)
        target = self.directory / f"{new_stem}.json"
        counter = 2
        while target.exists() and target != book.path:
            target = self.directory / f"{new_stem} ({counter}).json"
            counter += 1
        book.name = new
        book.save(target)
        if target != book.path:
            book.path.unlink(missing_ok=True)
        book.path = target
        del self._books[old]
        self._books[new] = book
        self._by_id[book.id] = book
        return book

    def set_book_id(self, book: Wordbook, book_id: str) -> None:
        """Adopt a server-side identity (used when merging the first sync)."""
        book_id = str(book_id or "").strip()
        if not book_id:
            raise WordbookError("单词库 id 不能为空")
        other = self._by_id.get(book_id)
        if other is not None and other is not book:
            raise WordbookError("该同步 id 已被另一个词库使用")
        self._by_id.pop(book.id, None)
        book.id = book_id
        self._by_id[book_id] = book
        book.save()

    def export(self, name: str, destination: Path | str) -> Path:
        book = self._books.get(name)
        if book is None:
            raise WordbookError(f"单词库 {name!r} 不存在")
        target = Path(destination)
        if target.suffix.lower() != ".json":
            target = target.with_suffix(target.suffix + ".json") if target.suffix else target.with_suffix(".json")
        book.save(target)
        return target

    def export_csv(self, name: str, destination: Path | str) -> Path:
        book = self._books.get(name)
        if book is None:
            raise WordbookError(f"单词库 {name!r} 不存在")
        target = Path(destination)
        if target.suffix.lower() != ".csv":
            target = target.with_suffix(".csv")
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("w", encoding="utf-8-sig", newline="") as handle:
            writer = csv.writer(handle)
            writer.writerow(["word", "phonetic", "translation", "tag", "source", "note", "added_at", "mastered"])
            for entry in book.entries:
                writer.writerow(
                    [
                        entry.word,
                        entry.phonetic,
                        entry.translation.replace("\n", " "),
                        entry.tag,
                        entry.source,
                        entry.note,
                        entry.added_at,
                        "1" if entry.mastered else "0",
                    ]
                )
        return target

    def duplicate(self, name: str) -> Wordbook:
        book = self._books.get(name)
        if book is None:
            raise WordbookError(f"单词库 {name!r} 不存在")
        return self.create(self.unique_name(f"{name} 副本"), entries=copy.deepcopy(book.entries))
