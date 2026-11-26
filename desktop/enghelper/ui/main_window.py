"""Main window: native system title bar, top-level tabs, gear and status bar."""

from __future__ import annotations

from PyQt6.QtCore import QByteArray, QEvent, QSize, Qt
from PyQt6.QtGui import QKeySequence, QPainter, QShortcut
from PyQt6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QStackedWidget,
    QTabWidget,
    QToolButton,
    QWidget,
)

from .account_badge import AccountBadge
from .admin_dict import AdminDictAddDialog, AdminDictModifyDialog
from .context import AppContext
from .frameless import FramelessController, ShadowMode
from .icon import app_icon, gear_icon
from .lookup_tab import LookupTab
from .ocr_tab import OcrTab
from .recite import ReciteOverlay
from .settings_dialog import SettingsPage
from .titlebar import TitleDragFilter, TitleTabBar, TitleTabWidget
from .translate_tab import TranslateTab
from .windowbuttons import GEAR_GAP, WindowButtons
from .wordbook_tab import WordbookTab


class MainWindow(QMainWindow):
    def __init__(self, context: AppContext) -> None:
        super().__init__()
        self.context = context
        self._recite_overlay: ReciteOverlay | None = None
        self._title_before_recite = ""
        self._shortcuts: list[QShortcut] = []
        self._admin_dialog = None
        self.setWindowTitle("EngHelper · 英语辅学")
        self.setWindowIcon(app_icon())
        self.resize(1180, 800)
        self.setMinimumSize(940, 640)
        # Frameless before the first show; dialogs keep their decorations.
        self.frameless = FramelessController(self, ShadowMode.AUTO)
        self.frameless.install()
        self._build_ui()
        self.frameless.attach()
        self._restore_geometry()
        self.context.current_changed.connect(lambda _: self._refresh_status())
        self.context.book_updated.connect(self._refresh_status)
        self.context.books_changed.connect(self._refresh_status)
        self.context.sync.status_changed.connect(self._refresh_sync_status)
        self.context.sync.state_changed.connect(self._refresh_sync_status)
        self.context.account_changed.connect(self._refresh_admin_ui)
        self.context.sync.state_changed.connect(self._refresh_admin_ui)
        self.context.settings_changed.connect(self._on_settings_changed)
        self._refresh_admin_ui()

    # -- UI ------------------------------------------------------------------
    def _build_ui(self) -> None:
        self.tabs = TitleTabWidget()
        self.tabs.setTabBar(TitleTabBar(self.tabs))
        self.tabs.setDocumentMode(False)
        # No base line across the tab row: the selected tab should look like a
        # sheet flowing straight into the content pane below it.
        self.tabs.tabBar().setDrawBase(False)
        self.lookup_tab = LookupTab(self.context)
        self.translate_tab = TranslateTab(self.context)
        self.ocr_tab = OcrTab(self.context)
        self.wordbook_tab = WordbookTab(self.context)
        self.tabs.addTab(self.lookup_tab, "单词查询")
        self.tabs.addTab(self.translate_tab, "AI 翻译")
        self.tabs.addTab(self.ocr_tab, "手写建库")
        self.tabs.addTab(self.wordbook_tab, "单词库")

        # Settings is not a peer tab: it lives behind the gear as a hidden page
        # of the same tab widget, so the title row (avatar / capsule / window
        # buttons) stays visible and draggable while settings are open.
        self.settings_page = SettingsPage(self.context)
        self.settings_tab = self.settings_page.settings
        self.settings_index = self.tabs.addTab(self.settings_page, "设置")
        self.tabs.setTabVisible(self.settings_index, False)
        self._last_tab_index = 0
        self.setCentralWidget(self.tabs)
        self.settings_page.back_requested.connect(self.close_settings)
        self.settings_tab.admin_add_requested.connect(self.open_admin_add)
        self.settings_tab.admin_modify_requested.connect(self.open_admin_modify)

        self.account_badge = AccountBadge(self.context)
        self.account_badge.clicked.connect(self.open_account_settings)
        left_corner = QWidget(self.tabs)
        left_layout = QHBoxLayout(left_corner)
        left_layout.setContentsMargins(12, 4, 10, 4)
        left_layout.setSpacing(0)
        left_layout.addWidget(self.account_badge, 0, Qt.AlignmentFlag.AlignVCenter)
        self.tabs.setCornerWidget(left_corner, Qt.Corner.TopLeftCorner)
        self._title_drag_filter = TitleDragFilter(self)
        left_corner.installEventFilter(self._title_drag_filter)

        self.settings_button = self._build_settings_button()
        self.window_buttons = WindowButtons()
        self.window_buttons.set_inactive(not self.isActiveWindow())
        self.frameless.active_changed.connect(lambda active: self.window_buttons.set_inactive(not active))
        self.window_buttons.minimize_requested.connect(self.showMinimized)
        self.window_buttons.maximize_requested.connect(self._toggle_maximized)
        self.window_buttons.close_requested.connect(self.close)
        corner = QWidget(self.tabs)
        corner_layout = QHBoxLayout(corner)
        corner_layout.setContentsMargins(6, 4, 12, 4)
        corner_layout.setSpacing(0)
        corner_layout.addWidget(
            self.settings_button, 0, Qt.AlignmentFlag.AlignVCenter
        )
        corner_layout.addSpacing(GEAR_GAP)
        corner_layout.addWidget(
            self.window_buttons, 0, Qt.AlignmentFlag.AlignVCenter
        )
        self.tabs.setCornerWidget(corner, Qt.Corner.TopRightCorner)
        corner.installEventFilter(self._title_drag_filter)

        self.book_label = QLabel()
        self.book_label.setStyleSheet("color: #4b5563; padding-left: 6px;")
        self.dict_label = QLabel()
        self.dict_label.setStyleSheet("color: #6b7280; padding-right: 6px;")
        self.sync_label = QLabel()
        self.sync_label.setStyleSheet("color: #6b7280; padding-right: 12px;")
        self.statusBar().setSizeGripEnabled(True)
        self.statusBar().addPermanentWidget(self.book_label, 1)
        self.statusBar().addPermanentWidget(self.sync_label)
        self.statusBar().addPermanentWidget(self.dict_label)
        self.statusBar().showMessage("就绪", 2500)

        for index in range(self.tabs.count()):
            if not self.tabs.isTabVisible(index):
                continue
            shortcut = QShortcut(QKeySequence(f"Ctrl+{index + 1}"), self)
            shortcut.activated.connect(lambda idx=index: self._show_tab(idx))
            self._shortcuts.append(shortcut)
        focus_shortcut = QShortcut(QKeySequence("Ctrl+L"), self)
        focus_shortcut.activated.connect(self._focus_search)
        self._shortcuts.append(focus_shortcut)
        settings_shortcut = QShortcut(QKeySequence("Ctrl+,"), self)
        settings_shortcut.activated.connect(self.open_settings)
        self._shortcuts.append(settings_shortcut)
        back_shortcut = QShortcut(QKeySequence(Qt.Key.Key_Escape), self)
        back_shortcut.activated.connect(self.close_settings)
        self._shortcuts.append(back_shortcut)
        quit_shortcut = QShortcut(QKeySequence("Ctrl+Q"), self)
        quit_shortcut.activated.connect(self.close)
        self._shortcuts.append(quit_shortcut)

        self._refresh_status()
        self._refresh_sync_status()

    def _toggle_maximized(self) -> None:
        if self.isMaximized():
            self.showNormal()
        else:
            self.showMaximized()

    def _build_settings_button(self) -> QToolButton:
        button = QToolButton(self.tabs)
        button.setObjectName("settingsButton")
        button.setAccessibleName("设置（Ctrl+,）")
        button.setIcon(gear_icon(20, "#64748b"))
        button.setIconSize(QSize(20, 20))
        button.setFixedSize(34, 34)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setStyleSheet(
            "QToolButton#settingsButton { background: #ffffff; border: 1px solid #e5e7eb;"
            " border-radius: 9px; padding: 0px; }"
            "QToolButton#settingsButton:hover { background: #eff6ff; border-color: #bfdbfe; }"
            "QToolButton#settingsButton:focus { background: #eff6ff; border-color: #2563eb; }"
            "QToolButton#settingsButton:pressed { background: #dbeafe; }"
            "QToolButton#settingsButton:disabled { background: #f3f4f6; }"
        )
        button.clicked.connect(self.open_settings)
        return button

    # -- status --------------------------------------------------------------
    def _refresh_status(self) -> None:
        book = self.context.current_book()
        if book is not None:
            self.book_label.setText(f"当前词库：{book.name}（{len(book)} 词）")
        else:
            self.book_label.setText("当前词库：未创建")
        try:
            count = self.context.dictdb().count
            self.dict_label.setText(f"ECDICT {count:,} 词条 · 离线")
        except Exception:  # noqa: BLE001 - a missing dictionary is not fatal
            self.dict_label.setText("ECDICT 未就绪")

    def _refresh_sync_status(self, _message: str = "") -> None:
        state = self.context.sync.state
        if not state.enabled:
            text = "同步：已关闭"
        elif self.context.sync.busy:
            text = "同步：进行中…"
        elif state.last_sync:
            text = f"同步：已开启 · {state.last_sync[5:16]}"
        else:
            text = "同步：已开启"
        self.sync_label.setText(text)
        self.sync_label.setToolTip(self.context.sync.status_text())

    def _show_tab(self, index: int) -> None:
        """Switch to a main tab, leaving the settings page if it is open."""
        if self._recite_overlay is not None:
            return
        if index < 0 or index >= self.tabs.count() or not self.tabs.isTabVisible(index):
            return
        self.tabs.setCurrentIndex(index)

    def _focus_search(self) -> None:
        if self._recite_overlay is not None:
            return
        self.tabs.setCurrentWidget(self.lookup_tab)
        self.lookup_tab.focus_search()

    def _on_settings_changed(self) -> None:
        self.translate_tab._load_providers()  # noqa: SLF001 - intentional refresh
        self.wordbook_tab.refresh_books(select_current=True)
        self._refresh_status()

    # -- recite mode ---------------------------------------------------------
    def start_recite(self) -> None:
        """Open the full-window practice overlay for the current wordbook."""
        if self._recite_overlay is not None:
            return
        book = self.context.current_book()
        if book is None:
            QMessageBox.information(self, "记词", "当前没有可用的词库，请先新建一个词库。")
            return
        unmastered = [entry for entry in book.entries if not entry.mastered]
        if not unmastered:
            QMessageBox.information(
                self,
                "记词",
                "当前词库没有未掌握的单词了。\n"
                "可以先添加新单词，或在词库里取消部分单词的「已掌握」标记。",
            )
            return
        overlay = ReciteOverlay(self.context, book, self)
        overlay.closed.connect(self._finish_recite)
        self._recite_overlay = overlay
        self._title_before_recite = self.windowTitle()
        self.setWindowTitle(f"EngHelper · 记词 · {book.name}")
        self._set_recite_mode(True)
        overlay.setGeometry(self.rect())
        overlay.show()
        overlay.raise_()
        overlay.setFocus()

    def _finish_recite(self) -> None:
        overlay = self._recite_overlay
        self._recite_overlay = None
        self._set_recite_mode(False)
        self.setWindowTitle(self._title_before_recite or "EngHelper · 英语辅学")
        if overlay is not None:
            overlay.deleteLater()
        self.wordbook_tab.refresh_table()
        self._refresh_status()

    def _set_recite_mode(self, active: bool) -> None:
        self.tabs.setEnabled(not active)
        self.settings_button.setEnabled(not active)
        self.account_badge.setEnabled(not active)
        self.settings_page.setEnabled(not active)
        self.statusBar().setEnabled(not active)
        for shortcut in self._shortcuts:
            shortcut.setEnabled(not active)

    # -- administrator tools -------------------------------------------------
    def _is_admin_session(self) -> bool:
        account = self.context.account.account
        return bool(
            account
            and account.is_admin
            and self.context.sync.state.token
        )

    def _refresh_admin_ui(self) -> None:
        is_admin = self._is_admin_session()
        self.settings_tab.refresh_admin_visibility()
        if not is_admin and self._admin_dialog is not None:
            self._admin_dialog.reject()

    def _open_admin_dialog(self, dialog_class) -> None:
        if not self._is_admin_session():
            QMessageBox.information(self, "管理员", "当前账号没有管理员权限。")
            return
        if self._admin_dialog is not None:
            return
        dialog = dialog_class(self.context, self)
        self._admin_dialog = dialog
        try:
            dialog.exec()
        finally:
            self._admin_dialog = None

    def open_admin_add(self) -> None:
        self._open_admin_dialog(AdminDictAddDialog)

    def open_admin_modify(self) -> None:
        self._open_admin_dialog(AdminDictModifyDialog)

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        self.frameless.paint(painter)
        painter.end()
        super().paintEvent(event)

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self.frameless.attach()
        self.frameless.update()

    def changeEvent(self, event) -> None:  # noqa: N802
        super().changeEvent(event)
        if event.type() == QEvent.Type.WindowStateChange:
            self.window_buttons.set_maximized(self.isMaximized())
            self.frameless.update()

    def moveEvent(self, event) -> None:  # noqa: N802
        super().moveEvent(event)
        self.frameless.update()

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        if self._recite_overlay is not None and self._recite_overlay.isVisible():
            self._recite_overlay.setGeometry(self.rect())
        self.frameless.update()

    # -- actions -------------------------------------------------------------
    def open_settings(self) -> None:
        """Show the settings page (gear button, Ctrl+, or the help page)."""
        if self._recite_overlay is not None:
            return
        if self.is_settings_open():
            self.settings_tab.tabs.nav.setFocus(Qt.FocusReason.OtherFocusReason)
            return
        current = self.tabs.currentIndex()
        if 0 <= current < self.settings_index:
            self._last_tab_index = current
        self.tabs.setCurrentIndex(self.settings_index)
        self.settings_tab.tabs.nav.setFocus(Qt.FocusReason.OtherFocusReason)

    def open_account_settings(self) -> None:
        """Avatar badge: open the settings page on the account section."""
        if self._recite_overlay is not None:
            return
        self.open_settings()
        self.settings_tab.tabs.nav.setCurrentRow(0)

    def close_settings(self) -> None:
        """Leave the settings page and return to the tab that was open."""
        if self._recite_overlay is not None:
            return
        if not self.is_settings_open():
            return
        index = self._last_tab_index if 0 <= self._last_tab_index < self.settings_index else 0
        self.tabs.setCurrentIndex(index)
        self.tabs.tabBar().setFocus(Qt.FocusReason.OtherFocusReason)

    def is_settings_open(self) -> bool:
        return self.tabs.currentIndex() == self.settings_index

    # -- window state ---------------------------------------------------------
    def _restore_geometry(self) -> None:
        raw = str(self.context.config.get("ui.window_geometry") or "")
        if raw:
            try:
                self.restoreGeometry(QByteArray.fromBase64(raw.encode("ascii")))
            except Exception:  # noqa: BLE001
                pass

    def closeEvent(self, event) -> None:  # noqa: N802
        try:
            self.frameless.shutdown()
        except Exception:  # noqa: BLE001 - never block closing
            pass
        try:
            self.context.sync.flush(2.5)
        except Exception:  # noqa: BLE001 - never block closing
            pass
        try:
            geometry = bytes(self.saveGeometry()).decode("ascii")
            self.context.config.set("ui.window_geometry", geometry)
            self.context.config.save()
        except Exception:  # noqa: BLE001
            pass
        self.context.close()
        super().closeEvent(event)
