"""Read-only access to the ECDICT SQLite dictionary plus word extraction helpers."""

from __future__ import annotations

import logging
import math
import re
import sqlite3
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Iterator

from .fuzzy import FuzzyIndex, is_fuzzy_query, normalize_word

logger = logging.getLogger(__name__)

# Common function words that are rarely worth putting in a personal wordbook.
STOPWORDS: frozenset[str] = frozenset(
    """
    a an the and or but if then than that this these those there here of to in on at by for with
    about against between into through during before after above below from up down out off over under
    again further once only own same so such no not nor too very can will just should now is am are was
    were be been being have has had having do does did doing done would could might must shall may
    i me my myself we us our ours ourselves you your yours yourself yourselves he him his himself she her
    hers herself it its itself they them their theirs themselves what which who whom whose when where why
    how all any both each few more most other some many much every either neither also as because while
    until unless though although whether yet still even ever never always often sometimes usually
    s t re ve ll d m o y ain don didn doesn isn wasn aren weren won couldn wouldn shouldn
    one two three four five six seven eight nine ten first second third many much few little
    another others anyone everyone someone something anything nothing everything somebody
    sb sth
    """.split()
)

WORD_RE = re.compile(r"[A-Za-z][A-Za-z'’\-]*")
_CLEAN_RE = re.compile(r"[^A-Za-z0-9]+")
_LEGAL_QUERY_RE = re.compile(r"^[A-Za-z0-9'’\- .]+$")

_EXCHANGE_LABELS = {
    "p": "过去式",
    "d": "过去分词",
    "i": "现在分词",
    "3": "第三人称单数",
    "r": "比较级",
    "t": "最高级",
    "s": "复数",
    "0": "原形",
    "1": "词形类型",
}

_SUFFIX_RULES: tuple[tuple[str, str], ...] = (
    ("ies", "y"),
    ("ied", "y"),
    ("ier", "y"),
    ("iest", "y"),
    ("ing", ""),
    ("ing", "e"),
    ("ed", ""),
    ("ed", "e"),
    ("es", ""),
    ("s", ""),
    ("ly", ""),
    ("ily", "y"),
    ("ably", "able"),
    ("ibly", "ible"),
    ("ally", "al"),
    ("er", ""),
    ("er", "e"),
    ("est", ""),
    ("est", "e"),
)

_VOWELS = set("aeiou")


@dataclass
class Entry:
    """One dictionary record, ready for display or for a wordbook entry."""

    word: str
    phonetic: str = ""
    translation: str = ""
    definition: str = ""
    pos: str = ""
    tag: str = ""
    exchange: str = ""
    collins: int = 0
    oxford: int = 0
    bnc: int = 0
    frq: int = 0
    matched_form: str = ""
    lemma: str = ""

    @property
    def exchange_map(self) -> dict[str, str]:
        result: dict[str, str] = {}
        for part in self.exchange.split("/"):
            if ":" in part:
                key, value = part.split(":", 1)
                result[key] = value
        return result

    def forms_text(self) -> str:
        """Human readable word forms, e.g. ``过去式: abandoned``."""
        parts: list[str] = []
        for key, value in self.exchange_map.items():
            if key in ("0", "1") or not value:
                continue
            label = _EXCHANGE_LABELS.get(key, key)
            parts.append(f"{label}: {value}")
        return "; ".join(parts)

    def to_plain_dict(self) -> dict[str, str]:
        return {
            "word": self.word,
            "phonetic": self.phonetic,
            "translation": self.translation,
            "definition": self.definition,
            "tag": self.tag,
        }


def clean_query(text: str) -> str:
    """Normalise a user query: trim, unify quotes, strip stray punctuation."""
    value = (text or "").strip().replace("’", "'").replace("‘", "'")
    value = re.sub(r"\s+", " ", value)
    return value.strip(" .,;:!?\"“”")


def sw_key(text: str) -> str:
    """Fuzzy key used by ECDICT's ``sw`` column."""
    return _CLEAN_RE.sub("", (text or "").lower())


def is_safe_query(text: str) -> bool:
    """Only allow characters that can appear in a dictionary head word."""
    return bool(_LEGAL_QUERY_RE.match(text or ""))


