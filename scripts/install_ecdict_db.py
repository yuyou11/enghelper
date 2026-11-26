#!/usr/bin/env python3
"""Restore ``data/ecdict.db`` from the compressed copy tracked in the repo.

The full 118 MB ECDICT database is committed as ``data/ecdict.db.xz`` (33 MB)
so a fresh clone has all 771,045 entries - including the 431 words merged from
the exam word books and their zk/gk/cet4/cet6/ky/toefl/ielts/gre tags - without
the 116 MB of third-party ``.xlsx`` sources.  Run this once after cloning:

    python3 scripts/install_ecdict_db.py [--force] [--check]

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
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / "data" / "ecdict.db.xz"
TARGET = ROOT / "data" / "ecdict.db"
EXPECTED_SHA256 = "ab5bfc69c42642c4be2ccc63e7660ef61383052e66563c8457a343e99eb98069"
EXPECTED_ENTRIES = 771045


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


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--force", action="store_true", help="overwrite an existing database")
    parser.add_argument("--check", action="store_true", help="only verify the installed database")
    args = parser.parse_args()

    if args.check:
        return 0 if TARGET.is_file() and report(TARGET) else 1

    if not SOURCE.is_file():
        print(f"missing {SOURCE}", file=sys.stderr)
        return 1

    if TARGET.is_file() and not args.force:
        print(f"{TARGET} already exists; use --force to reinstall")
        return 0 if report(TARGET) else 1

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
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
