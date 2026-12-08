"""Offline collocation matching for OCR lines (port of the mobile P1/P2 rules).

The phone build matches phrases from ``scripts/build_phrase_index.py``: a
compact ``[phrase, translation, tag, core]`` lexicon plus an inflection map.
This module is the Qt-free Python port.  It takes recognised lines with pixel
boxes, groups them into reading columns, and proposes collocations such as
"give up" or "pay attention to" for the OCR tab.

Rules (kept in sync with ``mobile/www/app.js``):

* P1 -- without coordinates every line is its own stream, so a match never
  crosses a line boundary.
* P2 -- with coordinates, vertical gutters split the page into columns; only
  lines in the same column may be joined, and only when the vertical gap,
  punctuation, line width, word count and lowercase start all allow it.
* Matching is longest-first over 2..6 tokens; inflected forms fall back to the
  lemma map; separable phrasal verbs ("give it up") are recognised inside one
  line; results are de-duplicated per page.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Sequence

TOKEN_RE = re.compile(r"[A-Za-z][A-Za-z'\-]*")
SENTENCE_END = re.compile(r"[.!?;:。！？；：]$")
LOWERCASE_START = re.compile(r"[a-z]")

STOPWORDS = frozenset(
    (
        "a an the be am is are was were been being do does did done "
        "have has had to of in on at for with by from up down out off away back into onto about as than "
        "that this these those it its one one's sb sth somebody someone something not no and or but if so "
        "such very more most least own same other another will would shall should can could may might must "
        "here there when where why how what which who whom whose"
    ).split()
)

# Particles that can detach from their verb ("give it up", "take the day off").
PARTICLES = frozenset("up down out off away back over through along apart aside in on".split())

DEFAULT_MAX_WORDS = 5
HARD_MAX_WORDS = 6
MIN_GUTTER = 24.0
GUTTER_RATIO = 0.04
MIN_LINE_WORDS = 3
JOIN_WIDTH_RATIO = 0.7
MAX_LINE_GAP = 30.0
MAX_LINE_GAP_RATIO = 1.2
MAX_LINE_SPAN = 1


@dataclass(frozen=True)
class PhraseEntry:
    """One phrase from ``phrases.json``."""

    word: str
    translation: str
    tag: str = ""
    core: str = ""


@dataclass(frozen=True)
class PhraseHit:
    """A phrase found in recognised text, ready for the OCR candidate table."""

    word: str
    translation: str
    tag: str = ""
    core: str = ""


@dataclass
class LayoutStream:
    """One reading stream: ordered line texts and whether i->i+1 may be joined."""

    texts: list[str]
    joinable: list[bool]


def phrase_tokens(text: Any) -> list[str]:
    """Lowercase word tokens, normalising curly apostrophes (matches app.js)."""
    return TOKEN_RE.findall(str(text or "").replace("\u2019", "'").lower())


def core_word(phrase: Any) -> str:
    """First non-stopword token, the way the phone labels a phrase card."""
    for raw in str(phrase or "").split():
        token = re.sub(r"[^a-z'\-]", "", raw.lower())
        if not token or token in STOPWORDS:
            continue
        return re.sub(r"[^A-Za-z'\-]", "", raw)
    return ""


def _line_text(line: Any) -> str:
    if isinstance(line, dict):
        return str(line.get("words") or line.get("text") or "").strip()
    return str(getattr(line, "words", "") or getattr(line, "text", "") or "").strip()


def _line_box(line: Any) -> tuple[int, int, int, int] | None:
    raw = line.get("box") if isinstance(line, dict) else getattr(line, "box", None)
    return valid_box(raw)


def valid_box(raw: Any) -> tuple[int, int, int, int] | None:
    """Accept ``(left, top, right, bottom)``; reject degenerate/malformed boxes."""
    if not isinstance(raw, (tuple, list)) or len(raw) < 4:
        return None
    try:
        left, top, right, bottom = (int(value) for value in raw[:4])
    except (TypeError, ValueError):
        return None
    if right <= left or bottom <= top:
        return None
    return left, top, right, bottom


class PhraseIndex:
    """Loaded phrase lexicon plus the matching rules."""

    def __init__(
        self,
        entries: dict[str, PhraseEntry] | None = None,
        lemmas: dict[str, str] | None = None,
        *,
        max_words: int = DEFAULT_MAX_WORDS,
    ) -> None:
        self.map: dict[str, PhraseEntry] = entries or {}
        self.lemmas: dict[str, str] = lemmas or {}
        self.max_words = max(2, min(int(max_words or DEFAULT_MAX_WORDS), HARD_MAX_WORDS))

    def __len__(self) -> int:
        return len(self.map)

    def __bool__(self) -> bool:
        return bool(self.map)

    # -- loading ---------------------------------------------------------
    @classmethod
    def load(cls, phrases_path: str | Path, lemmas_path: str | Path | None = None) -> "PhraseIndex":
        """Load the generated index; a missing/unreadable file yields an empty index.

        Phrase candidates are an optimisation, never a hard requirement: an old
        build or a partial install must still start and recognise words.
        """
        entries, max_words = _load_phrases(Path(phrases_path))
        lemmas = _load_lemmas(Path(lemmas_path)) if lemmas_path is not None else {}
        return cls(entries, lemmas, max_words=max_words)

    @classmethod
    def empty(cls) -> "PhraseIndex":
        return cls()

    # -- matching --------------------------------------------------------
    def _base(self, token: str) -> str:
        return self.lemmas.get(token, token)

    def entry_for(self, tokens: Sequence[str]) -> PhraseEntry | None:
        """Exact match first, then the lemma-normalised form (as app.js does)."""
        if not tokens:
            return None
        raw = " ".join(tokens)
        direct = self.map.get(raw)
        if direct is not None:
            return direct
        normalized = " ".join(self._base(token) for token in tokens)
        if normalized == raw:
            return None
        return self.map.get(normalized)

    def separable_hits(self, flat: Sequence[tuple[str, int]]) -> list[PhraseHit]:
        """Detect "give it up" / "take the day off" within one line."""
        hits: list[PhraseHit] = []
        seen: set[str] = set()
        for index, (token, line_index) in enumerate(flat):
            verb = self._base(token)
            for gap in (1, 2):
                particle_index = index + gap + 1
                if particle_index >= len(flat):
                    break
                if flat[particle_index][1] != line_index:
                    break
                particle = flat[particle_index][0]
                if particle not in PARTICLES:
                    continue
                key = f"{verb} {particle}"
                if key in seen:
                    continue
                entry = self.map.get(key)
                if entry is None:
                    continue
                seen.add(key)
                hits.append(_hit(entry))
        return hits

    def match_stream(self, stream: LayoutStream) -> list[PhraseHit]:
        """Longest-first n-gram matching inside one stream."""
        if not stream or not stream.texts or not self.map:
            return []
        flat: list[tuple[str, int]] = []
        for line_index, text in enumerate(stream.texts):
            flat.extend((token, line_index) for token in phrase_tokens(text))
        if not flat:
            return []

        hits: list[PhraseHit] = []
        index = 0
        while index < len(flat):
            matched = False
            max_length = min(self.max_words, len(flat) - index)
            for length in range(max_length, 1, -1):
                span = flat[index:index + length]
                if span[-1][1] - span[0][1] > MAX_LINE_SPAN:
                    break  # longer matches can only span more lines
                if not self._join_allowed(span, stream):
                    continue
                entry = self.entry_for([token for token, _ in span])
                if entry is None:
                    continue
                hits.append(_hit(entry))
                index += length
                matched = True
                break
            if not matched:
                index += 1

        seen = {hit.word.lower() for hit in hits}
        for hit in self.separable_hits(flat):
            key = hit.word.lower()
            if key in seen:
                continue
            seen.add(key)
            hits.append(hit)
        return hits

    @staticmethod
    def _join_allowed(span: Sequence[tuple[str, int]], stream: LayoutStream) -> bool:
        for step in range(1, len(span)):
            if span[step][1] == span[step - 1][1]:
                continue
            if not stream.joinable[span[step][1]]:
                return False
        return True

    def match_line(self, text: str) -> list[PhraseHit]:
        """P1 helper: match inside a single line (used by tests and callers)."""
        return self.match_stream(LayoutStream(texts=[str(text or "")], joinable=[False]))

    def collect(self, lines: Iterable[Any]) -> list[PhraseHit]:
        """Layout + match a page of ``OcrLine``-like objects, de-duplicated."""
        rows: list[PhraseHit] = []
        seen: set[str] = set()
        for stream in layout_lines(lines):
            for hit in self.match_stream(stream):
                key = hit.word.lower()
                if key in seen:
                    continue
                seen.add(key)
                rows.append(hit)
        return rows


PLACEHOLDER_TOKENS = frozenset(
    {"sb", "sth", "sbs", "sths", "sb's", "sth's", "somebody", "something"}
)


def placeholder_phrase_hit(index: PhraseIndex, text: str) -> PhraseHit | None:
    """Match dictionary-style collocations such as ``pair sb with sth``.

    ``sb`` / ``sth`` are placeholders, so the phrase is not a head word.  Drop
    them, look up the reduced phrase (``pair with``) and keep the original
    spelling as the candidate so it can be added to the wordbook.
    """
    tokens = phrase_tokens(text)
    if len(tokens) < 2 or not any(token in PLACEHOLDER_TOKENS for token in tokens):
        return None
    reduced = [token for token in tokens if token not in PLACEHOLDER_TOKENS]
    if len(reduced) < 2:
        return None
    word = " ".join(tokens)
    entry = index.entry_for(reduced)
    if entry is None:
        return PhraseHit(word=word, translation="", core=core_word(word))
    return PhraseHit(
        word=word,
        translation=entry.translation,
        tag=entry.tag,
        core=entry.core or core_word(entry.word),
    )


def _hit(entry: PhraseEntry) -> PhraseHit:
    return PhraseHit(
        word=entry.word,
        translation=entry.translation,
        tag=entry.tag,
        core=entry.core or core_word(entry.word),
    )


def _load_phrases(path: Path) -> tuple[dict[str, PhraseEntry], int]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}, DEFAULT_MAX_WORDS
    if not isinstance(payload, list):
        return {}, DEFAULT_MAX_WORDS

    entries: dict[str, PhraseEntry] = {}
    max_words = 2
    for row in payload:
        if not isinstance(row, (list, tuple)) or len(row) < 2:
            continue
        phrase = str(row[0] or "").strip()
        translation = str(row[1] or "").strip()
        if not phrase or not translation:
            continue
        tokens = phrase_tokens(phrase)
        if not 2 <= len(tokens) <= HARD_MAX_WORDS:
            continue
        key = " ".join(tokens)
        if key in entries:
            continue
        entries[key] = PhraseEntry(
            word=phrase,
            translation=translation,
            tag=str(row[2] or "").strip() if len(row) > 2 else "",
            core=str(row[3] or "").strip() if len(row) > 3 else "",
        )
        max_words = max(max_words, len(tokens))
    return entries, max_words


def _load_lemmas(path: Path) -> dict[str, str]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(payload, dict):
        return {}
    return {str(key).lower(): str(value).lower() for key, value in payload.items() if value}


def layout_lines(lines: Iterable[Any]) -> list[LayoutStream]:
    """Group OCR lines into columns and mark which boundaries may be joined.

    Mirrors ``layoutOcrLines`` in app.js.  Lines without a box (older clients)
    keep every line isolated, preserving the P1 behaviour.
    """
    items: list[tuple[Any, str, tuple[int, int, int, int] | None]] = []
    for line in lines or []:
        text = _line_text(line)
        if text:
            items.append((line, text, _line_box(line)))
    if not items:
        return []

    boxed = [item for item in items if item[2] is not None]
    if not boxed:
        return [LayoutStream(texts=[text for _, text, _ in items], joinable=[False] * len(items))]

    spans = sorted((box[0], box[2]) for _, _, box in boxed)
    merged: list[list[int]] = []
    for left, right in spans:
        if not merged or left > merged[-1][1]:
            merged.append([left, right])
        else:
            merged[-1][1] = max(merged[-1][1], right)
    content_left = merged[0][0]
    content_right = merged[-1][1]
    content_width = max(1, content_right - content_left)
    min_gutter = max(MIN_GUTTER, content_width * GUTTER_RATIO)

    boundaries: list[float] = []
    for index in range(1, len(merged)):
        gap = merged[index][0] - merged[index - 1][1]
        if gap >= min_gutter:
            boundaries.append((merged[index][0] + merged[index - 1][1]) / 2.0)

    columns: list[list[tuple[Any, str, tuple[int, int, int, int]]]] = [
        [] for _ in range(len(boundaries) + 1)
    ]
    wide: list[tuple[Any, str, tuple[int, int, int, int]]] = [
        item for item in items if item[2] is None
    ]
    for item in boxed:
        _, _, box = item
        assert box is not None  # narrowed by the list comprehension
        if any(box[0] < boundary < box[2] for boundary in boundaries):
            wide.append(item)
            continue
        center = (box[0] + box[2]) / 2.0
        column = sum(1 for boundary in boundaries if center > boundary)
        columns[column].append(item)

    streams: list[LayoutStream] = []
    for column_items in columns:
        if not column_items:
            continue
        column_items.sort(key=lambda item: (item[2][1], item[2][0]))
        widths = sorted(item[2][2] - item[2][0] for item in column_items)
        heights = sorted(item[2][3] - item[2][1] for item in column_items)
        column_width = widths[-1]
        median_height = heights[len(heights) // 2] if heights[len(heights) // 2] else 24

        texts = [item[1] for item in column_items]
        joinable = [False] * len(column_items)
        for index in range(1, len(column_items)):
            previous = column_items[index - 1]
            current = column_items[index]
            gap = current[2][1] - previous[2][3]
            if gap < -2 or gap > max(median_height * MAX_LINE_GAP_RATIO, MAX_LINE_GAP):
                continue
            if SENTENCE_END.search(previous[1]):
                continue
            if previous[2][2] - previous[2][0] < column_width * JOIN_WIDTH_RATIO:
                continue
            # Wrapped prose keeps several words; word-list rows are 2-3 tokens.
            if len(phrase_tokens(previous[1])) < MIN_LINE_WORDS:
                continue
            first = current[1][:1]
            if not LOWERCASE_START.match(first):
                continue
            joinable[index] = True
        streams.append(LayoutStream(texts=texts, joinable=joinable))

    for _, text, _ in wide:
        streams.append(LayoutStream(texts=[text], joinable=[False]))
    return streams
