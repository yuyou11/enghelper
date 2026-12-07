#!/usr/bin/env python3
"""Build the mobile fuzzy-lookup (BK-tree) index.

The mobile dictionary is flat JSON, so a typo in the lookup box currently
returns nothing.  This script builds a BK-tree over the headwords and writes a
compact binary that the WebView loads lazily on the first miss:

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

Nodes are stored in (randomised) insertion order; node i's word is the i-th
word in the blob, so the reader never needs a word-offset table.  Edges are
grouped by parent node, which keeps a query to a few sequential reads.

Usage:
    python3 mobile/scripts/build_fuzzy_index.py
    python3 mobile/scripts/build_fuzzy_index.py --check
"""

from __future__ import annotations

import argparse
import json
import random
import struct
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
DEFAULT_DICT = ROOT / "mobile" / "www" / "dict"
DEFAULT_OUT = ROOT / "mobile" / "www" / "fuzzy.bin"
MAGIC = b"EFZ1"
VERSION = 1
DEFAULT_RADIUS = 2
DEFAULT_SEED = 12345


def load_words(dict_dir: Path) -> list[str]:
    """All headwords, lowercased and de-duplicated, in stable letter order."""
    words: list[str] = []
    seen: set[str] = set()
    meta = dict_dir / "meta.json"
    if not meta.is_file():
        raise SystemExit(f"找不到手机词典：{meta}\n先运行 mobile/scripts/build_mobile_dict.py")
    for path in sorted(dict_dir.glob("*.json")):
        if path.name == "meta.json":
            continue
        rows = json.loads(path.read_text(encoding="utf-8"))
        for row in rows:
            word = str(row[0] if isinstance(row, list) else row.get("word") or "").strip()
            key = word.lower()
            if not word or key in seen:
                continue
            seen.add(key)
            words.append(key)
    if not words:
        raise SystemExit("手机词典是空的")
    return words


def lev(a: str, b: str) -> int:
    """Unit-cost Levenshtein distance; the inner loop is the hot path."""
    la, lb = len(a), len(b)
    if la == 0:
        return lb
    if lb == 0:
        return la
    prev = list(range(lb + 1))
    cur = [0] * (lb + 1)
    for i in range(1, la + 1):
        cur[0] = i
        ca = a[i - 1]
        for j in range(1, lb + 1):
            cost = ca != b[j - 1]
            best = prev[j - 1] + cost
            deletion = prev[j] + 1
            insertion = cur[j - 1] + 1
            if deletion < best:
                best = deletion
            if insertion < best:
                best = insertion
            cur[j] = best
        prev, cur = cur, prev
    return prev[lb]


class Tree:
    """Build-only BK-tree backed by flat arrays."""

    def __init__(self, words: list[str], seed: int) -> None:
        self.words = words
        self.order = list(range(len(words)))
        random.Random(seed).shuffle(self.order)
        self.word_of: list[int] = []
        self.first_edge: list[int] = []
        self.count: list[int] = []
        self.child: list[int] = []
        self.dist: list[int] = []
        self.nxt: list[int] = []
        self.depth_sum = 0
        self.max_depth = 0
        self.max_children = 0
        self.distance_calls = 0

    def _node(self, word_index: int) -> int:
        node = len(self.word_of)
        self.word_of.append(word_index)
        self.first_edge.append(-1)
        self.count.append(0)
        return node

    def build(self) -> None:
        self._node(self.order[0])
        for word_index in self.order[1:]:
            self._insert(word_index)

    def _insert(self, word_index: int) -> None:
        word = self.words[word_index]
        node = 0
        depth = 0
        while True:
            self.distance_calls += 1
            d = lev(word, self.words[self.word_of[node]])
            edge = self.first_edge[node]
            while edge != -1 and self.dist[edge] != d:
                edge = self.nxt[edge]
            if edge != -1:
                node = self.child[edge]
                depth += 1
                continue
            child = self._node(word_index)
            self.child.append(child)
            self.dist.append(d)
            self.nxt.append(self.first_edge[node])
            self.first_edge[node] = len(self.child) - 1
            self.count[node] += 1
            self.max_children = max(self.max_children, self.count[node])
            self.max_depth = max(self.max_depth, depth + 1)
            self.depth_sum += depth + 1
            return

    def grouped_edges(self) -> tuple[list[int], list[int], list[int], list[int]]:
        """Return (edge_start, count, child, dist) with children contiguous."""
        n = len(self.word_of)
        starts = [0] * n
        cursor = 0
        for i in range(n):
            starts[i] = cursor
            cursor += self.count[i]
        child = [0] * cursor
        dist = [0] * cursor
        fill = starts.copy()
        for i in range(n):
            edge = self.first_edge[i]
            while edge != -1:
                pos = fill[i]
                child[pos] = self.child[edge]
                dist[pos] = self.dist[edge]
                fill[i] += 1
                edge = self.nxt[edge]
        return starts, self.count, child, dist


