"""Word-list preview and export dialog shared by the OCR and wordbook tabs."""

from __future__ import annotations

from pathlib import Path

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QFontDatabase, QGuiApplication
from PyQt6.QtWidgets import (
    QApplication,
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ..config import safe_filename
from ..wordbook import Wordbook
from ..wordlist import (
    EXPORT_FILTERS,
    build_export,
    collect_standard_rows,
    compose_text,
    file_stamp,
    shuffle_copy,
)
from .context import AppContext
from .widgets import muted, show_error, status_label

PRIMARY_BUTTON = (
    "QPushButton { background: #2563eb; color: white; border: none; border-radius: 6px;"
    " padding: 6px 16px; font-weight: 600; }"
    "QPushButton:hover { background: #1d4ed8; }"
)
SECONDARY_BUTTON = (
    "QPushButton { background: #ffffff; color: #374151; border: 1px solid #d1d5db;"
    " border-radius: 6px; padding: 5px 12px; }"
    "QPushButton:hover { background: #f9fafb; border-color: #9ca3af; }"
)


class WordListDialog(QDialog):
    """Turn OCR results or a wordbook into standard forms and export them."""

    def __init__(
        self,
        context: AppContext,
        *,
        kind: str,
        title: str,
        parent: QWidget | None = None,
        ocr_rows: list[dict] | None = None,
        book: Wordbook | None = None,
    ) -> None:
        super().__init__(parent)
        self.context = context
        self.kind = "ocr" if kind == "ocr" else "book"
        self.title = title or ("识别词表" if self.kind == "ocr" else "词表")
        self.ocr_rows = list(ocr_rows or [])
        self.book = book
        self._rows: list[dict[str, str]] = []
        self._export_options: dict[str, bool] = {}
        self.setWindowTitle(f"词表 · {self.title}")
        self.setModal(True)
        self.resize(680, 600)
        self._build_ui()
        self.generate()

    # -- UI ----------------------------------------------------------------
    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 12)
        layout.setSpacing(10)

        heading = QLabel(
            f"把{self._describe_source()}转成标准词形（原形）输出，重复词形会自动合并。"
        )
        heading.setWordWrap(True)
        heading.setStyleSheet("font-size: 11pt; font-weight: 600; color: #111827;")
        layout.addWidget(heading)
        layout.addWidget(muted("词表只用于预览和导出，不会改动词库内容。"))

        options = QHBoxLayout()
        options.setSpacing(12)
        self.pos_check = QCheckBox("包含词性")
        self.translation_check = QCheckBox("包含中文释义")
        self.shuffle_check = QCheckBox("打乱顺序")
        self.mastered_check = QCheckBox("包含已掌握")
        self.mastered_check.setChecked(True)
        for widget in (self.pos_check, self.translation_check, self.shuffle_check):
            options.addWidget(widget)
        if self.kind == "book":
            options.addWidget(self.mastered_check)
        options.addStretch(1)
        layout.addLayout(options)

        self.preview = QPlainTextEdit()
        self.preview.setReadOnly(True)
        self.preview.setPlaceholderText("点「生成词表」后显示在这里")
        self.preview.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
        self.preview.setStyleSheet(
            "QPlainTextEdit { background: white; border: 1px solid #e5e7eb; border-radius: 8px;"
            " padding: 8px; font-size: 11pt; }"
        )
        layout.addWidget(self.preview, 1)

        buttons = QHBoxLayout()
        self.generate_btn = QPushButton("生成词表")
        self.generate_btn.setStyleSheet(PRIMARY_BUTTON)
        self.generate_btn.clicked.connect(self.generate)
        self.copy_btn = QPushButton("复制")
        self.copy_btn.setStyleSheet(SECONDARY_BUTTON)
        self.copy_btn.clicked.connect(self._copy)
        self.export_btn = QPushButton("导出…")
        self.export_btn.setStyleSheet(SECONDARY_BUTTON)
        self.export_btn.clicked.connect(self._export)
        buttons.addWidget(self.generate_btn)
        buttons.addWidget(self.copy_btn)
        buttons.addWidget(self.export_btn)
        buttons.addStretch(1)
        layout.addLayout(buttons)

        self.status = status_label("")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)

        box = QDialogButtonBox()
        box.addButton("关闭", QDialogButtonBox.ButtonRole.RejectRole)
        box.rejected.connect(self.reject)
        layout.addWidget(box)

        for widget in (
            self.pos_check,
            self.translation_check,
            self.shuffle_check,
            self.mastered_check,
        ):
            widget.stateChanged.connect(lambda _state: self.generate())

    def _describe_source(self) -> str:
        if self.kind == "ocr":
            return f"识别结果（{len(self.ocr_rows)} 个单词）"
        if self.book is not None:
            return f"「{self.book.name}」（{len(self.book.entries)} 个单词）"
        return "当前词库"

    # -- data --------------------------------------------------------------
    def _options(self) -> dict[str, bool]:
        return {
            "pos": self.pos_check.isChecked(),
            "translation": self.translation_check.isChecked(),
            "shuffle": self.shuffle_check.isChecked(),
            "include_mastered": self.mastered_check.isChecked() if self.kind == "book" else True,
        }

    def _source_rows(self, options: dict[str, bool]) -> list:
        if self.kind == "ocr":
            return self.ocr_rows
        if self.book is None:
            return []
        if options.get("include_mastered", True):
            return list(self.book.entries)
        return [entry for entry in self.book.entries if not entry.mastered]

    def generate(self) -> None:
        options = self._options()
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            try:
                lookup = self.context.dictdb().lookup
            except FileNotFoundError as exc:
                self.status.setText(f"词典不可用：{exc}")
                return
            rows = collect_standard_rows(self._source_rows(options), lookup)
            if options.get("shuffle"):
                rows = shuffle_copy(rows)
            self._rows = rows
            self._export_options = options
            self.preview.setPlainText(compose_text(rows, options))
            state = "已打乱顺序" if options.get("shuffle") else "按原顺序"
            if rows:
                self.status.setText(f"{len(rows)} 个标准词形 · {state}")
            else:
                self.status.setText("没有可输出的单词")
        except Exception as exc:  # noqa: BLE001
            self.status.setText(f"生成失败：{exc}")
        finally:
            QApplication.restoreOverrideCursor()

    # -- actions -----------------------------------------------------------
    def _copy(self) -> None:
        text = self.preview.toPlainText().strip()
        if not text:
            self.status.setText("先点「生成词表」")
            return
        QGuiApplication.clipboard().setText(text)
        self.status.setText("词表已复制到剪贴板")

    def _export(self) -> None:
        if not self._rows:
            self.status.setText("没有可导出的单词")
            return
        if self.kind == "ocr":
            base = f"识别词表-{file_stamp()}"
        else:
            base = f"{safe_filename(self.title)}-词表"
        last_dir = str(self.context.config.get("ui.last_dir") or "")
        directory = Path(last_dir) if last_dir else self.context.config.wordbook_dir
        default = str(directory / f"{base}.docx")
        file, selected = QFileDialog.getSaveFileName(self, "导出词表", default, EXPORT_FILTERS)
        if not file:
            return
        fmt = self._format_for(file, selected)
        if not Path(file).suffix:
            file = f"{file}.{fmt}"
        try:
            data = build_export(fmt, self._rows, self._export_options, self.title)
            Path(file).write_bytes(data)
        except Exception as exc:  # noqa: BLE001
            show_error(self, "导出失败", str(exc))
            return
        self.context.config.set("ui.last_dir", str(Path(file).parent))
        self.context.config.save()
        self.status.setText(f"已导出 {fmt.upper()}：{file}")
        self.status.setToolTip(file)

    @staticmethod
    def _format_for(file: str, selected_filter: str) -> str:
        suffix = Path(file).suffix.lower().lstrip(".")
        if suffix in {"docx", "xlsx", "txt"}:
            return suffix
        selected = (selected_filter or "").lower()
        if "xlsx" in selected:
            return "xlsx"
        if "txt" in selected:
            return "txt"
        return "docx"
