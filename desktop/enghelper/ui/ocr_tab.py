"""Handwriting OCR tab: images -> recognized words -> personal wordbook."""

from __future__ import annotations

import os
import re

from PyQt6.QtCore import Qt, QThread, pyqtSignal
from PyQt6.QtGui import QDragEnterEvent, QDropEvent
from PyQt6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QProgressBar,
    QPushButton,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from ..dictdb import STOPWORDS, extract_words
from ..ocr import IMAGE_SUFFIXES, MODE_LABELS, BaiduOCRClient, OcrError
from ..phrases import placeholder_phrase_hit
from .context import SOURCE_MANUAL, SOURCE_OCR, AppContext
from .widgets import CandidateTable, muted, show_error, status_label
from .wordlist_dialog import WordListDialog

PRIMARY_BUTTON = (
    "QPushButton { background: #2563eb; color: white; border: none; border-radius: 6px;"
    " padding: 7px 18px; font-weight: 600; }"
    "QPushButton:hover { background: #1d4ed8; }"
    "QPushButton:disabled { background: #93c5fd; }"
)

SECONDARY_BUTTON = (
    "QPushButton { background: #ffffff; color: #374151; border: 1px solid #d1d5db;"
    " border-radius: 6px; padding: 6px 14px; }"
    "QPushButton:hover { background: #f9fafb; border-color: #9ca3af; }"
)


def _plausible_hit(entry, word: str) -> bool:
    """True when a dictionary hit really explains the OCR token."""
    head = str(getattr(entry, "word", "") or "").lower()
    token = str(word or "").lower()
    if head == token or " " in head:
        return True
    return bool(getattr(entry, "matched_form", "") or getattr(entry, "lemma", ""))


