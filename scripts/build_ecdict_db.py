#!/usr/bin/env python3
"""Build a queryable SQLite DB from ECDICT's CSV export.

Usage:
    python3 scripts/build_ecdict_db.py [--csv PATH] [--out PATH]

Defaults:
    --csv data/repos/ECDICT-master/ecdict.csv
    --out data/ecdict.db
"""

import argparse
import csv
import os
import sqlite3
import sys

FIELDS = ["word", "phonetic", "definition", "translation", "pos",
          "collins", "oxford", "tag", "bnc", "frq", "exchange",
          "detail", "audio"]

SCHEMA = """
CREATE TABLE IF NOT EXISTS stardict (
    id          INTEGER PRIMARY KEY,
    word        TEXT NOT NULL COLLATE NOCASE,
    sw          TEXT NOT NULL,
    phonetic    TEXT,
    definition  TEXT,
    translation TEXT,
    pos         TEXT,
    collins     INTEGER,
    oxford      INTEGER,
    tag         TEXT,
    bnc         INTEGER,
    frq         INTEGER,
    exchange    TEXT,
    detail      TEXT,
    audio       TEXT
);
"""


def stripword(word: str) -> str:
    return "".join(ch for ch in word if ch.isalnum()).lower()


def build(csv_path: str, db_path: str) -> int:
    if os.path.exists(db_path):
        os.remove(db_path)
    conn = sqlite3.connect(db_path)
    conn.executescript(SCHEMA)

    inserted = 0
    with open(csv_path, "r", encoding="utf-8", newline="") as fh:
        reader = csv.DictReader(fh)
        missing = [f for f in FIELDS if f not in (reader.fieldnames or [])]
        if missing:
            sys.exit(f"CSV is missing expected columns: {missing}")
        batch = []
        for row in reader:
            word = (row.get("word") or "").strip()
            if not word:
                continue
            batch.append((
                word, stripword(word),
                row.get("phonetic") or None,
                row.get("definition") or None,
                row.get("translation") or None,
                row.get("pos") or None,
                int(row["collins"]) if (row.get("collins") or "").isdigit() else None,
                int(row["oxford"]) if (row.get("oxford") or "").isdigit() else None,
                row.get("tag") or None,
                int(row["bnc"]) if (row.get("bnc") or "").isdigit() else None,
                int(row["frq"]) if (row.get("frq") or "").isdigit() else None,
                row.get("exchange") or None,
                row.get("detail") or None,
                row.get("audio") or None,
            ))
            if len(batch) >= 5000:
                conn.executemany(
                    "INSERT INTO stardict (word, sw, phonetic, definition, translation,"
                    " pos, collins, oxford, tag, bnc, frq, exchange, detail, audio)"
                    " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)", batch)
                inserted += len(batch)
                batch.clear()
        if batch:
            conn.executemany(
                "INSERT INTO stardict (word, sw, phonetic, definition, translation,"
                " pos, collins, oxford, tag, bnc, frq, exchange, detail, audio)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)", batch)
            inserted += len(batch)

    conn.execute("CREATE INDEX IF NOT EXISTS idx_stardict_word ON stardict(word)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_stardict_sw ON stardict(sw)")
    conn.commit()
    conn.execute("VACUUM")
    conn.close()
    return inserted


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--csv", default="data/repos/ECDICT-master/ecdict.csv")
    ap.add_argument("--out", default="data/ecdict.db")
    args = ap.parse_args()

    total = build(args.csv, args.out)
    size = os.path.getsize(args.out) / 1024 / 1024
    print(f"built {args.out}: {total} entries, {size:.1f} MB")


if __name__ == "__main__":
    main()
