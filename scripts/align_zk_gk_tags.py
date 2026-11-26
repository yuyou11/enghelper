#!/usr/bin/env python3
"""Re-apply the official 中考 / 高考 vocabulary tags to the ECDICT database.

Earlier merges of commercial word books tagged every word that appeared in any
book, so ``zk`` grew to ~3,700 and ``gk`` to ~12,000 words.  This script uses
the official curriculum lists instead:

* ``data/meta/official-vocab/zk-2022-core.txt``
  《义务教育英语课程标准（2022年版）》三级词汇表（1,600 词；a/an 与
  actor/actress 按词条拆开后为 1,608 条）。OCR 自教育部课标 PDF。
* ``data/meta/official-vocab/zk-2022-appendix.txt``
  课标附录中的数词、月份/星期、国家/国籍、常见机构缩写。
* ``data/meta/official-vocab/gk-2025-core.txt``
  《普通高中英语课程标准》附录词汇表 3,100 词（2025 修订版，含义务教育
  阶段词汇）。来源：github.com/laoshuikaixue/gaokao-3100-wordlist。

Rules:

1. every existing zk/gk tag is dropped;
2. words in the official lists get exactly the level(s) the lists give them
   (the high-school list is the cumulative list, so gk also gets every zk word
   that the source list happened to miss);
3. British spellings in the standards also tag the common American variant
   when ECDICT has it (centre/center, colour/color, ...);
4. other tags (cet4/cet6/ky/toefl/ielts/gre) are preserved;
5. missing words are reported but not inserted (ECDICT already covers the
   lists except ``café``).

Usage:
    python3 scripts/align_zk_gk_tags.py --dry-run
    python3 scripts/align_zk_gk_tags.py --apply
"""

from __future__ import annotations

import argparse
import collections
import shutil
import sqlite3
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DB = ROOT / "data" / "ecdict.db"
LIST_DIR = ROOT / "data" / "meta" / "official-vocab"
ZK_CORE = LIST_DIR / "zk-2022-core.txt"
ZK_APPENDIX = LIST_DIR / "zk-2022-appendix.txt"
GK_CORE = LIST_DIR / "gk-2025-core.txt"
REPORT = LIST_DIR / "tag-report.txt"

TAG_ORDER = ["zk", "gk", "cet4", "cet6", "ky", "toefl", "ielts", "gre"]
TARGET_TAGS = {"zk", "gk"}

# The standards use British spelling; students also look words up with the
# American spelling, so tag both rows when ECDICT has both.
VARIANTS = [
    ("centre", "center"), ("colour", "color"), ("behaviour", "behavior"),
    ("favourite", "favorite"), ("honour", "honor"), ("labour", "labor"),
    ("neighbour", "neighbor"), ("practise", "practice"), ("organise", "organize"),
    ("organisation", "organization"), ("recognise", "recognize"),
    ("apologise", "apologize"), ("realise", "realize"), ("analyse", "analyze"),
    ("traveller", "traveler"), ("cancelled", "canceled"), ("jewellery", "jewelry"),
    ("programme", "program"), ("kilometre", "kilometer"), ("metre", "meter"),
    ("theatre", "theater"), ("yogurt", "yoghurt"), ("maths", "math"),
    ("towards", "toward"), ("grey", "gray"), ("mum", "mom"),
]
VARIANT_MAP: dict[str, set[str]] = {}
for left, right in VARIANTS:
    VARIANT_MAP.setdefault(left, set()).update({left, right})
    VARIANT_MAP.setdefault(right, set()).update({left, right})


def load_list(path: Path) -> list[str]:
    words = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        word = raw.strip().lower()
        if not word or word.startswith("#"):
            continue
        if word not in words:
            words.append(word)
    return words


def variants(word: str) -> list[str]:
    return sorted(VARIANT_MAP.get(word, {word}))


def read_words(path: Path) -> tuple[list[str], dict[str, str]]:
    entries = []
    missing: dict[str, str] = {}
    for word in load_list(path):
        forms = variants(word)
        entries.append(word)
        if not any(form in ALL_DB_WORDS for form in forms):
            missing[word] = ",".join(forms)
    return entries, missing


def order_tags(tags: set[str]) -> str:
    known = [tag for tag in TAG_ORDER if tag in tags]
    extra = sorted(tags - set(TAG_ORDER))
    return " ".join(known + extra)


