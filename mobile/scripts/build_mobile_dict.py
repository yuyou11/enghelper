#!/usr/bin/env python3
"""Build the compact mobile dictionary shipped inside the Android APK.

The desktop app uses the full 111 MB ECDICT database.  For the phone we keep
every word that is likely to be looked up or appear in study material:

  * any word carrying an exam tag (zk/gk/cet4/cet6/ky/toefl/ielts/gre)
  * Collins-starred or Oxford-3000 core words
  * the 30 000 most frequent words by COCA rank or BNC rank

It can optionally merge the curated phrase layer produced by
``scripts/import_english_phrases.py`` (vault word books + english-phrases
lists) so exam wordbooks contain collocations; pass ``--extra`` to enable it.
The layer is off by default while the collocation feature is still being
polished.

Output: ``mobile/www/dict/<letter>.json`` (arrays) plus ``meta.json``.
"""

from __future__ import annotations

import argparse
import json
import sqlite3
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

MOBILE = Path(__file__).resolve().parent.parent
ROOT = MOBILE.parent
DEFAULT_DB = ROOT / "data" / "ecdict.db"
DEFAULT_EXTRA = ROOT / "data" / "vault" / "phrases-extra.tsv"
DEFAULT_OUT = MOBILE / "www" / "dict"

PREDICATE = """(
    (tag IS NOT NULL AND tag != '')
    OR (collins > 0)
    OR oxford = 1
    OR (frq > 0 AND frq <= 30000)
    OR (bnc > 0 AND bnc <= 30000)
) AND length(word) <= 40 AND word GLOB '[A-Za-z]*'"""

EXAM_TAGS = ("zk", "gk", "cet4", "cet6")
TAG_ORDER = ("zk", "gk", "cet4", "cet6", "ky", "toefl", "ielts", "gre")


def sort_tags(tags) -> str:
    return " ".join(sorted(tags, key=lambda tag: TAG_ORDER.index(tag) if tag in TAG_ORDER else len(TAG_ORDER)))


def clean(text: str) -> str:
    return (text or "").replace("\\r\\n", "\n").replace("\\n", "\n").strip()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--extra", type=Path, default=None,
                        help="可选：手工整理/分级过的词组层 TSV（如 data/vault/phrases-extra.tsv）")
    args = parser.parse_args()

    if not args.db.exists():
        raise SystemExit(f"找不到词典数据库：{args.db}")

    conn = sqlite3.connect(f"file:{args.db}?mode=ro", uri=True)
    rows = conn.execute(
        f"SELECT word, phonetic, translation, tag, exchange, frq, bnc FROM stardict WHERE {PREDICATE}"
    ).fetchall()
    conn.close()

    words: dict[str, list] = {}
    for word, phonetic, translation, tag, exchange, frq, bnc in rows:
        key = str(word).strip().lower()
        if not key or key in words:
            continue
        # Prefer the entry that carries exam tags / richer translation.
        translation = clean(translation)
        if not translation:
            continue
        rank = int(frq or 0) or int(bnc or 0)
        words[key] = [
            str(word).strip(),
            clean(phonetic),
            translation,
            (tag or "").strip(),
            (exchange or "").strip(),
            rank,
        ]

    extra_added = 0
    extra_tagged = 0
    if args.extra and args.extra.exists():
        for line in args.extra.read_text(encoding="utf-8").splitlines():
            if not line or line.startswith("#") or line.startswith("word\t"):
                continue
            parts = line.split("\t")
            if len(parts) < 4:
                continue
            word, tag, phonetic, translation = (part.strip() for part in parts[:4])
            key = word.lower()
            if not key or not translation:
                continue
            tags = set(tag.split())
            row = words.get(key)
            if row is None:
                words[key] = [word, phonetic, translation, sort_tags(tags), "", 0]
                extra_added += 1
                continue
            merged = set(str(row[3] or "").split()) | tags
            if merged != set(str(row[3] or "").split()):
                extra_tagged += 1
            row[3] = sort_tags(merged)
            if not row[1] and phonetic:
                row[1] = phonetic
    if args.extra:
        print(f"phrase layer: +{extra_added:,} entries, {extra_tagged:,} existing entries gained tags")

    buckets: dict[str, list[list]] = {}
    for entry in words.values():
        letter = entry[0][0].lower()
        if "a" <= letter <= "z":
            buckets.setdefault(letter, []).append(entry)
        else:
            buckets.setdefault("_", []).append(entry)

    args.out.mkdir(parents=True, exist_ok=True)
    total = 0
    letters: dict[str, int] = {}
    for letter, entries in sorted(buckets.items()):
        entries.sort(key=lambda item: item[0].lower())
        path = args.out / f"{letter}.json"
        path.write_text(json.dumps(entries, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        letters[letter] = len(entries)
        total += len(entries)

    exam_counts: dict[str, int] = {tag: 0 for tag in EXAM_TAGS}
    # Wordbooks are cumulative: a CET-6 book includes CET-4, and a 高考 book
    # includes 中考.  Keep both the raw tag counts and the cumulative counts
    # used by the batch wordbook picker.
    exam_union: dict[str, int] = {tag: 0 for tag in EXAM_TAGS}
    exam_sets: dict[str, int] = {}

    def carries(tags: set[str], tag: str) -> bool:
        if tag == "cet6":
            return "cet6" in tags or "cet4" in tags
        if tag == "gk":
            return "gk" in tags or "zk" in tags
        return tag in tags

    word_tags = [set(str(entry[3] or "").split()) for entry in words.values()]
    for chosen_mask in range(1, 1 << len(EXAM_TAGS)):
        chosen = [tag for index, tag in enumerate(EXAM_TAGS) if chosen_mask & (1 << index)]
        exam_sets["+".join(chosen)] = sum(
            1 for tags in word_tags if any(carries(tags, tag) for tag in chosen)
        )

    for entry in words.values():
        tags = set(str(entry[3] or "").split())
        for tag in exam_counts:
            if tag in tags:
                exam_counts[tag] += 1
            if carries(tags, tag):
                exam_union[tag] += 1

    meta = {
        "format": "enghelper.dict.mobile",
        "version": 2,
        "source": "ECDICT",
        "generated_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "entries": total,
        "letters": letters,
        # Word counts for the batch "new wordbook from exam vocabulary" picker.
        # ``exam`` is the raw per-tag count; ``exam_union`` is what the picker
        # shows, where CET-6 includes CET-4 and 高考 includes 中考.
        "exam": exam_counts,
        "exam_union": exam_union,
        # Exact unique counts for every combination of the four picker lists.
        "exam_sets": exam_sets,
    }
    (args.out / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")

    size = sum(path.stat().st_size for path in args.out.glob("*.json"))
    print(f"entries: {total:,}")
    print(f"letters: {len(letters)}")
    print(f"size: {size / 1e6:.2f} MB in {args.out}")
    print("top letters:", Counter(letters).most_common(5))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
