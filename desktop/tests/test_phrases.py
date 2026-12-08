"""OCR phrase matching tests (mirrors mobile/scripts/mobile_phrase_test.js)."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

try:
    from helpers import REPO_ROOT
except ImportError:
    from tests.helpers import REPO_ROOT

from enghelper.ocr import OcrLine
from enghelper.phrases import (
    PhraseEntry,
    PhraseIndex,
    core_word,
    layout_lines,
    phrase_tokens,
    placeholder_phrase_hit,
    valid_box,
)

SHARED = REPO_ROOT / "data" / "phrases"


def make_index() -> PhraseIndex:
    """Small deterministic lexicon covering the cases the mobile suite asserts."""
    rows = [
        ("give up", "放弃", "zk gk cet4", "give"),
        ("take off", "起飞；脱下", "cet4", "take"),
        ("look forward to", "期待", "cet4", "look"),
        ("pay attention to", "注意", "cet4", "pay"),
        ("be supposed to", "应该", "cet4", "suppose"),
        ("pair with", "与…配对", "ky", "pair"),
        ("give", "给", "zk", "give"),
        ("take", "拿", "zk", "take"),
    ]
    entries: dict[str, PhraseEntry] = {}
    max_words = 2
    for word, translation, tag, core in rows:
        tokens = phrase_tokens(word)
        entries[" ".join(tokens)] = PhraseEntry(
            word=word, translation=translation, tag=tag, core=core
        )
        max_words = max(max_words, len(tokens))
    return PhraseIndex(entries, {"gave": "give", "took": "take"}, max_words=max_words)


def line(text: str, box=None) -> OcrLine:
    return OcrLine(words=text, box=box)


def words(hits) -> list[str]:
    return [hit.word for hit in hits]


class PlaceholderPhraseTests(unittest.TestCase):
    def test_sb_sth_keeps_the_written_collocation(self):
        hit = placeholder_phrase_hit(make_index(), "14 pair sb with sth")
        self.assertIsNotNone(hit)
        self.assertEqual(hit.word, "pair sb with sth")
        self.assertEqual(hit.translation, "与…配对")
        self.assertEqual(hit.core, "pair")

    def test_collocation_without_head_phrase_is_english_only(self):
        hit = placeholder_phrase_hit(make_index(), "make sth a hit")
        self.assertIsNotNone(hit)
        self.assertEqual(hit.word, "make sth a hit")
        self.assertEqual(hit.translation, "")

    def test_plain_lines_are_not_phrases(self):
        self.assertIsNone(placeholder_phrase_hit(make_index(), "be associated with"))


class TokenTests(unittest.TestCase):
    def test_tokens_normalise_case_and_apostrophes(self):
        self.assertEqual(phrase_tokens("Don’t GIVE up!"), ["don't", "give", "up"])
        self.assertEqual(phrase_tokens("take-off"), ["take-off"])

    def test_core_word_skips_stopwords(self):
        self.assertEqual(core_word("be supposed to"), "supposed")
        self.assertEqual(core_word("give up"), "give")
        self.assertEqual(core_word("the"), "")

    def test_valid_box(self):
        self.assertEqual(valid_box([1, 2, 30, 40]), (1, 2, 30, 40))
        self.assertIsNone(valid_box([30, 40, 1, 2]))
        self.assertIsNone(valid_box(["x", 1, 2, 3]))
        self.assertIsNone(valid_box(None))


class MatchTests(unittest.TestCase):
    def setUp(self):
        self.index = make_index()

    def test_same_line_longest_match(self):
        self.assertEqual(words(self.index.match_line("please pay attention to the teacher")),
                         ["pay attention to"])

    def test_two_phrases_in_one_line(self):
        self.assertEqual(words(self.index.match_line("give up and take off")),
                         ["give up", "take off"])

    def test_inflected_forms_fall_back_to_the_base(self):
        self.assertEqual(words(self.index.match_line("she gave up smoking")), ["give up"])

    def test_separable_phrasal_verbs(self):
        self.assertEqual(words(self.index.match_line("please give it up")), ["give up"])
        self.assertEqual(words(self.index.match_line("he took a day off")), ["take off"])

    def test_unrelated_words_do_not_match(self):
        self.assertEqual(words(self.index.match_line("alpha bravo echo foxtrot")), [])

    def test_entry_for_uses_lemma_map(self):
        entry = self.index.entry_for(["gave", "up"])
        self.assertIsNotNone(entry)
        self.assertEqual(entry.word, "give up")
        self.assertIsNone(self.index.entry_for(["alpha", "bravo"]))


class LayoutTests(unittest.TestCase):
    def setUp(self):
        self.index = make_index()

    def test_p2_joins_wrapped_lines_inside_one_column(self):
        hits = self.index.collect([
            line("I look forward", (50, 100, 750, 140)),
            line("to the trip", (50, 150, 750, 190)),
        ])
        self.assertIn("look forward to", words(hits))

    def test_p2_never_joins_across_a_column_gutter(self):
        hits = self.index.collect([
            line("look forward", (50, 100, 380, 140)),
            line("to the trip", (520, 100, 850, 140)),
        ])
        self.assertNotIn("look forward to", words(hits))

    def test_p2_leaves_word_list_rows_separate(self):
        hits = self.index.collect([
            line("give up", (50, 100, 300, 140)),
            line("take off", (50, 150, 300, 190)),
        ])
        self.assertEqual(words(hits), ["give up", "take off"])

    def test_p2_does_not_join_at_sentence_punctuation(self):
        hits = self.index.collect([
            line("I look forward.", (50, 100, 750, 140)),
            line("To the trip", (50, 150, 750, 190)),
        ])
        self.assertNotIn("look forward to", words(hits))

    def test_p2_does_not_join_lines_with_a_large_vertical_gap(self):
        hits = self.index.collect([
            line("I look forward", (50, 100, 750, 140)),
            line("to the trip", (50, 340, 750, 380)),
        ])
        self.assertNotIn("look forward to", words(hits))

    def test_without_boxes_each_line_stays_isolated(self):
        hits = self.index.collect([
            line("I look forward"),
            line("to the trip"),
        ])
        self.assertEqual(words(hits), [])

    def test_unboxed_lines_are_isolated_even_mixed_with_boxes(self):
        hits = self.index.collect([
            line("I look forward", (50, 100, 750, 140)),
            line("to the trip"),
        ])
        self.assertNotIn("look forward to", words(hits))

    def test_layout_returns_one_stream_per_column(self):
        streams = layout_lines([
            line("look forward", (50, 100, 380, 140)),
            line("to the trip", (520, 100, 850, 140)),
        ])
        self.assertEqual(len(streams), 2)

    def test_duplicate_hits_are_removed_per_page(self):
        hits = self.index.collect([
            line("give up", (50, 100, 300, 140)),
            line("give up", (50, 150, 300, 190)),
        ])
        self.assertEqual(words(hits), ["give up"])


class LoadTests(unittest.TestCase):
    def test_load_tolerates_missing_files(self):
        index = PhraseIndex.load(Path("/nonexistent/phrases.json"), Path("/nonexistent/lemmas.json"))
        self.assertEqual(len(index), 0)
        self.assertEqual(index.collect([line("give up")]), [])

    def test_load_reads_rows_and_lemma_map(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            (directory / "phrases.json").write_text(
                json.dumps([["give up", "放弃", "cet4", "give"]], ensure_ascii=False),
                encoding="utf-8",
            )
            (directory / "lemmas.json").write_text(
                json.dumps({"gave": "give"}), encoding="utf-8"
            )
            index = PhraseIndex.load(directory / "phrases.json", directory / "lemmas.json")
            self.assertEqual(len(index), 1)
            self.assertEqual(words(index.match_line("she gave up")), ["give up"])

    def test_malformed_json_is_treated_as_empty(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "phrases.json"
            path.write_text("{not json", encoding="utf-8")
            self.assertEqual(len(PhraseIndex.load(path)), 0)


@unittest.skipUnless(
    (SHARED / "phrases.json").is_file(), "先运行 python3 scripts/build_phrase_index.py"
)
class RealIndexTests(unittest.TestCase):
    """Smoke test against the generated shared index, when it exists."""

    @classmethod
    def setUpClass(cls):
        cls.index = PhraseIndex.load(SHARED / "phrases.json", SHARED / "lemmas.json")

    def test_real_index_is_populated(self):
        self.assertGreater(len(self.index), 1000)
        self.assertIsNotNone(self.index.entry_for(["give", "up"]))

    def test_real_index_matches_an_ocr_line(self):
        hits = self.index.collect([line("Please give up smoking", (10, 10, 700, 60))])
        self.assertIn("give up", words(hits))


if __name__ == "__main__":
    unittest.main()
