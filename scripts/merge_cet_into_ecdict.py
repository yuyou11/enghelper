#!/usr/bin/env python3
"""Align ECDICT's CET tags with the official syllabus classification.

The official 2016 syllabus ("四、六级考试大纲（2016 年修订版）") is the single
source of truth: it lists 5,418 词目, tier-6 words marked with ★. This script
makes every CET tag in ECDICT come from that list and nothing else:

  1. existing cet4/cet6 tags are dropped (they disagree with the official list
     for 707 words and tag 815 words the syllabus does not contain);
  2. each word found in the official list gets exactly the level(s) the
     syllabus gives it (a handful of homographs such as appropriate¹/² are
     genuinely listed at both levels);
  3. words in the syllabus but missing from ECDICT are appended.

Syllabus spellings ("hono(u)r", "bank¹", "a/an", "analyze/-yse") are expanded
into their real dictionary forms first.

Usage:
    python3 scripts/merge_cet_into_ecdict.py --dry-run   # report only
    python3 scripts/merge_cet_into_ecdict.py --in-place  # patch ecdict.csv in place
    python3 scripts/merge_cet_into_ecdict.py            # write ecdict.csv.cet

Pass --keep-existing-tags for the older "only fill in the blanks" behaviour,
--backup to keep a <csv>.orig copy of the pre-merge file.
"""

import argparse
import collections
import csv
import os
import re
import shutil
import sys
import unicodedata

CSV_FIELDS = ["word", "phonetic", "definition", "translation", "pos", "collins",
              "oxford", "tag", "bnc", "frq", "exchange", "detail", "audio"]

TAG_ORDER = ["zk", "gk", "cet4", "cet6", "ky", "toefl", "ielts", "gre"]
CET_TAGS = {"cet4", "cet6"}

INSERTED = re.compile(r"^([A-Za-z]+)\(([A-Za-z]+)\)([A-Za-z]*)$")
PARENS = re.compile(r"\s*\([A-Za-z]+\)\s*")
SLASH_TAIL = re.compile(r"^([A-Za-z]+)/-([A-Za-z]+)$")

# Syllabus tokens that are only OCR fragments: map them to the real headword.
ALIASES = {
    "(d'état)": {"word": "coup d'état", "translation": "n. 政变",
                 "phonetic": "'ku: dei'ta:", "level_from": "coup"},
}
# Headwords ECDICT spells differently: reuse the existing entry's gloss/phonetic.
VARIANT_SOURCE = {
    "babyboomer": "baby boomer",
    "microwavable": "microwaveable",
}


def strip_superscript(text: str) -> str:
    return "".join(ch for ch in text if unicodedata.category(ch) != "No")


