"""Full-window flashcard practice for the current wordbook.

The overlay covers the whole client area (menu bar and status bar included),
shows one unmastered word at a time and writes the mastered flag back to the
wordbook.  A round never repeats a word.
"""

from __future__ import annotations

import random
import re
from dataclasses import dataclass

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QKeySequence, QShortcut
from PyQt6.QtWidgets import (
    QApplication,
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from ..wordbook import Wordbook
from .context import AppContext
from .widgets import format_tags

POS_RE = re.compile(
    r"^(n|v|vt|vi|a|adj|ad|adv|prep|conj|pron|num|art|int|aux|abbr|pl|suff|pref)\.\s*",
    re.IGNORECASE,
)

STYLE = """
#reciteOverlay { background: #f6f8fc; }
#reciteClose {
    background: transparent; border: none; border-radius: 18px;
    color: #6b7280; font-size: 15pt; font-weight: 600;
}
#reciteClose:hover { background: #e8edf5; color: #111827; }
#reciteTitle { font-size: 14pt; font-weight: 700; color: #111827; }
#reciteBook { color: #6b7280; font-size: 10pt; }
#reciteEyebrow { color: #2563eb; font-size: 10pt; font-weight: 600; }
#reciteHeading { font-size: 23pt; font-weight: 700; color: #111827; }
#reciteSub { color: #6b7280; font-size: 11pt; }
#reciteHint { color: #9ca3af; font-size: 9.5pt; }
QPushButton#reciteMode {
    background: #ffffff; border: 1px solid #dbe3ee; border-radius: 16px;
}
QPushButton#reciteMode:hover {
    background: #f8faff; border: 1px solid #2563eb;
}
QLabel#reciteModeTitle { font-size: 16pt; font-weight: 700; color: #111827; }
QLabel#reciteModeSub { font-size: 10pt; color: #6b7280; }
QCheckBox#recitePos { color: #4b5563; font-size: 10.5pt; spacing: 8px; }
QLabel#reciteCaption { color: #6b7280; font-size: 10.5pt; }
QLabel#recitePrompt { color: #111827; }
QLabel#recitePhonetic { color: #6b7280; font-size: 13pt; }
QFrame#reciteAnswerCard {
    background: #f8faff; border: 1px solid #dbeafe; border-radius: 16px;
}
QLabel#reciteAnswerWord { color: #1d4ed8; }
QProgressBar#reciteProgress {
    background: #e5e7eb; border: none; border-radius: 0; min-height: 6px;
    max-height: 6px;
}
QProgressBar#reciteProgress::chunk { background: #2563eb; border-radius: 0; }
QPushButton#reciteForgot, QPushButton#reciteWrong {
    background: #ffffff; border: 1px solid #fca5a5; border-radius: 12px;
    color: #b91c1c; padding: 13px 40px; font-size: 12.5pt; font-weight: 600;
}
QPushButton#reciteForgot:hover, QPushButton#reciteWrong:hover { background: #fef2f2; }
QPushButton#reciteRemembered, QPushButton#reciteNext {
    background: #2563eb; border: none; border-radius: 12px; color: #ffffff;
    padding: 14px 40px; font-size: 12.5pt; font-weight: 600;
}
QPushButton#reciteRemembered:hover, QPushButton#reciteNext:hover { background: #1d4ed8; }
QPushButton#reciteCorrect {
    background: #059669; border: none; border-radius: 12px; color: #ffffff;
    padding: 14px 40px; font-size: 12.5pt; font-weight: 600;
}
QPushButton#reciteCorrect:hover { background: #047857; }
QLabel#reciteCelebrate { font-size: 46pt; }
QLabel#reciteEndTitle { font-size: 23pt; font-weight: 700; color: #111827; }
QLabel#reciteEndBook { color: #6b7280; font-size: 11pt; }
QFrame#reciteStatCard {
    background: #ffffff; border: 1px solid #e5e7eb; border-radius: 14px;
}
QLabel#reciteStatNumber { font-size: 30pt; font-weight: 700; color: #2563eb; }
QLabel#reciteStatLabel { color: #6b7280; font-size: 10pt; }
QPushButton#reciteExit {
    background: #ffffff; border: 1px solid #d1d5db; border-radius: 10px;
    color: #374151; padding: 12px 32px; font-size: 11.5pt;
}
QPushButton#reciteExit:hover { background: #f9fafb; }
QPushButton#reciteAgain {
    background: #2563eb; border: none; border-radius: 10px; color: #ffffff;
    padding: 12px 32px; font-size: 11.5pt; font-weight: 600;
}
QPushButton#reciteAgain:hover { background: #1d4ed8; }
"""


@dataclass
class ReciteItem:
    """One word prepared for a practice round."""

    word: str
    phonetic: str = ""
    translation: str = ""
    tag: str = ""
    rank: int = 0
    pos: str = ""

    @property
    def clean_translation(self) -> str:
        lines: list[str] = []
        for line in (self.translation or "").splitlines():
            text = POS_RE.sub("", line.strip()).strip()
            if text:
                lines.append(text)
        return "\n".join(lines) or "暂无释义"

    @property
    def frequency(self) -> tuple[str, str]:
        """Return (label, level) with the same thresholds as the mobile app."""
        if 0 < self.rank <= 10_000:
            return "高", "high"
        if 0 < self.rank <= 30_000:
            return "中", "medium"
        return "低", "low"


def part_of_speech(translation: str) -> str:
    tags: list[str] = []
    for line in (translation or "").splitlines():
        match = POS_RE.match(line.strip())
        if not match:
            continue
        tag = match.group(1).lower() + "."
        if tag not in tags:
            tags.append(tag)
    return "/".join(tags)


class ModeCard(QPushButton):
    """Large clickable card used for the 记英文 / 记中文 choice."""

    def __init__(self, title: str, subtitle: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("reciteMode")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMinimumSize(270, 158)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(8)
        layout.addStretch(1)
        title_label = QLabel(title)
        title_label.setObjectName("reciteModeTitle")
        title_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        subtitle_label = QLabel(subtitle)
        subtitle_label.setObjectName("reciteModeSub")
        subtitle_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        subtitle_label.setWordWrap(True)
        for label in (title_label, subtitle_label):
            # Let clicks fall through to the button itself.
            label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        layout.addWidget(title_label)
        layout.addWidget(subtitle_label)
        layout.addStretch(1)


class ReciteOverlay(QWidget):
    """Covers the main window and runs one flashcard round."""

    closed = pyqtSignal()

    def __init__(self, context: AppContext, book: Wordbook, parent: QWidget) -> None:
        super().__init__(parent)
        self.context = context
        self.book = book
        self.mode = "en"
        self.show_pos = False
        self.items: list[ReciteItem] = []
        self.index = 0
        self.remembered = 0
        self.revealed = False
        self.last_action = ""
        self._closed = False

        self.setObjectName("reciteOverlay")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setAutoFillBackground(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setStyleSheet(STYLE)
        self._build_ui()
        self._refresh_start()
        self._esc = QShortcut(QKeySequence("Escape"), self)
        self._esc.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self._esc.activated.connect(self.exit_recite)

    # -- construction ------------------------------------------------------
    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        self.progress = QProgressBar()
        self.progress.setObjectName("reciteProgress")
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.progress.setTextVisible(False)
        outer.addWidget(self.progress)

        body = QWidget()
        body_layout = QVBoxLayout(body)
        body_layout.setContentsMargins(34, 14, 34, 24)
        body_layout.setSpacing(14)
        outer.addWidget(body, 1)

        top_bar = QHBoxLayout()
        top_bar.setSpacing(10)
        self.close_btn = QPushButton("✕")
        self.close_btn.setObjectName("reciteClose")
        self.close_btn.setFixedSize(36, 36)
        self.close_btn.setToolTip("退出记词（Esc）")
        self.close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.close_btn.clicked.connect(self.exit_recite)
        self.top_label = QLabel("记词")
        self.top_label.setObjectName("reciteTitle")
        self.book_label = QLabel(self.book.name)
        self.book_label.setObjectName("reciteBook")
        top_bar.addWidget(self.close_btn)
        top_bar.addWidget(self.top_label)
        top_bar.addStretch(1)
        top_bar.addWidget(self.book_label)
        body_layout.addLayout(top_bar)

        self.stack = QStackedWidget()
        self.start_page = self._build_start_page()
        self.question_page = self._build_question_page()
        self.end_page = self._build_end_page()
        self.stack.addWidget(self.start_page)
        self.stack.addWidget(self.question_page)
        self.stack.addWidget(self.end_page)
        self.stack.setCurrentWidget(self.start_page)
        body_layout.addWidget(self.stack, 1)

    def _build_start_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(16)
        layout.addStretch(2)

        self.start_kicker = QLabel(self.book.name)
        self.start_kicker.setObjectName("reciteEyebrow")
        self.start_kicker.setAlignment(Qt.AlignmentFlag.AlignCenter)
        heading = QLabel("选择记词方式")
        heading.setObjectName("reciteHeading")
        heading.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.start_sub = QLabel()
        self.start_sub.setObjectName("reciteSub")
        self.start_sub.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.start_kicker)
        layout.addWidget(heading)
        layout.addWidget(self.start_sub)

        modes = QHBoxLayout()
        modes.setSpacing(22)
        modes.addStretch(1)
        self.en_btn = ModeCard("记英文", "看中文释义\n回忆英文单词和音标")
        self.zh_btn = ModeCard("记中文", "看英文单词和音标\n回忆中文释义")
        self.en_btn.clicked.connect(lambda: self.start_round("en"))
        self.zh_btn.clicked.connect(lambda: self.start_round("zh"))
        modes.addWidget(self.en_btn)
        modes.addWidget(self.zh_btn)
        modes.addStretch(1)
        layout.addLayout(modes)

        check_row = QHBoxLayout()
        check_row.addStretch(1)
        self.pos_check = QCheckBox("显示词性")
        self.pos_check.setObjectName("recitePos")
        check_row.addWidget(self.pos_check)
        check_row.addStretch(1)
        layout.addLayout(check_row)

        hint = QLabel("只记当前词库的未掌握单词，一轮内不会重复；记对后会标记为已掌握。")
        hint.setObjectName("reciteHint")
        hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        hint.setWordWrap(True)
        layout.addWidget(hint)
        layout.addStretch(3)
        return page

    def _build_question_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)
        layout.addStretch(1)

        self.caption = QLabel()
        self.caption.setObjectName("reciteCaption")
        self.caption.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.caption)

        self.prompt = QLabel()
        self.prompt.setObjectName("recitePrompt")
        self.prompt.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.prompt.setWordWrap(True)
        self.prompt.setMaximumWidth(940)
        layout.addWidget(self.prompt, 0, Qt.AlignmentFlag.AlignHCenter)

        self.prompt_extra = QLabel()
        self.prompt_extra.setObjectName("recitePhonetic")
        self.prompt_extra.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.prompt_extra, 0, Qt.AlignmentFlag.AlignHCenter)

        self.answer_frame = QFrame()
        self.answer_frame.setObjectName("reciteAnswerCard")
        self.answer_frame.setMaximumWidth(940)
        answer_layout = QVBoxLayout(self.answer_frame)
        answer_layout.setContentsMargins(26, 18, 26, 18)
        answer_layout.setSpacing(4)
        self.answer_word = QLabel()
        self.answer_word.setObjectName("reciteAnswerWord")
        self.answer_word.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.answer_word.setWordWrap(True)
        self.answer_extra = QLabel()
        self.answer_extra.setObjectName("recitePhonetic")
        self.answer_extra.setAlignment(Qt.AlignmentFlag.AlignCenter)
        answer_layout.addWidget(self.answer_word)
        answer_layout.addWidget(self.answer_extra)
        self.answer_frame.setVisible(False)
        layout.addWidget(self.answer_frame, 0, Qt.AlignmentFlag.AlignHCenter)

        self.meta_host = QWidget()
        self.meta_layout = QHBoxLayout(self.meta_host)
        self.meta_layout.setContentsMargins(0, 0, 0, 0)
        self.meta_layout.setSpacing(8)
        layout.addWidget(self.meta_host, 0, Qt.AlignmentFlag.AlignHCenter)
        layout.addStretch(2)

        actions = QHBoxLayout()
        actions.setSpacing(14)
        actions.addStretch(1)
        self.forgot_btn = self._action_button("我忘了", "reciteForgot")
        self.remembered_btn = self._action_button("我记得", "reciteRemembered")
        self.wrong_btn = self._action_button("记错了", "reciteWrong")
        self.correct_btn = self._action_button("记对了", "reciteCorrect")
        self.next_btn = self._action_button("下一个", "reciteNext")
        for button in (
            self.forgot_btn,
            self.remembered_btn,
            self.wrong_btn,
            self.correct_btn,
            self.next_btn,
        ):
            actions.addWidget(button)
        actions.addStretch(1)
        layout.addLayout(actions)

        self.forgot_btn.clicked.connect(lambda: self.reveal("forgot"))
        self.remembered_btn.clicked.connect(lambda: self.reveal("remembered"))
        self.wrong_btn.clicked.connect(self.next_word)
        self.correct_btn.clicked.connect(self.mark_correct)
        self.next_btn.clicked.connect(self.next_word)
        return page

    def _build_end_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)
        layout.addStretch(2)

        celebrate = QLabel("🎉")
        celebrate.setObjectName("reciteCelebrate")
        celebrate.setAlignment(Qt.AlignmentFlag.AlignCenter)
        title = QLabel("恭喜，已完成一轮记词")
        title.setObjectName("reciteEndTitle")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.end_book = QLabel()
        self.end_book.setObjectName("reciteEndBook")
        self.end_book.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(celebrate)
        layout.addWidget(title)
        layout.addWidget(self.end_book)

        stats = QHBoxLayout()
        stats.setSpacing(18)
        stats.addStretch(1)
        remembered_card, self.end_remembered = self._stat_card("本轮记住了")
        remaining_card, self.end_remaining = self._stat_card("剩余未掌握")
        stats.addWidget(remembered_card)
        stats.addWidget(remaining_card)
        stats.addStretch(1)
        layout.addLayout(stats)
        layout.addStretch(3)

        actions = QHBoxLayout()
        actions.setSpacing(14)
        actions.addStretch(1)
        self.exit_btn = QPushButton("退出记词")
        self.exit_btn.setObjectName("reciteExit")
        self.exit_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.exit_btn.clicked.connect(self.exit_recite)
        self.again_btn = QPushButton("再来一轮")
        self.again_btn.setObjectName("reciteAgain")
        self.again_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.again_btn.clicked.connect(self.restart)
        actions.addWidget(self.exit_btn)
        actions.addWidget(self.again_btn)
        actions.addStretch(1)
        layout.addLayout(actions)
        return page

    def _action_button(self, text: str, object_name: str) -> QPushButton:
        button = QPushButton(text)
        button.setObjectName(object_name)
        button.setMinimumWidth(170)
        button.setMinimumHeight(52)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setVisible(False)
        return button

    def _stat_card(self, label_text: str) -> tuple[QFrame, QLabel]:
        card = QFrame()
        card.setObjectName("reciteStatCard")
        card.setFixedSize(220, 132)
        layout = QVBoxLayout(card)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(0)
        number = QLabel("0")
        number.setObjectName("reciteStatNumber")
        number.setAlignment(Qt.AlignmentFlag.AlignCenter)
        label = QLabel(label_text)
        label.setObjectName("reciteStatLabel")
        label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(number)
        layout.addWidget(label)
        return card, number

    # -- round control -----------------------------------------------------
    def start_round(self, mode: str) -> None:
        self.mode = "zh" if mode == "zh" else "en"
        self.show_pos = self.pos_check.isChecked()
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            items = self._build_items()
        finally:
            QApplication.restoreOverrideCursor()
        if not items:
            QMessageBox.information(
                self,
                "记词",
                "当前词库没有未掌握的单词了，先添加单词或取消已掌握标记。",
            )
            self.stack.setCurrentWidget(self.start_page)
            self._refresh_start()
            return
        random.shuffle(items)
        self.items = items
        self.index = 0
        self.remembered = 0
        self.revealed = False
        self.last_action = ""
        self.progress.setRange(0, len(items))
        self.progress.setValue(1)
        self.stack.setCurrentWidget(self.question_page)
        self._render_question()

    def _build_items(self) -> list[ReciteItem]:
        seen: set[str] = set()
        items: list[ReciteItem] = []
        dictionary = None
        try:
            dictionary = self.context.dictdb()
        except Exception:  # noqa: BLE001 - practice still works from wordbook data
            dictionary = None

        for entry in self.book.entries:
            if entry.mastered:
                continue
            key = entry.key
            if not key or key in seen:
                continue
            seen.add(key)
            hit = None
            if dictionary is not None:
                try:
                    hit = dictionary.lookup(entry.word)
                except Exception:  # noqa: BLE001
                    hit = None
            translation = entry.translation or (hit.translation if hit else "")
            phonetic = entry.phonetic or (hit.phonetic if hit else "")
            tag = entry.tag or (hit.tag if hit else "")
            rank = (hit.frq or hit.bnc or 0) if hit else 0
            items.append(
                ReciteItem(
                    word=entry.word,
                    phonetic=phonetic,
                    translation=translation,
                    tag=tag,
                    rank=rank,
                    pos=part_of_speech(translation),
                )
            )
        return items

    def _refresh_start(self) -> None:
        count = sum(1 for entry in self.book.entries if not entry.mastered)
        self.start_kicker.setText(self.book.name)
        self.start_sub.setText(f"当前词库有 {count} 个未掌握单词")
        self.en_btn.setEnabled(count > 0)
        self.zh_btn.setEnabled(count > 0)
        self.top_label.setText("记词")
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.book_label.setText(self.book.name)

    # -- question ----------------------------------------------------------
    def _render_question(self) -> None:
        item = self.items[self.index]
        total = len(self.items)
        self.top_label.setText(f"第 {self.index + 1} / {total} 个")
        self.progress.setRange(0, total)
        self.progress.setValue(self.index + 1)
        self.caption.setText(
            "看中文释义，回忆英文单词和音标"
            if self.mode == "en"
            else "看英文单词和音标，回忆中文释义"
        )

        if self.mode == "en":
            self.prompt.setText(item.clean_translation)
            self.prompt.setStyleSheet(
                "font-size: 22pt; font-weight: 600; color: #111827;"
            )
            self.prompt_extra.setVisible(False)
            self.answer_word.setText(item.word)
            self.answer_word.setStyleSheet(
                "font-size: 38pt; font-weight: 700; color: #1d4ed8;"
            )
            self.answer_extra.setText(f"[{item.phonetic}]" if item.phonetic else "")
            self.answer_extra.setVisible(bool(item.phonetic))
        else:
            self.prompt.setText(item.word)
            self.prompt.setStyleSheet(
                "font-size: 40pt; font-weight: 700; color: #111827;"
            )
            self.prompt_extra.setText(f"[{item.phonetic}]" if item.phonetic else "")
            self.prompt_extra.setVisible(bool(item.phonetic))
            self.answer_word.setText(item.clean_translation)
            self.answer_word.setStyleSheet(
                "font-size: 22pt; font-weight: 600; color: #1d4ed8;"
            )
            self.answer_extra.setVisible(False)

        self.answer_frame.setVisible(self.revealed)
        self._render_meta(item)
        self._render_actions()

    def _render_meta(self, item: ReciteItem) -> None:
        self._clear_layout(self.meta_layout)
        self.meta_layout.addStretch(1)
        tag_text = format_tags(item.tag) or "无标签"
        self.meta_layout.addWidget(self._chip(f"标签 {tag_text}"))
        if self.show_pos and item.pos:
            self.meta_layout.addWidget(self._chip(f"词性 {item.pos}"))
        label, level = item.frequency
        colors = {
            "high": ("#166534", "#dcfce7"),
            "medium": ("#92400e", "#fef3c7"),
            "low": ("#6b7280", "#f3f4f6"),
        }
        fg, bg = colors[level]
        self.meta_layout.addWidget(self._chip(f"词频 {label}", fg=fg, bg=bg))
        self.meta_layout.addStretch(1)

    def _render_actions(self) -> None:
        for button in (
            self.forgot_btn,
            self.remembered_btn,
            self.wrong_btn,
            self.correct_btn,
            self.next_btn,
        ):
            button.setVisible(False)
        if not self.revealed:
            self.forgot_btn.setVisible(True)
            self.remembered_btn.setVisible(True)
        elif self.last_action == "forgot":
            self.next_btn.setVisible(True)
        else:
            self.wrong_btn.setVisible(True)
            self.correct_btn.setVisible(True)

    def _chip(self, text: str, *, fg: str = "#3730a3", bg: str = "#eef2ff") -> QLabel:
        label = QLabel(text)
        label.setStyleSheet(
            f"QLabel {{ background: {bg}; color: {fg}; border-radius: 10px;"
            " padding: 4px 10px; font-size: 9.5pt; }"
        )
        return label

    @staticmethod
    def _clear_layout(layout: QHBoxLayout) -> None:
        while layout.count():
            item = layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()

    # -- actions -----------------------------------------------------------
    def reveal(self, action: str) -> None:
        self.revealed = True
        self.last_action = action
        self._render_question()

    def next_word(self) -> None:
        self.index += 1
        if self.index >= len(self.items):
            self._show_end()
            return
        self.revealed = False
        self.last_action = ""
        self._render_question()

    def mark_correct(self) -> None:
        if not self.items:
            return
        item = self.items[self.index]
        if self.book.set_mastered(item.word, True):
            self.book.save()
            self.remembered += 1
            self.context.book_updated.emit()
        self.next_word()

    def _show_end(self) -> None:
        remaining = sum(1 for entry in self.book.entries if not entry.mastered)
        self.end_book.setText(self.book.name)
        self.end_remembered.setText(str(self.remembered))
        self.end_remaining.setText(str(remaining))
        self.top_label.setText("完成")
        self.progress.setRange(0, 100)
        self.progress.setValue(100)
        self.stack.setCurrentWidget(self.end_page)

    def restart(self) -> None:
        self.start_round(self.mode)

    def exit_recite(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._esc.setEnabled(False)
        self.hide()
        self.closed.emit()
