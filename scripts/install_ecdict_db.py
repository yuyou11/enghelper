#!/usr/bin/env python3
"""Restore ``data/ecdict.db`` and build the desktop fuzzy-lookup index.

The full 118 MB ECDICT database is committed as ``data/ecdict.db.xz`` (33 MB)
so a fresh clone has all 771,045 entries - including the 431 words merged from
the exam word books and their zk/gk/cet4/cet6/ky/toefl/ielts/gre tags - without
the 116 MB of third-party ``.xlsx`` sources.  Run this once after cloning:

    python3 scripts/install_ecdict_db.py [--force] [--check] [--no-fuzzy]

The same command also builds ``data/fuzzy.bin`` (the BK-tree behind the
desktop "模糊匹配" mode).  It takes ~20 seconds and is skipped when it already
exists and is newer than the database.  ``--check`` verifies both files.

Rebuilding from ``data/repos/ECDICT-master/ecdict.csv`` only produces the
770,614-entry base dictionary (no word-book additions or merged tags), which is
why this snapshot is shipped instead.
"""

from __future__ import annotations

import argparse
import hashlib
import lzma
import shutil
import sqlite3
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / "data" / "ecdict.db.xz"
TARGET = ROOT / "data" / "ecdict.db"
FUZZY = ROOT / "data" / "fuzzy.bin"
EXPECTED_SHA256 = "ab5bfc69c42642c4be2ccc63e7660ef61383052e66563c8457a343e99eb98069"
EXPECTED_ENTRIES = 771045

sys.path.insert(0, str(ROOT / "desktop"))
sys.path.insert(0, str(ROOT / "scripts"))


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def entry_count(path: Path) -> int:
    conn = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
    try:
        return int(conn.execute("SELECT count(*) FROM stardict").fetchone()[0])
    finally:
        conn.close()


def report(path: Path) -> bool:
    digest = sha256(path)
    if digest != EXPECTED_SHA256:
        print(f"{path} exists but has the wrong checksum", file=sys.stderr)
        print(f"  expected {EXPECTED_SHA256}", file=sys.stderr)
        print(f"  actual   {digest}", file=sys.stderr)
        return False
    try:
        entries = entry_count(path)
    except sqlite3.Error as exc:
        print(f"{path} is not a readable ECDICT database: {exc}", file=sys.stderr)
        return False
    if entries != EXPECTED_ENTRIES:
        print(f"{path} has {entries:,} entries, expected {EXPECTED_ENTRIES:,}", file=sys.stderr)
        return False
    print(f"{path} OK: {entries:,} entries, {path.stat().st_size / 2**20:.0f} MB")
    return True


def report_fuzzy(path: Path = FUZZY) -> bool:
    """Verify the generated fuzzy index can be loaded by the desktop app."""
    if not path.is_file():
        print(f"{path} missing", file=sys.stderr)
        print("  run python3 scripts/install_ecdict_db.py (or scripts/build_fuzzy_index.py)", file=sys.stderr)
        return False
    try:
        from enghelper.fuzzy import FuzzyIndex

        index = FuzzyIndex.load(path)
    except (OSError, ValueError) as exc:
        print(f"{path} is not a readable fuzzy index: {exc}", file=sys.stderr)
        return False
    if index.count < 100_000:
        print(f"{path} only has {index.count:,} words, expected the full head-word set", file=sys.stderr)
        return False
    print(
        f"{path} OK: {index.count:,} words, radius {index.radius}, "
        f"{path.stat().st_size / 2**20:.1f} MB"
    )
    return True


def build_fuzzy() -> bool:
    """Generate data/fuzzy.bin from the restored ECDICT database."""
    from build_fuzzy_index import load_words
    from enghelper.fuzzy import build_index

    started = time.perf_counter()
    words = load_words(TARGET)
    print(f"building fuzzy index over {len(words):,} words ...")
    stats = build_index(words, FUZZY)
    elapsed = time.perf_counter() - started
    print(
        f"built {FUZZY.name} in {elapsed:.1f}s "
        f"({stats.index_bytes / 2**20:.1f} MiB, {stats.words:,} words)"
    )
    return report_fuzzy()


def ensure_fuzzy(*, force: bool) -> bool:
    """Build the index when missing/stale; verify it otherwise."""
    if FUZZY.is_file() and not force and FUZZY.stat().st_mtime >= TARGET.stat().st_mtime:
        return report_fuzzy()
    return build_fuzzy()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--force", action="store_true", help="overwrite an existing database")
    parser.add_argument("--check", action="store_true", help="only verify the installed files")
    parser.add_argument(
        "--no-fuzzy",
        action="store_true",
        help="只恢复词典数据库，不生成模糊查找索引",
    )
    args = parser.parse_args()

    if args.check:
        ok = TARGET.is_file() and report(TARGET)
        if args.no_fuzzy:
            return 0 if ok else 1
        return 0 if ok and report_fuzzy() else 1

    if not SOURCE.is_file():
        print(f"missing {SOURCE}", file=sys.stderr)
        return 1

    if TARGET.is_file() and not args.force:
        print(f"{TARGET} already exists; use --force to reinstall")
        if not report(TARGET):
            return 1
    else:
        part = TARGET.with_name(TARGET.name + ".part")
        print(f"extracting {SOURCE.name} -> {TARGET.name} ...")
        try:
            with lzma.open(SOURCE, "rb") as src, part.open("wb") as dst:
                shutil.copyfileobj(src, dst, 1 << 20)
            if not report(part):
                return 1
            part.replace(TARGET)
        finally:
            if part.exists():
                part.unlink()
        print(f"restored {TARGET}")

    if args.no_fuzzy:
        if not FUZZY.is_file():
            print("skipped fuzzy index; run scripts/build_fuzzy_index.py to enable 模糊匹配")
        return 0
    return 0 if ensure_fuzzy(force=args.force) else 1


if __name__ == "__main__":
    raise SystemExit(main())
