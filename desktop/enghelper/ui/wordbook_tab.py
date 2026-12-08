"""Wordbook management tab: select, create, import/export and edit wordbooks."""

from __future__ import annotations

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..wordbook import WordEntry
from .context import AppContext
from .widgets import HtmlView, format_tags, muted, show_error, show_info, status_label, wordbook_entry_html
from .wordlist_dialog import WordListDialog

PRIMARY_BUTTON = (
    "QPushButton { background: #2563eb; color: white; border: none; border-radius: 6px;"
    " padding: 6px 14px; font-weight: 600; }"
    "QPushButton:hover { background: #1d4ed8; }"
)
SECONDARY_BUTTON = (
    "QPushButton { background: #ffffff; color: #374151; border: 1px solid #d1d5db;"
    " border-radius: 6px; padding: 5px 12px; }"
    "QPushButton:hover { background: #f9fafb; border-color: #9ca3af; }"
)
DANGER_BUTTON = (
    "QPushButton { background: #ffffff; color: #b91c1c; border: 1px solid #fecaca;"
    " border-radius: 6px; padding: 5px 12px; }"
    "QPushButton:hover { background: #fef2f2; }"
)

# A wordbook can hold thousands of words.  Inserting every row into a
# QTableWidget in one go blocks the UI, so the table is filled in chunks and
# the next chunk is appended when the scrollbar reaches the bottom.
TABLE_PAGE_SIZE = 300


class WordDetailDialog(QDialog):
    """Show one wordbook entry and allow note/mastered edits or deletion."""

    def __init__(self, parent: QWidget, book_name: str, entry: WordEntry) -> None:
        super().__init__(parent)
        self.entry = entry
        self.deleted = False
        self.setWindowTitle(f"{entry.word} · {book_name}")
        self.resize(620, 520)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 12)
        layout.setSpacing(10)
        view = HtmlView()
        view.setHtml(wordbook_entry_html(entry))
        layout.addWidget(view, 1)
        layout.addWidget(QLabel("备注"))
        self.note_edit = QPlainTextEdit()
        self.note_edit.setPlaceholderText("记下例句、记忆法、易错点…")
        self.note_edit.setPlainText(entry.note)
        self.note_edit.setFixedHeight(80)
        layout.addWidget(self.note_edit)
        self.mastered_check = QCheckBox("已掌握")
        self.mastered_check.setChecked(entry.mastered)
        layout.addWidget(self.mastered_check)
        buttons = QDialogButtonBox()
        self.save_btn = buttons.addButton("保存", QDialogButtonBox.ButtonRole.AcceptRole)
        self.delete_btn = buttons.addButton("从词库删除", QDialogButtonBox.ButtonRole.DestructiveRole)
        buttons.addButton("关闭", QDialogButtonBox.ButtonRole.RejectRole)
        self.save_btn.setStyleSheet(PRIMARY_BUTTON)
        self.delete_btn.setStyleSheet(DANGER_BUTTON)
        layout.addWidget(buttons)
        self.save_btn.clicked.connect(self.accept)
        self.delete_btn.clicked.connect(self._delete)

    def _delete(self) -> None:
        confirm = QMessageBox.question(self, "删除单词", f"确定要从词库删除「{self.entry.word}」吗？")
        if confirm == QMessageBox.StandardButton.Yes:
            self.deleted = True
            self.accept()


