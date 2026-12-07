"""Typo-tolerant word suggestions backed by a compact BK-tree.

The desktop dictionary has far too many head words to scan on every miss, so
``scripts/build_fuzzy_index.py`` serialises a BK-tree over the head words into
``fuzzy.bin`` next to ``ecdict.db``.  The binary is the same ``EFZ1`` container
the Android client uses (see ``mobile/scripts/build_fuzzy_index.py``)::

    magic   "EFZ1"           4 bytes
    version 1                1 byte
    radius  2                1 byte   (suggested max edit distance)
    pad                      2 bytes
    n                        u32
    word_bytes               u32
    words                    n NUL-terminated, lowercased, in node order
    edge_start[n]            u24 per node (0..edge_count)
    child_count[n]           u16 per node
    edge_child[edge_count]   u24 per edge
    edge_dist[edge_count]    u8 per edge

Edges are grouped by parent node, so a lookup only needs a handful of small
reads.  Words are stored in BK-tree node order, which lets the reader pair the
i-th word with the i-th edge range without an offset table.

The index is optional: when the file is missing every caller falls back to the
plain prefix/contains search, so a fresh checkout still works.
"""

from __future__ import annotations

import random
import re
import struct
from array import array
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Sequence

MAGIC = b"EFZ1"
VERSION = 1
DEFAULT_RADIUS = 2
DEFAULT_SEED = 12345
MIN_QUERY_LENGTH = 3
MAX_QUERY_LENGTH = 32
MAX_NODES = (1 << 24) - 1

# Indexed head words: a single alphabetic token, optionally with the
# apostrophes/hyphens ECDICT keeps for forms such as "o'clock" or "well-being".
INDEXABLE_RE = re.compile(r"^[a-z][a-z'\-]*$")
_FUZZY_QUERY_RE = re.compile(r"^[a-z][a-z'\-]*$")


def normalize_word(word: str) -> str:
    """Lowercase and unify apostrophes; ``""`` when the word is not indexable."""
    value = (word or "").strip().replace("’", "'").replace("‘", "'").lower()
    return value


def indexable(word: str) -> bool:
    """Whether ``word`` belongs in the fuzzy index (single English token)."""
    value = normalize_word(word)
    return (
        MIN_QUERY_LENGTH <= len(value) <= MAX_QUERY_LENGTH
        and bool(value)
        and bool(INDEXABLE_RE.match(value))
    )


def is_fuzzy_query(text: str) -> bool:
    """Whether a query can be looked up in the BK-tree."""
    value = normalize_word(text)
    return (
        MIN_QUERY_LENGTH <= len(value) <= MAX_QUERY_LENGTH
        and bool(_FUZZY_QUERY_RE.match(value))
    )


def levenshtein(a: str, b: str) -> int:
    """Unit-cost Levenshtein distance, trimming the common ends first."""
    if a == b:
        return 0
    la, lb = len(a), len(b)
    if la == 0:
        return lb
    if lb == 0:
        return la
    start = 0
    while start < la and start < lb and a[start] == b[start]:
        start += 1
    a = a[start:]
    b = b[start:]
    la, lb = len(a), len(b)
    if la == 0:
        return lb
    end = 0
    while end < la and end < lb and a[la - 1 - end] == b[lb - 1 - end]:
        end += 1
    if end:
        a = a[: la - end]
        b = b[: lb - end]
        la, lb = len(a), len(b)
    if la == 0:
        return lb
    if lb == 0:
        return la

    previous = list(range(lb + 1))
    current = [0] * (lb + 1)
    for i in range(1, la + 1):
        current[0] = i
        char = a[i - 1]
        for j in range(1, lb + 1):
            best = previous[j - 1] + (char != b[j - 1])
            deletion = previous[j] + 1
            insertion = current[j - 1] + 1
            if deletion < best:
                best = deletion
            if insertion < best:
                best = insertion
            current[j] = best
        previous, current = current, previous
    return previous[lb]


@dataclass(frozen=True)
class BuildStats:
    """Numbers reported after writing an index."""

    words: int
    edges: int
    index_bytes: int
    distance_calls: int
    max_depth: int
    avg_depth: float


