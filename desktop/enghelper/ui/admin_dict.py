"""Administrator-only cloud wordbook tools.

These dialogs speak the same cloud-dictionary API as the mobile app and the
command line tool, but only appear for accounts whose ``is_admin`` flag is set.
"""

from __future__ import annotations

import re
from typing import Any

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QGuiApplication
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDialog,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..cloud import cloud_client
from ..dictdb import clean_query
from .widgets import format_tags, muted, run_task, status_label

PRIMARY = (
    "QPushButton { background: #2563eb; color: white; border: none; border-radius: 6px;"
    " padding: 7px 18px; font-weight: 600; }"
    "QPushButton:hover { background: #1d4ed8; }"
    "QPushButton:disabled { background: #93c5fd; }"
)
SECONDARY = (
    "QPushButton { background: #ffffff; color: #374151; border: 1px solid #d1d5db;"
    " border-radius: 6px; padding: 6px 14px; }"
    "QPushButton:hover { background: #f9fafb; border-color: #9ca3af; }"
)
DANGER = (
    "QPushButton { background: #ffffff; color: #b91c1c; border: 1px solid #fecaca;"
    " border-radius: 6px; padding: 6px 14px; }"
    "QPushButton:hover { background: #fef2f2; }"
)


class EntryFields(QWidget):
    """Editable form covering every field stored in the cloud dictionary."""

    def __init__(self, parent: QWidget | None = None, *, word_editable: bool = True) -> None:
        super().__init__(parent)
        grid = QGridLayout(self)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(8)

        self.word_edit = QLineEdit()
        self.word_edit.setPlaceholderText("例如 zymurgy")
        self.word_edit.setReadOnly(not word_editable)
        self.phonetic_edit = QLineEdit()
        self.phonetic_edit.setPlaceholderText("例如 'zaimә:dʒi")
        self.pos_edit = QLineEdit()
        self.pos_edit.setPlaceholderText("例如 n. / vt.")
        self.tag_edit = QLineEdit()
        self.tag_edit.setPlaceholderText("空格分隔：zk gk cet4 cet6 ky toefl ielts gre")

        self.translation_edit = QPlainTextEdit()
        self.translation_edit.setPlaceholderText("中文释义，可多行")
        self.translation_edit.setFixedHeight(82)
        self.definition_edit = QPlainTextEdit()
        self.definition_edit.setPlaceholderText("English definition (optional)")
        self.definition_edit.setFixedHeight(82)
        self.exchange_edit = QLineEdit()
        self.exchange_edit.setPlaceholderText("词形变化，例如 p:abandoned/d:abandoned/i:abandoning/3:abandons")

        self.collins_spin = self._score_spin(5)
        self.oxford_spin = self._score_spin(5)
        self.bnc_spin = self._large_spin()
        self.frq_spin = self._large_spin()

        grid.addWidget(QLabel("单词 *"), 0, 0)
        grid.addWidget(self.word_edit, 0, 1)
        grid.addWidget(QLabel("音标"), 0, 2)
        grid.addWidget(self.phonetic_edit, 0, 3)
        grid.addWidget(QLabel("词性"), 1, 0)
        grid.addWidget(self.pos_edit, 1, 1)
        grid.addWidget(QLabel("标签"), 1, 2)
        grid.addWidget(self.tag_edit, 1, 3)
        grid.addWidget(QLabel("中文释义"), 2, 0, Qt.AlignmentFlag.AlignTop)
        grid.addWidget(self.translation_edit, 2, 1, 1, 3)
        grid.addWidget(QLabel("英文释义"), 3, 0, Qt.AlignmentFlag.AlignTop)
        grid.addWidget(self.definition_edit, 3, 1, 1, 3)
        grid.addWidget(QLabel("词形变化"), 4, 0)
        grid.addWidget(self.exchange_edit, 4, 1, 1, 3)

        scores = QHBoxLayout()
        scores.setSpacing(8)
        scores.addWidget(QLabel("柯林斯"))
        scores.addWidget(self.collins_spin)
        scores.addWidget(QLabel("牛津"))
        scores.addWidget(self.oxford_spin)
        scores.addWidget(QLabel("BNC"))
        scores.addWidget(self.bnc_spin)
        scores.addWidget(QLabel("词频排名"))
        scores.addWidget(self.frq_spin)
        scores.addStretch(1)
        grid.addLayout(scores, 5, 0, 1, 4)
        grid.setColumnStretch(1, 1)
        grid.setColumnStretch(3, 1)

    @staticmethod
    def _score_spin(maximum: int) -> QSpinBox:
        spin = QSpinBox()
        spin.setRange(0, maximum)
        spin.setFixedWidth(70)
        return spin

    @staticmethod
    def _large_spin() -> QSpinBox:
        spin = QSpinBox()
        spin.setRange(0, 999_999_999)
        spin.setFixedWidth(120)
        return spin

    def value(self) -> dict[str, Any]:
        return {
            "word": self.word_edit.text().strip(),
            "phonetic": self.phonetic_edit.text().strip(),
            "translation": self.translation_edit.toPlainText().strip(),
            "definition": self.definition_edit.toPlainText().strip(),
            "pos": self.pos_edit.text().strip(),
            "tag": self.tag_edit.text().strip(),
            "exchange": self.exchange_edit.text().strip(),
            "collins": self.collins_spin.value(),
            "oxford": self.oxford_spin.value(),
            "bnc": self.bnc_spin.value(),
            "frq": self.frq_spin.value(),
        }

    def set_value(self, data: dict[str, Any]) -> None:
        self.word_edit.setText(str(data.get("word") or ""))
        self.phonetic_edit.setText(str(data.get("phonetic") or ""))
        self.translation_edit.setPlainText(str(data.get("translation") or ""))
        self.definition_edit.setPlainText(str(data.get("definition") or ""))
        self.pos_edit.setText(str(data.get("pos") or ""))
        self.tag_edit.setText(str(data.get("tag") or ""))
        self.exchange_edit.setText(str(data.get("exchange") or ""))
        self.collins_spin.setValue(int(data.get("collins") or 0))
        self.oxford_spin.setValue(int(data.get("oxford") or 0))
        self.bnc_spin.setValue(int(data.get("bnc") or 0))
        self.frq_spin.setValue(int(data.get("frq") or 0))

    def clear(self) -> None:
        self.set_value({})

    def focus_word(self) -> None:
        self.word_edit.setFocus()
        self.word_edit.selectAll()


