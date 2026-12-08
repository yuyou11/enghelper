"""Word-list standardisation and OOXML export tests."""

from __future__ import annotations

import io
import unittest
import zipfile
from xml.etree import ElementTree

try:
    from helpers import ROOT  # noqa: F401 - keeps sys.path consistent
except ImportError:
    from tests.helpers import ROOT  # noqa: F401

from enghelper.wordlist import (
    build_docx,
    build_export,
    build_xlsx,
    collect_standard_rows,
    compose_text,
    part_of_speech,
    short_gloss,
    shuffle_copy,
)


class Entry:
    def __init__(self, word, translation="", lemma=""):
        self.word = word
        self.translation = translation
        self.lemma = lemma


TABLE = {
    "studies": Entry("studies", "study 的复数", "study"),
    "study": Entry("study", "n. 学习, 研究\nvt. 学习"),
    "running": Entry("running", "n. 跑步", "run"),
    "run": Entry("run", "vi. 跑, 奔跑\nn. 奔跑"),
    "abandon": Entry("abandon", "vt. 放弃, 抛弃\nn. 放任"),
}


def lookup(word):
    return TABLE.get(word)


class TextHelperTests(unittest.TestCase):
    def test_part_of_speech(self):
        self.assertEqual(part_of_speech("n. 苹果\nvt. 放弃"), "n./vt.")
        self.assertEqual(part_of_speech("（无词性）"), "")
        self.assertEqual(part_of_speech("n. 苹果\nn. 苹果树"), "n.")

    def test_short_gloss_strips_markers_and_brackets(self):
        self.assertEqual(short_gloss("n. [C] 苹果, 苹果树; 苹果色"), "苹果，苹果树，苹果色")
        long_gloss = short_gloss("vt. " + "很长的释义" * 10, limit=12)
        self.assertEqual(len(long_gloss), 13)
        self.assertTrue(long_gloss.endswith("…"))
        self.assertEqual(short_gloss(""), "")

    def test_collect_standard_rows_uses_lemma_and_dedupes(self):
        rows = collect_standard_rows(
            [{"word": "studies"}, {"word": "running"}, {"word": "study"}, {"word": "unknown", "translation": "生词"}],
            lookup,
        )
        self.assertEqual([row["word"] for row in rows], ["study", "run", "unknown"])
        self.assertEqual(rows[0]["pos"], "n./vt.")
        self.assertEqual(rows[0]["translation"], "学习，研究")
        self.assertEqual(rows[2]["translation"], "生词")

    def test_collect_handles_failed_lookup(self):
        def broken(word):
            raise RuntimeError("boom")

        rows = collect_standard_rows([{"word": "alpha", "translation": "阿尔法"}], broken)
        self.assertEqual(rows, [{"word": "alpha", "pos": "", "translation": "阿尔法"}])

    def test_compose_and_shuffle(self):
        rows = [
            {"word": "study", "pos": "n.", "translation": "学习"},
            {"word": "run", "pos": "vi.", "translation": "跑"},
        ]
        self.assertEqual(compose_text(rows, {}), "study\nrun")
        self.assertEqual(
            compose_text(rows, {"pos": True, "translation": True}),
            "study  n.  学习\nrun  vi.  跑",
        )
        shuffled = shuffle_copy(rows)
        self.assertEqual(sorted(row["word"] for row in shuffled), ["run", "study"])
        self.assertIsNot(shuffled, rows)


class ExportTests(unittest.TestCase):
    ROWS = [
        {"word": "study", "pos": "n.", "translation": "学习"},
        {"word": "run", "pos": "vi.", "translation": "跑 & 奔跑 <快>"},
    ]

    def test_docx_is_a_valid_package(self):
        data = build_docx(self.ROWS, {"pos": True, "translation": True}, "测试词表")
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            self.assertIsNone(archive.testzip())
            names = archive.namelist()
            self.assertIn("[Content_Types].xml", names)
            self.assertIn("word/document.xml", names)
            document = archive.read("word/document.xml").decode("utf-8")
            ElementTree.fromstring(document)
        self.assertIn("测试词表", document)
        self.assertIn("study", document)
        self.assertIn("跑 &amp; 奔跑 &lt;快&gt;", document)
        # Printable dictation layout: no table, 16 pt body and double spacing.
        self.assertNotIn("w:tbl", document)
        self.assertIn('w:line="480"', document)
        self.assertIn('w:sz w:val="32"', document)
        self.assertIn("w:tabs", document)

    def test_xlsx_is_a_valid_package(self):
        data = build_xlsx(self.ROWS, {"pos": True, "translation": True}, "词表")
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            self.assertIsNone(archive.testzip())
            names = archive.namelist()
            for name in names:
                if name.endswith(".xml") or name.endswith(".rels"):
                    ElementTree.fromstring(archive.read(name))
            self.assertIn("xl/worksheets/sheet1.xml", names)
            sheet = archive.read("xl/worksheets/sheet1.xml").decode("utf-8")
        self.assertIn("inlineStr", sheet)
        self.assertIn("学习", sheet)

    def test_text_export(self):
        data = build_export("txt", self.ROWS, {"pos": True}, "词表")
        self.assertEqual(data.decode("utf-8"), "study  n.\nrun  vi.\n")


class PhraseExportTests(unittest.TestCase):
    """Multi-word OCR phrases must survive standardisation and every export."""

    ROWS = [{"word": "give up", "pos": "", "translation": "放弃"}]

    def test_collect_standard_rows_keeps_the_space(self):
        rows = collect_standard_rows([{"word": "give up", "translation": "放弃"}], lookup)
        self.assertEqual(rows, [{"word": "give up", "pos": "", "translation": "放弃"}])

    def test_text_export_keeps_the_phrase_intact(self):
        data = build_export("txt", self.ROWS, {}, "词表")
        self.assertEqual(data.decode("utf-8"), "give up\n")

    def test_docx_and_xlsx_keep_the_phrase_intact(self):
        docx = build_docx(self.ROWS, {}, "词表")
        with zipfile.ZipFile(io.BytesIO(docx)) as archive:
            document = archive.read("word/document.xml").decode("utf-8")
        self.assertIn("give up", document)

        xlsx = build_xlsx(self.ROWS, {}, "词表")
        with zipfile.ZipFile(io.BytesIO(xlsx)) as archive:
            sheet = archive.read("xl/worksheets/sheet1.xml").decode("utf-8")
        self.assertIn("give up", sheet)


if __name__ == "__main__":
    unittest.main()
