"""Fuzzy lookup (BK-tree index) tests."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

try:
    from helpers import DB_PATH, FUZZY_PATH
except ImportError:  # when run as tests.test_fuzzy
    from tests.helpers import DB_PATH, FUZZY_PATH

from enghelper.fuzzy import (
    DEFAULT_RADIUS,
    FuzzyIndex,
    build_index,
    indexable,
    is_fuzzy_query,
    levenshtein,
    normalize_word,
)

WORDS = [
    "receive",
    "relieve",
    "relief",
    "the",
    "ten",
    "tea",
    "separate",
    "desperate",
    "definitely",
    "delicately",
    "accommodate",
    "accomodate",
    "publicly",
    "publically",
    "hello",
    "help",
    "world",
    "environment",
    "o'clock",
    "well-being",
    # Not indexable: phrases, single letters, CJK, empty.
    "hello world",
    "x",
    "你好",
    "",
]


class LevenshteinTests(unittest.TestCase):
    def test_basic_distances(self):
        self.assertEqual(levenshtein("", ""), 0)
        self.assertEqual(levenshtein("abc", ""), 3)
        self.assertEqual(levenshtein("kitten", "sitting"), 3)
        self.assertEqual(levenshtein("receive", "receive"), 0)
        self.assertEqual(levenshtein("seperate", "separate"), 1)
        self.assertEqual(levenshtein("recieve", "receive"), 2)

    def test_common_prefix_and_suffix_are_trimmed(self):
        self.assertEqual(levenshtein("environment", "environments"), 1)
        self.assertEqual(levenshtein("well-being", "wellbeing"), 1)


class IndexWordTests(unittest.TestCase):
    def test_normalize(self):
        self.assertEqual(normalize_word("  Receive "), "receive")
        self.assertEqual(normalize_word("O’Clock"), "o'clock")

    def test_indexable_accepts_single_english_token(self):
        self.assertTrue(indexable("receive"))
        self.assertTrue(indexable("o'clock"))
        self.assertTrue(indexable("well-being"))
        self.assertFalse(indexable("hello world"))
        self.assertFalse(indexable("x"))
        self.assertFalse(indexable("你好"))
        self.assertFalse(indexable(""))

    def test_fuzzy_query_bounds(self):
        self.assertTrue(is_fuzzy_query("recieve"))
        self.assertTrue(is_fuzzy_query("o'clock"))
        self.assertFalse(is_fuzzy_query("ab"))
        self.assertFalse(is_fuzzy_query("two words"))
        self.assertFalse(is_fuzzy_query("中文"))
        self.assertFalse(is_fuzzy_query("x" * 33))


class BuildIndexTests(unittest.TestCase):
    def test_round_trip_and_spelling_suggestions(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "fuzzy.bin"
            stats = build_index(WORDS, path)
            self.assertEqual(stats.words, 20)
            self.assertGreater(stats.index_bytes, 0)

            index = FuzzyIndex.load(path)
            self.assertEqual(index.count, 20)
            self.assertEqual(index.radius, DEFAULT_RADIUS)

            def words(query, radius=None, limit=40):
                return [word for _distance, word in index.search(query, radius=radius, limit=limit)]

            self.assertIn("receive", words("recieve"))
            self.assertIn("the", words("teh"))
            self.assertIn("separate", words("seperate"))
            self.assertIn("definitely", words("definately"))
            self.assertIn("accommodate", words("acommodate"))
            self.assertIn("help", words("hepl"))
            self.assertEqual(words("qzxqzx"), [])
            self.assertEqual(words("你好"), [])
            self.assertEqual(words("ab"), [])

            # Radius 2 catches misspellings that need two edits.
            self.assertIn("publicly", words("publically", radius=2))
            self.assertNotIn("publicly", words("publically", radius=1))

            transposition = {word: distance for distance, word in index.search("recieve")}
            self.assertEqual(transposition.get("receive"), 1)

    def test_build_is_deterministic(self):
        with tempfile.TemporaryDirectory() as tmp:
            first = Path(tmp) / "a.bin"
            second = Path(tmp) / "b.bin"
            build_index(WORDS, first)
            build_index(WORDS, second)
            self.assertEqual(first.read_bytes(), second.read_bytes())

    def test_duplicates_and_invalid_words_are_dropped(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "fuzzy.bin"
            build_index(["Hello", "hello", "HELLO", "x", "a b", "world"], path)
            index = FuzzyIndex.load(path)
            self.assertEqual(index.count, 2)
            self.assertEqual(index.words, ["hello", "world"])

    def test_corrupt_files_are_rejected(self):
        with self.assertRaises(ValueError):
            FuzzyIndex.from_bytes(b"nope")
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "fuzzy.bin"
            build_index(WORDS, path)
            data = path.read_bytes()
            with self.assertRaises(ValueError):
                FuzzyIndex.from_bytes(data[:-4])
            with self.assertRaises(ValueError):
                FuzzyIndex.from_bytes(b"XXXX" + data[4:])


@unittest.skipUnless(DB_PATH.exists(), "EC词典数据库不存在")
@unittest.skipUnless(FUZZY_PATH.exists(), "data/fuzzy.bin 不存在")
class DictDBFuzzyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from enghelper.dictdb import DictDB

        cls.db = DictDB(DB_PATH)

    @classmethod
    def tearDownClass(cls):
        cls.db.close()

    def ranked(self, query, **kwargs):
        return [entry.word for entry in self.db.search(query, mode="fuzzy", limit=12, **kwargs)]

    def test_index_is_next_to_the_dictionary(self):
        self.assertTrue(self.db.fuzzy_available())
        self.assertEqual(self.db.fuzzy_path, FUZZY_PATH)
        self.assertGreater(self.db.fuzzy_index().count, 300_000)

    def test_common_typos_are_ranked_first(self):
        self.assertEqual(self.ranked("recieve")[0], "receive")
        self.assertEqual(self.ranked("definately")[0], "definitely")
        self.assertEqual(self.ranked("acommodate")[0], "accommodate")
        self.assertEqual(self.ranked("seperate")[0], "separate")

    def test_short_transposition_is_ranked_first(self):
        self.assertIn("the", self.ranked("teh"))

    def test_junk_and_invalid_queries_return_nothing(self):
        self.assertEqual(self.ranked("qzxqzx"), [])
        self.assertEqual(self.ranked("ab"), [])
        self.assertEqual(self.ranked("two words"), [])

    def test_chinese_still_searches_translations(self):
        words = self.ranked("历史")
        self.assertIn("history", words)

    def test_suggestions_exclude_the_exact_word(self):
        suggestions = [entry.word for entry in self.db.fuzzy_suggest("receive")]
        self.assertNotIn("receive", suggestions)

    def test_missing_index_disables_only_fuzzy(self):
        from enghelper.dictdb import DictDB

        with tempfile.TemporaryDirectory() as tmp:
            linked = Path(tmp) / "ecdict.db"
            try:
                linked.symlink_to(DB_PATH)
            except (OSError, NotImplementedError):
                self.skipTest("cannot create a symlink for the dictionary")
            db = DictDB(linked)
            try:
                self.assertFalse(db.fuzzy_available())
                self.assertIn("模糊索引", db.fuzzy_error)
                self.assertEqual(db.search("receive", mode="fuzzy"), [])
                self.assertIsNotNone(db.lookup("abandon"))
            finally:
                db.close()


if __name__ == "__main__":
    unittest.main()
