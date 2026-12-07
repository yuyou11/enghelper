"""Personal wordbook storage tests."""

from __future__ import annotations

import json
import unittest
from pathlib import Path

try:
    from helpers import ROOT, temp_dir
except ImportError:
    from tests.helpers import ROOT, temp_dir

from enghelper.wordbook import WordEntry, WordbookError, WordbookStore


class WordbookStoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = temp_dir()
        self.store = WordbookStore(Path(self.tmp.name) / "wordbooks")
        self.book = self.store.create("测试词库")

    def tearDown(self):
        self.tmp.cleanup()

    def test_create_writes_single_json_file(self):
        files = list(self.store.directory.glob("*.json"))
        self.assertEqual(len(files), 1)
        payload = json.loads(files[0].read_text(encoding="utf-8"))
        self.assertEqual(payload["format"], "enghelper.wordbook")
        self.assertEqual(payload["name"], "测试词库")
        self.assertEqual(payload["entries"], [])

    def test_duplicate_name_rejected(self):
        with self.assertRaises(WordbookError):
            self.store.create("测试词库")

    def test_add_dedupes_case_insensitively(self):
        added = self.book.add(WordEntry(word="Abandon", translation="放弃"))
        duplicate = self.book.add(WordEntry(word="abandon", translation="再次添加"))
        self.assertTrue(added)
        self.assertFalse(duplicate)
        self.assertEqual(len(self.book), 1)
        self.assertEqual(self.book.entries[0].translation, "放弃")

    def test_multiword_phrases_are_ordinary_entries(self):
        """OCR phrase candidates ("give up") sync/export like single words."""
        self.book.add(WordEntry(word="give up", translation="放弃", source="手写识别"))
        self.book.add(WordEntry(word="Pay Attention TO", translation="注意"))
        self.book.add(WordEntry(word="give up", translation="重复"))
        self.assertTrue(self.book.has("give up"))
        self.assertTrue(self.book.has("pay attention to"))
        self.assertEqual(len(self.book), 2)
        self.assertEqual(self.book.get_entry("GIVE UP").translation, "放弃")
        self.assertEqual([entry.word for entry in self.book.filter("give up")], ["give up"])
        self.assertEqual(len(self.book.filter("attention")), 1)
        self.assertEqual(len(self.book.filter("注意")), 1)

        self.book.save()
        reloaded = self.store.get("测试词库")
        self.assertEqual(
            sorted(entry.word for entry in reloaded.entries),
            ["Pay Attention TO", "give up"],
        )

    def test_add_many_reports_skipped(self):
        added, skipped = self.book.add_many(
            [WordEntry(word="apple"), WordEntry(word="banana"), WordEntry(word="Apple")]
        )
        self.assertEqual([entry.word for entry in added], ["apple", "banana"])
        self.assertEqual(skipped, ["Apple"])

    def test_remove_and_mastered(self):
        self.book.add_many([WordEntry(word="apple"), WordEntry(word="banana")])
        self.assertTrue(self.book.remove("APPLE"))
        self.assertFalse(self.book.remove("apple"))
        self.assertTrue(self.book.set_mastered("banana"))
        self.assertTrue(self.book.entries[0].mastered)
        self.assertEqual(self.book.stats(), {"total": 1, "mastered": 1, "learning": 0})

    def test_filter_by_text_and_state(self):
        self.book.add_many(
            [WordEntry(word="apple", translation="苹果"), WordEntry(word="banana", translation="香蕉")]
        )
        self.book.set_mastered("apple")
        self.assertEqual([entry.word for entry in self.book.filter("苹果")], ["apple"])
        self.assertEqual([entry.word for entry in self.book.filter("", "learning")], ["banana"])
        self.assertEqual([entry.word for entry in self.book.filter("", "mastered")], ["apple"])

    def test_split_unmastered_moves_entries(self):
        self.book.add_many([
            WordEntry(word="apple", translation="苹果"),
            WordEntry(word="banana", translation="香蕉"),
            WordEntry(word="cherry", translation="樱桃"),
        ])
        self.book.set_mastered("apple")
        self.book.save()
        target = self.store.split_unmastered("测试词库")
        self.assertEqual(target.name, "测试词库 · 未掌握")
        self.assertEqual([entry.word for entry in target.entries], ["banana", "cherry"])
        self.assertFalse(any(entry.mastered for entry in target.entries))
        source = self.store.get("测试词库")
        self.assertEqual([entry.word for entry in source.entries], ["apple"])

        reloaded = WordbookStore(self.store.directory)
        self.assertEqual(
            [entry.word for entry in reloaded.get("测试词库").entries], ["apple"]
        )
        self.assertEqual(
            [entry.word for entry in reloaded.get("测试词库 · 未掌握").entries],
            ["banana", "cherry"],
        )

    def test_persistence_across_reload(self):
        self.book.add(WordEntry(word="abandon", phonetic="ə'bændən", translation="放弃", source="手写"))
        self.book.save()
        reloaded = WordbookStore(self.store.directory)
        book = reloaded.get("测试词库")
        self.assertIsNotNone(book)
        self.assertEqual(book.entries[0].phonetic, "ə'bændən")
        self.assertEqual(book.entries[0].source, "手写")

    def test_export_creates_standalone_file(self):
        self.book.add(WordEntry(word="apple"))
        target = Path(self.tmp.name) / "exported.json"
        written = self.store.export("测试词库", target)
        self.assertTrue(written.exists())
        payload = json.loads(written.read_text(encoding="utf-8"))
        self.assertEqual(payload["entries"][0]["word"], "apple")

    def test_import_renames_on_conflict(self):
        self.book.add(WordEntry(word="apple"))
        self.book.save()
        source = self.book.path
        imported = self.store.import_file(source)
        self.assertEqual(imported.name, "测试词库 (2)")
        self.assertEqual(len(imported), 1)
        self.assertEqual(imported.entries[0].word, "apple")

    def test_rename_moves_file(self):
        self.book.add(WordEntry(word="apple"))
        self.book.save()
        old_path = self.book.path
        renamed = self.store.rename("测试词库", "四级词汇")
        self.assertEqual(renamed.name, "四级词汇")
        self.assertFalse(old_path.exists())
        self.assertIn("四级词汇", self.store)

    def test_delete_removes_file(self):
        path = self.book.path
        self.assertTrue(self.store.delete("测试词库"))
        self.assertFalse(path.exists())
        self.assertNotIn("测试词库", self.store)

    def test_invalid_file_is_reported_not_fatal(self):
        bad = self.store.directory / "broken.json"
        bad.write_text("{not json")
        store = WordbookStore(self.store.directory)
        store.reload()
        self.assertTrue(store.errors)
        self.assertIn("测试词库", store.names())

    def test_duplicate_copies_entries(self):
        self.book.add(WordEntry(word="apple"))
        copy = self.store.duplicate("测试词库")
        self.assertIn("副本", copy.name)
        self.assertEqual(len(copy), 1)


if __name__ == "__main__":
    unittest.main()