class AdminDictAddDialog(QDialog):
    """Stage new entries in a list, then write them to the cloud overlay."""

    def __init__(self, context, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.context = context
        self.pending: list[dict[str, Any]] = []
        self._selected = -1
        self.setWindowTitle("词库扩容 · 新增词条")
        self.resize(880, 820)
        self._build()

    def _build(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 12)
        layout.setSpacing(9)
        title = QLabel("词库扩容")
        title.setStyleSheet("font-size: 15pt; font-weight: 700; color: #111827;")
        layout.addWidget(title)
        layout.addWidget(
            muted("新增的词条写入云端词典覆盖层，手机端会自动增量拉取；桌面查词仍使用本地 ECDICT。")
        )

        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["单词", "音标", "标签", "中文释义"])
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.table.verticalHeader().setDefaultSectionSize(30)
        self.table.setMinimumHeight(150)
        self.table.itemSelectionChanged.connect(self._row_selected)
        layout.addWidget(self.table, 2)

        self.form = EntryFields(word_editable=True)
        layout.addWidget(self.form, 3)
        layout.addWidget(
            muted("提示：词性可填 n. / vt. 等；标签用空格分隔；词形变化格式 p:过去式/d:过去分词/i:现在分词/3:三单/s:复数。")
        )

        actions = QHBoxLayout()
        actions.setSpacing(8)
        self.add_btn = QPushButton("加入列表")
        self.add_btn.setStyleSheet(PRIMARY)
        self.add_btn.clicked.connect(self._stage_form)
        self.update_btn = QPushButton("更新选中")
        self.update_btn.setStyleSheet(SECONDARY)
        self.update_btn.clicked.connect(self._update_selected)
        self.remove_btn = QPushButton("删除选中")
        self.remove_btn.setStyleSheet(DANGER)
        self.remove_btn.clicked.connect(self._remove_selected)
        self.clear_btn = QPushButton("清空表单")
        self.clear_btn.setStyleSheet(SECONDARY)
        self.clear_btn.clicked.connect(self.form.clear)
        actions.addWidget(self.add_btn)
        actions.addWidget(self.update_btn)
        actions.addWidget(self.remove_btn)
        actions.addWidget(self.clear_btn)
        actions.addStretch(1)
        layout.addLayout(actions)

        footer = QHBoxLayout()
        self.status = status_label("")
        self.status.setWordWrap(True)
        self.save_btn = QPushButton("保存到云端")
        self.save_btn.setStyleSheet(PRIMARY)
        self.save_btn.clicked.connect(self._save)
        self.close_btn = QPushButton("关闭")
        self.close_btn.setStyleSheet(SECONDARY)
        self.close_btn.clicked.connect(self.reject)
        footer.addWidget(self.status, 1)
        footer.addWidget(self.save_btn)
        footer.addWidget(self.close_btn)
        layout.addLayout(footer)

    # -- staging -----------------------------------------------------------
    def _entry_from_form(self) -> dict[str, Any] | None:
        entry = self.form.value()
        if not entry["word"]:
            self._say("请先填写单词", ok=False)
            self.form.focus_word()
            return None
        return entry

    def _find(self, word: str) -> int:
        key = word.strip().lower()
        for index, entry in enumerate(self.pending):
            if entry["word"].strip().lower() == key:
                return index
        return -1

    def _stage_form(self) -> None:
        entry = self._entry_from_form()
        if entry is None:
            return
        index = self._find(entry["word"])
        if index >= 0:
            self.pending[index] = entry
            self._say(f"已更新列表中的「{entry['word']}」", ok=True)
        else:
            self.pending.append(entry)
            self._say(f"已加入列表：{entry['word']}", ok=True)
        self._refresh_table()
        if index >= 0:
            self.table.selectRow(index)
        self.form.clear()
        self.form.focus_word()

    def _update_selected(self) -> None:
        if self._selected < 0 or self._selected >= len(self.pending):
            self._say("请先在列表中选择一行", ok=False)
            return
        entry = self._entry_from_form()
        if entry is None:
            return
        old_key = self.pending[self._selected]["word"].strip().lower()
        duplicate = self._find(entry["word"])
        if duplicate >= 0 and duplicate != self._selected:
            self._say(f"列表里已经有「{entry['word']}」", ok=False)
            return
        self.pending[self._selected] = entry
        self._refresh_table()
        self.table.selectRow(self._selected)
        self._say(f"已更新「{entry['word']}」" if old_key else "已更新", ok=True)

    def _remove_selected(self) -> None:
        if self._selected < 0 or self._selected >= len(self.pending):
            self._say("请先在列表中选择一行", ok=False)
            return
        entry = self.pending.pop(self._selected)
        self._selected = -1
        self.form.clear()
        self._refresh_table()
        self._say(f"已从列表移除「{entry['word']}」", ok=True)

    def _row_selected(self) -> None:
        rows = self.table.selectionModel().selectedRows()
        if not rows:
            self._selected = -1
            return
        self._selected = rows[0].row()
        if 0 <= self._selected < len(self.pending):
            self.form.set_value(self.pending[self._selected])

    def _refresh_table(self) -> None:
        self.table.setRowCount(len(self.pending))
        for row, entry in enumerate(self.pending):
            self.table.setItem(row, 0, QTableWidgetItem(str(entry.get("word") or "")))
            self.table.setItem(row, 1, QTableWidgetItem(str(entry.get("phonetic") or "")))
            self.table.setItem(row, 2, QTableWidgetItem(format_tags(str(entry.get("tag") or ""))))
            summary = str(entry.get("translation") or "").replace("\n", " ")
            if len(summary) > 100:
                summary = summary[:99] + "…"
            item = QTableWidgetItem(summary)
            item.setToolTip(str(entry.get("translation") or ""))
            self.table.setItem(row, 3, item)
        if not self.pending:
            self._selected = -1

    def _say(self, message: str, *, ok: bool) -> None:
        self.status.setText(message)
        self.status.setStyleSheet(
            f"color: {'#047857' if ok else '#b91c1c'}; font-size: 9.5pt;"
        )

    # -- upload ------------------------------------------------------------
    def _save(self) -> None:
        entries = list(self.pending)
        form_entry = self.form.value()
        if form_entry["word"]:
            index = self._find(form_entry["word"])
            if index >= 0:
                entries[index] = form_entry
            else:
                entries.append(form_entry)
        if not entries:
            self._say("列表和表单都是空的，先添加一个词条", ok=False)
            return
        token = self.context.sync.state.token
        if not token:
            self._say("登录状态已失效，请重新登录", ok=False)
            return
        self.save_btn.setEnabled(False)
        self._say(f"正在上传 {len(entries)} 条词条…", ok=True)

        def job():
            return cloud_client(token).dict_save(entries, replace=True)

        def ok(result: object) -> None:
            self.save_btn.setEnabled(True)
            data = result if isinstance(result, dict) else {}
            count = int(data.get("count") or len(entries))
            version = int(data.get("version") or 0)
            self.pending.clear()
            self._refresh_table()
            self.form.clear()
            self._say(f"已写入云端词典：{count} 条 · 版本 {version}", ok=True)

        def fail(message: str) -> None:
            self.save_btn.setEnabled(True)
            self._say(f"保存失败：{message}", ok=False)

        run_task(self, job, ok, fail)