def accent_strip(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def norm(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", accent_strip(text).lower())


def slash_alternate(base: str, tail: str, vocab: set[str]) -> str | None:
    """Resolve "analyze/-yse" -> analyse, "connection/-xion" -> connexion.

    The syllabus only prints the tail; how many characters it replaces is not
    stated, so try longest-first and keep the first candidate that exists in
    the dictionary.
    """
    for k in range(min(len(tail), len(base) - 1), 0, -1):
        cand = base[:-k] + tail
        if cand.lower() in vocab:
            return cand
    return None


def expand(token: str, vocab: set[str]) -> list[str]:
    """All plausible dictionary forms of a syllabus token, best first."""
    base = strip_superscript(token).strip()
    forms: list[str] = []
    m = INSERTED.match(base)
    if m:
        head, inner, rest = m.groups()
        forms += [head + inner + rest, head + rest]      # honour, honor
    elif "(" in base:
        forms.append(PARENS.sub("", base))               # analytical
    forms.append(base)
    forms.append(accent_strip(base))                     # cliche
    m = SLASH_TAIL.match(base)
    if m:
        alt = slash_alternate(*m.groups(), vocab)        # analyse, fibre
        if alt:
            forms.append(alt)
    forms += [p for p in base.split("/") if p and not p.startswith("-")]
    out, seen = [], set()
    for f in forms:
        f = f.strip()
        if f and f.lower() not in seen:
            seen.add(f.lower())
            out.append(f)
    return out


def load_levels(path: str) -> dict[str, set[str]]:
    """norm(form) -> {cet4, cet6}; homographs keep both levels."""
    levels: dict[str, set[str]] = collections.defaultdict(set)
    for row in csv.DictReader(open(path, encoding="utf-8")):
        level = row["level"]
        candidates = [row["word"]] + [p for p in re.split(r"[\s/]+", row["word"]) if p]
        for variant in candidates:
            # "apartment/apt." -- a trailing period marks an abbreviation, not the
            # word "apt"; normalising it away would merge two different entries
            if variant.endswith("."):
                continue
            key = norm(variant)
            if key:
                levels[key].add(level)
    return levels


def load_tokens(path: str) -> list[str]:
    """Split a word-list line into tokens.

    Whitespace separates tokens. A slash normally separates two alternative
    spellings ("a/an"), but "analyze/-yse" is a suffix shorthand that must stay
    in one piece for expand() to resolve it.
    """
    tokens: list[str] = []
    seen = set()

    def add(token: str) -> None:
        token = token.strip(",.;")
        if not token or token.startswith("-"):
            return
        if token.lower() not in seen:
            seen.add(token.lower())
            tokens.append(token)

    for line in open(path, encoding="utf-8"):
        for raw in line.strip().split():
            if SLASH_TAIL.match(raw):
                add(raw)
            elif "/" in raw:
                for part in raw.split("/"):
                    add(part)
            else:
                add(raw)
    return tokens


def lookup_levels(forms: list[str], levels: dict[str, set[str]]) -> set[str]:
    found: set[str] = set()
    for form in forms:
        key = norm(form)
        if key in levels:
            found |= levels[key]
    if found:
        return found
    key = norm(forms[0])
    # the PDF drops the space in multi-word entries ("according to" -> "accordingto")
    for cand, vals in levels.items():
        if len(cand) > len(key) and cand.startswith(key) and len(cand) - len(key) <= 4:
            found |= vals
    if found:
        return found
    # ...and concatenates slash-joined pairs ("esthetic/aestheticesthetics/aesthetics")
    for cand, vals in levels.items():
        if len(cand) >= 12 and 0 < len(cand) - len(key) <= 24 and cand.endswith(key):
            found |= vals
    return found


def order_tags(tags: list[str]) -> str:
    """Canonical order, so every row uses the same 口径."""
    known = [t for t in TAG_ORDER if t in tags]
    extra = [t for t in tags if t not in TAG_ORDER]
    return " ".join(known + extra)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--csv", default="data/repos/ECDICT-master/ecdict.csv")
    ap.add_argument("--list", default="data/repos/cet-word-list-master/word-list.txt")
    ap.add_argument("--levels", default="data/cet/cet-levels.csv")
    ap.add_argument("--report", default="data/cet/merge-report.txt")
    ap.add_argument("--in-place", action="store_true",
                    help="overwrite --csv instead of writing <csv>.cet")
    ap.add_argument("--dry-run", action="store_true", help="report only")
    ap.add_argument("--backup", action="store_true",
                    help="keep a copy of the pre-merge CSV as <csv>.orig")
    ap.add_argument("--keep-existing-tags", action="store_true",
                    help="only fill in missing CET tags, never touch existing ones")
    args = ap.parse_args()

    levels = load_levels(args.levels)
    tokens = load_tokens(args.list)

    # pass 1: vocabulary + which forms the dictionary already has
    existing: set[str] = set()
    source_rows: dict[str, dict] = {}
    with open(args.csv, encoding="utf-8", newline="") as fh:
        for row in csv.DictReader(fh):
            key = row["word"].strip().lower()
            existing.add(key)
            if key in VARIANT_SOURCE.values():
                source_rows[key] = dict(row)

    # pass 2: the official classification, keyed by dictionary form
    official: dict[str, set[str]] = {}
    additions: list[tuple[str, str, str]] = []
    no_level: list[str] = []
    for token in tokens:
        forms = expand(token, existing)
        found = lookup_levels(forms, levels)
        alias = ALIASES.get(token)
        if alias and not found:
            found = levels.get(norm(alias["level_from"]), set())
        if not found:
            no_level.append(token)
        hits = [f for f in forms if f.lower() in existing]
        for hit in hits:
            if found:
                official.setdefault(hit.lower(), set()).update(found)
        if alias and found and alias["word"].lower() in existing:
            official.setdefault(alias["word"].lower(), set()).update(found)
        if not hits:
            if alias:
                word = alias["word"]
                if word.lower() not in existing:
                    additions.append((word, sorted(found), token))
            else:
                canonical = next((f for f in forms
                                  if re.fullmatch(r"[A-Za-z][A-Za-z' \-.]*", f)), forms[0])
                if canonical.lower() not in existing:
                    additions.append((canonical, sorted(found), token))

    if args.dry_run:
        out_path = os.devnull
    elif args.in_place:
        out_path = args.csv + ".tmp"          # never write into the file we read
        if args.backup:
            backup = args.csv + ".orig"
            if not os.path.exists(backup):
                shutil.copy2(args.csv, backup)
    else:
        out_path = args.csv + ".cet"

    stats = collections.Counter()
    changed: list[tuple[str, str, str]] = []
    removed: list[tuple[str, str]] = []
    with open(args.csv, encoding="utf-8", newline="") as src:
        reader = csv.DictReader(src)
        if reader.fieldnames != CSV_FIELDS:
            sys.exit(f"unexpected header: {reader.fieldnames}")
        with open(out_path, "w", encoding="utf-8", newline="") as dst:
            writer = csv.DictWriter(dst, fieldnames=CSV_FIELDS, quoting=csv.QUOTE_MINIMAL)
            writer.writeheader()
            for row in reader:
                key = row["word"].strip().lower()
                before = row["tag"].split()
                had = {t for t in before if t in CET_TAGS}
                want = official.get(key, set())

                if args.keep_existing_tags and had:
                    stats["kept existing tag"] += 1
                else:
                    if had and not want:
                        removed.append((row["word"], " ".join(sorted(had))))
                        stats["cet tag dropped (not in syllabus)"] += 1
                    elif want and not had:
                        stats["cet tag added"] += 1
                    elif want and had and had != want:
                        stats["cet tag corrected"] += 1
                        changed.append((row["word"], " ".join(sorted(had)), " ".join(sorted(want))))
                    elif want and had == want:
                        stats["already correct"] += 1
                    tags = [t for t in before if t not in CET_TAGS] + sorted(want)
                    row["tag"] = order_tags(tags)
                writer.writerow(row)

            new_rows = []
            for word, want, token in additions:
                alias = ALIASES.get(token, {})
                new = {f: "" for f in CSV_FIELDS}
                new["word"] = word
                new["tag"] = order_tags(list(want))
                new["translation"] = alias.get("translation", "")
                new["phonetic"] = alias.get("phonetic", "")
                source = source_rows.get(VARIANT_SOURCE.get(token, ""))
                if source:
                    new["translation"] = new["translation"] or source["translation"]
                    new["phonetic"] = new["phonetic"] or source["phonetic"]
                new_rows.append(new)
            writer.writerows(new_rows)

    if args.in_place and not args.dry_run:
        os.replace(out_path, args.csv)
        out_path = args.csv

    level_counts = collections.Counter()
    for vals in official.values():
        level_counts[",".join(sorted(vals))] += 1

    report = [
        f"mode                : {'fill blanks (legacy)' if args.keep_existing_tags else 'official syllabus is authoritative'}",
        f"cet tokens          : {len(tokens)}",
        f"dictionary forms    : {len(official)}",
        f"no level            : {len(no_level)}",
        f"new entries         : {len(new_rows)}",
        "",
        "CET tags in result  : " + ", ".join(
            f"{k}={v}" for k, v in sorted(level_counts.items())),
        "",
        "changes             :",
    ]
    report += [f"  {k:34s} {v}" for k, v in sorted(stats.items())]
    if changed:
        report.append("")
        report.append("corrected (was -> official): " + "; ".join(
            f"{w} {a}->{b}" for w, a, b in changed[:25]) + (" ..." if len(changed) > 25 else ""))
    if removed:
        report.append("dropped (not in syllabus): " + ", ".join(w for w, _ in removed[:30])
                      + (" ..." if len(removed) > 30 else ""))
    if new_rows:
        report.append("added: " + "; ".join(
            f"{r['word']} [{r['tag'] or '-'}] {r['translation'][:26]}" for r in new_rows))
    if no_level:
        report.append("tokens without level (left untouched): " + ", ".join(no_level))

    text = "\n".join(report)
    print(text)
    if not args.dry_run:
        with open(args.report, "w", encoding="utf-8") as fh:
            fh.write(text + "\n")
        print(f"\ndictionary written to {out_path}")


if __name__ == "__main__":
    main()
