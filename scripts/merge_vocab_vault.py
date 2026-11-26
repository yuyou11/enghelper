#!/usr/bin/env python3
"""Merge English Vocabulary Vault word books into the local ECDICT database.

Input: the Excel books downloaded by ``scripts/fetch_vocab_vault.py`` into
``data/vault/<tag>/*.xlsx``.  Each book directory maps to one EngHelper exam tag
(zk / gk / cet4 / cet6 / ky / toefl / ielts / gre).

What it does
------------
1. Parse every book (stdlib zipfile + XML reader, no Excel dependency) and pick
   the word / phonetic / definition columns.
2. Merge the per-word tag sets across books.
3. Compare with ``data/ecdict.db``:
   * existing word, missing tag  -> append the tag,
   * existing word, empty field  -> fill phonetic / translation from the vault,
   * unknown word                -> insert a new ECDICT row,
   * track every genuinely new word for the cloud overlay.
4. Write a report and (unless ``--dry-run``) apply the changes inside one
   transaction.  A database backup is written next to it first.

Outputs
-------
* ``data/vault/merge-report.txt``       human readable summary
* ``data/vault/cloud-additions.json``   entries for /api/v1/dict/entries
* ``data/vault/vault-words.tsv``        word -> tags -> phonetic -> translation

Usage
-----
    python3 scripts/merge_vocab_vault.py --dry-run
    python3 scripts/merge_vocab_vault.py --apply

By default only single head words become new entries; the exam books are full of
collocations ("as well as", "repay a loan") that would otherwise bloat the
mobile dictionary.  Pass ``--phrases`` to include them too.  Existing entries
always pick up tags, whether they are single words or phrases.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import sqlite3
import sys
import zipfile
from datetime import datetime
from pathlib import Path
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from enghelper.dictdb import sw_key  # noqa: E402  (stdlib only, no Qt import)

DEFAULT_DB = ROOT / "data" / "ecdict.db"
DEFAULT_VAULT = ROOT / "data" / "vault"

TAG_ORDER = ["zk", "gk", "cet4", "cet6", "ky", "toefl", "ielts", "gre"]
TAG_LABELS = {
    "zk": "中考", "gk": "高考", "cet4": "四级", "cet6": "六级",
    "ky": "考研", "toefl": "托福", "ielts": "雅思", "gre": "GRE",
}
NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
CELL_RE = re.compile(r"^([A-Z]+)")
WORD_RE = re.compile(r"^[A-Za-z][A-Za-z'’-]*(?:\s+[A-Za-z][A-Za-z'’-]*){0,2}$")
CJK_RE = re.compile(r"[\u4e00-\u9fff]")
PHONETIC_RE = re.compile(r"[/\[]([^/\[\]]{1,80})[/\]]")
STRIP_PREFIX_RE = re.compile(r"^\s*(?:\d+[.、)．]\s*|[*•·\-–—]\s*)")

HEADER_WORD = {"word", "单词", "词汇", "英文单词", "词条", "word list"}
HEADER_PHONETIC = {"phonetic", "音标", "ipa", "发音", "国际音标"}
HEADER_DEF = {
    "definition", "释义", "中文释义", "词性及释义", "词义", "解释",
    "中文", "translation", "meaning", "词性", "翻译",
}


def log(message: str) -> None:
    print(message, flush=True)


# --------------------------------------------------------------------- xlsx
def _column_index(cell_ref: str) -> int:
    match = CELL_RE.match(cell_ref or "")
    if not match:
        return -1
    index = 0
    for char in match.group(1):
        index = index * 26 + (ord(char) - ord("A") + 1)
    return index - 1


def read_xlsx(path: Path) -> list[list[str]]:
    """Return the first worksheet as rows of strings (shared/inline strings OK)."""
    with zipfile.ZipFile(path) as archive:
        names = set(archive.namelist())
        shared: list[str] = []
        if "xl/sharedStrings.xml" in names:
            root = ElementTree.fromstring(archive.read("xl/sharedStrings.xml"))
            for item in root.findall(f"{NS}si"):
                shared.append("".join(node.text or "" for node in item.iter(f"{NS}t")))
        sheets = sorted(
            name for name in names
            if re.match(r"xl/worksheets/sheet\d+\.xml$", name)
        )
        if not sheets:
            return []
        root = ElementTree.fromstring(archive.read(sheets[0]))
        rows: list[list[str]] = []
        for row in root.iter(f"{NS}row"):
            values: dict[int, str] = {}
            for cell in row.findall(f"{NS}c"):
                block = cell.get("t")
                if block == "inlineStr":
                    node = cell.find(f"{NS}is")
                    text = "".join(part.text or "" for part in node.iter(f"{NS}t")) if node is not None else ""
                else:
                    node = cell.find(f"{NS}v")
                    text = node.text if node is not None and node.text else ""
                    if block == "s" and text:
                        try:
                            text = shared[int(text)]
                        except (ValueError, IndexError):
                            text = ""
                index = _column_index(cell.get("r", ""))
                if index >= 0 and text:
                    values[index] = text
            if values:
                width = max(values) + 1
                rows.append([values.get(i, "") for i in range(width)])
        return rows


def detect_columns(rows: list[list[str]]) -> tuple[int, int, int, int] | None:
    """Locate (header_row, word_col, phonetic_col, definition_col)."""
    for row_index, row in enumerate(rows[:15]):
        labels = [str(cell or "").strip().lower() for cell in row]
        word_col = next(
            (i for i, label in enumerate(labels) if label in HEADER_WORD), None
        )
        if word_col is None:
            continue
        phonetic_col = next(
            (i for i, label in enumerate(labels) if label in HEADER_PHONETIC), -1
        )
        definition_col = next(
            (i for i, label in enumerate(labels) if label in HEADER_DEF), -1
        )
        if definition_col < 0:
            definition_col = next(
                (i for i, label in enumerate(labels) if label not in HEADER_WORD
                 and i not in (phonetic_col,) and label),
                -1,
            )
        return row_index, word_col, phonetic_col, definition_col
    return None


def clean_word(raw: str) -> str | None:
    text = STRIP_PREFIX_RE.sub("", str(raw or "")).replace("’", "'").strip()
    text = text.strip(" .,;:!?\"“”()[]{}")
    if not text or len(text) > 40:
        return None
    if not WORD_RE.match(text):
        return None
    parts = text.split()
    if parts and parts[0].lower() in {"unit", "module", "lesson", "list", "word"}:
        return None
    return text.lower()


def clean_phonetic(raw: str) -> str:
    text = str(raw or "").strip()
    if not text:
        return ""
    match = PHONETIC_RE.search(text)
    if match:
        text = match.group(1)
    text = text.strip().strip("/[]").replace("英", " ").replace("美", " ")
    text = re.sub(r"\s+", " ", text).strip()
    return text[:200]


def clean_definition(raw: str) -> str:
    text = str(raw or "").replace("\\r\\n", "\n").replace("\\n", "\n")
    text = re.sub(r"[ \t\u00a0]+", " ", text)
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    text = "\n".join(lines)
    return text[:4000]


def parse_book(path: Path) -> list[tuple[str, str, str]]:
    """Return [(word, phonetic, definition)] from one workbook."""
    try:
        rows = read_xlsx(path)
    except (zipfile.BadZipFile, ElementTree.ParseError, OSError) as exc:
        log(f"  ! 读取失败 {path.name}: {exc}")
        return []
    if not rows:
        return []
    columns = detect_columns(rows)
    if columns is None:
        # No header: assume the widest row layout A=word, B=phonetic, C+ = definition.
        header_index = -1
        word_col, phonetic_col, definition_col = 0, 1, 2
    else:
        header_index, word_col, phonetic_col, definition_col = columns
    entries: list[tuple[str, str, str]] = []
    for row in rows[header_index + 1:]:
        if word_col >= len(row):
            continue
        word = clean_word(row[word_col])
        if not word:
            continue
        phonetic = clean_phonetic(row[phonetic_col]) if 0 <= phonetic_col < len(row) else ""
        definition = ""
        if 0 <= definition_col < len(row):
            definition = clean_definition(row[definition_col])
        if not definition:
            for cell in row:
                if CJK_RE.search(cell or ""):
                    definition = clean_definition(cell)
                    break
        entries.append((word, phonetic, definition))
    return entries


# --------------------------------------------------------------------- merge
JUNK_TRANSLATIONS = {
    "无", "无。", "—", "-", "——", "（无）", "(无)", "n/a", "找不到解释", "无释义",
}


def usable_translation(text: str) -> bool:
    value = (text or "").strip()
    if not value or value in JUNK_TRANSLATIONS:
        return False
    if value.startswith(("＝", "=")) or "＝" in value[:6]:
        return False
    if value.startswith("《") or "词典》" in value[:20]:
        return False
    if not any("\u4e00" <= char <= "\u9fff" for char in value):
        return False
    return True


def tag_sort_key(tag: str) -> tuple[int, str]:
    try:
        return TAG_ORDER.index(tag), ""
    except ValueError:
        return len(TAG_ORDER), tag


def merge_tags(existing: str, extra: set[str]) -> str:
    tags = {item for item in (existing or "").split() if item}
    tags |= extra
    return " ".join(sorted(tags, key=tag_sort_key))


def collect(vault: Path) -> tuple[dict[str, dict], dict[str, int], list[str]]:
    """word -> {phonetic, definition, tags}; plus per-tag counters and errors."""
    words: dict[str, dict] = {}
    per_tag: dict[str, int] = {}
    errors: list[str] = []
    for tag in TAG_ORDER:
        directory = vault / tag
        if not directory.is_dir():
            continue
        books = sorted(directory.glob("*.xlsx"))
        before = len(words)
        for book in books:
            entries = parse_book(book)
            per_tag[tag] = per_tag.get(tag, 0) + len(entries)
            for word, phonetic, definition in entries:
                item = words.setdefault(
                    word, {"phonetic": "", "definition": "", "tags": set()}
                )
                item["tags"].add(tag)
                if phonetic and not item["phonetic"]:
                    item["phonetic"] = phonetic
                if len(definition) > len(item["definition"]):
                    item["definition"] = definition
        log(f"  {tag:6s} {len(books):3d} 本 -> 新增 {len(words) - before} 个词条（累计 {len(words)}）")
    return words, per_tag, errors


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    parser.add_argument("--vault", type=Path, default=DEFAULT_VAULT)
    parser.add_argument("--apply", action="store_true", help="写入数据库（默认只预演）")
    parser.add_argument("--dry-run", action="store_true", help="只统计，不写库")
    parser.add_argument("--phrases", action="store_true",
                        help="把词书里的短语/搭配也作为新词条写入（默认只加单字词）")
    parser.add_argument("--no-backup", action="store_true")
    args = parser.parse_args()
    apply = args.apply and not args.dry_run
    if not args.db.exists():
        raise SystemExit(f"找不到词典数据库：{args.db}")
    if not args.vault.is_dir():
        raise SystemExit(f"找不到词书目录：{args.vault}（先运行 scripts/fetch_vocab_vault.py）")

    log("解析词书…")
    words, per_tag, errors = collect(args.vault)
    if not words:
        raise SystemExit("没有解析到任何词条，检查 xlsx 是否下载完整")

    conn = sqlite3.connect(args.db)
    try:
        existing = {
            str(row[0]).lower(): {"word": row[0], "phonetic": row[1] or "",
                                  "translation": row[2] or "", "tag": row[3] or ""}
            for row in conn.execute("SELECT word, phonetic, translation, tag FROM stardict")
        }
    finally:
        conn.close()

    tag_updates: list[dict] = []
    field_fills: list[dict] = []
    additions: list[dict] = []
    skipped_additions: list[str] = []
    include_phrases = bool(getattr(args, "phrases", False))
    unchanged = 0
    for word, item in sorted(words.items()):
        vault_tags = item["tags"]
        row = existing.get(word)
        if row is None:
            phrase = " " in word
            if (phrase and not include_phrases) or not usable_translation(item["definition"]):
                skipped_additions.append(word)
                continue
            additions.append({
                "word": word,
                "phonetic": item["phonetic"],
                "translation": item["definition"],
                "tag": " ".join(sorted(vault_tags, key=tag_sort_key)),
                "source": "English Vocabulary Vault",
            })
            continue
        merged = merge_tags(row["tag"], vault_tags)
        phonetic = row["phonetic"] or item["phonetic"]
        translation = row["translation"] or item["definition"]
        changed = False
        if merged != row["tag"]:
            tag_updates.append({
                "word": row["word"], "old": row["tag"], "new": merged,
                "phonetic": phonetic, "translation": translation,
            })
            changed = True
        if (not row["phonetic"] and item["phonetic"]) or (
            not row["translation"] and item["definition"]
        ):
            field_fills.append({
                "word": row["word"], "phonetic": phonetic, "translation": translation,
            })
            changed = True
        if not changed:
            unchanged += 1

    total_tags_added = sum(
        len(set(item["new"].split()) - set(item["old"].split())) for item in tag_updates
    )
    per_tag_counts = {
        tag: sum(1 for item in words.values() if tag in item["tags"]) for tag in TAG_ORDER
    }

    log("")
    log(f"词书词条（去重后）：{len(words):,}")
    log(f"  ECDICT 已有的词：{len(tag_updates) + len(field_fills) + unchanged:,}"
        f"（其中 {len(tag_updates):,} 个补 tag，{len(field_fills):,} 个补音标/释义）")
    log(f"  ECDICT 没有的新词：{len(additions):,}"
        f"（跳过 {len(skipped_additions):,} 个短语/无效释义）")
    log(f"  标签新增组合：{total_tags_added:,}")
    for tag in TAG_ORDER:
        log(f"    {tag:6s} 覆盖 {per_tag_counts.get(tag, 0):,} 词")

    report_dir = args.vault
    report_dir.mkdir(parents=True, exist_ok=True)
    report = [
        f"English Vocabulary Vault 合并报告 · {datetime.now():%Y-%m-%d %H:%M}",
        "来源：https://github.com/lilinji/English（CC BY-NC-SA 4.0）",
        "",
        f"解析词条：{len(words):,}",
        f"新增单词：{len(additions):,}（只收单字词；跳过 {len(skipped_additions):,} 个短语或无效释义）",
        f"补充 tag：{len(tag_updates):,}（新增标签组合 {total_tags_added:,}）",
        f"补充音标/释义：{len(field_fills):,}",
        f"保持不变：{unchanged:,}",
        "",
        "每个 tag 的词条数：",
        *[f"  {tag:6s} {per_tag_counts.get(tag, 0):,}" for tag in TAG_ORDER],
    ]
    (report_dir / "merge-report.txt").write_text("\n".join(report) + "\n", encoding="utf-8")
    (report_dir / "cloud-additions.json").write_text(
        json.dumps({"entries": additions}, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    with (report_dir / "vault-words.tsv").open("w", encoding="utf-8") as handle:
        handle.write("word\ttag\tphonetic\ttranslation\n")
        for word, item in sorted(words.items()):
            handle.write(
                f"{word}\t{' '.join(sorted(item['tags'], key=tag_sort_key))}\t"
                f"{item['phonetic']}\t{item['definition'].replace(chr(9), ' ')}\n"
            )

    if not apply:
        log("")
        log("预演完成，未写入数据库；加 --apply 才会真正合并。")
        return 0

    backup = args.db.with_name(
        f"{args.db.stem}.backup-{datetime.now():%Y%m%d-%H%M%S}{args.db.suffix}"
    )
    if not args.no_backup:
        log(f"备份数据库 -> {backup.name}")
        shutil.copy2(args.db, backup)
    conn = sqlite3.connect(args.db)
    try:
        conn.execute("BEGIN IMMEDIATE")
        stamp_tag_updates = 0
        for item in tag_updates:
            cursor = conn.execute(
                "UPDATE stardict SET tag = ? WHERE word = ? COLLATE NOCASE",
                (item["new"], item["word"]),
            )
            stamp_tag_updates += cursor.rowcount
        for item in field_fills:
            conn.execute(
                "UPDATE stardict SET phonetic = CASE WHEN phonetic = '' THEN ? ELSE phonetic END,"
                " translation = CASE WHEN translation = '' THEN ? ELSE translation END"
                " WHERE word = ? COLLATE NOCASE",
                (item["phonetic"], item["translation"], item["word"]),
            )
        for item in additions:
            conn.execute(
                "INSERT INTO stardict (word, sw, phonetic, definition, translation, pos,"
                " collins, oxford, tag, bnc, frq, exchange, detail, audio)"
                " VALUES (?, ?, ?, ?, ?, '', 0, 0, ?, 0, 0, '', '', '')",
                (item["word"], sw_key(item["word"]), item["phonetic"], "",
                 item["translation"].replace("\n", "\\n"), item["tag"]),
            )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    log(f"已写入：更新 tag {stamp_tag_updates:,} 行，新增单词 {len(additions):,} 行")
    log(f"报告：{report_dir / 'merge-report.txt'}")
    log("下一步：python3 scripts/build_mobile_dict.py（重建手机词典）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
