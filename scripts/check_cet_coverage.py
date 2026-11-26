#!/usr/bin/env python3
"""Cross-check the CET word list against the ECDICT SQLite DB.

word-list.txt comes from the official CET syllabus PDF and carries a few
transcription artefacts that are not ECDICT headwords:

    analytic(al)  blond(e)      hono(u)r     distil(l)
    host¹         -ice          stor(e)y     encyclop(a)edia

This script expands those variants, then reports real coverage. With
--export it also writes a flat CSV of the matched entries (word, phonetic,
translation, tag) for direct use by the app.

Usage:
    python3 scripts/check_cet_coverage.py --export data/cet/cet-words.csv
"""

import argparse
import csv
import re
import sqlite3
import unicodedata

NO_PARENS = re.compile(r"\s*\([A-Za-z]+\)\s*")
INSERTED = re.compile(r"^([A-Za-z]+)\(([A-Za-z]+)\)([A-Za-z]*)$")

# Syllabus fragments that the merge script maps to a real headword.
ALIASES = {"(d'état)": "coup d'état"}


def strip_superscript(text: str) -> str:
    """Drop superscript sense markers (host¹, subject²) and the like."""
    return "".join(ch for ch in text if unicodedata.category(ch) != "No")


def expand(token: str) -> list[str]:
    """Return the headword variants a syllabus token may refer to."""
    forms = [token]
    # hono(u)r -> honor / honour ; stor(e)y -> story / storey
    m = INSERTED.match(token)
    if m:
        head, inner, rest = m.groups()
        forms += [head + rest, head + inner + rest]
    # analytic(al) -> analytic / analytical ; blond(e) -> blond / blonde
    if "(" in token:
        forms.append(NO_PARENS.sub("", token))
    # résumé -> resume, cliché -> cliche
    decomposed = unicodedata.normalize("NFKD", token)
    stripped = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    if stripped != token:
        forms.append(stripped)
    return list(dict.fromkeys(f for f in forms if f))


def load_tokens(path: str) -> tuple[int, list[str]]:
    lines = [ln.strip() for ln in open(path, encoding="utf-8") if ln.strip()]
    tokens: list[str] = []
    for line in lines:
        for token in re.split(r"[\s/]+", strip_superscript(line)):
            token = token.strip().strip(",.;")
            if not token or token.startswith("-"):
                continue  # bare suffix entries such as "-ice", "-sation"
            tokens.append(token)
    return len(lines), list(dict.fromkeys(tokens))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--list", default="data/repos/cet-word-list-master/word-list.txt")
    ap.add_argument("--db", default="data/ecdict.db")
    ap.add_argument("--export", default="")
    args = ap.parse_args()

    db = sqlite3.connect(args.db)
    lines_num, tokens = load_tokens(args.list)

    sql = ("SELECT word, phonetic, translation, tag FROM stardict"
           " WHERE word = ? COLLATE NOCASE")
    hits, misses, rows, seen = 0, [], [], set()
    for token in tokens:
        row = None
        forms = expand(token)
        if token in ALIASES:
            forms.append(ALIASES[token])
        for form in forms:
            row = db.execute(sql, (form,)).fetchone()
            if row is not None:
                break
        if row is None:
            misses.append(token)
            continue
        hits += 1
        key = row[0].lower()
        if key not in seen:
            seen.add(key)
            rows.append(row)

    total = len(tokens)
    report = [
        f"word-list.txt lines : {lines_num}",
        f"headword variants   : {total}",
        f"found in ECDICT     : {hits} ({hits / total * 100:.2f}%)",
        f"still missing       : {len(misses)}",
    ]
    if misses:
        report.append("  " + ", ".join(misses[:40]))
    print("\n".join(report))

    if args.export:
        # `level` mirrors the official syllabus classification (cet6 words are
        # the ones the PDF stars); `tag` keeps the full ECDICT tag string.
        with open(args.export, "w", encoding="utf-8", newline="") as fh:
            w = csv.writer(fh)
            w.writerow(["word", "phonetic", "translation", "level", "tag"])
            for word, phonetic, translation, tag in rows:
                tags = (tag or "").split()
                levels = [t for t in ("cet4", "cet6") if t in tags]
                w.writerow([word, phonetic, translation, "+".join(levels) or "-", tag])
        print(f"exported {len(rows)} unique entries -> {args.export}")


if __name__ == "__main__":
    main()