class OcrWorker(QThread):
    """Runs OCR + dictionary matching off the UI thread."""

    progress = pyqtSignal(int, int, str)
    ok = pyqtSignal(object)
    fail = pyqtSignal(str)

    def __init__(self, job, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._job = job

    def run(self) -> None:  # noqa: D102
        try:
            result = self._job(self.progress.emit)
        except OcrError as exc:
            self.fail.emit(str(exc))
            return
        except Exception as exc:  # noqa: BLE001
            self.fail.emit(f"{exc.__class__.__name__}: {exc}")
            return
        self.ok.emit(result)


class OcrTab(QWidget):
    def __init__(self, context: AppContext) -> None:
        super().__init__()
        self.context = context
        self._worker: OcrWorker | None = None
        self.setAcceptDrops(True)
        self._build_ui()
        self._wire()

    # -- UI ---------------------------------------------------------------
    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 14)
        layout.setSpacing(10)

        title = QLabel("手写图片建库")
        title.setStyleSheet("font-size: 15pt; font-weight: 700; color: #111827;")
        layout.addWidget(title)
        layout.addWidget(
            muted(
                "默认用本地 PP-OCRv6_tiny 模型离线识别照片中的英文单词，勾选后加入当前词库。"
                "可直接把图片拖进窗口；云端识别需在「设置 → 手写 OCR」中手动开启。"
            )
        )

        controls = QHBoxLayout()
        controls.setSpacing(8)
        controls.addWidget(QLabel("识别引擎"))
        self.engine_combo = QComboBox()
        controls.addWidget(self.engine_combo)
        self._populate_engines()
        self.filter_check = QCheckBox("过滤常见虚词")
        self.filter_check.setChecked(bool(self.context.config.get("ui.filter_stopwords", True)))
        self.filter_check.setToolTip("过滤 the / a / is 之类的高频虚词，让词库更干净")
        controls.addWidget(self.filter_check)
        controls.addStretch(1)
        self.add_btn = QPushButton("添加图片")
        self.add_btn.setStyleSheet(SECONDARY_BUTTON)
        self.remove_btn = QPushButton("移除选中")
        self.remove_btn.setStyleSheet(SECONDARY_BUTTON)
        self.clear_btn = QPushButton("清空")
        self.clear_btn.setStyleSheet(SECONDARY_BUTTON)
        self.start_btn = QPushButton("开始识别")
        self.start_btn.setStyleSheet(PRIMARY_BUTTON)
        self.start_btn.setEnabled(False)
        for button in (self.add_btn, self.remove_btn, self.clear_btn, self.start_btn):
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            controls.addWidget(button)
        layout.addLayout(controls)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        left = QWidget()
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(0, 0, 0, 0)
        left_layout.setSpacing(6)
        self.file_list = QListWidget()
        self.file_list.setSelectionMode(QListWidget.SelectionMode.ExtendedSelection)
        self.file_list.setStyleSheet(
            "QListWidget { background: white; border: 1px solid #e5e7eb; border-radius: 8px; padding: 4px; }"
            "QListWidget::item { padding: 5px 6px; }"
        )
        left_layout.addWidget(self.file_list, 1)
        self.file_count = status_label("共 0 张图片")
        left_layout.addWidget(self.file_count)
        drag_hint = muted("也可以直接把图片拖进窗口")
        left_layout.addWidget(drag_hint)
        splitter.addWidget(left)

        right = QWidget()
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(10, 0, 0, 0)
        right_layout.setSpacing(8)
        right_layout.addWidget(QLabel("词组候选（跨行自动匹配，勾选后加入当前词库）"))
        self.phrase_table = CandidateTable()
        right_layout.addWidget(self.phrase_table, 1)
        phrase_actions = QHBoxLayout()
        self.add_phrases_btn = QPushButton("加入选中的词组")
        self.add_phrases_btn.setStyleSheet(PRIMARY_BUTTON)
        self.phrase_status = status_label("")
        self.phrase_status.setWordWrap(True)
        phrase_actions.addWidget(self.add_phrases_btn)
        phrase_actions.addSpacing(10)
        phrase_actions.addWidget(self.phrase_status, 1)
        right_layout.addLayout(phrase_actions)

        right_layout.addWidget(QLabel("单词候选（勾选后加入当前词库）"))
        self.table = CandidateTable()
        right_layout.addWidget(self.table, 2)
        table_actions = QHBoxLayout()
        self.select_all_btn = QPushButton("全选新词")
        self.select_all_btn.setStyleSheet(SECONDARY_BUTTON)
        self.select_all_btn.setToolTip("同时勾选词组和单词中状态为「新」的条目")
        self.select_none_btn = QPushButton("全不选")
        self.select_none_btn.setStyleSheet(SECONDARY_BUTTON)
        self.wordlist_btn = QPushButton("生成词表")
        self.wordlist_btn.setStyleSheet(SECONDARY_BUTTON)
        self.wordlist_btn.setToolTip("把识别结果转成标准词形，可导出 Word / Excel / TXT")
        self.add_words_btn = QPushButton("加入当前词库")
        self.add_words_btn.setStyleSheet(PRIMARY_BUTTON)
        self.words_status = status_label("")
        self.words_status.setWordWrap(True)
        table_actions.addWidget(self.select_all_btn)
        table_actions.addWidget(self.select_none_btn)
        table_actions.addWidget(self.wordlist_btn)
        table_actions.addWidget(self.add_words_btn)
        table_actions.addSpacing(10)
        table_actions.addWidget(self.words_status, 1)
        right_layout.addLayout(table_actions)

        manual_row = QHBoxLayout()
        manual_row.addWidget(QLabel("补充单词"))
        self.manual_edit = QLineEdit()
        self.manual_edit.setPlaceholderText("识别不准时可以手动补录，用空格或逗号分隔，例如 apple, banana")
        self.manual_btn = QPushButton("查词并加入")
        self.manual_btn.setStyleSheet(SECONDARY_BUTTON)
        manual_row.addWidget(self.manual_edit, 1)
        manual_row.addWidget(self.manual_btn)
        right_layout.addLayout(manual_row)
        splitter.addWidget(right)
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([250, 750])
        layout.addWidget(splitter, 1)

        progress_row = QHBoxLayout()
        self.progress = QProgressBar()
        self.progress.setTextVisible(True)
        self.progress.setFixedHeight(8)
        self.progress.hide()
        self.status = status_label("")
        progress_row.addWidget(self.status, 1)
        progress_row.addWidget(self.progress)
        layout.addLayout(progress_row)

    def _wire(self) -> None:
        self.add_btn.clicked.connect(self.choose_images)
        self.remove_btn.clicked.connect(self.remove_selected)
        self.clear_btn.clicked.connect(self.clear_files)
        self.start_btn.clicked.connect(self.start_recognition)
        self.select_all_btn.clicked.connect(lambda: self._check_all(True))
        self.select_none_btn.clicked.connect(lambda: self._check_all(False))
        self.wordlist_btn.clicked.connect(self.open_word_list)
        self.add_words_btn.clicked.connect(self.add_selected)
        self.add_phrases_btn.clicked.connect(self.add_selected_phrases)
        self.manual_btn.clicked.connect(self.add_manual)
        self.manual_edit.returnPressed.connect(self.add_manual)
        self.engine_combo.currentIndexChanged.connect(self._engine_changed)
        self.context.settings_changed.connect(self._populate_engines)
        self.file_list.itemSelectionChanged.connect(self._update_buttons)

    # -- files -------------------------------------------------------------
    def choose_images(self) -> None:
        start_dir = str(self.context.config.get("ui.last_dir") or "")
        files, _ = QFileDialog.getOpenFileNames(
            self,
            "选择手写图片",
            start_dir,
            "图片 (*.jpg *.jpeg *.png *.bmp *.webp);;所有文件 (*)",
        )
        if files:
            self.add_paths(files)
            self.context.config.set("ui.last_dir", str(files[0]).rsplit("/", 1)[0])
            self.context.config.save()

    def add_paths(self, paths) -> None:
        existing = set(self.image_paths())
        for path in paths:
            path = str(path)
            if path in existing:
                continue
            item = QListWidgetItem(os.path.basename(path))
            item.setData(Qt.ItemDataRole.UserRole, path)
            item.setToolTip(path)
            self.file_list.addItem(item)
        self._update_buttons()

    def image_paths(self) -> list[str]:
        return [
            str(self.file_list.item(i).data(Qt.ItemDataRole.UserRole) or "")
            for i in range(self.file_list.count())
        ]

    def remove_selected(self) -> None:
        for item in self.file_list.selectedItems():
            self.file_list.takeItem(self.file_list.row(item))
        self._update_buttons()

    def clear_files(self) -> None:
        self.file_list.clear()
        self.table.set_candidates([])
        self.phrase_table.set_candidates([])
        self.words_status.setText("")
        self.phrase_status.setText("")
        self.status.setText("")
        self._update_buttons()

    def _check_all(self, checked: bool) -> None:
        """Apply 全选/全不选 to both the phrase and word candidate tables."""
        self.phrase_table.check_all(checked)
        self.table.check_all(checked)

    def _update_buttons(self) -> None:
        count = self.file_list.count()
        self.file_count.setText(f"共 {count} 张图片")
        self.start_btn.setEnabled(count > 0 and not self._busy)

    @property
    def _busy(self) -> bool:
        return self._worker is not None and self._worker.isRunning()

    def _populate_engines(self) -> None:
        """PP-OCRv6_tiny is the default; Baidu only appears after opt-in."""
        current = str(self.engine_combo.currentData() or "")
        self.engine_combo.blockSignals(True)
        self.engine_combo.clear()
        self.engine_combo.addItem("本地 PP-OCRv6（离线）", "local")
        if bool(self.context.config.get("ocr.cloud_enabled", False)):
            for key, label in MODE_LABELS.items():
                self.engine_combo.addItem(f"百度云端 · {label}", f"baidu:{key}")
        preferred = current or (
            f"baidu:{self.context.config.get('ocr.mode', 'handwriting')}"
            if self.context.config.ocr_engine() == "baidu"
            else "local"
        )
        index = self.engine_combo.findData(preferred)
        self.engine_combo.setCurrentIndex(max(0, index))
        self.engine_combo.blockSignals(False)

    def _engine_changed(self) -> None:
        value = str(self.engine_combo.currentData() or "local")
        if value.startswith("baidu:"):
            self.context.config.set("ocr.engine", "baidu")
            self.context.config.set("ocr.mode", value.split(":", 1)[1])
        else:
            self.context.config.set("ocr.engine", "local")
        self.context.config.save()

    # -- drag & drop -------------------------------------------------------
    def dragEnterEvent(self, event: QDragEnterEvent) -> None:  # noqa: N802
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event: QDropEvent) -> None:  # noqa: N802
        paths = [
            url.toLocalFile()
            for url in event.mimeData().urls()
            if url.isLocalFile() and url.toLocalFile().lower().endswith(tuple(IMAGE_SUFFIXES))
        ]
        if paths:
            self.add_paths(paths)
            event.acceptProposedAction()

    # -- recognition -------------------------------------------------------
    def start_recognition(self) -> None:
        if self._busy:
            return
        paths = self.image_paths()
        if not paths:
            return
        engine = str(self.engine_combo.currentData() or "local")
        ocr_settings = self.context.config.ocr_settings()
        mode = "handwriting"
        if engine.startswith("baidu:"):
            mode = engine.split(":", 1)[1]
            if not ocr_settings.get("api_key") or not ocr_settings.get("secret_key"):
                show_error(
                    self,
                    "尚未配置百度 OCR",
                    "云端识别已启用，但还没有填写 API Key 与 Secret Key。"
                    "请到「设置 → 手写 OCR → 云端 OCR」填写，或切回本地引擎。",
                )
                return
        else:
            engine = "local"
            try:
                from ..ppocr import PPOCREngine
            except ImportError as exc:
                show_error(
                    self,
                    "本地识别不可用",
                    f"缺少本地识别依赖：{exc}\n请安装 onnxruntime 与 numpy 后重启。",
                )
                return
            missing = PPOCREngine(self.context.config.ocr_model_dir).missing_files()
            if missing:
                show_error(
                    self,
                    "本地手写模型未安装",
                    "缺少模型文件：" + "、".join(missing)
                    + f"\n模型目录：{self.context.config.ocr_model_dir}\n\n"
                    "本地识别离线运行，请确认 det.onnx、rec.onnx 与 ppocr_keys.txt 完整。"
                    "缺失时可重新运行 scripts/fetch_ocr_models.py。",
                )
                return
        filter_stopwords = self.filter_check.isChecked()
        self.context.config.set("ui.filter_stopwords", filter_stopwords)
        self.context.config.save()
        db = self.context.dictdb()
        book = self.context.current_book()

        def job(emit_progress):
            if engine == "local":
                from ..ppocr import PPOCREngine

                recognizer = PPOCREngine(
                    self.context.config.ocr_model_dir,
                    threads=int(self.context.config.get("ocr.local.threads", 4) or 4),
                )
                recognize = recognizer.recognize_file
            else:
                client = BaiduOCRClient(
                    str(ocr_settings.get("api_key") or ""),
                    str(ocr_settings.get("secret_key") or ""),
                    app_id=str(ocr_settings.get("app_id") or ""),
                    mode=mode,
                    detect_direction=bool(ocr_settings.get("detect_direction", True)),
                    timeout=float(ocr_settings.get("timeout") or 45),
                )
                recognize = client.recognize_file
            words: list[str] = []
            failures: list[str] = []
            line_count = 0
            pages: list[list] = []
            for index, path in enumerate(paths, start=1):
                emit_progress(index - 1, len(paths), path)
                try:
                    lines = recognize(path)
                except OcrError as exc:
                    failures.append(f"{path.rsplit('/', 1)[-1]}: {exc}")
                    continue
                line_count += len(lines)
                pages.append(lines)
                text = "\n".join(line.words for line in lines)
                words.extend(extract_words(text, filter_stopwords=filter_stopwords))
                emit_progress(index, len(paths), path)
            if not words and failures:
                raise OcrError("所有图片都识别失败：\n" + "\n".join(failures[:3]))

            # Phrases are matched per page so two-column layouts keep their
            # geometry; the index is loaded lazily and empties out gracefully.
            phrase_index = self.context.phrase_index()
            phrase_hits = []
            seen_phrases: set[str] = set()
            for page in pages:
                for hit in phrase_index.collect(page):
                    key = hit.word.lower()
                    if key in seen_phrases:
                        continue
                    seen_phrases.add(key)
                    phrase_hits.append(hit)
                # Dictionary-style collocations ("pair sb with sth") keep the
                # placeholders in the candidate even though the head phrase is
                # "pair with".
                for line in page:
                    hit = placeholder_phrase_hit(
                        phrase_index, getattr(line, "words", "") or ""
                    )
                    if hit is None:
                        continue
                    key = hit.word.lower()
                    if key in seen_phrases:
                        continue
                    seen_phrases.add(key)
                    phrase_hits.append(hit)

            rows: list[dict] = []
            seen: set[str] = set()
            for word in words:
                if word.lower() in seen:
                    continue
                seen.add(word.lower())
                entry = db.lookup(word)
                if entry is not None and not _plausible_hit(entry, word):
                    # lookup() also tries a stripped search key, which can map
                    # a misread ("compoer") onto an unrelated short word
                    # ("compo").  Only trust hits that are the word itself, an
                    # inflected form, or a multi-word phrase.
                    entry = None
                if entry is None:
                    # OCR often glues neighbouring words together
                    # ("liveperformance"); recover the dictionary parts before
                    # falling back to an English-only candidate.
                    parts = db.split_compound(word)
                    if parts:
                        for part in parts:
                            key = part.lower()
                            if key in STOPWORDS:
                                # Function words from the split ("prior to")
                                # are noise in a personal wordbook.
                                continue
                            if key in seen:
                                continue
                            seen.add(key)
                            sub = db.lookup(part)
                            if sub is None:
                                continue
                            sub_in_book = bool(book and book.has(sub.word))
                            rows.append(
                                {
                                    "word": sub.word,
                                    "phonetic": sub.phonetic,
                                    "translation": sub.translation,
                                    "tag": sub.tag,
                                    "status": "known" if sub_in_book else "new",
                                    "checked": not sub_in_book,
                                    "split_from": word,
                                }
                            )
                        continue
                    rows.append(
                        {
                            "word": word,
                            "phonetic": "",
                            "translation": "",
                            "tag": "",
                            "status": "missing",
                            "checked": False,
                            "english_only": True,
                        }
                    )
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
            rows.sort(key=lambda row: (row["status"] != "new", row["word"].lower()))

            phrase_rows: list[dict] = []
            for hit in phrase_hits:
                in_book = bool(book and book.has(hit.word))
                phrase_rows.append(
                    {
                        "word": hit.word,
                        "phonetic": "",
                        "translation": hit.translation,
                        "tag": hit.tag,
                        "core": hit.core,
                        "status": "known" if in_book else "new",
                        "checked": not in_book,
                    }
                )
            phrase_rows.sort(
                key=lambda row: (row["status"] != "new", row["word"].lower())
            )
            return {
                "rows": rows,
                "phrase_rows": phrase_rows,
                "images": len(paths),
                "failed": failures,
                "lines": line_count,
                "words": len(seen),
                "phrases": len(phrase_rows),
            }

        self.progress.setRange(0, len(paths))
        self.progress.setValue(0)
        self.progress.show()
        self.start_btn.setEnabled(False)
        self.status.setText("正在识别…")
        worker = OcrWorker(job, self)
        self._worker = worker
        worker.progress.connect(self._on_progress)
        worker.ok.connect(self._on_done)
        worker.fail.connect(self._on_failed)
        worker.finished.connect(lambda: setattr(self, "_worker", None))
        worker.start()

    def _on_progress(self, done: int, total: int, path: str) -> None:
        self.progress.setRange(0, total)
        self.progress.setValue(done)
        if 0 < done <= total:
            self.status.setText(f"已识别 {done}/{total}：{path.rsplit('/', 1)[-1]}")

    def _on_done(self, result) -> None:
        self.progress.hide()
        self.start_btn.setEnabled(True)
        rows = result["rows"]
        phrase_rows = result.get("phrase_rows") or []
        self.table.set_candidates(rows)
        self.phrase_table.set_candidates(phrase_rows)
        new_count = sum(
            1 for row in rows if row.get("status") in ("new", "missing")
        )
        new_phrases = sum(1 for row in phrase_rows if row.get("status") == "new")
        message = (
            f"识别 {result['images']} 张图片、{result['lines']} 行文本，得到 "
            f"{result['words']} 个单词、{len(phrase_rows)} 个词组；"
            f"{new_count} 个单词、{new_phrases} 个词组可加入当前词库"
        )
        if result["failed"]:
            message += f"（{len(result['failed'])} 张失败）"
        self.status.setText(
            f"识别完成 · 共 {len(rows)} 个单词、{len(phrase_rows)} 个词组"
        )
        self.words_status.setText(message)
        if result["failed"]:
            self.words_status.setToolTip("\n".join(result["failed"]))
        if phrase_rows:
            self.phrase_status.setText(
                f"词组候选 {len(phrase_rows)} 个，"
                f"{new_phrases} 个可加入「{self.context.current_name()}」"
            )
        else:
            self.phrase_status.setText("本次没有匹配到词组")

    def _on_failed(self, message: str) -> None:
        self.progress.hide()
        self.start_btn.setEnabled(True)
        self.status.setText("识别失败")
        show_error(self, "识别失败", message)

    # -- word list ---------------------------------------------------------
    def open_word_list(self) -> None:
        rows = self.table.all_rows()
        if not rows:
            self.words_status.setText("识别结果还是空的，先识别一些单词")
            return
        dialog = WordListDialog(
            self.context,
            kind="ocr",
            title="识别词表",
            ocr_rows=rows,
            parent=self,
        )
        dialog.exec()

    # -- adding ------------------------------------------------------------
    def add_selected(self) -> None:
        rows = self.table.checked_rows()
        if not rows:
            self.words_status.setText("请先勾选要加入的单词")
            return
        try:
            added, skipped = self.context.add_entries(rows, SOURCE_OCR)
        except Exception as exc:  # noqa: BLE001
            show_error(self, "加入失败", str(exc))
            return
        if added:
            self.table.update_statuses({word: "added" for word in added})
        message = f"已加入 {len(added)} 个单词到「{self.context.current_name()}」"
        if skipped:
            message += f"，{len(skipped)} 个已存在"
        self.words_status.setText(message)

    def add_selected_phrases(self) -> None:
        rows = self.phrase_table.checked_rows()
        if not rows:
            self.phrase_status.setText("请先勾选要加入的词组")
            return
        try:
            added, skipped = self.context.add_entries(rows, SOURCE_OCR)
        except Exception as exc:  # noqa: BLE001
            show_error(self, "加入失败", str(exc))
            return
        if added:
            self.phrase_table.update_statuses({word: "added" for word in added})
        message = f"已加入 {len(added)} 个词组到「{self.context.current_name()}」"
        if skipped:
            message += f"，{len(skipped)} 个已存在"
        self.phrase_status.setText(message)

    def add_manual(self) -> None:
        text = self.manual_edit.text().strip()
        if not text:
            return
        words = [part for part in re.split(r"[,\s;，、]+", text) if part]
        rows: list[dict] = []
        missing: list[str] = []
        try:
            db = self.context.dictdb()
        except FileNotFoundError as exc:
            show_error(self, "词典不可用", str(exc))
            return
        for word in words:
            entry = db.lookup(word)
            if entry is None:
                missing.append(word)
                rows.append({"word": word, "source": SOURCE_MANUAL})
            else:
                data = entry.to_plain_dict()
                data["source"] = SOURCE_MANUAL
                rows.append(data)
        try:
            added, skipped = self.context.add_entries(rows, SOURCE_MANUAL)
        except Exception as exc:  # noqa: BLE001
            show_error(self, "加入失败", str(exc))
            return
        self.manual_edit.clear()
        message = f"已手动加入 {len(added)} 个单词"
        if skipped:
            message += f"，{len(skipped)} 个已存在"
        if missing:
            message += f"（{len(missing)} 个未收录：{', '.join(missing[:4])}）"
        self.words_status.setText(message)
