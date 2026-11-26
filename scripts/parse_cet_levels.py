#!/usr/bin/env python3
"""Recover the CET-4 / CET-6 split from the official 2016 syllabus PDF.

The syllabus word table marks every CET-6 word with a star (★); the word list
in the cet-word-list repo was transcribed with the stars stripped, so the level
information was lost. This script reads the PDF's text layer with coordinates
(``pdftotext -bbox-layout``), rebuilds each table row from the glyph fragments
(the PDF is letter-spaced, so words are split into overlapping boxes), and
writes a ``word,level`` mapping.

Output: data/cet/cet-levels.csv with columns word,level,role,source_page
"""

import argparse
import csv
import os
import re
import subprocess
import tempfile
import unicodedata
import xml.etree.ElementTree as ET

NS = "{http://www.w3.org/1999/xhtml}"
WORD_RE = re.compile(r"^[★]?[A-Za-z][A-Za-z'’\-/(). 0-9]*$")
HEAD_X = 100.0      # headword column starts around x=81, star glyph at x=69
LINE_TOL = 5.0      # same-row glyphs differ by < 1pt; rows are ~14pt apart
CELL_GAP = 1.0      # letters inside a word overlap; any positive gap is a new cell


def normalise(text: str) -> str:
    """Repair the PDF's broken glyph mapping (hyphen -> full-width G)."""
    return unicodedata.normalize("NFKC", text.replace("\uff27", "-"))


def dump_bbox(pdf: str, first: int, last: int) -> str:
    fd, path = tempfile.mkstemp(suffix=".xml")
    os.close(fd)
    subprocess.run(
        ["pdftotext", "-f", str(first), "-l", str(last), "-bbox-layout", pdf, path],
        check=True,
    )
    return path


def row_cells(glyphs: list[tuple[float, float, str]]) -> list[str]:
    """Split one visual row into cells (words / derived forms) at positive gaps."""
    cells: list[list[tuple[float, float, str]]] = []
    for x0, x1, text in sorted(glyphs):
        if cells and x0 - cells[-1][-1][1] <= CELL_GAP:
            cells[-1].append((x0, x1, text))
        else:
            cells.append([(x0, x1, text)])
    texts = ["".join(t for _, _, t in cell) for cell in cells]
    # a lone star glyph forms its own cell; fold it into the word that follows
    merged: list[str] = []
    for t in texts:
        if t == "★":
            merged.append("★")
        elif merged and merged[-1] == "★":
            merged[-1] += t
        else:
            merged.append(t)
    return merged


def parse(pdf: str, first: int, last: int) -> list[tuple[str, str, list[str], int]]:
    """Return (headword, level, derived_forms, page) for every table row."""
    path = dump_bbox(pdf, first, last)
    try:
        tree = ET.parse(path)
    finally:
        os.unlink(path)

    rows = []
    for page_no, page in enumerate(tree.getroot().iter(NS + "page"), start=first):
        glyphs = []
        for w in page.iter(NS + "word"):
            y = float(w.get("yMin"))
            if y < 62 or y > 700:      # running head / page number
                continue
            glyphs.append((float(w.get("xMin")), float(w.get("xMax")), y, normalise(w.text or "")))

        rows_by_y: list[list[tuple[float, float, float, str]]] = []
        for g in sorted(glyphs, key=lambda r: r[2]):
            if rows_by_y and abs(g[2] - rows_by_y[-1][0][2]) <= LINE_TOL:
                rows_by_y[-1].append(g)
            else:
                rows_by_y.append([g])

        for row in rows_by_y:
            cells = row_cells([(x0, x1, t) for x0, x1, _, t in row])
            if not cells:
                continue
            head = cells[0].strip()
            level = "cet6" if head.startswith("★") else "cet4"
            word = re.sub(r"\d+$", "", head.lstrip("★").strip())
            if not WORD_RE.match(head) or len(word) < 1:
                continue
            forms = []
            for cell in cells[1:]:
                cell = cell.strip()
                if WORD_RE.match(cell) and not cell.startswith("★"):
                    forms.append(cell.lstrip("★"))
            rows.append((word, level, forms, page_no))
    return rows


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--pdf", default="data/meta/cet-syllabus.pdf")
    ap.add_argument("--first", type=int, default=20)
    ap.add_argument("--last", type=int, default=149)
    ap.add_argument("--out", default="data/cet/cet-levels.csv")
    args = ap.parse_args()

    rows = parse(args.pdf, args.first, args.last)
    heads = {}
    conflicts = []
    for word, level, _forms, page in rows:
        key = word.lower()
        if key in heads and heads[key][0] != level:
            conflicts.append((word, heads[key][0], level, heads[key][1], page))
        heads.setdefault(key, (level, page, word))

    with open(args.out, "w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["word", "level", "role", "page"])
        for word, level, forms, page in rows:
            w.writerow([word, level, "head", page])
            for f in forms:
                w.writerow([f, level, "derived", page])

    starred = sum(1 for v in heads.values() if v[0] == "cet6")
    print(f"rows parsed      : {len(rows)}")
    print(f"unique headwords : {len(heads)}  (syllabus says 5,418)")
    print(f"cet6 headwords   : {starred}  (syllabus says 2,551)")
    print(f"cet4 headwords   : {len(heads) - starred}")
    if conflicts:
        print(f"level conflicts  : {len(conflicts)} e.g. {conflicts[:5]}")
    print(f"written          : {args.out}")


if __name__ == "__main__":
    main()