def _unescape(text: str) -> str:
    """ECDICT stores newlines as literal ``\\n`` sequences."""
    return (text or "").replace("\\r\\n", "\n").replace("\\n", "\n").strip()


def brief(text: str, limit: int = 70) -> str:
    """One-line preview for tables."""
    flat = re.sub(r"\s+", " ", (text or "").replace("\\n", " ")).strip()
    return flat if len(flat) <= limit else flat[: limit - 1] + "…"


def extract_words(text: str, *, filter_stopwords: bool = True, min_length: int = 2) -> list[str]:
    """Extract unique English word tokens from OCR text or a sentence.

    Keeps the original casing of the first occurrence and ignores single
    letters, pure numbers and (optionally) high-frequency function words.
    """
    seen: set[str] = set()
    result: list[str] = []
    for match in WORD_RE.finditer(text or ""):
        token = match.group(0).strip("'-'’")
        token = token.replace("’", "'")
        token = re.sub(r"[-']+$", "", token)
        token = re.sub(r"^[-']+", "", token)
        token = re.sub(r"'{2,}", "'", token)
        if not token or len(token) < min_length:
            continue
        if not re.search(r"[A-Za-z]", token):
            continue
        lowered = token.lower()
        if filter_stopwords and lowered in STOPWORDS:
            continue
        if lowered in seen:
            continue
        seen.add(lowered)
        result.append(token)
    return result


SHORT_SPLIT_WORDS: frozenset[str] = frozenset(
    """
    to be in on at by of up out off for and or as is it sth sb per not but nor so no
    """.split()
)


def split_compound_words(
    word: str,
    lookup,
    *,
    max_parts: int = 3,
    min_length: int = 6,
) -> list[str] | None:
    """Split a glued OCR token into dictionary words.

    OCR often returns neighbouring words without a space (``liveperformance``,
    ``sustainabledevelopment``).  Those tokens are not dictionary entries, so
    callers would drop them.  A small dynamic program over known words recovers
    the parts: ``live + performance``.

    ``lookup`` is any callable returning an entry (``word``, ``frq``, ``bnc``)
    or ``None``.  Parts without any frequency data are rejected unless they are
    common function words, which keeps ``conzestant`` from becoming
    ``con + zest + ant``.  Returns lowercase parts, or ``None``.
    """
    text = (word or "").strip().lower()
    if len(text) < min_length or not text.isalpha():
        return None

    def piece_cost(piece: str, entry) -> float | None:
        """None = not usable as a part."""
        if len(piece) == 1:
            return 4.0  # OCR noise between two real words (merelyfonly)
        if piece in SHORT_SPLIT_WORDS:
            return 1.4 + max(0, 3 - len(piece)) * 0.3
        if len(piece) < 4:
            return None
        rank = min((value for value in (
            int(getattr(entry, "frq", 0) or 0),
            int(getattr(entry, "bnc", 0) or 0),
        ) if value > 0), default=0)
        if not rank:
            return None  # rare/unknown head word: not a safe split point
        return 1.0 + max(0, 5 - len(piece)) * 0.4 + min(1.2, rank / 40000.0)

    size = len(text)
    best: list[tuple[float, list[str]] | None] = [None] * (size + 1)
    best[0] = (0.0, [])
    for end in range(1, size + 1):
        for start in range(max(0, end - 18), end):
            state = best[start]
            if state is None:
                continue
            piece = text[start:end]
            entry = lookup(piece) if len(piece) > 1 else None
            cost = piece_cost(piece, entry)
            if cost is None:
                continue
            total, parts = state
            if len(parts) + 1 > max_parts:
                continue
            total += cost
            if best[end] is None or total < best[end][0]:
                best[end] = (total, parts + [piece])
    final = best[size]
    if final is None:
        return None
    parts = [part for part in final[1] if len(part) > 1]
    if len(parts) < 2:
        return None
    if not any(len(part) >= 4 for part in parts):
        return None
    return parts