class WordbookTab(QWidget):
    def __init__(self, context: AppContext) -> None:
        super().__init__()
        self.context = context
        self._table_entries: list[WordEntry] = []
        self._table_shown = 0
        self._appending_rows = False
        self._build_ui()
        self._wire()
        self.refresh_books(select_current=True)
        self.refresh_table()

    # -- UI ---------------------------------------------------------------
    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 14)
        layout.setSpacing(10)

        title = QLabel("我的单词库")
        title.setStyleSheet("font-size: 15pt; font-weight: 700; color: #111827;")
        layout.addWidget(title)
        layout.addWidget(muted("每个单词库是 data/wordbooks 下的一个 JSON 文件；可导出为单个 JSON（或 CSV）保存、备份或分享。"))

        top_row = QHBoxLayout()
        top_row.setSpacing(8)
        top_row.addWidget(QLabel("当前词库"))
        self.book_combo = QComboBox()
        self.book_combo.setMinimumWidth(190)
        top_row.addWidget(self.book_combo)
        self.recite_btn = QPushButton("记词")
        self.recite_btn.setStyleSheet(PRIMARY_BUTTON)
        self.recite_btn.setToolTip("只记当前词库中未掌握的单词，记对后自动标记已掌握")
        top_row.addWidget(self.recite_btn)
        self.new_btn = QPushButton("新建")
        self.import_btn = QPushButton("导入")
        self.export_btn = QPushButton("导出")
        self.wordlist_btn = QPushButton("词表")
        self.wordlist_btn.setToolTip("把整个词库转成标准词形，可导出 Word / Excel / TXT")
        self.split_btn = QPushButton("拆分未掌握")
        self.split_btn.setToolTip("把当前词库的未掌握单词移动到新词库，原词库只保留已掌握单词")
        self.rename_btn = QPushButton("重命名")
        self.delete_btn = QPushButton("删除")
        for button in (self.new_btn, self.import_btn, self.export_btn, self.wordlist_btn, self.split_btn, self.rename_btn):
            button.setStyleSheet(SECONDARY_BUTTON)
            top_row.addWidget(button)
        self.delete_btn.setStyleSheet(DANGER_BUTTON)
        top_row.addWidget(self.delete_btn)
        top_row.addStretch(1)
        layout.addLayout(top_row)

        self.stats_label = status_label("")

        filter_row = QHBoxLayout()
        filter_row.setSpacing(8)
        self.filter_edit = QLineEdit()
        self.filter_edit.setPlaceholderText("在本词库中搜索单词或释义")
        self.filter_edit.setClearButtonEnabled(True)
        self.filter_edit.setMinimumHeight(30)
        filter_row.addWidget(self.filter_edit, 1)
        self.state_combo = QComboBox()
        self.state_combo.addItem("全部", "all")
        self.state_combo.addItem("未掌握", "learning")
        self.state_combo.addItem("已掌握", "mastered")
        filter_row.addWidget(self.state_combo)
        self.sort_combo = QComboBox()
        self.sort_combo.addItem("最近加入", "added_desc")
        self.sort_combo.addItem("最早加入", "added_asc")
        self.sort_combo.addItem("字母顺序", "alpha")
        filter_row.addWidget(self.sort_combo)
        filter_row.addSpacing(10)
        filter_row.addWidget(self.stats_label)
        layout.addLayout(filter_row)

        self.table = QTableWidget(0, 7)
        self.table.setHorizontalHeaderLabels(["单词", "音标", "释义", "标签", "来源", "加入时间", "掌握"])
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        header = self.table.horizontalHeader()
        header.setStretchLastSection(False)
        for index, mode in enumerate(
            [
                QHeaderView.ResizeMode.ResizeToContents,
                QHeaderView.ResizeMode.ResizeToContents,
                QHeaderView.ResizeMode.Stretch,
                QHeaderView.ResizeMode.ResizeToContents,
                QHeaderView.ResizeMode.ResizeToContents,
                QHeaderView.ResizeMode.ResizeToContents,
                QHeaderView.ResizeMode.ResizeToContents,
            ]
        ):
            header.setSectionResizeMode(index, mode)
        self.table.verticalHeader().setDefaultSectionSize(30)
        layout.addWidget(self.table, 1)

        actions = QHBoxLayout()
        self.delete_entry_btn = QPushButton("删除选中")
        self.delete_entry_btn.setStyleSheet(DANGER_BUTTON)
        self.master_btn = QPushButton("标记已掌握")
        self.master_btn.setStyleSheet(SECONDARY_BUTTON)
        self.unmaster_btn = QPushButton("取消掌握")
        self.unmaster_btn.setStyleSheet(SECONDARY_BUTTON)
        self.note_btn = QPushButton("编辑备注 / 详情")
        self.note_btn.setStyleSheet(PRIMARY_BUTTON)
        self.status = status_label("")
        actions.addWidget(self.delete_entry_btn)
        actions.addWidget(self.master_btn)
        actions.addWidget(self.unmaster_btn)
        actions.addWidget(self.note_btn)
        actions.addSpacing(12)
        actions.addWidget(self.status, 1)
        layout.addLayout(actions)

    def _wire(self) -> None:
        self.book_combo.currentIndexChanged.connect(self._book_selected)
        self.recite_btn.clicked.connect(self.open_recite)
        self.new_btn.clicked.connect(self.create_book)
        self.import_btn.clicked.connect(self.import_book)
        self.export_btn.clicked.connect(self.export_book)
        self.wordlist_btn.clicked.connect(self.open_word_list)
        self.split_btn.clicked.connect(self.split_unmastered_book)
        self.rename_btn.clicked.connect(self.rename_book)
        self.delete_btn.clicked.connect(self.delete_book)
        self.filter_edit.textChanged.connect(lambda _: self.refresh_table())
        self.state_combo.currentIndexChanged.connect(lambda _: self.refresh_table())
        self.sort_combo.currentIndexChanged.connect(lambda _: self.refresh_table())
        self.table.verticalScrollBar().valueChanged.connect(self._maybe_load_more_rows)
        self.table.cellDoubleClicked.connect(self._open_detail)
        self.delete_entry_btn.clicked.connect(self.delete_selected)
        self.master_btn.clicked.connect(lambda: self.set_mastered(True))
        self.unmaster_btn.clicked.connect(lambda: self.set_mastered(False))
        self.note_btn.clicked.connect(self.open_selected_detail)
        self.context.books_changed.connect(lambda: self.refresh_books(select_current=True))
        self.context.book_updated.connect(self.refresh_table)
        self.context.current_changed.connect(lambda _: self.refresh_books(select_current=True))

    # -- books -------------------------------------------------------------
    def refresh_books(self, *, select_current: bool = True) -> None:
        names = self.context.store.names()
        current = self.context.current_name()
        self.book_combo.blockSignals(True)
        self.book_combo.clear()
        for name in names:
            self.book_combo.addItem(name, name)
        index = self.book_combo.findData(current)
        if index >= 0:
            self.book_combo.setCurrentIndex(index)
        self.book_combo.blockSignals(False)
        self._update_stats()
        if select_current:
            self.refresh_table()

    def _book_selected(self, index: int) -> None:
        name = self.book_combo.itemData(index)
        if not name or name == self.context.current_name():
            return
        try:
            self.context.set_current(str(name))
        except Exception as exc:  # noqa: BLE001
            show_error(self, "切换失败", str(exc))
            return
        self.refresh_table()
        self.status.setText(f"已切换到「{name}」")

    def _update_stats(self) -> None:
        book = self.context.current_book()
        if book is None:
            self.stats_label.setText("")
            return
        stats = book.stats()
        self.stats_label.setText(
            f"共 {stats['total']} 词 · 已掌握 {stats['mastered']} · 待学习 {stats['learning']}"
        )
        self.stats_label.setToolTip(str(book.path))

    def refresh_table(self) -> None:
        book = self.context.current_book()
        self.table.setRowCount(0)
        self._table_entries = []
        self._table_shown = 0
        if book is None:
            self.status.setText("")
            return
        entries = book.filter(
            self.filter_edit.text(), str(self.state_combo.currentData() or "all")
        )
        order = str(self.sort_combo.currentData() or "added_desc")
        if order == "alpha":
            entries.sort(key=lambda entry: entry.word.lower())
        elif order == "added_asc":
            entries.sort(key=lambda entry: entry.added_at)
        else:
            entries.sort(key=lambda entry: entry.added_at, reverse=True)
        self._table_entries = entries
        self._update_stats()
        if not entries:
            self.status.setText(
                "这个词库还是空的：到「查词」「AI 翻译」或「手写建库」里添加单词吧"
                if not book.entries else "没有符合条件的单词"
            )
            return
        self._append_table_rows(TABLE_PAGE_SIZE)

    def _append_table_rows(self, count: int) -> None:
        if self._appending_rows or self._table_shown >= len(self._table_entries):
            return
        start = self._table_shown
        rows = self._table_entries[start:start + count]
        if not rows:
            return
        self._appending_rows = True
        self.table.setUpdatesEnabled(False)
        try:
            self.table.setRowCount(start + len(rows))
            for offset, entry in enumerate(rows):
                row = start + offset
                word_item = QTableWidgetItem(entry.word)
                word_item.setData(Qt.ItemDataRole.UserRole, entry.word)
                self.table.setItem(row, 0, word_item)
                self.table.setItem(row, 1, QTableWidgetItem(entry.phonetic))
                translation = entry.translation.replace("\n", " ")
                summary = translation if len(translation) <= 100 else translation[:99] + "…"
                if not summary:
                    summary = "（无释义）"
                translation_item = QTableWidgetItem(summary)
                translation_item.setToolTip(entry.translation)
                self.table.setItem(row, 2, translation_item)
                self.table.setItem(row, 3, QTableWidgetItem(format_tags(entry.tag)))
                self.table.setItem(row, 4, QTableWidgetItem(entry.source))
                self.table.setItem(row, 5, QTableWidgetItem(entry.added_at))
                mastered_item = QTableWidgetItem("✓" if entry.mastered else "")
                mastered_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                self.table.setItem(row, 6, mastered_item)
            self._table_shown = start + len(rows)
        finally:
            self.table.setUpdatesEnabled(True)
            self._appending_rows = False
        total = len(self._table_entries)
        if self._table_shown < total:
            self.status.setText(
                f"显示 {self._table_shown} / {total} 词（继续向下滚动加载）"
            )
        else:
            self.status.setText(f"显示 {total} / {total} 词")

    def _maybe_load_more_rows(self, value: int) -> None:
        if self._appending_rows or self._table_shown >= len(self._table_entries):
            return
        bar = self.table.verticalScrollBar()
        if bar.maximum() - value <= 2:
            self._append_table_rows(TABLE_PAGE_SIZE)

    def _selected_words(self) -> list[str]:
        words: list[str] = []
        for item in self.table.selectedItems():
            if item.column() == 0:
                words.append(str(item.data(Qt.ItemDataRole.UserRole)))
        return words

    def _selected_entry(self) -> WordEntry | None:
        words = self._selected_words()
        book = self.context.current_book()
        if not words or book is None:
            return None
        target = words[0].lower()
        for entry in book.entries:
            if entry.key == target:
                return entry
        return None

    # -- actions -----------------------------------------------------------
    def create_book(self) -> None:
        name, ok = QInputDialog.getText(self, "新建单词库", "给新词库起个名字：")
        if not ok or not name.strip():
            return
        try:
            book = self.context.store.create(name.strip())
            self.context.set_current(book.name)
        except Exception as exc:  # noqa: BLE001
            show_error(self, "新建失败", str(exc))
            return
        self.context.books_changed.emit()
        self.refresh_books()
        self.status.setText(f"已新建「{book.name}」并设为当前词库")

    def import_book(self) -> None:
        file, _ = QFileDialog.getOpenFileName(
            self, "导入单词库", str(self.context.config.wordbook_dir), "EngHelper 单词库 (*.json);;所有文件 (*)"
        )
        if not file:
            return
        try:
            book = self.context.store.import_file(file)
            self.context.set_current(book.name)
        except Exception as exc:  # noqa: BLE001
            show_error(self, "导入失败", str(exc))
            return
        self.context.books_changed.emit()
        self.refresh_books()
        self.status.setText(f"已导入 {len(book)} 个单词到「{book.name}」")

    def export_book(self) -> None:
        book = self.context.current_book()
        if book is None:
            return
        default = f"{book.name}.json"
        file, selected_filter = QFileDialog.getSaveFileName(
            self,
            "导出单词库",
            f"{self.context.config.wordbook_dir}/{default}",
            "EngHelper 单词库 (*.json);;CSV 表格 (*.csv)",
        )
        if not file:
            return
        try:
            if "csv" in (selected_filter or "").lower() or file.lower().endswith(".csv"):
                target = self.context.store.export_csv(book.name, file)
            else:
                target = self.context.store.export(book.name, file)
        except Exception as exc:  # noqa: BLE001
            show_error(self, "导出失败", str(exc))
            return
        show_info(self, "导出完成", f"已导出 {len(book)} 个单词到：\n{target}")

    def open_word_list(self) -> None:
        book = self.context.current_book()
        if book is None or not book.entries:
            self.status.setText("当前词库还是空的，先添加一些单词")
            return
        dialog = WordListDialog(
            self.context,
            kind="book",
            title=book.name,
            book=book,
            parent=self,
        )
        dialog.exec()

    def split_unmastered_book(self) -> None:
        book = self.context.current_book()
        if book is None:
            return
        unmastered = [entry for entry in book.entries if not entry.mastered]
        if not unmastered:
            self.status.setText("当前词库没有未掌握单词")
            return
        keep = len(book.entries) - len(unmastered)
        target_name = self.context.store.unique_name(f"{book.name} · 未掌握")
        confirm = QMessageBox.question(
            self,
            "拆分未掌握单词",
            f"将把 {len(unmastered)} 个未掌握单词移动到新词库「{target_name}」，"
            f"原词库「{book.name}」只保留 {keep} 个已掌握单词。",
        )
        if confirm != QMessageBox.StandardButton.Yes:
            return
        try:
            target = self.context.store.split_unmastered(book.name, target_name)
        except Exception as exc:  # noqa: BLE001
            show_error(self, "拆分失败", str(exc))
            return
        self.context.set_current(target.name)
        self.context.books_changed.emit()
        self.refresh_books()
        self.status.setText(f"已拆分 {len(unmastered)} 个未掌握单词到「{target.name}」")

    def open_recite(self) -> None:
        window = self.window()
        starter = getattr(window, "start_recite", None)
        if starter is None:
            self.status.setText("记词功能需要在主窗口中使用")
            return
        starter()

    def rename_book(self) -> None:
        book = self.context.current_book()
        if book is None:
            return
        name, ok = QInputDialog.getText(self, "重命名单词库", "新的名称：", text=book.name)
        if not ok or not name.strip() or name.strip() == book.name:
            return
        old = book.name
        try:
            renamed = self.context.store.rename(old, name.strip())
            if self.context.current_name() == old:
                self.context.set_current(renamed.name)
        except Exception as exc:  # noqa: BLE001
            show_error(self, "重命名失败", str(exc))
            return
        self.context.books_changed.emit()
        self.refresh_books()
        self.status.setText(f"已重命名为「{renamed.name}」")

    def delete_book(self) -> None:
        book = self.context.current_book()
        if book is None:
            return
        confirm = QMessageBox.question(
            self,
            "删除单词库",
            f"确定要删除「{book.name}」（{len(book)} 个单词）吗？\n此操作不可撤销。",
        )
        if confirm != QMessageBox.StandardButton.Yes:
            return
        try:
            self.context.store.delete(book.name)
        except Exception as exc:  # noqa: BLE001
            show_error(self, "删除失败", str(exc))
            return
        self.context.config.set("current_wordbook", "")
        self.context.config.save()
        self.context.refresh_books()
        self.refresh_books()
        self.status.setText(f"已删除「{book.name}」")

    def delete_selected(self) -> None:
        words = self._selected_words()
        book = self.context.current_book()
        if not words or book is None:
            self.status.setText("请先在表格中选中要删除的单词")
            return
        confirm = QMessageBox.question(
            self, "删除单词", f"确定要删除选中的 {len(words)} 个单词吗？"
        )
        if confirm != QMessageBox.StandardButton.Yes:
            return
        for word in words:
            book.remove(word)
        book.save()
        self.context.book_updated.emit()
        self.refresh_table()
        self.status.setText(f"已删除 {len(words)} 个单词")

    def set_mastered(self, mastered: bool) -> None:
        words = self._selected_words()
        book = self.context.current_book()
        if not words or book is None:
            self.status.setText("请先选中单词")
            return
        for word in words:
            book.set_mastered(word, mastered)
        book.save()
        self.context.book_updated.emit()
        self.refresh_table()
        self.status.setText(("已标记 " if mastered else "已取消掌握 ") + f"{len(words)} 个单词")

    def open_selected_detail(self) -> None:
        entry = self._selected_entry()
        if entry is None:
            self.status.setText("请先选中一个单词")
            return
        self._show_detail(entry)

    def _open_detail(self, row: int, _column: int) -> None:
        item = self.table.item(row, 0)
        if item is None:
            return
        book = self.context.current_book()
        if book is None:
            return
        target = str(item.data(Qt.ItemDataRole.UserRole)).lower()
        for entry in book.entries:
            if entry.key == target:
                self._show_detail(entry)
                return

    def _show_detail(self, entry: WordEntry) -> None:
        book = self.context.current_book()
        if book is None:
            return
        dialog = WordDetailDialog(self, book.name, entry)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        if dialog.deleted:
            book.remove(entry.word)
            message = f"已删除「{entry.word}」"
        else:
            entry.note = dialog.note_edit.toPlainText().strip()
            entry.mastered = dialog.mastered_check.isChecked()
            entry.touch()
            message = f"已保存「{entry.word}」"
        book.save()
        self.context.book_updated.emit()
        self.refresh_table()
        self.status.setText(message)