class _Tree:
    """Build-only BK-tree; insertion order is shuffled for a balanced shape."""

    def __init__(self, words: Sequence[str], seed: int) -> None:
        self.words = words
        order = list(range(len(words)))
        random.Random(seed).shuffle(order)
        self.order = order
        self.word_of: list[int] = []
        self.first_edge: list[int] = []
        self.edge_count: list[int] = []
        self.child: list[int] = []
        self.dist: list[int] = []
        self.next_edge: list[int] = []
        self.distance_calls = 0
        self.depth_sum = 0
        self.max_depth = 0

    def _add_node(self, word_index: int) -> int:
        node = len(self.word_of)
        self.word_of.append(word_index)
        self.first_edge.append(-1)
        self.edge_count.append(0)
        return node

    def build(self) -> None:
        self._add_node(self.order[0])
        for word_index in self.order[1:]:
            self._insert(word_index)

    def _insert(self, word_index: int) -> None:
        word = self.words[word_index]
        node = 0
        depth = 0
        while True:
            self.distance_calls += 1
            distance = levenshtein(word, self.words[self.word_of[node]])
            edge = self.first_edge[node]
            while edge != -1 and self.dist[edge] != distance:
                edge = self.next_edge[edge]
            if edge != -1:
                node = self.child[edge]
                depth += 1
                continue
            child = self._add_node(word_index)
            self.child.append(child)
            self.dist.append(distance)
            self.next_edge.append(self.first_edge[node])
            self.first_edge[node] = len(self.child) - 1
            self.edge_count[node] += 1
            self.max_depth = max(self.max_depth, depth + 1)
            self.depth_sum += depth + 1
            return

    def grouped_edges(self) -> tuple[list[int], list[int], list[int], list[int]]:
        """Return (edge_start, edge_count, child, dist) with children contiguous."""
        n = len(self.word_of)
        starts = [0] * n
        cursor = 0
        for i in range(n):
            starts[i] = cursor
            cursor += self.edge_count[i]
        child = [0] * cursor
        dist = [0] * cursor
        fill = starts.copy()
        for i in range(n):
            edge = self.first_edge[i]
            while edge != -1:
                position = fill[i]
                child[position] = self.child[edge]
                dist[position] = self.dist[edge]
                fill[i] += 1
                edge = self.next_edge[edge]
        return starts, self.edge_count, child, dist


def _normalise_words(words: Iterable[str]) -> list[str]:
    result: list[str] = []
    seen: set[str] = set()
    for raw in words:
        value = normalize_word(raw)
        if not indexable(value) or value in seen:
            continue
        seen.add(value)
        result.append(value)
    return result


def build_index(
    words: Iterable[str],
    path: str | Path,
    *,
    radius: int = DEFAULT_RADIUS,
    seed: int = DEFAULT_SEED,
) -> BuildStats:
    """Build a BK-tree over ``words`` and write it atomically to ``path``."""
    unique = _normalise_words(words)
    if len(unique) < 2:
        raise ValueError("模糊索引至少需要两个单词")
    if len(unique) > MAX_NODES:
        raise ValueError(f"单词数量超出 24 位索引上限：{len(unique):,}")
    radius = max(1, min(int(radius), 9))

    tree = _Tree(unique, seed)
    tree.build()
    starts, counts, child, distances = tree.grouped_edges()
    nodes = [unique[index] for index in tree.word_of]
    blob = b"\0".join(word.encode("utf-8") for word in nodes) + b"\0"

    out = bytearray()
    out += MAGIC
    out += bytes((VERSION, radius, 0, 0))
    out += struct.pack("<II", len(nodes), len(blob))
    out += blob
    for value in starts:
        _put_u24(out, value)
    for value in counts:
        if value > 0xFFFF:
            raise ValueError("BK-tree 单节点子边过多，无法写入 16 位计数")
        out += struct.pack("<H", value)
    for value in child:
        _put_u24(out, value)
    out += bytes(distances)

    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(target.name + ".part")
    temporary.write_bytes(out)
    temporary.replace(target)

    return BuildStats(
        words=len(nodes),
        edges=len(child),
        index_bytes=len(out),
        distance_calls=tree.distance_calls,
        max_depth=tree.max_depth,
        avg_depth=tree.depth_sum / max(1, len(nodes) - 1),
    )


def _put_u24(buffer: bytearray, value: int) -> None:
    if not 0 <= value <= MAX_NODES:
        raise ValueError(f"索引偏移超出 24 位：{value}")
    buffer.append(value & 0xFF)
    buffer.append((value >> 8) & 0xFF)
    buffer.append((value >> 16) & 0xFF)