def chinese_score(entry: Entry, query: str) -> float:
    """Relevance of a Chinese->English hit.

    A core sense (``n. 历史``) outranks a passing mention, and a common word
    (low COCA/BNC rank) outranks a rare compound.
    """
    text = entry.translation
    index = text.find(query)
    if index < 0:
        return 0.0
    before = text[max(0, index - 6):index]
    after = text[index + len(query): index + len(query) + 1]
    score = 0.0
    if re.search(r"(?:^|[;；,，、。\s])\s*[a-z]{1,6}\.\s*$", before, re.I):
        score += 12.0
    elif index == 0 or (before and before[-1] in " ;；,，、。\n\t(（[【"):
        score += 6.0
    if not after or after in " \t\n,，;；、。：:）)]】":
        score += 3.0
    score += max(0.0, 9.0 - len(text) / 18.0)
    if entry.tag:
        score += 3.0
    rank = entry.frq or entry.bnc or 0
    if rank > 0:
        score += max(0.0, 22.0 - math.log10(rank) * 4.5)
    return score


def _dedouble(candidate: str) -> str | None:
    """``runn`` -> ``run`` for doubled final consonants."""
    if len(candidate) >= 3 and candidate[-1] == candidate[-2] and candidate[-1] not in _VOWELS:
        return candidate[:-1]
    return None


def lemma_candidates(word: str) -> Iterator[str]:
    """Yield plausible base forms for an inflected word (best effort)."""
    lowered = word.lower()
    for suffix, replacement in _SUFFIX_RULES:
        if not lowered.endswith(suffix):
            continue
        stem = lowered[: -len(suffix)] + replacement
        if len(stem) < 2:
            continue
        if suffix == "s" and lowered.endswith("ss"):
            continue
        yield stem
        dedoubled = _dedouble(stem.rstrip("e") if stem.endswith("e") else stem)
        if dedoubled:
            yield dedoubled
        if suffix in ("ing", "ed") and stem and stem[-1] not in _VOWELS and stem[-1] != "y":
            yield stem + "e"


def _common_prefix(a: str, b: str, limit: int = 8) -> int:
    count = 0
    for left, right in zip(a, b):
        if left != right or count >= limit:
            break
        count += 1
    return count


