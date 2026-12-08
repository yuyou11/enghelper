"""Headless UI wiring tests (offscreen Qt)."""

from __future__ import annotations

import os
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PyQt6.QtCore import Qt, QUrl
    from PyQt6.QtWidgets import QApplication
except ImportError:  # pragma: no cover - Qt is an optional test dependency
    QApplication = None
    Qt = None
    QUrl = None

try:
    from helpers import DB_PATH, FUZZY_PATH, temp_dir
except ImportError:
    from tests.helpers import DB_PATH, FUZZY_PATH, temp_dir

from enghelper.config import Config
from enghelper.ui.widgets import CandidateTable


@unittest.skipIf(QApplication is None, "PyQt6 不可用")
@unittest.skipUnless(DB_PATH.exists(), "EC词典数据库不存在")
class UITests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        from enghelper.ui.context import AppContext
        from enghelper.ui.main_window import MainWindow
        from enghelper.ui.theme import apply

        apply(self.app)
        self.tmp = temp_dir()
        self.config = Config(Path(self.tmp.name) / "config.json")
        self.config.set("wordbook_dir", str(Path(self.tmp.name) / "wordbooks"))
        self.config.save()
        self.context = AppContext(self.config)
        self.window = MainWindow(self.context)
        self.window.show()
        self.app.processEvents()

    def tearDown(self):
        self.window.close()
        self.context.close()
        self.tmp.cleanup()

    def test_main_window_builds_all_tabs(self):
        # Settings is no longer a peer tab; it lives behind the header gear.
        visible = [i for i in range(self.window.tabs.count()) if self.window.tabs.isTabVisible(i)]
        self.assertEqual(visible, [0, 1, 2, 3])
        # The settings page is a hidden fifth page so the title row can stay.
        self.assertEqual(self.window.tabs.count(), 5)
        self.assertFalse(self.window.tabs.isTabVisible(self.window.settings_index))
        self.assertEqual(
            [
                self.window.tabs.tabText(i)
                for i in range(self.window.tabs.count())
                if self.window.tabs.isTabVisible(i)
            ],
            ["单词查询", "AI 翻译", "手写建库", "单词库"],
        )
        self.assertTrue(self.context.current_name())

    def test_settings_gear_sits_in_the_top_right_corner(self):
        corner = self.window.tabs.cornerWidget(Qt.Corner.TopRightCorner)
        self.assertIsNotNone(corner)
        self.assertTrue(self.window.settings_button.isVisible())
        self.assertFalse(self.window.settings_button.icon().isNull())
        self.assertEqual(self.window.settings_button.text(), "")
        # No hover tooltip (kept out of the title row); the accessible name
        # carries the shortcut hint instead.
        self.assertEqual(self.window.settings_button.toolTip(), "")
        self.assertEqual(self.window.settings_button.accessibleName(), "设置（Ctrl+,）")
        # The button is anchored to the right edge of the tab row.
        bar = self.window.tabs.tabBar()
        right = self.window.settings_button.mapTo(self.window, self.window.settings_button.rect().topLeft())
        self.assertGreater(right.x(), bar.width())

    def test_gear_opens_the_settings_page_and_back_returns(self):
        self.window.tabs.setCurrentIndex(3)
        self.assertFalse(self.window.is_settings_open())
        self.window.settings_button.click()
        self.app.processEvents()
        self.assertTrue(self.window.is_settings_open())
        self.assertEqual(self.window.tabs.currentIndex(), self.window.settings_index)
        # The title row stays: the tab bar, gear and window buttons remain usable
        # (and the window keeps being draggable) while settings are shown.
        self.assertTrue(self.window.tabs.tabBar().isVisible())
        self.assertTrue(self.window.settings_button.isVisible())
        self.assertTrue(self.window.window_buttons.isVisible())
        self.assertTrue(self.window.settings_page.back_btn.isVisible())
        self.assertEqual(self.window.settings_page.title_label.text(), "设置")
        self.window.settings_page.back_btn.click()
        self.app.processEvents()
        self.assertFalse(self.window.is_settings_open())
        self.assertTrue(self.window.tabs.tabBar().isVisible())
        self.assertLess(self.window.tabs.currentIndex(), self.window.settings_index)
        self.assertEqual(self.window.tabs.currentIndex(), 3)

    def test_title_row_keeps_its_height_when_settings_open(self):
        # Opening the hidden settings page deselects every visible tab.  The
        # tab bar, its chrome band and the page below must keep exactly the
        # same geometry, otherwise the title row visibly shrinks.
        from PyQt6.QtCore import QPoint

        bar = self.window.tabs.tabBar()

        def metrics():
            bar_bottom = bar.mapTo(self.window, QPoint(0, bar.height())).y()
            page_top = self.window.tabs.currentWidget().mapTo(self.window, QPoint(0, 0)).y()
            return {
                "bar_height": bar.height(),
                "bar_bottom": bar_bottom,
                "page_top": page_top,
                "header_height": self.window.frameless._header_height(),  # noqa: SLF001
            }

        closed = metrics()
        # The chrome band is exactly the tab row, and the pane starts at its
        # bottom edge: no page may bleed up into the title row.
        self.assertEqual(closed["header_height"], closed["bar_height"])
        self.assertEqual(closed["page_top"], closed["bar_bottom"])

        self.window.open_settings()
        self.app.processEvents()
        opened = metrics()
        self.assertTrue(self.window.is_settings_open())
        self.assertEqual(opened, closed)

        self.window.settings_tab.tabs.nav.setCurrentRow(3)
        self.app.processEvents()
        self.assertEqual(metrics(), closed)

        self.window.close_settings()
        self.app.processEvents()
        self.assertEqual(metrics(), closed)

    def test_tab_capsule_slides_between_tabs(self):
        # The selected-tab pill moves to the new tab instead of jumping, while
        # the tab geometry stays identical (no bold/padding swap on select).
        try:
            from PyQt6.QtTest import QTest
        except ImportError:  # pragma: no cover - QtTest ships with PyQt6
            self.skipTest("PyQt6.QtTest 不可用")
        from enghelper.ui.titlebar import PILL_ANIMATION_MS

        bar = self.window.tabs.tabBar()
        self.window._show_tab(0)  # noqa: SLF001
        self.app.processEvents()
        widths = [bar.tabRect(i).width() for i in range(4)]
        target = bar._tab_pill_rect(2)  # noqa: SLF001

        self.window._show_tab(2)  # noqa: SLF001
        self.app.processEvents()
        self.assertEqual(bar._pill_index, 2)  # noqa: SLF001
        # Mid-flight: the pill has not arrived yet, the animation is running.
        self.assertNotEqual(bar._pill_rect, target)  # noqa: SLF001
        self.assertEqual(bar._pill_anim.state().name, "Running")  # noqa: SLF001

        QTest.qWait(PILL_ANIMATION_MS + 150)
        self.assertEqual(bar._pill_rect, target)  # noqa: SLF001
        # Selecting another tab must not move or resize any tab.
        self.assertEqual(widths, [bar.tabRect(i).width() for i in range(4)])

    def test_settings_keep_the_tab_capsule_in_place(self):
        # While the hidden settings page is current the pill stays on the tab
        # that was open (no visible tab is selected), and closing settings
        # leaves it exactly where it was.
        try:
            from PyQt6.QtTest import QTest
        except ImportError:  # pragma: no cover - QtTest ships with PyQt6
            self.skipTest("PyQt6.QtTest 不可用")
        from enghelper.ui.titlebar import TAB_ACTIVE_TEXT_COLOR, TAB_TEXT_COLOR

        bar = self.window.tabs.tabBar()
        self.window._show_tab(2)  # noqa: SLF001
        self.app.processEvents()
        QTest.qWait(300)
        pill = bar._pill_rect  # noqa: SLF001
        widths = [bar.tabRect(i).width() for i in range(4)]

        self.window.open_settings()
        self.app.processEvents()
        QTest.qWait(300)
        self.assertEqual(bar._pill_index, 2)  # noqa: SLF001
        self.assertEqual(bar._pill_rect, pill)  # noqa: SLF001
        # The tab under the pill keeps its highlight; the others stay muted.
        self.assertEqual(bar.tabTextColor(2).name(), TAB_ACTIVE_TEXT_COLOR.name())
        for index in (0, 1, 3):
            self.assertEqual(bar.tabTextColor(index).name(), TAB_TEXT_COLOR.name())
        self.assertEqual(widths, [bar.tabRect(i).width() for i in range(4)])

        self.window.close_settings()
        self.app.processEvents()
        QTest.qWait(300)
        self.assertEqual(bar._pill_index, 2)  # noqa: SLF001
        self.assertEqual(bar._pill_rect, pill)  # noqa: SLF001

    def test_settings_page_hosts_the_same_sections(self):
        page = self.window.settings_page
        self.assertIs(page.settings, self.window.settings_tab)
        self.assertEqual(page.settings.tabs.count(), 8)
        self.assertEqual(page.settings.tabs.tabText(0), "账户")
        self.assertEqual(page.settings.tabs.tabText(7), "帮助")
        # Ctrl+, opens the page from any tab.
        self.window._show_tab(1)
        self.app.processEvents()
        self.window.open_settings()
        self.app.processEvents()
        self.assertTrue(self.window.is_settings_open())
        self.window.close_settings()
        self.assertFalse(self.window.is_settings_open())

        # Leaving through a tab shortcut also dismisses the settings page.
        self.window.open_settings()
        self.app.processEvents()
        self.window._show_tab(0)  # noqa: SLF001 - shortcut target
        self.app.processEvents()
        self.assertFalse(self.window.is_settings_open())
        self.assertEqual(self.window.tabs.currentIndex(), 0)

    def test_main_window_has_application_icon(self):
        self.assertFalse(self.window.windowIcon().isNull())

    def test_frameless_window_chrome_and_settings_tabs(self):
        # The main window is client-side decorated: the tab row doubles as the
        # title bar and the three window buttons live next to the gear.
        self.assertTrue(
            self.window.windowFlags() & Qt.WindowType.FramelessWindowHint
        )
        self.assertTrue(
            self.window.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        )
        self.assertTrue(hasattr(self.window, "window_buttons"))
        self.assertTrue(hasattr(self.window, "frameless"))
        from enghelper.ui.titlebar import TitleTabBar

        self.assertIsInstance(self.window.tabs.tabBar(), TitleTabBar)
        self.assertEqual(self.window.settings_tab.tabs.count(), 8)
        self.assertFalse(
            self.window.settings_tab.tabs.isTabVisible(self.window.settings_tab.admin_index)
        )
        self.assertEqual(
            self.window.settings_tab.tabs.tabText(self.window.settings_tab.help_index),
            "帮助",
        )

    def test_tabs_use_browser_style_tab_bar(self):
        # The pane and tab borders draw the base line, so the selected tab can
        # merge into the content area instead of floating like a button.
        self.assertFalse(self.window.tabs.tabBar().drawBase())
        self.assertEqual(
            [
                self.window.tabs.tabText(i)
                for i in range(self.window.tabs.count())
                if self.window.tabs.isTabVisible(i)
            ],
            ["单词查询", "AI 翻译", "手写建库", "单词库"],
        )

    def test_lookup_and_add_to_wordbook(self):
        tab = self.window.lookup_tab
        tab.set_query("abandon")
        self.app.processEvents()
        self.assertGreater(tab.results.count(), 0)
        self.assertTrue(tab.add_btn.isEnabled())
        tab.add_current()
        self.app.processEvents()
        book = self.context.current_book()
        self.assertIn("abandon", [entry.word for entry in book.entries])
        self.assertFalse(tab.add_btn.isEnabled())  # already in the wordbook

    def test_chinese_translation_search(self):
        tab = self.window.lookup_tab
        tab.search_edit.setText("放弃")
        tab.mode_combo.setCurrentIndex(1)
        tab.search()
        self.app.processEvents()
        self.assertGreater(tab.results.count(), 0)

    def test_chinese_search_puts_history_first(self):
        tab = self.window.lookup_tab
        tab.search_edit.setText("历史")
        tab.mode_combo.setCurrentIndex(0)
        tab.search()
        self.app.processEvents()
        first = tab.results.item(0)
        self.assertIsNotNone(first)
        entry = first.data(Qt.ItemDataRole.UserRole)
        self.assertEqual(entry.word, "history")
        self.assertIn("按常用度排序", tab.status.text())

    @unittest.skipUnless(FUZZY_PATH.exists(), "data/fuzzy.bin 不存在")
    def test_fuzzy_lookup_and_miss_suggestions(self):
        tab = self.window.lookup_tab
        tab.mode_combo.setCurrentIndex(tab.mode_combo.findData("fuzzy"))
        self.assertEqual(tab.mode_combo.currentData(), "fuzzy")

        tab.set_query("recieve")
        self.app.processEvents()
        self.assertGreater(tab.results.count(), 0)
        first = tab.results.item(0).data(Qt.ItemDataRole.UserRole)
        self.assertEqual(first.word, "receive")
        self.assertIn("相似度", tab.status.text())

        tab.mode_combo.setCurrentIndex(tab.mode_combo.findData("prefix"))
        tab.set_query("recieve")
        self.app.processEvents()
        self.assertEqual(tab.results.count(), 0)
        self.assertIn("猜你想找", tab.detail.toPlainText())
        self.assertIn("receive", tab.detail.toPlainText())

        # The suggestion links re-run the lookup.
        tab._open_suggestion(QUrl("receive"))  # noqa: SLF001 - simulate a click
        self.app.processEvents()
        self.assertGreater(tab.results.count(), 0)
        self.assertEqual(
            tab.results.item(0).data(Qt.ItemDataRole.UserRole).word, "receive"
        )

    def test_wordbook_switch_and_table(self):
        tab = self.window.wordbook_tab
        book = self.context.store.create("第二词库")
        self.context.books_changed.emit()
        self.app.processEvents()
        index = tab.book_combo.findData(book.name)
        self.assertGreaterEqual(index, 0)
        tab.book_combo.setCurrentIndex(index)
        self.app.processEvents()
        self.assertEqual(self.context.current_name(), "第二词库")

    def test_large_wordbook_table_loads_in_batches(self):
        from enghelper.ui.wordbook_tab import TABLE_PAGE_SIZE
        from enghelper.wordbook import WordEntry

        tab = self.window.wordbook_tab
        book = self.context.current_book()
        book.entries = [
            WordEntry(word=f"word{index:04d}", translation=f"释义 {index}")
            for index in range(TABLE_PAGE_SIZE * 2 + 20)
        ]
        tab.refresh_table()
        self.app.processEvents()
        self.assertEqual(tab.table.rowCount(), TABLE_PAGE_SIZE)
        self.assertIn("继续向下滚动加载", tab.status.text())

        tab._append_table_rows(TABLE_PAGE_SIZE)  # noqa: SLF001
        self.app.processEvents()
        self.assertEqual(tab.table.rowCount(), TABLE_PAGE_SIZE * 2)

        tab._append_table_rows(TABLE_PAGE_SIZE)  # noqa: SLF001
        self.app.processEvents()
        self.assertEqual(tab.table.rowCount(), TABLE_PAGE_SIZE * 2 + 20)

    def test_recite_round_marks_correct_word_mastered(self):
        from enghelper.wordbook import WordEntry

        book = self.context.current_book()
        book.add(
            WordEntry(
                word="abandon",
                phonetic="ә'bændәn",
                translation="vt. 放弃, 抛弃\nn. 放任",
                tag="cet4",
            )
        )
        book.save()
        self.context.book_updated.emit()
        self.app.processEvents()

        tab = self.window.wordbook_tab
        self.assertEqual(tab.recite_btn.text(), "记词")
        tab.recite_btn.click()
        self.app.processEvents()
        overlay = self.window._recite_overlay
        self.assertIsNotNone(overlay)
        self.assertTrue(overlay.isVisible())
        self.assertFalse(self.window.tabs.isEnabled())
        self.assertFalse(self.window.settings_button.isEnabled())

        overlay.en_btn.click()
        self.app.processEvents()
        self.assertEqual(overlay.stack.currentWidget(), overlay.question_page)
        self.assertIn("放弃", overlay.prompt.text())
        self.assertFalse(overlay.answer_frame.isVisible())

        overlay.remembered_btn.click()
        self.app.processEvents()
        self.assertTrue(overlay.answer_frame.isVisible())
        self.assertEqual(overlay.answer_word.text(), "abandon")
        self.assertTrue(overlay.correct_btn.isVisible())
        self.assertFalse(overlay.forgot_btn.isVisible())

        overlay.correct_btn.click()
        self.app.processEvents()
        entry = book.get_entry("abandon")
        self.assertIsNotNone(entry)
        self.assertTrue(entry.mastered)
        self.assertEqual(overlay.stack.currentWidget(), overlay.end_page)
        self.assertEqual(overlay.end_remembered.text(), "1")
        self.assertEqual(overlay.end_remaining.text(), "0")

        overlay.exit_btn.click()
        self.app.processEvents()
        self.assertIsNone(self.window._recite_overlay)
        self.assertTrue(self.window.tabs.isEnabled())
        self.assertTrue(self.window.settings_button.isEnabled())

    def test_recite_forgot_flow_reveals_answer_without_mastering(self):
        from enghelper.wordbook import WordEntry

        book = self.context.current_book()
        for word in ("abandon", "abundant"):
            book.add(
                WordEntry(
                    word=word,
                    phonetic="",
                    translation="vt. 放弃" if word == "abandon" else "a. 丰富的",
                    tag="cet4",
                )
            )
        book.save()
        self.context.book_updated.emit()

        self.window.start_recite()
        self.app.processEvents()
        overlay = self.window._recite_overlay
        self.assertIsNotNone(overlay)
        overlay.zh_btn.click()
        self.app.processEvents()
        self.assertFalse(overlay.answer_frame.isVisible())

        overlay.forgot_btn.click()
        self.app.processEvents()
        self.assertTrue(overlay.answer_frame.isVisible())
        self.assertTrue(overlay.next_btn.isVisible())
        self.assertFalse(overlay.correct_btn.isVisible())
        self.assertFalse(overlay.wrong_btn.isVisible())

        current = overlay.items[overlay.index].word
        overlay.next_btn.click()
        self.app.processEvents()
        self.assertFalse(book.get_entry(current).mastered)
        overlay.exit_recite()
        self.app.processEvents()
        self.assertIsNone(self.window._recite_overlay)

    def test_profile_avatar_is_a_large_centered_circle(self):
        from enghelper.cloud import CLOUD_SERVER
        from enghelper.ui.settings_dialog import SettingsDialog

        self.context.account.adopt_cloud(
            {
                "username": "alice",
                "avatar": "🦊",
                "avatar_updated_at": "2026-11-18 10:00:00",
                "created_at": "2026-11-17 09:00:00",
            }
        )
        self.context.sync.set_credentials(CLOUD_SERVER, "alice", "test-token")
        self.context.account_changed.emit()
        dialog = SettingsDialog(self.context, self.window)
        page = dialog.account_page
        self.assertEqual(page.stack.currentIndex(), 2)
        self.assertEqual(page.profile_avatar_btn.text(), "")
        self.assertEqual(page.profile_avatar_btn.size().width(), 132)
        self.assertEqual(page.profile_avatar_btn.size().height(), 132)
        self.assertEqual(page.profile_avatar_btn.iconSize().width(), 128)
        self.assertEqual(page.profile_avatar_btn.iconSize().height(), 128)
        dialog.close()

    def test_admin_settings_tab_is_hidden_until_an_admin_logs_in(self):
        from enghelper.cloud import CLOUD_SERVER

        tabs = self.window.settings_tab.tabs
        admin_index = self.window.settings_tab.admin_index
        self.assertFalse(tabs.isTabVisible(admin_index))
        self.context.account.adopt_cloud(
            {
                "username": "shark",
                "avatar": "🦊",
                "created_at": "2026-11-17 09:00:00",
                "is_admin": True,
            }
        )
        self.context.sync.set_credentials(CLOUD_SERVER, "shark", "admin-token")
        self.context.account_changed.emit()
        self.app.processEvents()
        self.assertTrue(tabs.isTabVisible(admin_index))
        self.assertEqual(
            [labels for labels in (
                self.window.settings_tab.admin_add_btn.text(),
                self.window.settings_tab.admin_modify_btn.text(),
            )],
            ["词库扩容…", "词库修改…"],
        )
        self.context.account.set_admin(False)
        self.context.account_changed.emit()
        self.app.processEvents()
        self.assertFalse(tabs.isTabVisible(admin_index))

    def test_admin_can_rotate_registration_invites(self):
        from unittest.mock import patch

        from enghelper.cloud import CLOUD_SERVER

        class FakeClient:
            def invites(self):
                return {"invites": [
                    {"kind": "user", "label": "普通用户", "active": True, "source": "内置",
                     "updated_at": "", "updated_by": ""},
                    {"kind": "admin", "label": "管理员", "active": True, "source": "内置",
                     "updated_at": "", "updated_by": ""},
                ]}

            def rotate_invite(self, kind, code=""):
                return {
                    "kind": kind,
                    "code": "NEWCODE123",
                    "updated_at": "2026-11-23 12:00:00",
                    "updated_by": "shark",
                    "invites": [
                        {"kind": "user", "label": "普通用户", "active": True, "source": "自定义",
                         "updated_at": "2026-11-23 12:00:00", "updated_by": "shark"},
                        {"kind": "admin", "label": "管理员", "active": True, "source": "内置",
                         "updated_at": "", "updated_by": ""},
                    ],
                }

        self.context.account.adopt_cloud(
            {
                "username": "shark",
                "avatar": "🦊",
                "created_at": "2026-11-17 09:00:00",
                "is_admin": True,
            }
        )
        self.context.sync.set_credentials(CLOUD_SERVER, "shark", "admin-token")
        self.context.account_changed.emit()
        self.app.processEvents()

        settings = self.window.settings_tab
        with patch("enghelper.ui.settings_dialog.cloud_client", lambda token: FakeClient()):
            settings.refresh_invites()
            deadline = __import__("time").time() + 5
            while __import__("time").time() < deadline and "内置" not in settings.invite_labels["user"].text():
                self.app.processEvents()
                __import__("time").sleep(0.02)
            self.assertIn("内置", settings.invite_labels["user"].text())

            settings._rotate_invite("user")  # noqa: SLF001 - exercise the action
            deadline = __import__("time").time() + 5
            while __import__("time").time() < deadline and not settings.invite_output.text():
                self.app.processEvents()
                __import__("time").sleep(0.02)
        self.assertEqual(settings.invite_output.text(), "NEWCODE123")
        self.assertIn("自定义", settings.invite_labels["user"].text())
        self.assertIn("只显示这一次", settings.invite_status.text())

    def test_admin_profile_avatar_has_gold_border(self):
        from enghelper.cloud import CLOUD_SERVER
        from enghelper.ui.settings_dialog import SettingsDialog

        self.context.account.adopt_cloud(
            {
                "username": "shark",
                "avatar": "🦊",
                "created_at": "2026-11-17 09:00:00",
                "is_admin": True,
            }
        )
        self.context.sync.set_credentials(CLOUD_SERVER, "shark", "admin-token")
        self.context.account_changed.emit()
        dialog = SettingsDialog(self.context, self.window)
        page = dialog.account_page
        self.assertEqual(page.stack.currentIndex(), 2)
        self.assertEqual(page.profile_avatar_btn.size().width(), 136)
        self.assertIn("#eab308", page.profile_avatar_btn.styleSheet())
        dialog.close()

    def test_admin_add_dialog_stages_an_entry(self):
        from enghelper.ui.admin_dict import AdminDictAddDialog

        dialog = AdminDictAddDialog(self.context, self.window)
        dialog.form.word_edit.setText("zymurgy")
        dialog.form.translation_edit.setPlainText("n. 酿造学")
        dialog.form.tag_edit.setText("gre")
        dialog._stage_form()  # noqa: SLF001
        self.assertEqual(len(dialog.pending), 1)
        self.assertEqual(dialog.pending[0]["word"], "zymurgy")
        self.assertEqual(dialog.table.rowCount(), 1)
        dialog.close()

    def test_settings_save_updates_config(self):
        from enghelper.ui.settings_dialog import SettingsDialog

        dialog = SettingsDialog(self.context, self.window)
        dialog.ocr_key_edit.setText("ocr-key")
        dialog.ocr_secret_edit.setText("ocr-secret")
        dialog.tabs.setCurrentIndex(4)
        dialog.provider_combo.setCurrentIndex(dialog.provider_combo.findData("opencode_go"))
        self.app.processEvents()
        dialog.api_key_edit.setText("go-key")
        dialog._save()  # noqa: SLF001 - exercise the accept path
        self.assertEqual(self.context.config.get("ocr.api_key"), "ocr-key")
        self.assertEqual(self.context.config.get("ai.active_provider"), "opencode_go")
        providers = self.context.config.providers()
        self.assertEqual(providers["opencode_go"]["api_key"], "go-key")

    def test_translate_tab_collects_sentence_words(self):
        tab = self.window.translate_tab
        tab._collect_words("Curious students usually accumulate knowledge.")  # noqa: SLF001
        rows = tab.words_table.rowCount()
        self.assertGreater(rows, 0)
        self.assertGreater(tab.words_table.count_new(), 0)

    def test_translate_direction_toggle_is_persisted(self):
        tab = self.window.translate_tab
        tab.zh2en_btn.click()
        self.assertEqual(tab.translate_btn.text(), "译成英文")
        self.assertIn("译文生词", tab.words_group.title())
        self.assertEqual(self.context.config.get("ai.translate_direction"), "zh2en")
        tab.en2zh_btn.click()
        self.assertEqual(tab.translate_btn.text(), "译成中文")
        self.assertEqual(self.context.config.get("ai.translate_direction"), "en2zh")

    def test_settings_has_account_tab(self):
        from enghelper.ui.settings_dialog import SettingsDialog

        dialog = SettingsDialog(self.context, self.window)
        self.assertEqual(dialog.tabs.count(), 8)
        self.assertEqual(dialog.tabs.tabText(0), "账户")
        self.assertEqual(dialog.tabs.tabText(1), "数据同步")
        self.assertEqual(dialog.tabs.tabText(7), "帮助")
        dialog.close()

    def test_account_page_logs_into_cloud_account(self):
        from unittest.mock import patch

        from enghelper.ui.settings_dialog import SettingsDialog

        class FakeCloud:
            def login(self, username, password):
                return {
                    "token": "cloud-token",
                    "username": username,
                    "created_at": "2026-11-17 20:00:00",
                    "avatar": "",
                    "avatar_updated_at": "",
                }

        dialog = SettingsDialog(self.context, self.window)
        page = dialog.account_page
        page.login_username.setText("alice")
        page.login_password.setText("secret1")
        with patch("enghelper.ui.account_page.cloud_client", lambda *args, **kwargs: FakeCloud()):
            page._login()  # noqa: SLF001
            deadline = __import__("time").time() + 5
            while __import__("time").time() < deadline and not self.context.sync.state.token:
                self.app.processEvents()
                __import__("time").sleep(0.02)
        self.assertEqual(self.context.sync.state.token, "cloud-token")
        self.assertEqual(self.context.account.account.username, "alice")
        self.assertEqual(page.stack.currentIndex(), 2)
        dialog.close()

    def test_ocr_tab_lists_and_adds_phrase_candidates(self):
        tab = self.window.ocr_tab
        tab._on_done(  # noqa: SLF001 - exercises the worker result path directly
            {
                "rows": [],
                "phrase_rows": [
                    {
                        "word": "give up",
                        "translation": "放弃",
                        "tag": "cet4",
                        "status": "new",
                        "checked": True,
                    },
                    {
                        "word": "take off",
                        "translation": "起飞",
                        "status": "known",
                        "checked": False,
                    },
                ],
                "images": 1,
                "failed": [],
                "lines": 2,
                "words": 0,
                "phrases": 2,
            }
        )
        self.assertEqual(
            [row["word"] for row in tab.phrase_table.all_rows()],
            ["give up", "take off"],
        )
        tab.add_selected_phrases()
        book = self.context.current_book()
        self.assertTrue(book.has("give up"))
        self.assertFalse(book.has("take off"))
        self.assertEqual(tab.phrase_table.all_rows()[0]["status"], "added")

    def test_wordlist_dialog_standardises_ocr_rows(self):
        from enghelper.ui.wordlist_dialog import WordListDialog

        dialog = WordListDialog(
            self.context,
            kind="ocr",
            title="识别词表",
            ocr_rows=[{"word": "studies"}, {"word": "running"}],
            parent=self.window,
        )
        text = dialog.preview.toPlainText()
        self.assertIn("study", text)
        self.assertIn("run", text)
        self.assertNotIn("studies", text)
        self.assertEqual(dialog.status.text(), f"{len(dialog._rows)} 个标准词形 · 按原顺序")  # noqa: SLF001
        dialog.close()


@unittest.skipIf(QApplication is None, "PyQt6 不可用")
class CandidateTableTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_check_states_and_status_updates(self):
        table = CandidateTable()
        table.set_candidates(
            [
                {"word": "apple", "translation": "苹果", "status": "new"},
                {"word": "banana", "translation": "香蕉", "status": "known"},
                {"word": "qwerty", "translation": "", "status": "missing"},
            ]
        )
        self.assertEqual([row["word"] for row in table.checked_rows()], ["apple"])
        table.check_all(True)
        self.assertEqual([row["word"] for row in table.checked_rows()], ["apple"])
        # Missing entries stay unselected by "select all" but can be checked by
        # hand: they are imported as English-only wordbook rows.
        table.item(2, 0).setCheckState(Qt.CheckState.Checked)
        self.assertEqual(
            [row["word"] for row in table.checked_rows()], ["apple", "qwerty"]
        )
        table.item(2, 0).setCheckState(Qt.CheckState.Unchecked)
        table.update_statuses({"apple": "added"})
        self.assertEqual(table.checked_rows(), [])
        self.assertEqual(table.item(0, 5).text(), "已加入")


if __name__ == "__main__":
    unittest.main()