class FuzzyIndex:
    """Read-only BK-tree used for spelling suggestions."""

    __slots__ = ("words", "_starts", "_counts", "_child", "_dist", "radius", "path")

    def __init__(
        self,
        words: Sequence[str],
        starts: Sequence[int],
        counts: Sequence[int],
        child: Sequence[int],
        dist: bytes | bytearray | Sequence[int],
        radius: int = DEFAULT_RADIUS,
        path: Path | None = None,
    ) -> None:
        self.words = list(words)
        self._starts = array("I", starts)
        self._counts = array("H", counts)
        self._child = array("I", child)
        self._dist = bytes(dist)
        self.radius = int(radius) or DEFAULT_RADIUS
        self.path = path

    def __len__(self) -> int:
        return len(self.words)

    @property
    def count(self) -> int:
        return len(self.words)

    @classmethod
    def load(cls, path: str | Path) -> "FuzzyIndex":
        """Read and validate ``fuzzy.bin``; raises ``ValueError`` if corrupt."""
        source = Path(path)
        return cls.from_bytes(source.read_bytes(), source)

    @classmethod
    def from_bytes(cls, data: bytes, path: Path | None = None) -> "FuzzyIndex":
        if len(data) < 16:
            raise ValueError("模糊索引文件不完整")
        if data[:4] != MAGIC:
            raise ValueError("不是 EngHelper 模糊索引（magic 不匹配）")
        version = data[4]
        if version != VERSION:
            raise ValueError(f"不支持的模糊索引版本：{version}")
        radius = data[5] or DEFAULT_RADIUS
        count, word_bytes = struct.unpack_from("<II", data, 8)
        if count < 2 or count > MAX_NODES:
            raise ValueError(f"模糊索引节点数异常：{count}")
        if not 1 <= radius <= 9:
            raise ValueError(f"模糊索引半径异常：{radius}")
        expected = 12 + word_bytes + 9 * count
        if len(data) != expected:
            raise ValueError(
                f"模糊索引长度不符：{len(data)} 字节，应为 {expected} 字节"
            )

        position = 16
        if position + word_bytes > len(data):
            raise ValueError("模糊索引词条区被截断")
        blob = data[position : position + word_bytes]
        position += word_bytes
        words = blob.decode("utf-8").split("\0")
        if words and words[-1] == "":
            words.pop()
        if len(words) != count:
            raise ValueError(f"模糊索引词条数与头部不符：{len(words)} != {count}")

        starts = array("I")
        for _ in range(count):
            starts.append(
                data[position] | (data[position + 1] << 8) | (data[position + 2] << 16)
            )
            position += 3
        counts = array("H", struct.unpack_from(f"<{count}H", data, position))
        position += 2 * count

        edges = count - 1
        if position + edges * 4 != len(data):
            raise ValueError("模糊索引边数据长度不符")
        child = array("I")
        for _ in range(edges):
            child.append(
                data[position] | (data[position + 1] << 8) | (data[position + 2] << 16)
            )
            position += 3
        dist = data[position : position + edges]
        position += edges
        if position != len(data):
            raise ValueError("模糊索引尾部长度不符")
        return cls(words, starts, counts, child, dist, radius, path)

    def distance(self, a: str, b: str) -> int:
        return levenshtein(a, b)

    def _collect(self, query: str, radius: int, limit: int) -> list[tuple[int, str]]:
        words = self.words
        starts = self._starts
        counts = self._counts
        child = self._child
        dist = self._dist
        hits: list[tuple[int, str]] = []
        stack = [0]
        while stack:
            node = stack.pop()
            distance = levenshtein(query, words[node])
            if distance <= radius:
                hits.append((distance, words[node]))
                if len(hits) >= limit:
                    break
            low = distance - radius
            high = distance + radius
            for edge in range(starts[node], starts[node] + counts[node]):
                if low <= dist[edge] <= high:
                    stack.append(child[edge])
        return hits

    def search(
        self,
        query: str,
        *,
        radius: int | None = None,
        limit: int = 400,
    ) -> list[tuple[int, str]]:
        """Return ``(distance, word)`` hits inside the edit radius.

        The default radius is one edit: it covers the overwhelming majority of
        real typos, and a 2-edit BK-tree walk in pure Python is slow enough to
        be felt in the UI.  Callers that need the wider net (the explicit
        "模糊匹配" mode) pass ``radius=2`` as a fallback.

        Adjacent transpositions ("recieve" -> "receive", "teh" -> "the") are
        added as one-edit hits for every length.  A BK-tree needs a metric, so
        they are found by looking up each neighbouring swap exactly instead of
        changing the distance function.
        """
        value = normalize_word(query)
        if not is_fuzzy_query(value):
            return []
        if radius is None:
            radius = 1
        radius = max(0, min(int(radius), self.radius))
        limit = max(1, min(int(limit), 2000))
        hits = self._collect(value, radius, limit)
        if radius <= 1:
            # Always add the swaps: for short words the radius-1 hit list can
            # already be full of unrelated three-letter words.
            hits.extend(self._transpositions(value, limit))
        return hits

    def _transpositions(self, query: str, limit: int) -> list[tuple[int, str]]:
        """Exact matches of a neighbouring swap, ranked as one edit."""
        result: list[tuple[int, str]] = []
        for index in range(len(query) - 1):
            if query[index] == query[index + 1]:
                continue
            swapped = query[:index] + query[index + 1] + query[index] + query[index + 2 :]
            for _distance, word in self._collect(swapped, 0, 1):
                if word != query:
                    result.append((1, word))
                    if len(result) >= limit:
                        return result
        return result
