"""AI sentence translation tab with vocabulary extraction."""

from __future__ import annotations

import re
from pathlib import Path

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QGuiApplication, QKeySequence, QShortcut
from PyQt6.QtWidgets import (
    QButtonGroup,
    QComboBox,
    QFileDialog,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from ..ai import provider_from_config, Translator
from ..dictdb import extract_words
from .context import SOURCE_TRANSLATE, AppContext
from .widgets import ACCENT, CandidateTable, HtmlView, muted, run_task, status_label

PRIMARY_BUTTON = (
    f"QPushButton {{ background: {ACCENT}; color: white; border: none; border-radius: 6px;"
    " padding: 7px 20px; font-weight: 600; }"
    "QPushButton:hover { background: #1d4ed8; }"
    "QPushButton:disabled { background: #93c5fd; }"
)

SECONDARY_BUTTON = (
    "QPushButton { background: #ffffff; color: #374151; border: 1px solid #d1d5db;"
    " border-radius: 6px; padding: 6px 14px; }"
    "QPushButton:hover { background: #f9fafb; border-color: #9ca3af; }"
)

SEGMENT_BUTTON = (
    "QPushButton { background: #ffffff; color: #374151; border: 1px solid #d1d5db;"
    " padding: 5px 16px; margin: 0; }"
    "QPushButton:hover { background: #f9fafb; }"
    "QPushButton:checked { background: #2563eb; color: white; border-color: #2563eb;"
    " font-weight: 600; }"
)

TRANSLATION_LABEL_RE = re.compile(
    r"^\s*(?:#{1,3}\s*)?(?:\*\*|__)?\s*(?:译文|翻译结果)\s*(?:\*\*|__)?\s*[:：]?\s*"
)


def strip_translation_label(markdown: str) -> str:
    """Drop a leading ``**译文**`` label (the mobile build does the same)."""
    text = str(markdown or "")
    cleaned = TRANSLATION_LABEL_RE.sub("", text, count=1)
    return cleaned or text


class TranslateTab(QWidget):
    def __init__(self, context: AppContext) -> None:
        super().__init__()
        self.context = context
        self._busy = False
        self._has_output = False
        initial = str(context.config.get("ai.translate_direction", "en2zh") or "en2zh")
        self._direction = "zh2en" if initial == "zh2en" else "en2zh"
        self._model_bases: dict[str, str] = {}
        self._build_ui()
        self._wire()
        self._load_providers()
        self.output.show_placeholder("翻译结果会显示在这里；译文下方的生词可以一键加入当前词库。")

    # -- UI ---------------------------------------------------------------
    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 14)
        layout.setSpacing(10)

        title = QLabel("AI 句子翻译")
        title.setStyleSheet("font-size: 15pt; font-weight: 700; color: #111827;")
        layout.addWidget(title)
        layout.addWidget(muted("调用 DeepSeek / OpenCode Go 等 OpenAI 兼容接口，翻译并给出学习要点；Ctrl+Enter 翻译。"))

        direction_row = QHBoxLayout()
        direction_row.setSpacing(0)
        direction_row.addWidget(QLabel("翻译方向"))
        direction_row.addSpacing(8)
        self.direction_group = QButtonGroup(self)
        self.direction_group.setExclusive(True)
        self.en2zh_btn = QPushButton("英 → 中")
        self.zh2en_btn = QPushButton("中 → 英")
        for index, (button, value) in enumerate(((self.en2zh_btn, "en2zh"), (self.zh2en_btn, "zh2en"))):
            button.setCheckable(True)
            button.setStyleSheet(SEGMENT_BUTTON)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setProperty("direction", value)
            self.direction_group.addButton(button, index)
            direction_row.addWidget(button)
        direction_row.addStretch(1)
        self.count_label = status_label("0 词")
        direction_row.addWidget(self.count_label)
        layout.addLayout(direction_row)

        provider_row = QHBoxLayout()
        provider_row.setSpacing(8)
        provider_row.addWidget(QLabel("服务"))
        self.provider_combo = QComboBox()
        self.provider_combo.setMinimumWidth(150)
        provider_row.addWidget(self.provider_combo)
        provider_row.addWidget(QLabel("模型"))
        self.model_combo = QComboBox()
        self.model_combo.setEditable(True)
        self.model_combo.setMinimumWidth(220)
        provider_row.addWidget(self.model_combo, 1)
        self.refresh_models_btn = QPushButton("刷新模型")
        self.refresh_models_btn.setStyleSheet(SECONDARY_BUTTON)
        self.refresh_models_btn.setToolTip("从服务商的 /models 接口拉取可用模型列表")
        provider_row.addWidget(self.refresh_models_btn)
        layout.addLayout(provider_row)

        self.splitter = QSplitter(Qt.Orientation.Vertical)
        self.source = QPlainTextEdit()
        self.source.setPlaceholderText("粘贴或输入需要翻译的英文（支持多句、段落），Ctrl+Enter 翻译。")
        self.source.setMinimumHeight(110)
        self.source.setStyleSheet(
            "QPlainTextEdit { background: white; border: 1px solid #e5e7eb; border-radius: 8px;"
            " padding: 10px; font-size: 11.5pt; }"
        )
        self.splitter.addWidget(self.source)
        self.output = HtmlView()
        self.splitter.addWidget(self.output)
        self.splitter.setSizes([150, 200])
        layout.addWidget(self.splitter, 3)

        action_row = QHBoxLayout()
        self.translate_btn = QPushButton("翻译")
        self.translate_btn.setStyleSheet(PRIMARY_BUTTON)
        self.translate_btn.setMinimumHeight(34)
        self.translate_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.copy_btn = QPushButton("复制译文")
        self.copy_btn.setStyleSheet(SECONDARY_BUTTON)
        self.clear_btn = QPushButton("清空")
        self.clear_btn.setStyleSheet(SECONDARY_BUTTON)
        self.image_btn = QPushButton("图片识别")
        self.image_btn.setStyleSheet(SECONDARY_BUTTON)
        self.image_btn.setToolTip(
            "选择手写/印刷图片，用 OCR 识别出文字并填入上方输入框（默认本地 PP-OCRv6，离线）"
        )
        self.status = status_label("")
        action_row.addWidget(self.translate_btn)
        action_row.addWidget(self.copy_btn)
        action_row.addWidget(self.clear_btn)
        action_row.addWidget(self.image_btn)
        action_row.addSpacing(12)
        action_row.addWidget(self.status, 1)
        layout.addLayout(action_row)

        self.words_group = QGroupBox("句中生词（勾选后可加入当前词库）")
        self.words_group.setStyleSheet(
            "QGroupBox { font-weight: 600; color: #374151; border: 1px solid #e5e7eb;"
            " border-radius: 8px; margin-top: 10px; padding-top: 10px; background: white; }"
            "QGroupBox::title { subcontrol-origin: margin; left: 12px; padding: 0 4px; }"
        )
        group_layout = QVBoxLayout(self.words_group)
        group_layout.setContentsMargins(10, 8, 10, 10)
        self.words_table = CandidateTable()
        self.words_table.setMinimumHeight(186)
        group_layout.addWidget(self.words_table)
        word_actions = QHBoxLayout()
        self.select_all_btn = QPushButton("全选新词")
        self.select_all_btn.setStyleSheet(SECONDARY_BUTTON)
        self.select_none_btn = QPushButton("全不选")
        self.select_none_btn.setStyleSheet(SECONDARY_BUTTON)
        self.add_words_btn = QPushButton("加入选中单词")
        self.add_words_btn.setStyleSheet(PRIMARY_BUTTON)
        self.words_status = status_label("")
        word_actions.addWidget(self.select_all_btn)
        word_actions.addWidget(self.select_none_btn)
        word_actions.addWidget(self.add_words_btn)
        word_actions.addSpacing(10)
        word_actions.addWidget(self.words_status, 1)
        group_layout.addLayout(word_actions)
        layout.addWidget(self.words_group, 2)

    def _wire(self) -> None:
        self.translate_btn.clicked.connect(self.translate)
        self.clear_btn.clicked.connect(self.clear)
        self.image_btn.clicked.connect(self.recognize_image)
        self.copy_btn.clicked.connect(self.copy_result)
        self.provider_combo.currentIndexChanged.connect(self._provider_changed)
        self.refresh_models_btn.clicked.connect(self.refresh_models)
        self.select_all_btn.clicked.connect(lambda: self.words_table.check_all(True))
        self.select_none_btn.clicked.connect(lambda: self.words_table.check_all(False))
        self.add_words_btn.clicked.connect(self.add_selected_words)
        self.en2zh_btn.clicked.connect(lambda: self._set_direction("en2zh"))
        self.zh2en_btn.clicked.connect(lambda: self._set_direction("zh2en"))
        self.source.textChanged.connect(self._update_count)
        self._set_direction(self._direction, save=False)
        shortcut = QShortcut(QKeySequence("Ctrl+Return"), self.source)
        shortcut.activated.connect(self.translate)
        shortcut2 = QShortcut(QKeySequence("Ctrl+Enter"), self.source)
        shortcut2.activated.connect(self.translate)

    # -- direction ---------------------------------------------------------
    def _set_direction(self, direction: str, *, save: bool = True) -> None:
        self._direction = "zh2en" if direction == "zh2en" else "en2zh"
        if save:
            self.context.config.set("ai.translate_direction", self._direction)
            self.context.config.save()
        self.zh2en_btn.setChecked(self._direction == "zh2en")
        self.en2zh_btn.setChecked(self._direction == "en2zh")
        self._sync_direction_ui()

    def _sync_direction_ui(self) -> None:
        zh = self._direction == "zh2en"
        self.source.setPlaceholderText(
            "粘贴或输入需要翻译的中文（支持多句、段落），Ctrl+Enter 译成英文。"
            if zh
            else "粘贴或输入需要翻译的英文（支持多句、段落），Ctrl+Enter 译成中文。"
        )
        self.translate_btn.setText("译成英文" if zh else "译成中文")
        self.words_group.setTitle(("译文生词" if zh else "句中生词") + "（勾选后可加入当前词库）")
        if not self._has_output:
            self.output.show_placeholder(
                "英文译文会显示在这里；译文下方的生词可以一键加入当前词库。"
                if zh
                else "翻译结果会显示在这里；译文下方的生词可以一键加入当前词库。"
            )
        self._update_count()

    def _update_count(self) -> None:
        text = self.source.toPlainText().strip()
        if self._direction == "zh2en":
            count = len(re.sub(r"\s+", "", text))
            self.count_label.setText(f"{count} 字")
        else:
            self.count_label.setText(f"{len(text.split())} 词")

    # -- providers ---------------------------------------------------------
    def _load_providers(self) -> None:
        providers = self.context.config.providers()
        active = self.context.config.active_provider_key()
        self.provider_combo.blockSignals(True)
        self.provider_combo.clear()
        for key, data in providers.items():
            self.provider_combo.addItem(str(data.get("label") or key), key)
        index = self.provider_combo.findData(active)
        if index >= 0:
            self.provider_combo.setCurrentIndex(index)
        self.provider_combo.blockSignals(False)
        self._provider_changed()

    def _provider_key(self) -> str:
        return str(self.provider_combo.currentData() or "deepseek")

    def _provider_changed(self) -> None:
        key = self._provider_key()
        provider = self.context.config.providers().get(key, {})
        model = str(provider.get("model") or "")
        self.model_combo.blockSignals(True)
        self.model_combo.clear()
        if model:
            self.model_combo.addItem(model)
        self.model_combo.setCurrentText(model)
        self.model_combo.blockSignals(False)
        bases = provider.get("model_bases") or {}
        self._model_bases = {str(k): str(v) for k, v in bases.items() if v} if isinstance(bases, dict) else {}
        self.context.config.set("ai.active_provider", key)
        self.context.config.save()
        self.status.setText("")

    def refresh_models(self) -> None:
        key = self._provider_key()
        self.refresh_models_btn.setEnabled(False)
        self.status.setText("正在获取模型列表…")

        def job():
            provider = provider_from_config(self.context.config, key)
            translator = Translator(provider)
            models = translator.list_models()
            return [(model.id, model.name, model.base_url) for model in models]

        def ok(result) -> None:
            self.refresh_models_btn.setEnabled(True)
            models = list(result)
            if not models:
                self.status.setText("服务商没有返回可用模型")
                return
            current = self.model_combo.currentText().strip()
            self.model_combo.blockSignals(True)
            self.model_combo.clear()
            for model_id, name, _ in models:
                self.model_combo.addItem(model_id, name)
            self.model_combo.setEditable(True)
            if current:
                self.model_combo.setCurrentText(current)
            else:
                self.model_combo.setCurrentIndex(0)
            self.model_combo.blockSignals(False)
            bases = {model_id: base for model_id, _, base in models if base}
            providers = self.context.config.providers()
            providers[key]["model_bases"] = bases
            self.context.config.set("ai.providers", providers)
            self.context.config.save()
            self._model_bases = bases
            self.status.setText(f"已获取 {len(models)} 个模型")

        def fail(message: str) -> None:
            self.refresh_models_btn.setEnabled(True)
            self.status.setText(f"获取模型失败：{message}")

        run_task(self, job, ok, fail)

    # -- translation -------------------------------------------------------
    def translate(self) -> None:
        if self._busy:
            return
        text = self.source.toPlainText().strip()
        if not text:
            self.status.setText(
                "请先输入需要翻译的中文" if self._direction == "zh2en" else "请先输入需要翻译的英文"
            )
            return
        key = self._provider_key()
        model = self.model_combo.currentText().strip()
        if not model:
            self.status.setText("请先填写模型名称")
            return
        providers = self.context.config.providers()
        providers[key]["model"] = model
        self.context.config.set("ai.providers", providers)
        self.context.config.set("ai.active_provider", key)
        self.context.config.save()

        system_prompt = str(self.context.config.get("ai.system_prompt") or "")
        direction = self._direction
        self._busy = True
        self.translate_btn.setEnabled(False)
        self.translate_btn.setText("翻译中…")
        self.en2zh_btn.setEnabled(False)
        self.zh2en_btn.setEnabled(False)
        self.status.setText("正在请求模型…")
        self.output.show_placeholder("正在请求模型，请稍候…")

        def job():
            provider = provider_from_config(self.context.config, key)
            translator = Translator(provider)
            if self._model_bases:
                translator.set_model_bases(self._model_bases)
            return translator.translate(
                text, system_prompt=system_prompt or None, direction=direction
            )

        def ok(markdown) -> None:
            self._finish()
            content = strip_translation_label(str(markdown))
            self.output.setMarkdown(content)
            self._has_output = True
            self.status.setText(f"翻译完成 · {self.provider_combo.currentText()} / {model}")
            self._collect_words(content if direction == "zh2en" else text)

        def fail(message: str) -> None:
            self._finish()
            self.output.setHtml(
                f'<div style="color:#b91c1c; font-size:11pt;">翻译失败</div>'
                f'<div style="color:#374151; margin-top:8px;">{message}</div>'
                '<div style="color:#6b7280; margin-top:10px; font-size:10pt;">'
                "请检查「设置 → AI 服务」中的地址、API Key 与模型名称。若使用 OpenCode Go，"
                "需确保请求头带有 x-opencode-session。</div>"
            )
            self.status.setText("翻译失败")

        run_task(self, job, ok, fail)

    def _finish(self) -> None:
        self._busy = False
        self.translate_btn.setEnabled(True)
        self.en2zh_btn.setEnabled(True)
        self.zh2en_btn.setEnabled(True)
        self.translate_btn.setText("译成英文" if self._direction == "zh2en" else "译成中文")

    def _collect_words(self, text: str) -> None:
        try:
            db = self.context.dictdb()
        except FileNotFoundError as exc:
            self.words_status.setText(f"词典不可用：{exc}")
            return
        book = self.context.current_book()
        filter_stopwords = bool(self.context.config.get("ui.filter_stopwords", True))
        rows: list[dict] = []
        seen: set[str] = set()
        for word in extract_words(text, filter_stopwords=filter_stopwords):
            if word.lower() in seen:
                continue
            seen.add(word.lower())
            entry = db.lookup(word)
            if entry is None:
                continue
            in_book = bool(book and book.has(entry.word))
            rows.append(
                {
                    "word": entry.word,
                    "phonetic": entry.phonetic,
                    "translation": entry.translation,
                    "tag": entry.tag,
                    "status": "known" if in_book else "new",
                    "checked": not in_book,
                }
            )
        self.words_table.set_candidates(rows)
        new_count = sum(1 for row in rows if row["status"] == "new")
        heading = "译文生词" if self._direction == "zh2en" else "句中生词"
        self.words_group.setTitle(f"{heading}（勾选后可加入当前词库）")
        self.words_status.setText(
            f"{heading}：{len(seen)} 个词，{len(rows)} 个可在词典中查到，其中 {new_count} 个待加入"
        )

    def add_selected_words(self) -> None:
        rows = self.words_table.checked_rows()
        if not rows:
            self.words_status.setText("请先勾选要加入的单词")
            return
        try:
            added, skipped = self.context.add_entries(rows, SOURCE_TRANSLATE)
        except Exception as exc:  # noqa: BLE001
            self.words_status.setText(f"加入失败：{exc}")
            return
        if added:
            self.words_table.update_statuses({word: "added" for word in added})
        message = f"已加入 {len(added)} 个单词"
        if skipped:
            message += f"，{len(skipped)} 个已存在"
        self.words_status.setText(message)

    # -- image OCR ---------------------------------------------------------
    def recognize_image(self) -> None:
        start_dir = str(self.context.config.get("ui.last_dir") or "")
        path, _ = QFileDialog.getOpenFileName(
            self,
            "选择要识别的图片",
            start_dir,
            "图片 (*.jpg *.jpeg *.png *.bmp *.webp);;所有文件 (*)",
        )
        if not path:
            return
        self.context.config.set("ui.last_dir", str(Path(path).parent))
        self.context.config.save()
        self.recognize_path(path)

    def recognize_path(self, path: str) -> None:
        """OCR ``path`` in the background and append the text to the input."""
        engine = self.context.config.ocr_engine()
        self.image_btn.setEnabled(False)
        self.status.setText("正在识别图片…")

        def job() -> str:
            if engine == "local":
                from ..ppocr import PPOCREngine

                ocr = PPOCREngine(
                    self.context.config.ocr_model_dir,
                    threads=int(self.context.config.get("ocr.local.threads", 4) or 4),
                )
                lines = ocr.recognize_file(path)
            else:
                from ..ocr import BaiduOCRClient

                settings = self.context.config.ocr_settings()
                client = BaiduOCRClient(
                    str(settings.get("api_key") or ""),
                    str(settings.get("secret_key") or ""),
                    app_id=str(settings.get("app_id") or ""),
                    mode=str(settings.get("mode") or "handwriting"),
                    detect_direction=bool(settings.get("detect_direction", True)),
                    timeout=float(settings.get("timeout") or 45),
                )
                lines = client.recognize_file(path)
            return "\n".join(line.words for line in lines).strip()

        def ok(text: object) -> None:
            self.image_btn.setEnabled(True)
            content = str(text or "").strip()
            if not content:
                self.status.setText("没有识别到文字，换一张更清晰的图片试试")
                return
            existing = self.source.toPlainText().strip()
            self.source.setPlainText((existing + "\n" + content) if existing else content)
            self.status.setText(f"已识别 {len(content.splitlines())} 行文字，可继续编辑后翻译")
            self.source.setFocus()

        def fail(message: str) -> None:
            self.image_btn.setEnabled(True)
            self.status.setText(f"识别失败：{message}")

        run_task(self, job, ok, fail)

    # -- misc --------------------------------------------------------------
    def copy_result(self) -> None:
        text = self.output.toPlainText().strip()
        if text:
            QGuiApplication.clipboard().setText(text)
            self.status.setText("译文已复制到剪贴板")

    def clear(self) -> None:
        self.source.clear()
        self._has_output = False
        self.output.show_placeholder("翻译结果会显示在这里；译文下方的生词可以一键加入当前词库。")
        self.words_table.set_candidates([])
        self.words_status.setText("")
        self.status.setText("")
        self._sync_direction_ui()
        # Deliberately do not focus the editor here: clearing must not pop up
        # the input method (the clear button should only clear).

    def set_text(self, text: str) -> None:
        self.source.setPlainText(text)
        self.source.setFocus()