class AdminDictModifyDialog(QDialog):
    """Search the shared dictionary index, then edit the selected cloud entry."""

    def __init__(self, context, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.context = context
        self.results: list[dict[str, Any]] = []
        self._search_seq = 0
        self._load_seq = 0
        self._busy = False
        self.setWindowTitle("词库修改 · 编辑词条")
        self.resize(920, 820)
        self._build()

    def _build(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 12)
        layout.setSpacing(9)
        title = QLabel("词库修改")
        title.setStyleSheet("font-size: 15pt; font-weight: 700; color: #111827;")
        layout.addWidget(title)
        layout.addWidget(
            muted("先用与「单词查询」相同的匹配规则锁定词条，再编辑它的全部属性；保存会覆盖云端覆盖层中的同名词条。")
        )

        search_row = QHBoxLayout()
        search_row.setSpacing(8)
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("输入英文单词或中文释义，例如 abandon / 放弃")
        self.search_edit.setClearButtonEnabled(True)
        self.mode_combo = QComboBox()
        self.mode_combo.addItem("前缀匹配", "prefix")
        self.mode_combo.addItem("精确匹配", "exact")
        self.mode_combo.addItem("包含匹配", "contains")
        self.search_btn = QPushButton("搜索")
        self.search_btn.setStyleSheet(PRIMARY)
        self.search_btn.clicked.connect(self.search)
        self.search_edit.returnPressed.connect(self.search)
        search_row.addWidget(self.search_edit, 1)
        search_row.addWidget(self.mode_combo)
        search_row.addWidget(self.search_btn)
        layout.addLayout(search_row)

        splitter = QSplitter(Qt.Orientation.Vertical)
        self.result_list = QListWidget()
        self.result_list.setMinimumHeight(150)
        self.result_list.currentRowChanged.connect(self._load_current)
        splitter.addWidget(self.result_list)

        editor = QWidget()
        editor_layout = QVBoxLayout(editor)
        editor_layout.setContentsMargins(0, 0, 0, 0)
        editor_layout.setSpacing(8)
        self.form = EntryFields(word_editable=False)
        self.form.setEnabled(False)
        editor_layout.addWidget(self.form)
        self.status = status_label("")
        self.status.setWordWrap(True)
        editor_layout.addWidget(self.status)
        splitter.addWidget(editor)
        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 3)
        layout.addWidget(splitter, 1)

        footer = QHBoxLayout()
        self.source_label = muted("")
        self.save_btn = QPushButton("保存修改")
        self.save_btn.setStyleSheet(PRIMARY)
        self.save_btn.setEnabled(False)
        self.save_btn.clicked.connect(self._save)
        self.close_btn = QPushButton("关闭")
        self.close_btn.setStyleSheet(SECONDARY)
        self.close_btn.clicked.connect(self.reject)
        footer.addWidget(self.source_label, 1)
        footer.addWidget(self.save_btn)
        footer.addWidget(self.close_btn)
        layout.addLayout(footer)

    # -- search ------------------------------------------------------------
    def search(self) -> None:
        query = clean_query(self.search_edit.text())
        if not query:
            self.result_list.clear()
            self.status.setText("请输入要修改的单词或中文释义")
            return
        if self._busy:
            return
        mode = str(self.mode_combo.currentData() or "prefix")
        token = self.context.sync.state.token
        if not token:
            self.status.setText("登录状态已失效，请重新登录")
            return
        self._busy = True
        self._search_seq += 1
        seq = self._search_seq
        self.search_btn.setEnabled(False)
        self.status.setText("正在搜索本地与云端词典…")
        QGuiApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)

        def job() -> dict[str, Any]:
            local: list[dict[str, Any]] = []
            local_error = ""
            try:
                for entry in self.context.dictdb().search(query, mode=mode, limit=80):
                    local.append(
                        {
                            "word": entry.word,
                            "phonetic": entry.phonetic,
                            "translation": entry.translation,
                            "definition": entry.definition,
                            "pos": entry.pos,
                            "tag": entry.tag,
                            "exchange": entry.exchange,
                            "collins": entry.collins,
                            "oxford": entry.oxford,
                            "bnc": entry.bnc,
                            "frq": entry.frq,
                            "source": "本地",
                        }
                    )
            except Exception as exc:  # noqa: BLE001
                local_error = str(exc)
            cloud: list[dict[str, Any]] = []
            cloud_error = ""
            try:
                cloud_mode = "auto" if re.search(r"[\u4e00-\u9fff]", query) else mode
                data = cloud_client(token).dict_search(query, cloud_mode, 80)
                cloud = list(data.get("results") or [])
                for item in cloud:
                    item["source"] = "云端"
            except Exception as exc:  # noqa: BLE001
                cloud_error = str(exc)
            return {
                "local": local,
                "cloud": cloud,
                "local_error": local_error,
                "cloud_error": cloud_error,
            }

        def ok(result: object) -> None:
            QGuiApplication.restoreOverrideCursor()
            if seq != self._search_seq:
                return
            self._busy = False
            self.search_btn.setEnabled(True)
            data = result if isinstance(result, dict) else {}
            merged: list[dict[str, Any]] = []
            seen: set[str] = set()
            for item in list(data.get("local") or []) + list(data.get("cloud") or []):
                key = str(item.get("word") or "").strip().lower()
                if not key or key in seen:
                    continue
                seen.add(key)
                merged.append(item)
            self.results = merged
            self.result_list.clear()
            for item in merged:
                word = str(item.get("word") or "")
                phonetic = f"  [{item['phonetic']}]" if item.get("phonetic") else ""
                source = str(item.get("source") or "")
                translation = str(item.get("translation") or "").replace("\n", " ")
                if len(translation) > 70:
                    translation = translation[:69] + "…"
                text = f"{word}{phonetic}  ·  {source}" + (f"　{translation}" if translation else "")
                row = QListWidgetItem(text)
                row.setData(Qt.ItemDataRole.UserRole, item)
                row.setToolTip(translation)
                self.result_list.addItem(row)
            errors = [
                error
                for error in (data.get("local_error"), data.get("cloud_error"))
                if error
            ]
            if merged:
                self.status.setText(
                    f"找到 {len(merged)} 条结果" + (f"（{'；'.join(errors)}）" if errors else "")
                )
                self.result_list.setCurrentRow(0)
            else:
                self.status.setText(
                    "没有找到词条" + (f"：{'；'.join(errors)}" if errors else "")
                )
                self.form.setEnabled(False)
                self.save_btn.setEnabled(False)

        def fail(message: str) -> None:
            QGuiApplication.restoreOverrideCursor()
            self._busy = False
            self.search_btn.setEnabled(True)
            self.status.setText(f"搜索失败：{message}")

        run_task(self, job, ok, fail)

    # -- loading -----------------------------------------------------------
    def _load_current(self, row: int) -> None:
        item = self.result_list.item(row)
        if item is None:
            self.form.setEnabled(False)
            self.save_btn.setEnabled(False)
            self.source_label.setText("")
            return
        data = item.data(Qt.ItemDataRole.UserRole) or {}
        word = str(data.get("word") or "")
        self._load_seq += 1
        seq = self._load_seq
        self.form.setEnabled(False)
        self.save_btn.setEnabled(False)
        self.source_label.setText("")
        self.status.setText(f"正在读取「{word}」的云端完整词条…")
        token = self.context.sync.state.token
        if not token:
            self.status.setText("登录状态已失效，请重新登录")
            return

        def job() -> dict[str, Any]:
            return cloud_client(token).dict_admin_entry(word)

        def ok(result: object) -> None:
            if seq != self._load_seq:
                return
            payload = result if isinstance(result, dict) else {}
            entry = payload.get("entry")
            if not payload.get("found") or not isinstance(entry, dict):
                self.form.clear()
                self.form.word_edit.setText(word)
                self.form.setEnabled(False)
                self.save_btn.setEnabled(False)
                self.status.setText(f"云端词典没有收录「{word}」，可以先到「扩容」里新增")
                return
            self.form.set_value(entry)
            self.form.setEnabled(True)
            self.save_btn.setEnabled(True)
            source = "云端覆盖层" if payload.get("source") == "overlay" else "ECDICT 基础库"
            version = int(payload.get("version") or 0)
            self.source_label.setText(f"来源：{source} · 云端版本 {version}")
            self.status.setText(f"已载入「{word}」，可编辑后保存")
            self.form.word_edit.setReadOnly(True)

        def fail(message: str) -> None:
            if seq != self._load_seq:
                return
            self.form.setEnabled(False)
            self.save_btn.setEnabled(False)
            self.status.setText(f"读取失败：{message}")

        run_task(self, job, ok, fail)

    # -- save --------------------------------------------------------------
    def _save(self) -> None:
        if not self.form.isEnabled():
            return
        entry = self.form.value()
        if not entry["word"]:
            self.status.setText("缺少单词")
            return
        token = self.context.sync.state.token
        if not token:
            self.status.setText("登录状态已失效，请重新登录")
            return
        self.save_btn.setEnabled(False)
        self.status.setText(f"正在保存「{entry['word']}」…")

        def job() -> dict[str, Any]:
            return cloud_client(token).dict_save([entry], replace=True)

        def ok(result: object) -> None:
            data = result if isinstance(result, dict) else {}
            version = int(data.get("version") or 0)
            self.save_btn.setEnabled(True)
            self.source_label.setText(f"来源：云端覆盖层 · 云端版本 {version}")
            self.status.setText(f"已保存「{entry['word']}」· 云端版本 {version}")

        def fail(message: str) -> None:
            self.save_btn.setEnabled(True)
            self.status.setText(f"保存失败：{message}")

        run_task(self, job, ok, fail)