def put_u24(buf: bytearray, value: int) -> None:
    if not 0 <= value < (1 << 24):
        raise SystemExit(f"值超出 24 位：{value}")
    buf.append(value & 0xFF)
    buf.append((value >> 8) & 0xFF)
    buf.append((value >> 16) & 0xFF)


def write_index(path: Path, tree: Tree, radius: int) -> dict[str, int]:
    starts, counts, child, dist = tree.grouped_edges()
    words = [tree.words[index] for index in tree.word_of]
    blob = b"\0".join(word.encode("utf-8") for word in words) + b"\0"

    out = bytearray()
    out += MAGIC
    out += bytes((VERSION, radius, 0, 0))
    out += struct.pack("<II", len(words), len(blob))
    out += blob
    for value in starts:
        put_u24(out, value)
    for value in counts:
        out += struct.pack("<H", value)
    for value in child:
        put_u24(out, value)
    out += bytes(dist)

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(out)
    return {
        "nodes": len(words),
        "edges": len(child),
        "word_bytes": len(blob),
        "index_bytes": len(out),
    }


def parse_index(path: Path) -> dict:
    data = path.read_bytes()
    if data[:4] != MAGIC:
        raise SystemExit(f"不是模糊索引：{path}")
    version, radius = data[4], data[5]
    n, word_bytes = struct.unpack_from("<II", data, 8)
    pos = 16
    blob = data[pos : pos + word_bytes]
    pos += word_bytes
    words = blob.split(b"\0")[:n]
    if len(words) != n:
        raise SystemExit("词条区损坏")
    starts = [0] * n
    for i in range(n):
        starts[i] = data[pos] | (data[pos + 1] << 8) | (data[pos + 2] << 16)
        pos += 3
    counts = list(struct.unpack_from(f"<{n}H", data, pos))
    pos += 2 * n
    edge_count = n - 1
    child = [0] * edge_count
    for i in range(edge_count):
        child[i] = data[pos] | (data[pos + 1] << 8) | (data[pos + 2] << 16)
        pos += 3
    dist = list(data[pos : pos + edge_count])
    if pos + edge_count != len(data):
        raise SystemExit("索引尾部长度不符")
    return {
        "version": version,
        "radius": radius,
        "words": [word.decode("utf-8") for word in words],
        "starts": starts,
        "counts": counts,
        "child": child,
        "dist": dist,
    }


def search(index: dict, query: str, max_distance: int = 2, limit: int = 200) -> list[tuple[int, str]]:
    words = index["words"]
    starts = index["starts"]
    counts = index["counts"]
    child = index["child"]
    dist = index["dist"]
    hits: list[tuple[int, str]] = []
    stack = [0]
    while stack:
        node = stack.pop()
        d = lev(query, words[node])
        if d <= max_distance:
            hits.append((d, words[node]))
            if len(hits) >= limit:
                break
        low, high = d - max_distance, d + max_distance
        for edge in range(starts[node], starts[node] + counts[node]):
            if low <= dist[edge] <= high:
                stack.append(child[edge])
    hits.sort()
    return hits[:limit]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dict-dir", type=Path, default=DEFAULT_DICT)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    parser.add_argument("--check", action="store_true", help="构建后回读并跑拼写样例")
    args = parser.parse_args()

    started = time.perf_counter()
    words = load_words(args.dict_dir)
    tree = Tree(words, args.seed)
    tree.build()
    stats = write_index(args.out, tree, DEFAULT_RADIUS)
    elapsed = time.perf_counter() - started

    print(f"words: {len(words):,}")
    print(
        f"depth: max {tree.max_depth}, avg {tree.depth_sum / max(1, len(words) - 1):.2f}, "
        f"max children {tree.max_children}"
    )
    print(f"distance calls: {tree.distance_calls:,}")
    print(f"size: {stats['index_bytes'] / 1024:.0f} KiB -> {args.out}")
    print(f"build: {elapsed:.2f}s")

    if args.check:
        index = parse_index(args.out)
        samples = {
            "recieve": "receive",
            "definately": "definitely",
            "acommodate": "accommodate",
            "seperate": "separate",
        }
        failed = False
        for typo, expected in samples.items():
            hits = search(index, typo, 2)
            words_only = [word for _, word in hits]
            ok = expected in words_only
            failed |= not ok
            print(f"check {typo} -> {expected}: {'ok' if ok else 'MISS'} ({len(hits)} hits, top {words_only[:5]})")
        if failed:
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
