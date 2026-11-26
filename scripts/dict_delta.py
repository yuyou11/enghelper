#!/usr/bin/env python3
"""Diff two ECDICT databases and apply the delta elsewhere.

Used to propagate a locally merged ``data/ecdict.db`` to a read-only cloud copy
without shipping the whole 111 MB file:

    # 1. make a delta from the backup taken before the merge
    python3 scripts/dict_delta.py diff \
        --old data/ecdict.backup-20261001.db --new data/ecdict.db \
        --out data/vault/ecdic-delta.tsv

    # 2. on the server (service stopped):
    python3 scripts/dict_delta.py apply \
        --db /var/lib/enghelper/ecdict.db --delta /root/ecdict-delta.tsv

Only ``tag`` / ``phonetic`` / ``translation`` are compared for existing rows, so
unrelated columns are never touched; rows missing from ``--old`` are inserted
with every column needed by the sync server.
"""

from __future__ import annotations

import argparse
import sqlite3
from pathlib import Path

FIELDS = [
    "word", "sw", "phonetic", "definition", "translation", "pos",
    "collins", "oxford", "tag", "bnc", "frq", "exchange", "detail", "audio",
]


def clean(value) -> str:
    return str(value or "").replace("\r\n", "\\n").replace("\n", "\\n")


def command_diff(args: argparse.Namespace) -> int:
    old = sqlite3.connect(f"file:{args.old}?mode=ro", uri=True)
    new = sqlite3.connect(f"file:{args.new}?mode=ro", uri=True)
    new.row_factory = sqlite3.Row
    old.row_factory = sqlite3.Row
    try:
        old_words = {
            str(row["word"]).lower(): row
            for row in old.execute("SELECT word, tag, phonetic, translation FROM stardict")
        }
        updates = 0
        inserts = 0
        with open(args.out, "w", encoding="utf-8", newline="\n") as handle:
            handle.write("\t".join(["action", *FIELDS]) + "\n")
            for row in new.execute(f"SELECT {', '.join(FIELDS)} FROM stardict ORDER BY word"):
                previous = old_words.get(str(row["word"]).lower())
                if previous is None:
                    action = "insert"
                    inserts += 1
                elif (
                    (previous["tag"] or "") != (row["tag"] or "")
                    or (previous["phonetic"] or "") != (row["phonetic"] or "")
                    or (previous["translation"] or "") != (row["translation"] or "")
                ):
                    action = "update"
                    updates += 1
                else:
                    continue
                handle.write(
                    "\t".join([action, *[clean(row[field]) for field in FIELDS]]) + "\n"
                )
    finally:
        old.close()
        new.close()
    print(f"delta: {updates} updates, {inserts} inserts -> {args.out}")
    return 0


def command_apply(args: argparse.Namespace) -> int:
    if not args.delta.is_file():
        raise SystemExit(f"找不到 delta 文件：{args.delta}")
    conn = sqlite3.connect(args.db)
    updates = inserts = 0
    try:
        conn.execute("BEGIN IMMEDIATE")
        with args.delta.open(encoding="utf-8") as handle:
            header = handle.readline().rstrip("\n").split("\t")
            if header[:2] != ["action", "word"]:
                raise SystemExit("delta 表头不正确")
            for line in handle:
                values = line.rstrip("\n").split("\t")
                if len(values) != len(FIELDS) + 1:
                    continue
                action = values[0]
                data = dict(zip(FIELDS, values[1:]))
                if action == "update":
                    conn.execute(
                        "UPDATE stardict SET tag = ?, phonetic = ?, translation = ?"
                        " WHERE word = ? COLLATE NOCASE",
                        (data["tag"], data["phonetic"], data["translation"], data["word"]),
                    )
                    updates += 1
                elif action == "insert":
                    row = {field: data[field] for field in FIELDS}
                    conn.execute(
                        f"INSERT INTO stardict ({', '.join(FIELDS)})"
                        f" VALUES ({', '.join('?' for _ in FIELDS)})",
                        [row[field] for field in FIELDS],
                    )
                    inserts += 1
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    print(f"applied: {updates} updates, {inserts} inserts -> {args.db}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    diff = sub.add_parser("diff", help="比较两个 ECDICT，输出 TSV delta")
    diff.add_argument("--old", type=Path, required=True)
    diff.add_argument("--new", type=Path, required=True)
    diff.add_argument("--out", type=Path, required=True)
    diff.set_defaults(func=command_diff)

    apply = sub.add_parser("apply", help="把 TSV delta 写入数据库")
    apply.add_argument("--db", type=Path, required=True)
    apply.add_argument("--delta", type=Path, required=True)
    apply.set_defaults(func=command_apply)

    args = parser.parse_args()
    if getattr(args, "out", None):
        args.out.parent.mkdir(parents=True, exist_ok=True)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
