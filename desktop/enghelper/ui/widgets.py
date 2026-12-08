"""Reusable widgets and helpers for the EngHelper UI."""

from __future__ import annotations

import html
from typing import Callable

from PyQt6.QtCore import Qt, QThread, pyqtSignal
from PyQt6.QtGui import QColor, QFont
from PyQt6.QtWidgets import (
    QHeaderView,
    QLabel,
    QMessageBox,
    QTableWidget,
    QTableWidgetItem,
    QTextBrowser,
    QWidget,
)

ACCENT = "#2563eb"
MUTED = "#6b7280"
BORDER = "#e5e7eb"

STATUS_STYLE = {
    "new": ("新词", "#111827"),
    "known": ("已在词库", "#9ca3af"),
    "missing": ("未收录", "#b45309"),
    "added": ("已加入", "#047857"),
}

TAG_LABELS = {
    "zk": "中考",
    "gk": "高考",
    "cet4": "四级",
    "cet6": "六级",
    "ky": "考研",
    "toefl": "托福",
    "ielts": "雅思",
    "gre": "GRE",
}


def html_escape(text: str) -> str:
    return html.escape(text or "", quote=False)


def format_tags(tag: str) -> str:
    labels = [TAG_LABELS.get(item, item) for item in (tag or "").split()]
    return " · ".join(labels)


def run_task(
    owner: QWidget,
    fn: Callable[[], object],
    on_ok: Callable[[object], None],
    on_error: Callable[[str], None],
) -> "BackgroundTask":
    """Run ``fn`` in a QThread and keep a reference alive on ``owner``."""
    task = BackgroundTask(fn, owner)
    tasks: list[BackgroundTask] = getattr(owner, "_background_tasks", [])
    owner._background_tasks = tasks  # type: ignore[attr-defined]
    tasks.append(task)

    def cleanup() -> None:
        if task in tasks:
            tasks.remove(task)

    task.ok.connect(on_ok)
    task.fail.connect(on_error)
    task.finished.connect(cleanup)
    task.start()
    return task


