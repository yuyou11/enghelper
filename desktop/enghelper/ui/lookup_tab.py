"""Word lookup tab: dictionary search + add to the current wordbook."""

from __future__ import annotations

import re

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QGuiApplication
from PyQt6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from ..dictdb import Entry, brief, clean_query
from .context import SOURCE_LOOKUP, AppContext
from .widgets import ACCENT, HtmlView, entry_html, html_escape, muted, show_error, status_label


class LookupTab(QWidget):
    def __init__(self, context: AppContext) -> None:
        super().__init__()
        self.context = context
        self._current: Entry | None = None
        self._build_ui()
        self._wire()
        self.detail.show_placeholder("输入单词后按回车查询；支持前缀匹配与中文释义查词。")

    # -- UI ---------------------------------------------------------------
    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 14)
        layout.setSpacing(10)

        title = QLabel("单词查询")
        title.setStyleSheet("font-size: 15pt; font-weight: 700; color: #111827;")
        subtitle = muted("本地 ECDICT 词库，离线可用；支持前缀 / 包含 / 模糊匹配与中文释义查词。")
        layout.addWidget(title)
        layout.addWidget(subtitle)

        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("输入英文单词或中文释义，例如 abandon / 放弃")
        self.search_edit.setClearButtonEnabled(True)
        self.search_edit.setMinimumHeight(34)
        self.mode_combo = QComboBox()
        self.mode_combo.addItem("前缀匹配", "prefix")
        self.mode_combo.addItem("精确匹配", "exact")
        self.mode_combo.addItem("包含匹配", "contains")
        self.mode_combo.addItem("模糊匹配", "fuzzy")
        self.mode_combo.setMinimumWidth(110)
        self.search_btn = QPushButton("查询")
        self.search_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.search_btn.setStyleSheet(
            f"QPushButton {{ background: {ACCENT}; color: white; border: none; border-radius: 6px;"
            " padding: 7px 20px; font-weight: 600; }"
            "QPushButton:hover { background: #1d4ed8; }"
        )
        search_row = QHBoxLayout()
        search_row.setSpacing(8)
        search_row.addWidget(self.search_edit, 1)
        search_row.addWidget(self.mode_combo)
        search_row.addWidget(self.search_btn)
        layout.addLayout(search_row)

        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        self.results = QListWidget()
        self.results.setObjectName("lookupResults")
        self.results.setMinimumWidth(230)
        self.results.setMaximumWidth(360)
        self.results.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.results.setStyleSheet(
            "QListWidget { background: white; border: 1px solid #e5e7eb; border-radius: 8px; padding: 4px; }"
            "QListWidget::item { padding: 7px 8px; border-radius: 6px; }"
            "QListWidget::item:selected { background: #eff6ff; color: #1d4ed8; }"
        )
        self.splitter.addWidget(self.results)

        detail_panel = QWidget()
        detail_layout = QVBoxLayout(detail_panel)
        detail_layout.setContentsMargins(10, 0, 0, 0)
        detail_layout.setSpacing(8)
        self.detail = HtmlView()
        detail_layout.addWidget(self.detail, 1)
        action_row = QHBoxLayout()
        self.status = status_label("")
        self.status.setWordWrap(True)
        self.add_btn = QPushButton("加入当前词库")
        self.add_btn.setMinimumHeight(32)
        self.add_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.add_btn.setEnabled(False)
        self.add_btn.setStyleSheet(
            "QPushButton { background: #ecfdf5; color: #047857; border: 1px solid #a7f3d0;"
            " border-radius: 6px; padding: 6px 16px; font-weight: 600; }"
            "QPushButton:hover { background: #d1fae5; }"
            "QPushButton:disabled { color: #9ca3af; background: #f3f4f6; border-color: #e5e7eb; }"
        )
        action_row.addWidget(self.status, 1)
        action_row.addWidget(self.add_btn)
        detail_layout.addLayout(action_row)
        self.splitter.addWidget(detail_panel)
        self.splitter.setStretchFactor(0, 0)
        self.splitter.setStretchFactor(1, 1)
        layout.addWidget(self.splitter, 1)

    def _wire(self) -> None:
        self.search_btn.clicked.connect(self.search)
        self.search_edit.returnPressed.connect(self.search)
        self.results.currentRowChanged.connect(self._show_current)
        self.add_btn.clicked.connect(self.add_current)
        self.detail.anchorClicked.connect(self._open_suggestion)
        self.mode_combo.currentIndexChanged.connect(lambda _: self.search())
        self.context.book_updated.connect(self._refresh_book_state)
        self.context.current_changed.connect(lambda _: self._refresh_book_state())

    # -- search ------------------------------------------------------------
    def focus_search(self) -> None:
        self.search_edit.setFocus()
        self.search_edit.selectAll()

    def search(self) -> None:
        query = clean_query(self.search_edit.text())
        if not query:
            self.results.clear()
            self._current = None
            self.add_btn.setEnabled(False)
            self.detail.show_placeholder("输入单词后按回车查询。")
            return
        mode = self.mode_combo.currentData() or "prefix"
        db = self.context.dictdb()
        if mode == "fuzzy" and not db.fuzzy_available():
            self.results.clear()
            self._current = None
            self.add_btn.setEnabled(False)
            reason = db.fuzzy_error or "模糊索引未生成"
            self.detail.setHtml(
                '<div style="font-size:12pt; color:#374151;">'
                f"模糊查找需要 <code>data/fuzzy.bin</code>，当前不可用：{html_escape(reason)}。<br><br>"
                "重新运行 <code>python3 scripts/install_ecdict_db.py</code>，"
                "或执行 <code>python3 scripts/build_fuzzy_index.py</code> 生成索引后再试。"
                "</div>"
            )
            self.status.setText("模糊索引不可用")
            return
        QGuiApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            entries = db.search(query, mode=mode, limit=120)
        except FileNotFoundError as exc:
            show_error(self, "词典不可用", str(exc))
            return
        except Exception as exc:  # noqa: BLE001
            show_error(self, "查询失败", f"词典查询出错：{exc}")
            return
        finally:
            QGuiApplication.restoreOverrideCursor()

        self.results.clear()
        if not entries:
            self._current = None
            self.add_btn.setEnabled(False)
            QGuiApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
            try:
                suggestions = self._suggestions(query)
            finally:
                QGuiApplication.restoreOverrideCursor()
            if mode == "fuzzy":
                message = f"没有找到与 <b>{html_escape(query)}</b> 相近的词。"
                tip = "可以检查拼写，或切换为「包含匹配」按片段查找。"
            else:
                message = f"词典中没有找到 <b>{html_escape(query)}</b>。"
                tip = "可以尝试缩短词形、切换为「包含匹配」，或直接用「模糊匹配」猜词。"
            hint = ""
            if suggestions:
                links = "、".join(self._suggestion_link(word) for word in suggestions)
                hint = f"<br><br><b>猜你想找：</b>{links}"
            self.detail.setHtml(
                f'<div style="font-size:12pt; color:#374151;">{message}<br>{tip}</div>' + hint
            )
            self.status.setText("")
            return
        for entry in entries:
            item = QListWidgetItem(self._item_text(entry))
            item.setData(Qt.ItemDataRole.UserRole, entry)
            item.setToolTip(brief(entry.translation, 120))
            self.results.addItem(item)
        self.results.setCurrentRow(0)
        if mode == "fuzzy" and not re.search(r"[\u4e00-\u9fff]", query):
            self.status.setText(f"找到 {len(entries)} 条结果 · 按相似度与常用度排序")
            return
        ranked = mode != "exact" or bool(re.search(r"[\u4e00-\u9fff]", query))
        self.status.setText(
            f"找到 {len(entries)} 条结果" + (" · 按常用度排序" if ranked else "")
        )

    def _item_text(self, entry: Entry) -> str:
        phonetic = f"  [{entry.phonetic}]" if entry.phonetic else ""
        return f"{entry.word}{phonetic}"

    def _suggestion_link(self, word: str) -> str:
        label = html_escape(word)
        return f'<a href="{label}" style="color:{ACCENT}; text-decoration:none;">{label}</a>'

    def _open_suggestion(self, url) -> None:
        text = url.toString().strip()
        if not text:
            return
        self.search_edit.setText(text)
        self.search()

    def _suggestions(self, query: str) -> list[str]:
        try:
            db = self.context.dictdb()
            entries = db.fuzzy_suggest(query, limit=6)
            if not entries:
                entries = db.search(query[:4] or query, mode="prefix", limit=6)
        except Exception:  # noqa: BLE001
            return []
        return [entry.word for entry in entries if entry.word.lower() != query.lower()]

    def _show_current(self, row: int) -> None:
        item = self.results.item(row)
        entry = item.data(Qt.ItemDataRole.UserRole) if item else None
        self._current = entry
        if entry is None:
            self.add_btn.setEnabled(False)
            return
        book = self.context.current_book()
        in_book = bool(book and book.has(entry.word))
        data = entry.to_plain_dict()
        data["exchange_text"] = entry.forms_text()
        self.detail.setHtml(entry_html(data, in_wordbook=in_book))
        self.add_btn.setEnabled(not in_book)
        if in_book:
            self.status.setText(f"「{entry.word}」已经在当前词库中")
        else:
            self.status.setText("")

    def _refresh_book_state(self) -> None:
        if self._current is not None:
            row = self.results.currentRow()
            if row >= 0:
                self._show_current(row)

    def add_current(self) -> None:
        if self._current is None:
            return
        try:
            added, skipped = self.context.add_entries([self._current.to_plain_dict()], SOURCE_LOOKUP)
        except Exception as exc:  # noqa: BLE001
            show_error(self, "加入失败", str(exc))
            return
        self._refresh_book_state()
        if added:
            self.status.setText(f"已加入「{self.context.current_name()}」：{added[0]}")
        elif skipped:
            self.status.setText(f"「{skipped[0]}」已经在当前词库中")

    def set_query(self, text: str) -> None:
        self.search_edit.setText(text)
        self.search()
