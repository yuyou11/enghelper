#!/usr/bin/env python3
"""Re-apply the official CET-4/6 classification to a live ECDICT database.

``merge_cet_into_ecdict.py`` works on the source CSV; this script performs the
same "official syllabus is authoritative" pass directly on ``data/ecdict.db`` so
it can run after later merges (for example the English Vocabulary Vault import,
which brings its own cet4/cet6 tags from commercial word books).

Rules (identical to the CSV merge):

1. every existing cet4/cet6 tag is dropped;
2. words in the official 2016 syllabus get exactly the level(s) it gives them;
3. other tags (zk/gk/ky/toefl/ielts/gre...) are preserved;
4. missing syllabus words are appended.

Usage:
    python3 scripts/align_cet_levels_db.py --dry-run
    python3 scripts/align_cet_levels_db.py --apply
"""

from __future__ import annotations

import argparse
import collections
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import merge_cet_into_ecdict as cet  # noqa: E402

DEFAULT_DB = ROOT / "data" / "ecdict.db"
CET_TAGS = {"cet4", "cet6"}


def compute_official(db_words: set[str]) -> tuple[dict[str, set[str]], list[str]]:
    levels = cet.load_levels(str(ROOT / "data" / "cet" / "cet-levels.csv"))
    tokens = cet.load_tokens(str(ROOT / "data" / "repos" / "cet-word-list-master" / "word-list.txt"))
    official: dict[str, set[str]] = {}
    no_level: list[str] = []
    for token in tokens:
        forms = cet.expand(token, db_words)
        found = cet.lookup_levels(forms, levels)
        alias = cet.ALIASES.get(token)
        if alias and not found:
            found = levels.get(cet.norm(alias["level_from"]), set())
        if not found:
            no_level.append(token)
        for hit in [form for form in forms if form.lower() in db_words]:
            if found:
                official.setdefault(hit.lower(), set()).update(found)
        if alias and found and alias["word"].lower() in db_words:
            official.setdefault(alias["word"].lower(), set()).update(found)
    return official, no_level


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    parser.add_argument("--report", type=Path, default=ROOT / "data" / "cet" / "merge-report-db.txt")
    parser.add_argument("--apply", action="store_true", help="写库（默认只统计）")
    parser.add_argument("--dry-run", action="store_true", help="只统计（默认行为）")
    parser.add_argument("--keep-existing-tags", action="store_true",
                        help="只补缺，不纠正已有 CET 标签（旧口径）")
    args = parser.parse_args()
    if not args.db.exists():
        raise SystemExit(f"找不到词典数据库：{args.db}")

    conn = sqlite3.connect(args.db)
    conn.row_factory = sqlite3.Row
    rows = conn.execute("SELECT word, tag FROM stardict").fetchall()
    db_words = {str(row["word"]).lower() for row in rows}
    official, no_level = compute_official(db_words)

    stats = collections.Counter()
    updates: list[tuple[str, str]] = []
    for row in rows:
        word = str(row["word"])
        before = [tag for tag in (row["tag"] or "").split() if tag]
        had = {tag for tag in before if tag in CET_TAGS}
        want = official.get(word.lower(), set())
        if args.keep_existing_tags and had:
            stats["kept existing tag"] += 1
            continue
        if had and not want:
            stats["cet tag dropped (not in syllabus)"] += 1
        elif want and not had:
            stats["cet tag added"] += 1
        elif want and had and had != want:
            stats["cet tag corrected"] += 1
        elif want and had == want:
            stats["already correct"] += 1
        else:
            continue
        tags = [tag for tag in before if tag not in CET_TAGS] + sorted(want)
        after = cet.order_tags(tags)
        if after != (row["tag"] or ""):
            updates.append((after, word))

    additions = [
        word for word in official if word not in db_words
    ]
    level_counts = collections.Counter(
        ",".join(sorted(values)) for values in official.values()
    )

    report = [
        f"四六级口径重跑（数据库）· {datetime.now():%Y-%m-%d %H:%M}",
        "来源：官方 2016 大纲（data/cet/cet-levels.csv）",
        "",
        f"大纲词形：{len(official)}",
        f"无级别 token：{len(no_level)}",
        "结果分布：" + ", ".join(f"{k}={v}" for k, v in sorted(level_counts.items())),
        "",
        "变更：",
        *[f"  {key:34s} {value}" for key, value in sorted(stats.items())],
        f"  实际更新行：{len(updates)}",
        f"  缺失词条（未插入）：{len(additions)}",
    ]
    text = "\n".join(report)
    print(text)

    if not args.apply:
        print("\n预演完成，未写入数据库；加 --apply 才会生效。")
        return 0

    conn.execute("BEGIN IMMEDIATE")
    try:
        for tag_text, word in updates:
            conn.execute(
                "UPDATE stardict SET tag = ? WHERE word = ? COLLATE NOCASE",
                (tag_text, word),
            )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(text + f"\n\n已更新 {len(updates)} 行\n", encoding="utf-8")
    print(f"\n已更新 {len(updates)} 行；报告：{args.report}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