class BackgroundTask(QThread):
    ok = pyqtSignal(object)
    fail = pyqtSignal(str)

    def __init__(self, fn: Callable[[], object], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._fn = fn

    def run(self) -> None:  # noqa: D102 - Qt entry point
        try:
            result = self._fn()
        except Exception as exc:  # noqa: BLE001 - report every failure to the UI
            self.fail.emit(str(exc) or exc.__class__.__name__)
            return
        self.ok.emit(result)


class HtmlView(QTextBrowser):
    """Read-only rich text view with sane defaults."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setOpenExternalLinks(False)
        self.setOpenLinks(False)
        self.setFrameShape(QTextBrowser.Shape.NoFrame)
        self.setStyleSheet(
            f"QTextBrowser {{ background: #ffffff; border: 1px solid {BORDER}; "
            f"border-radius: 8px; padding: 10px 14px; }}"
        )

    def show_placeholder(self, text: str) -> None:
        self.setHtml(
            f'<div style="color:{MUTED}; font-size:11pt; padding:24px 8px; text-align:center;">'
            f"{html_escape(text)}</div>"
        )


class CandidateTable(QTableWidget):
    """Checkable word candidates produced by OCR or sentence analysis."""

    COLUMNS = ["", "单词", "音标", "释义", "标签", "状态"]

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(0, len(self.COLUMNS), parent)
        self.setHorizontalHeaderLabels(self.COLUMNS)
        self.verticalHeader().setVisible(False)
        self.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.setAlternatingRowColors(True)
        self.setShowGrid(False)
        self.setWordWrap(False)
        header = self.horizontalHeader()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(5, QHeaderView.ResizeMode.ResizeToContents)
        self.setColumnWidth(0, 34)
        self.verticalHeader().setDefaultSectionSize(30)
        self._rows: list[dict] = []

    def set_candidates(self, rows: list[dict]) -> None:
        self._rows = [dict(row) for row in rows]
        self.setRowCount(0)
        self.setRowCount(len(self._rows))
        for index, row in enumerate(self._rows):
            status = row.get("status", "new")
            text, color = STATUS_STYLE.get(status, STATUS_STYLE["new"])
            check_item = QTableWidgetItem()
            # "missing" rows are English-only entries that can still be added
            # to the wordbook (no translation from the dictionary).
            addable = status in ("new", "missing")
            flags = Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
            if addable:
                flags |= Qt.ItemFlag.ItemIsUserCheckable
                check_item.setFlags(flags)
                # English-only ("missing") rows start unchecked: the user has
                # to opt in before a word without a translation is imported.
                default_checked = row.get("checked", status == "new")
                check_item.setCheckState(
                    Qt.CheckState.Checked if default_checked else Qt.CheckState.Unchecked
                )
            else:
                check_item.setFlags(flags)
            self.setItem(index, 0, check_item)

            word_item = QTableWidgetItem(row.get("word", ""))
            word_font = QFont()
            word_font.setBold(True)
            word_item.setFont(word_font)
            self.setItem(index, 1, word_item)

            self.setItem(index, 2, QTableWidgetItem(row.get("phonetic", "")))
            translation = row.get("translation", "")
            summary = translation.replace("\n", " ")
            if not summary:
                summary = "（无释义，仅英文）" if status == "missing" else "（无释义）"
            if len(summary) > 90:
                summary = summary[:89] + "…"
            translation_item = QTableWidgetItem(summary)
            translation_item.setToolTip(translation)
            self.setItem(index, 3, translation_item)

            self.setItem(index, 4, QTableWidgetItem(format_tags(row.get("tag", ""))))
            status_item = QTableWidgetItem(text)
            status_item.setForeground(QColor(color))
            self.setItem(index, 5, status_item)

    def update_statuses(self, statuses: dict[str, str]) -> None:
        for index, row in enumerate(self._rows):
            new_status = statuses.get(row.get("word", ""))
            if not new_status:
                continue
            row["status"] = new_status
            text, color = STATUS_STYLE.get(new_status, STATUS_STYLE["new"])
            item = QTableWidgetItem(text)
            item.setForeground(QColor(color))
            self.setItem(index, 5, item)
            check_item = self.item(index, 0)
            if check_item is not None:
                check_item.setCheckState(Qt.CheckState.Unchecked)
                check_item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)

    def check_all(self, checked: bool, *, only_new: bool = True) -> None:
        for index, row in enumerate(self._rows):
            if only_new and row.get("status") != "new":
                continue
            item = self.item(index, 0)
            if item is not None and item.flags() & Qt.ItemFlag.ItemIsUserCheckable:
                item.setCheckState(Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)

    def checked_rows(self) -> list[dict]:
        result: list[dict] = []
        for index, row in enumerate(self._rows):
            item = self.item(index, 0)
            if item is None or not (item.flags() & Qt.ItemFlag.ItemIsUserCheckable):
                continue
            if item.checkState() == Qt.CheckState.Checked:
                result.append(dict(row))
        return result

    def all_rows(self) -> list[dict]:
        """Every candidate row, regardless of check state or status."""
        return [dict(row) for row in self._rows]

    def count_new(self) -> int:
        return sum(1 for row in self._rows if row.get("status") == "new")


def entry_html(data: dict, *, in_wordbook: bool = False) -> str:
    """Render dictionary/wordbook data as HTML for :class:`HtmlView`."""
    word = html_escape(data.get("word", ""))
    phonetic = html_escape(data.get("phonetic", ""))
    tag_text = format_tags(data.get("tag", ""))
    translation = html_escape(data.get("translation", "")).replace("\n", "<br>")
    definition = html_escape(data.get("definition", "")).replace("\n", "<br>")
    exchange = html_escape(data.get("exchange_text", ""))
    source = html_escape(data.get("source", ""))
    added_at = html_escape(data.get("added_at", ""))
    note = html_escape(data.get("note", "")).replace("\n", "<br>")

    parts: list[str] = [
        '<div style="font-family: \'Noto Sans CJK SC\', sans-serif;">',
        f'<span style="font-size:20pt; font-weight:700; color:#111827;">{word}</span>',
    ]
    if phonetic:
        parts.append(
            f'&nbsp;&nbsp;<span style="font-size:12pt; color:{MUTED};">[{phonetic}]</span>'
        )
    if tag_text:
        parts.append(
            f'&nbsp;&nbsp;<span style="font-size:9pt; color:{ACCENT}; border:1px solid #bfdbfe;'
            f'background:#eff6ff; border-radius:4px; padding:2px 6px;">{tag_text}</span>'
        )
    if in_wordbook:
        parts.append(
            f'&nbsp;<span style="font-size:9pt; color:#047857; background:#ecfdf5;'
            f'border:1px solid #a7f3d0; border-radius:4px; padding:2px 6px;">已在我的词库</span>'
        )
    parts.append("</div>")

    parts.append('<div style="margin-top:12px; font-size:11.5pt; line-height:160%;">')
    parts.append(f'<div style="color:#111827;">{translation or "（词典没有中文释义）"}</div>')
    if definition:
        parts.append(
            '<div style="margin-top:12px; padding-top:10px; border-top:1px dashed #e5e7eb;">'
            f'<span style="font-size:9.5pt; color:{MUTED};">英文释义</span><br>'
            f'<span style="color:#374151; font-size:10.5pt;">{definition}</span></div>'
        )
    if exchange:
        parts.append(
            f'<div style="margin-top:8px;"><span style="font-size:9.5pt; color:{MUTED};">词形变化</span><br>'
            f'<span style="color:#374151; font-size:10.5pt;">{exchange}</span></div>'
        )
    meta: list[str] = []
    if source:
        meta.append(f"来源：{source}")
    if added_at:
        meta.append(f"加入时间：{added_at}")
    if meta:
        parts.append(
            f'<div style="margin-top:10px; font-size:9.5pt; color:{MUTED};">{" · ".join(meta)}</div>'
        )
    if note:
        parts.append(
            f'<div style="margin-top:8px; font-size:10.5pt; color:#374151;">备注：{note}</div>'
        )
    parts.append("</div>")
    return "".join(parts)


def wordbook_entry_html(entry) -> str:
    data = {
        "word": entry.word,
        "phonetic": entry.phonetic,
        "translation": entry.translation,
        "definition": entry.definition,
        "tag": entry.tag,
        "source": entry.source,
        "added_at": entry.added_at,
        "note": entry.note,
    }
    return entry_html(data, in_wordbook=True)


def show_error(parent: QWidget, title: str, message: str) -> None:
    box = QMessageBox(parent)
    box.setIcon(QMessageBox.Icon.Warning)
    box.setWindowTitle(title)
    box.setText(message)
    box.setStandardButtons(QMessageBox.StandardButton.Ok)
    box.exec()


def show_info(parent: QWidget, title: str, message: str) -> None:
    box = QMessageBox(parent)
    box.setIcon(QMessageBox.Icon.Information)
    box.setWindowTitle(title)
    box.setText(message)
    box.setStandardButtons(QMessageBox.StandardButton.Ok)
    box.exec()


def muted(text: str) -> QLabel:
    label = QLabel(text)
    label.setStyleSheet(f"color: {MUTED}; font-size: 9.5pt;")
    return label


def status_label(text: str = "") -> QLabel:
    label = QLabel(text)
    label.setStyleSheet("color: #374151; font-size: 9.5pt;")
    return label