class DictDB:
    """Thread-safe, read-only ECDICT wrapper."""

    COLUMNS = (
        "word, phonetic, translation, definition, pos, tag, exchange, collins, oxford, bnc, frq"
    )

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        if not self.path.exists():
            raise FileNotFoundError(f"找不到词典数据库：{self.path}")
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(self.path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA query_only = ON")
        self.count = self._scalar("SELECT count(*) FROM stardict")
        self._cache: dict[str, Entry | None] = {}
        self._cache_lock = threading.Lock()
        self._fuzzy: FuzzyIndex | None = None
        self._fuzzy_mtime: float = -1.0
        self._fuzzy_error = ""
        self._fuzzy_warned = False
        self._fuzzy_lock = threading.Lock()

    # -- basics ----------------------------------------------------------
    def _scalar(self, sql: str, params: Iterable[object] = ()) -> int:
        with self._lock:
            row = self._conn.execute(sql, tuple(params)).fetchone()
        return int(row[0]) if row and row[0] is not None else 0

    def close(self) -> None:
        with self._lock:
            self._conn.close()
        self._fuzzy = None
        self._cache.clear()

    def _row_to_entry(self, row: sqlite3.Row) -> Entry:
        data = {key: row[key] for key in row.keys()}
        return Entry(
            word=data.get("word") or "",
            phonetic=data.get("phonetic") or "",
            translation=_unescape(data.get("translation") or ""),
            definition=_unescape(data.get("definition") or ""),
            pos=data.get("pos") or "",
            tag=data.get("tag") or "",
            exchange=data.get("exchange") or "",
            collins=int(data.get("collins") or 0),
            oxford=int(data.get("oxford") or 0),
            bnc=int(data.get("bnc") or 0),
            frq=int(data.get("frq") or 0),
        )

    def _select(
        self, where: str, params: Iterable[object], limit: int = 20, order: str = ""
    ) -> list[Entry]:
        sql = f"SELECT {self.COLUMNS} FROM stardict WHERE {where}"
        if order:
            sql += f" ORDER BY {order}"
        sql += " LIMIT ?"
        with self._lock:
            rows = self._conn.execute(sql, (*tuple(params), limit)).fetchall()
        return [self._row_to_entry(row) for row in rows]

    # -- lookup ----------------------------------------------------------
    def _exact(self, word: str) -> Entry | None:
        rows = self._select("word = ? COLLATE NOCASE", (word,), 1)
        return rows[0] if rows else None

    def _sw(self, word: str) -> Entry | None:
        key = sw_key(word)
        if not key:
            return None
        rows = self._select("sw = ?", (key,), 1)
        return rows[0] if rows else None

    def lookup(self, word: str, *, use_cache: bool = True) -> Entry | None:
        """Look a word up: exact -> fuzzy key -> inflection heuristics."""
        query = clean_query(word)
        if not query:
            return None
        cache_key = query.lower()
        if use_cache:
            with self._cache_lock:
                if cache_key in self._cache:
                    cached = self._cache[cache_key]
                    return Entry(**cached.__dict__) if cached else None

        entry = self._exact(query) or self._sw(query)
        matched = entry.word if entry else ""
        if entry is None and " " not in query:
            for candidate in lemma_candidates(query):
                entry = self._exact(candidate)
                if entry:
                    matched = candidate
                    break
        if entry is not None:
            if matched and matched.lower() != entry.word.lower():
                entry.matched_form = matched
            lemma = entry.exchange_map.get("0", "")
            if lemma and lemma.lower() != entry.word.lower():
                entry.lemma = lemma
        if use_cache:
            with self._cache_lock:
                if len(self._cache) > 4096:
                    self._cache.clear()
                self._cache[cache_key] = Entry(**entry.__dict__) if entry else None
            return Entry(**entry.__dict__) if entry else None
        return entry

    def lookup_many(self, words: Iterable[str]) -> list[Entry | None]:
        return [self.lookup(word) for word in words]

    def lookup_exact(self, word: str) -> Entry | None:
        """Head-word-only lookup (no lemma/fuzzy fallbacks)."""
        query = clean_query(word)
        return self._exact(query) if query else None

    def split_compound(self, word: str) -> list[str] | None:
        """Dictionary split of a glued OCR token; see split_compound_words."""
        return split_compound_words(word, self.lookup_exact)

    # -- fuzzy lookup ----------------------------------------------------
    @property
    def fuzzy_path(self) -> Path:
        """``fuzzy.bin`` lives next to ``ecdict.db`` in every install layout."""
        return self.path.with_name("fuzzy.bin")

    def fuzzy_index(self) -> FuzzyIndex | None:
        """Load the BK-tree lazily; ``None`` when it was never generated."""
        path = self.fuzzy_path
        try:
            mtime = path.stat().st_mtime
        except OSError:
            self._fuzzy = None
            self._fuzzy_error = "模糊索引未生成"
            return None
        with self._fuzzy_lock:
            if self._fuzzy is not None and self._fuzzy_mtime == mtime:
                return self._fuzzy
            try:
                index = FuzzyIndex.load(path)
            except (OSError, ValueError) as exc:
                self._fuzzy = None
                self._fuzzy_mtime = mtime
                self._fuzzy_error = str(exc)
                if not self._fuzzy_warned:
                    logger.warning("模糊索引不可用（%s）：%s", path, exc)
                    self._fuzzy_warned = True
                return None
            self._fuzzy = index
            self._fuzzy_mtime = mtime
            self._fuzzy_error = ""
            return index

    def fuzzy_available(self) -> bool:
        return self.fuzzy_index() is not None

    @property
    def fuzzy_error(self) -> str:
        """Human readable reason for a missing/unreadable index."""
        self.fuzzy_index()
        return self._fuzzy_error

    def fuzzy_search(
        self,
        query: str,
        *,
        limit: int = 20,
        include_exact: bool = True,
        wide: bool = False,
    ) -> list[Entry]:
        """Ranked approximate matches for ``query``.

        One edit (plus adjacent transpositions) is the fast default.  ``wide``
        retries with the index's full radius when that finds nothing, which is
        what the explicit "模糊匹配" mode does.
        """
        key = normalize_word(query)
        if not is_fuzzy_query(key):
            return []
        index = self.fuzzy_index()
        if index is None:
            return []
        candidate_limit = max(120, min(limit * 6, 400))
        hits = index.search(key, radius=1, limit=candidate_limit)
        if not hits and wide:
            hits = index.search(key, radius=index.radius, limit=candidate_limit)
        if not hits:
            return []
        return self._rank_fuzzy(key, hits, limit, include_exact)

    def fuzzy_suggest(self, query: str, limit: int = 6) -> list[Entry]:
        """Spelling suggestions for a missed lookup (fast path only)."""
        return self.fuzzy_search(query, limit=limit, include_exact=False)

    def _rank_fuzzy(
        self,
        query: str,
        hits: Iterable[tuple[int, str]],
        limit: int,
        include_exact: bool,
    ) -> list[Entry]:
        scored: list[tuple[float, int, int, str, Entry]] = []
        seen: set[str] = set()
        for distance, word in hits:
            key = word.lower()
            if key in seen:
                continue
            seen.add(key)
            if not include_exact and key == query:
                continue
            entry = self._exact(word)
            if entry is None:
                continue
            rank = entry.frq or entry.bnc or 0
            if rank <= 0:
                rank_boost = 0.0
            elif rank <= 1000:
                rank_boost = 1.2
            elif rank <= 3000:
                rank_boost = 0.5
            elif rank <= 8000:
                rank_boost = 0.2
            else:
                rank_boost = 0.0
            common = _common_prefix(query, key)
            prefix_boost = 0.6 if common >= 4 else 0.3 if common >= 3 else 0.0
            scored.append(
                (
                    distance - rank_boost - prefix_boost,
                    rank or 10**9,
                    len(entry.word),
                    key,
                    entry,
                )
            )
        scored.sort(key=lambda item: item[:4])
        return [item[4] for item in scored[:limit]]

    def search(self, query: str, *, mode: str = "prefix", limit: int = 100) -> list[Entry]:
        """Search head words: ``exact`` | ``prefix`` | ``contains`` | ``fuzzy``."""
        query = clean_query(query)
        if not query:
            return []
        if re.search(r"[\u4e00-\u9fff]", query):
            # Chinese queries match the translation column.  Pull a generous
            # candidate set, then rank by sense position + frequency.
            candidates = self._select(
                "translation LIKE ?",
                (f"%{query}%",),
                max(limit, 800),
                order="(CASE WHEN frq > 0 THEN 0 ELSE 1 END), frq, length(translation)",
            )

            def key(entry: Entry) -> tuple[float, int, int, str]:
                rank = entry.frq or entry.bnc or 10 ** 9
                return (-chinese_score(entry, query), rank, len(entry.word), entry.word.lower())

            candidates.sort(key=key)
            return candidates[:limit]
        if mode == "exact" or " " in query:
            exact = self.lookup(query)
            return [exact] if exact else []
        if mode == "fuzzy":
            return self.fuzzy_search(query, limit=limit, wide=True)
        if not is_safe_query(query):
            return []
        if mode == "contains":
            key = sw_key(query)
            if not key:
                return []
            return self._select(
                "instr(sw, ?) > 0",
                (key,),
                limit,
                order="(CASE WHEN frq > 0 THEN 0 ELSE 1 END), frq, length(word), word",
            )
        # Prefix scan over the NOCASE index, bounded by a range instead of LIKE.
        lower = query.lower()
        upper = lower[:-1] + chr(ord(lower[-1]) + 1) if lower else ""

        def rows(where: str, params: tuple[object, ...]) -> list[Entry]:
            sql = (
                f"SELECT {self.COLUMNS} FROM stardict WHERE {where} "
                "ORDER BY (word = ? COLLATE NOCASE) DESC, "
                "(CASE WHEN frq > 0 THEN 0 ELSE 1 END), frq, length(word), word LIMIT ?"
            )
            with self._lock:
                res = self._conn.execute(sql, (*params, query, limit)).fetchall()
            return [self._row_to_entry(row) for row in res]

        results = rows("word >= ? AND word < ?", (lower, upper))
        if not results:
            key = sw_key(query)
            if key:
                results = self._select(
                    "instr(sw, ?) > 0",
                    (key,),
                    limit,
                    order="(CASE WHEN frq > 0 THEN 0 ELSE 1 END), frq, length(word), word",
                )
        return results