def main() -> int:
    global ALL_DB_WORDS
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    parser.add_argument("--apply", action="store_true", help="写库（默认只统计）")
    parser.add_argument("--dry-run", action="store_true", help="只统计（默认行为）")
    args = parser.parse_args()
    if not args.db.exists():
        raise SystemExit(f"找不到词典数据库：{args.db}")

    conn = sqlite3.connect(args.db)
    conn.row_factory = sqlite3.Row
    rows = conn.execute("SELECT word, tag FROM stardict").fetchall()
    ALL_DB_WORDS = {str(row["word"]).lower() for row in rows}

    zk_words, zk_missing = read_words(ZK_CORE)
    appendix, appendix_missing = read_words(ZK_APPENDIX)
    gk_words, gk_missing = read_words(GK_CORE)
    zk_all = set(zk_words) | set(appendix)
    gk_all = set(gk_words) | zk_all  # high school is cumulative

    # Map every DB spelling back to the official token so variants and phrases
    # are tagged consistently.
    zk_forms: set[str] = set()
    for word in zk_all:
        zk_forms.update(form for form in variants(word) if form in ALL_DB_WORDS)
    gk_forms: set[str] = set()
    for word in gk_all:
        gk_forms.update(form for form in variants(word) if form in ALL_DB_WORDS)

    stats = collections.Counter()
    updates: list[tuple[str, str]] = []
    final_tags = {str(row["word"]): (row["tag"] or "") for row in rows}
    dropped_zk = dropped_gk = 0
    for row in rows:
        word = str(row["word"])
        before = [tag for tag in (row["tag"] or "").split() if tag]
        had = set(before) & TARGET_TAGS
        want = set()
        if word.lower() in zk_forms:
            want.add("zk")
        if word.lower() in gk_forms:
            want.add("gk")
        if had == want:
            if want:
                stats["already correct"] += 1
            continue
        if "zk" in had and "zk" not in want:
            dropped_zk += 1
        if "gk" in had and "gk" not in want:
            dropped_gk += 1
        if want - had:
            stats["tag added"] += 1
        if had - want:
            stats["tag dropped"] += 1
        after = order_tags((set(before) - TARGET_TAGS) | want)
        if after != (row["tag"] or ""):
            updates.append((after, word))
            final_tags[word] = after

    def count_tag(tag: str) -> int:
        return sum(1 for value in final_tags.values() if tag in value.split())

    report = [
        f"中考 / 高考标签重跑 · {datetime.now():%Y-%m-%d %H:%M}",
        "",
        f"中考词条：{len(zk_words)} 条核心 + {len(appendix)} 条附录 = {len(zk_all)}",
        f"高考词条：{len(gk_words)} 条核心 + 中考补充 = {len(gk_all)}",
        f"中考缺失词条：{len(zk_missing)} {sorted(zk_missing)[:20]}",
        f"附录缺失词条：{len(appendix_missing)} {sorted(appendix_missing)[:20]}",
        f"高考缺失词条：{len(gk_missing)} {sorted(gk_missing)[:20]}",
        "",
        "变更：",
        f"  zk 标签移除行：{dropped_zk}",
        f"  gk 标签移除行：{dropped_gk}",
        f"  {stats['tag added']} 行新增标签，{stats['tag dropped']} 行移除标签",
        f"  实际更新行：{len(updates)}",
        "",
        "重跑后预计：",
        f"  zk：{count_tag('zk')} 词",
        f"  gk：{count_tag('gk')} 词",
        f"  cet4：{count_tag('cet4')} 词",
        f"  cet6：{count_tag('cet6')} 词",
        f"  ky：{count_tag('ky')} 词",
    ]
    text = "\n".join(report)
    print(text)

    if not args.apply:
        print("\n预演完成，未写入数据库；加 --apply 才会生效。")
        return 0

    backup = args.db.with_name(f"{args.db.stem}.backup-{datetime.now():%Y%m%d-%H%M%S}.db")
    shutil.copy2(args.db, backup)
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

    final_rows = conn.execute("SELECT tag FROM stardict").fetchall()
    conn.close()
    counts = {tag: sum(1 for (value,) in final_rows if tag in (value or "").split())
              for tag in ("zk", "gk", "cet4", "cet6", "ky")}

    text += "\n\n重跑后实测：\n" + "\n".join(
        f"  {tag}：{count} 词" for tag, count in counts.items()
    ) + f"\n\n备份：{backup.name}\n已更新 {len(updates)} 行\n"
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(text, encoding="utf-8")
    print(text)
    print(f"\n已更新 {len(updates)} 行；报告：{REPORT}")
    return 0


if __name__ == "__main__":
    ALL_DB_WORDS: set[str] = set()
    raise SystemExit(main())
