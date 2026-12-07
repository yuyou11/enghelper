#!/usr/bin/env python3
"""Build the shared OCR phrase-matching index.

`scripts/import_english_phrases.py` writes ``data/vault/phrases-extra.tsv``
(vault word books + english-phrases, with exam tags and Chinese glosses).  The
phone dictionary itself does not ship those entries; the OCR flow only needs
them as a lookup lexicon so a recognized line can propose collocations such as
"give up" or "pay attention to".

Output: ``data/phrases/phrases.json`` (a compact array of
``[phrase, translation, tag, core]`` rows) and ``data/phrases/lemmas.json``
(inflected form -> base form).  Both are generated, ignored by git and shared:
the desktop app reads them in place, while ``mobile/scripts/build_apk.sh``
copies them into ``mobile/www/`` before packaging the APK.
"""

from __future__ import annotations

import argparse
import json
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_TSV = ROOT / "data" / "vault" / "phrases-extra.tsv"
DEFAULT_DB = ROOT / "data" / "ecdict.db"
DEFAULT_OUT = ROOT / "data" / "phrases" / "phrases.json"
DEFAULT_LEMMAS_OUT = ROOT / "data" / "phrases" / "lemmas.json"

CJK = re.compile(r"[\u4e00-\u9fff]")
TOKEN = re.compile(r"[A-Za-z][A-Za-z'’\-]*")
STOPWORDS = set((
    "a an the be am is are was were been being do does did done "
    "have has had to of in on at for with by from up down out off away back into onto about as than "
    "that this these those it its one one's sb sth somebody someone something not no and or but if so "
    "such very more most least own same other another will would shall should can could may might must "
    "here there when where why how what which who whom whose"
).split())
LEMMA = re.compile(r"(?:^|/)0:([^/]+)")


def core_word(phrase: str) -> str:
    for raw in phrase.split():
        token = re.sub(r"[^a-z'\-]", "", raw.lower())
        if not token or token in STOPWORDS:
            continue
        return re.sub(r"[^A-Za-z'\-]", "", raw)
    return ""


def build_lemma_map(db_path: Path, tokens: set[str]) -> dict[str, str]:
    """Inflected form -> base form, limited to bases used by the phrase index.

    Keeps the file small (about 9k entries) while covering "gave up" -> "give up"
    and similar OCR text.
    """
    if not db_path.is_file() or not tokens:
        return {}
    mapping: dict[str, str] = {}
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        rows = conn.execute(
            "SELECT word, exchange FROM stardict WHERE exchange IS NOT NULL AND exchange != ''"
        )
        for word, exchange in rows:
            match = LEMMA.search(exchange or "")
            if not match:
                continue
            lemma = match.group(1).strip()
            key = str(word).lower()
            if lemma and lemma.lower() in tokens and key != lemma.lower():
                mapping[key] = lemma
    finally:
        conn.close()
    return mapping


def lemma_map(db_path: Path, words: set[str]) -> dict[str, str]:
    if not db_path.is_file() or not words:
        return {}
    result: dict[str, str] = {}
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        items = sorted(words)
        for start in range(0, len(items), 400):
            chunk = items[start:start + 400]
            placeholders = ",".join("?" for _ in chunk)
            rows = conn.execute(
                f"SELECT word, exchange FROM stardict WHERE word IN ({placeholders}) COLLATE NOCASE",
                chunk,
            )
            for word, exchange in rows:
                match = LEMMA.search(exchange or "")
                lemma = (match.group(1) if match else "").strip()
                if lemma and lemma.lower() != str(word).lower():
                    result[str(word).lower()] = lemma
    finally:
        conn.close()
    return result


def phrase_tokens(word: str) -> list[str]:
    return TOKEN.findall(word.replace("’", "'"))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tsv", type=Path, default=DEFAULT_TSV)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--lemmas-out", type=Path, default=DEFAULT_LEMMAS_OUT)
    args = parser.parse_args()

    if not args.tsv.is_file():
        raise SystemExit(f"找不到词组层：{args.tsv}\n先运行 scripts/import_english_phrases.py")

    rows: dict[str, list[str]] = {}
    dropped = 0
    for line in args.tsv.read_text(encoding="utf-8").splitlines():
        if not line or line.startswith("#") or line.startswith("word\t"):
            continue
        parts = line.split("\t")
        if len(parts) < 4:
            dropped += 1
            continue
        word, tag, translation = parts[0].strip(), parts[1].strip(), parts[3].strip()
        tokens = phrase_tokens(word)
        if not word or not translation or not CJK.search(translation) or not 2 <= len(tokens) <= 5:
            dropped += 1
            continue
        key = " ".join(tokens).lower()
        rows[key] = [word, translation, tag, core_word(word)]

    # Show the dictionary lemma (be supposed to -> suppose) so the chip matches
    # the headword a learner would look up.
    cores = {row[3].lower() for row in rows.values() if row[3]}
    lemmas = lemma_map(args.db, cores)
    for row in rows.values():
        lemma = lemmas.get(row[3].lower())
        if lemma:
            row[3] = lemma

    payload = sorted(rows.values(), key=lambda row: row[0].lower())
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    size = args.out.stat().st_size
    token_set = {token for row in payload for token in phrase_tokens(row[0])}
    inflections = build_lemma_map(args.db, token_set)
    args.lemmas_out.parent.mkdir(parents=True, exist_ok=True)
    args.lemmas_out.write_text(
        json.dumps(inflections, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )
    print(f"phrases: {len(payload):,} (dropped {dropped:,}, core lemmas {len(lemmas):,})")
    print(f"inflections: {len(inflections):,} ({args.lemmas_out.stat().st_size / 1e6:.2f} MB)")
    print(f"size: {size / 1e6:.2f} MB -> {args.out}")
    print(f"generated: {datetime.now(timezone.utc).replace(microsecond=0).isoformat()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
