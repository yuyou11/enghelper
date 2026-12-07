#!/usr/bin/env python3
"""Build the desktop fuzzy-lookup index from ``data/ecdict.db``.

A typo in the lookup box used to return nothing.  This script serialises a
BK-tree over the ECDICT head words into ``data/fuzzy.bin``, right next to the
database; ``desktop/enghelper/fuzzy.py`` reads it lazily on the first fuzzy
query.  The container format is shared with the Android client.

Usage:
    python3 scripts/build_fuzzy_index.py
    python3 scripts/build_fuzzy_index.py --check
    python3 scripts/build_fuzzy_index.py --out /tmp/fuzzy.bin --seed 7

``scripts/install_ecdict_db.py`` runs this automatically after restoring the
database, and every desktop packaging script includes the generated file.
"""

from __future__ import annotations

import argparse
import sqlite3
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DB = ROOT / "data" / "ecdict.db"
DEFAULT_OUT = ROOT / "data" / "fuzzy.bin"

sys.path.insert(0, str(ROOT / "desktop"))
from enghelper.fuzzy import (  # noqa: E402
    DEFAULT_RADIUS,
    DEFAULT_SEED,
    FuzzyIndex,
    build_index,
    indexable,
    normalize_word,
)

# Well-known misspellings, used by --check and by the tests.
SAMPLES: tuple[tuple[str, str], ...] = (
    ("recieve", "receive"),
    ("definately", "definitely"),
    ("acommodate", "accommodate"),
    ("seperate", "separate"),
    ("teh", "the"),
)


def load_words(path: Path) -> list[str]:
    """Every indexable ECDICT head word, lowercased and de-duplicated."""
    if not path.is_file():
        raise SystemExit(f"找不到词典数据库：{path}\n先运行 python3 scripts/install_ecdict_db.py")
    connection = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
    try:
        rows = connection.execute("SELECT word FROM stardict ORDER BY word")
        words: list[str] = []
        seen: set[str] = set()
        for (word,) in rows:
            value = normalize_word(word)
            if value in seen or not indexable(value):
                continue
            seen.add(value)
            words.append(value)
    finally:
        connection.close()
    if len(words) < 1000:
        raise SystemExit("数据库里的可索引单词太少，拒绝生成模糊索引")
    return words


def check(path: Path, db_path: Path | None = None) -> int:
    """Load the finished index and verify a few real-world typos."""
    index = FuzzyIndex.load(path)
    print(f"loaded {index.count:,} words, radius {index.radius} from {path}")

    # When the index lives next to its database, print the same frequency-aware
    # ranking the app uses instead of raw BK-tree order.
    ranking = None
    if db_path is not None and db_path.is_file() and path.resolve() == DEFAULT_OUT.resolve():
        from enghelper.dictdb import DictDB

        ranking = DictDB(db_path)

    failed = 0
    try:
        for typo, expected in SAMPLES:
            started = time.perf_counter()
            hits = index.search(typo, limit=40)
            elapsed = (time.perf_counter() - started) * 1000
            found = [word for _distance, word in hits]
            if ranking is not None:
                top = [entry.word for entry in ranking.fuzzy_suggest(typo, limit=6)]
            else:
                top = found[:8]
            ok = expected in found
            print(
                f"  {typo:12} -> {expected:12} {'ok' if ok else 'MISS'} "
                f"({len(hits)} hits, {elapsed:.1f} ms, top {top})"
            )
            failed += 0 if ok else 1
    finally:
        if ranking is not None:
            ranking.close()
    return 1 if failed else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--radius", type=int, default=DEFAULT_RADIUS)
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    parser.add_argument("--check", action="store_true", help="只回读已有索引并校验拼写样例")
    args = parser.parse_args(argv)

    if args.check:
        if not args.out.is_file():
            print(f"模糊索引不存在：{args.out}", file=sys.stderr)
            print("先运行 python3 scripts/build_fuzzy_index.py", file=sys.stderr)
            return 1
        return check(args.out, args.db)

    words = load_words(args.db)
    print(f"words: {len(words):,} (from {args.db})")
    started = time.perf_counter()
    stats = build_index(words, args.out, radius=args.radius, seed=args.seed)
    elapsed = time.perf_counter() - started
    print(
        f"tree: {stats.words:,} nodes, {stats.edges:,} edges, depth max {stats.max_depth} "
        f"avg {stats.avg_depth:.2f}"
    )
    print(f"distance calls: {stats.distance_calls:,}")
    print(f"size: {stats.index_bytes / 2**20:.1f} MiB -> {args.out}")
    print(f"build: {elapsed:.1f}s")
    return check(args.out, args.db)


if __name__ == "__main__":
    sys.exit(main())
