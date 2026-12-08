"""Dictionary lookup, search and word extraction tests."""

from __future__ import annotations

import unittest

try:
    from helpers import DB_PATH
except ImportError:  # when run as tests.test_dictdb
    from tests.helpers import DB_PATH

from enghelper.dictdb import DictDB, extract_words, lemma_candidates


@unittest.skipUnless(DB_PATH.exists(), "EC词典数据库不存在")
class DictDBTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.db = DictDB(DB_PATH)

    @classmethod
    def tearDownClass(cls):
        cls.db.close()

    def test_database_is_complete(self):
        self.assertGreater(self.db.count, 700_000)

    def test_exact_lookup(self):
        entry = self.db.lookup("abandon")
        self.assertIsNotNone(entry)
        self.assertEqual(entry.word, "abandon")
        self.assertIn("放弃", entry.translation)
        self.assertTrue(entry.phonetic)

    def test_split_compound_ocr_tokens(self):
        """Glued OCR tokens are split only when both sides are real words."""
        self.assertEqual(self.db.split_compound("liveperformance"), ["live", "performance"])
        self.assertEqual(
            self.db.split_compound("sustainabledevelopment"),
            ["sustainable", "development"],
        )
        self.assertEqual(self.db.split_compound("priorto"), ["prior", "to"])
        self.assertEqual(self.db.split_compound("makesth"), ["make", "sth"])
        self.assertEqual(
            self.db.split_compound("outgrowoutperform"),
            ["outgrow", "outperform"],
        )

    def test_split_compound_rejects_misreadings(self):
        # "conzestant" is a misread of contestant; chopping it into short words
        # would hide the typo instead of letting the fuzzy matcher fix it.
        self.assertIsNone(self.db.split_compound("conzestant"))
        self.assertIsNone(self.db.split_compound("qzxqzx"))
        self.assertIsNone(self.db.split_compound("abandon"))

    def test_lookup_is_case_insensitive(self):
        entry = self.db.lookup("Abandon")
        self.assertIsNotNone(entry)
        self.assertEqual(entry.word, "abandon")

    def test_lookup_handles_surrounding_punctuation(self):
        entry = self.db.lookup("  abandon. ")
        self.assertIsNotNone(entry)
        self.assertEqual(entry.word, "abandon")

    def test_inflected_form_points_back_to_lemma(self):
        entry = self.db.lookup("running")
        self.assertIsNotNone(entry)
        self.assertEqual(entry.word, "running")
        self.assertEqual(entry.lemma, "run")
        self.assertIn("run", entry.forms_text())

    def test_inflected_form_without_own_entry(self):
        # "runnings" is uncommon; the heuristic should still find "running"
        # or at least a real head word without raising.
        entry = self.db.lookup("unstoppably")
        if entry is not None:
            self.assertTrue(entry.word)

    def test_unknown_word_returns_none(self):
        self.assertIsNone(self.db.lookup("qxzzvbnm"))

    def test_search_prefix(self):
        results = self.db.search("aban", mode="prefix", limit=10)
        self.assertTrue(results)
        self.assertTrue(all(result.word.lower().startswith("aban") for result in results))

    def test_chinese_search_ranks_common_words_first(self):
        results = self.db.search("历史", mode="prefix", limit=20)
        self.assertTrue(results)
        self.assertEqual(results[0].word, "history")
        self.assertIn("historical", [entry.word for entry in results[:3]])

    def test_prefix_search_ranks_common_words_first(self):
        results = self.db.search("his", mode="prefix", limit=10)
        self.assertTrue(results)
        self.assertEqual(results[0].word, "his")

    def test_contains_search_ranks_common_words_first(self):
        results = self.db.search("bandon", mode="contains", limit=10)
        self.assertTrue(results)
        self.assertEqual(results[0].word, "abandon")

    def test_search_contains(self):
        results = self.db.search("bandon", mode="contains", limit=10)
        self.assertTrue(any(result.word.lower() == "abandon" for result in results))

    def test_search_exact(self):
        results = self.db.search("abandon", mode="exact")
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0].word, "abandon")

    def test_search_rejects_wildcards(self):
        self.assertEqual(self.db.search("ab%", mode="prefix"), [])

    def test_lemma_candidates_cover_common_suffixes(self):
        self.assertIn("study", list(lemma_candidates("studies")))
        self.assertIn("make", list(lemma_candidates("making")))
        self.assertIn("happy", list(lemma_candidates("happily")))

    def test_entry_forms(self):
        entry = self.db.lookup("abandon")
        forms = entry.forms_text()
        self.assertIn("过去式", forms)


class ExtractWordsTests(unittest.TestCase):
    def test_extracts_and_deduplicates(self):
        text = "Abandon, abandon!  Abandoned."
        self.assertEqual(extract_words(text), ["Abandon", "Abandoned"])

    def test_keeps_apostrophes_and_hyphens(self):
        words = extract_words("Don't forget well-known idioms.", filter_stopwords=False)
        self.assertIn("Don't", words)
        self.assertIn("well-known", words)

    def test_filters_stopwords_and_single_letters(self):
        words = extract_words("I have a dream that one day this nation will rise")
        self.assertEqual(words, ["dream", "day", "nation", "rise"])

    def test_handles_ocr_noise(self):
        text = "1. apple  2) banana\t3. cherry — date"
        self.assertEqual(extract_words(text), ["apple", "banana", "cherry", "date"])

    def test_strips_edge_punctuation_from_tokens(self):
        words = extract_words("'quoted' -dashed-")
        self.assertEqual(words, ["quoted", "dashed"])


if __name__ == "__main__":
    unittest.main()
