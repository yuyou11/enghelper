"""Read-only monthly check-in calendar, mirroring the mobile account page.

The phone writes the records (one entry per day) and syncs them through the
cloud account; the desktop only renders them.
"""

from __future__ import annotations

import calendar
from datetime import date, datetime, timedelta

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QColor, QFont, QPainter, QPen
from PyQt6.QtWidgets import QWidget

CHECKIN_START = "2026-11-23"

# Check-ins roll over at 04:00 local time, matching the phone: a session that
# ends at 01:30 still counts for the previous day, so the calendar's "today"
# must not jump at midnight either.
CHECKIN_DAY_START_HOUR = 4


def checkin_today(now: datetime | None = None) -> date:
    """Local date that check-ins currently belong to (04:00 rollover)."""
    moment = now or datetime.now()
    day = moment.date()
    if moment.hour < CHECKIN_DAY_START_HOUR:
        day -= timedelta(days=1)
    return day

DONE_COLOR = QColor("#2563eb")
DONE_PERFECT_COLOR = QColor("#22c55e")
MISSED_COLOR = QColor("#ef4444")
OUT_COLOR = QColor("#dde4ec")
TODAY_TODO_COLOR = QColor("#0f172a")
TEXT_COLOR = QColor("#0f172a")
MUTED_COLOR = QColor("#64748b")
FAINT_COLOR = QColor("#94a3b8")
LINE_COLOR = QColor("#e5e7eb")

WEEKDAYS = ("日", "一", "二", "三", "四", "五", "六")

MARGIN = 18
DOT_RADIUS = 6.5
TODAY_RADIUS = 9.75
CELL_HEIGHT = 38
HEADER_HEIGHT = 58
WEEKDAY_HEIGHT = 20
LEGEND_HEIGHT = 30


class CheckinCalendar(QWidget):
    """A month of dots: blue = checked in, red = missed, grey = out of range."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._days: dict[str, int] = {}
        self._perfect: set[str] = set()
        today = checkin_today()
        self._year = today.year
        self._month = today.month
        self._arrow_left = QRectF()
        self._arrow_right = QRectF()
        self._cells: list[tuple[QRectF, str]] = []
        self.setMouseTracking(True)
        self.setMinimumHeight(
            HEADER_HEIGHT + WEEKDAY_HEIGHT + 6 * CELL_HEIGHT + LEGEND_HEIGHT + 8
        )
        self.setCursor(Qt.CursorShape.ArrowCursor)

    # -- data ---------------------------------------------------------------
    def set_days(self, days: dict) -> None:
        parsed: dict[str, int] = {}
        perfect: set[str] = set()
        for key, value in (days or {}).items():
            text = str(key or "")
            if len(text) != 10 or text[4] != "-" or text[7] != "-":
                continue
            try:
                date.fromisoformat(text)
            except ValueError:
                continue
            count = value.get("count") if isinstance(value, dict) else value
            try:
                parsed[text] = max(0, int(count or 0))
            except (TypeError, ValueError):
                parsed[text] = 0
            if isinstance(value, dict) and value.get("perfect") is True:
                perfect.add(text)
        self._days = parsed
        self._perfect = perfect
        self.update()

    @property
    def days(self) -> dict[str, int]:
        return dict(self._days)

    @property
    def perfect_days(self) -> set[str]:
        return set(self._perfect)

    def month_stats(self) -> tuple[int, int]:
        prefix = f"{self._year:04d}-{self._month:02d}-"
        keys = [key for key in self._days if key.startswith(prefix)]
        return len(keys), sum(self._days[key] for key in keys)

    # -- month navigation ---------------------------------------------------
    def _shift_month(self, delta: int) -> None:
        index = self._year * 12 + (self._month - 1) + delta
        today = checkin_today()
        limit = today.year * 12 + (today.month - 1)
        index = min(limit, index)
        self._year, self._month = divmod(index, 12)
        self._month += 1
        self.update()

    # -- painting -----------------------------------------------------------
    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(self.rect())

        title_font = QFont(self.font())
        title_font.setPointSizeF(12.5)
        title_font.setBold(True)
        small = QFont(self.font())
        small.setPointSizeF(9.0)
        tiny = QFont(self.font())
        tiny.setPointSizeF(8.0)

        # header: ‹ 2026年11月 › + stats
        painter.setFont(title_font)
        painter.setPen(TEXT_COLOR)
        title = f"{self._year}年{self._month}月"
        painter.drawText(
            QRectF(rect.left(), 6, rect.width(), 26),
            Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter,
            title,
        )
        painter.setFont(tiny)
        painter.setPen(MUTED_COLOR)
        checked, words = self.month_stats()
        painter.drawText(
            QRectF(rect.left(), 30, rect.width(), 18),
            Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter,
            f"打卡 {checked} 天 · 记词 {words} 个",
        )

        arrow_font = QFont(self.font())
        arrow_font.setPointSizeF(15.0)
        painter.setFont(arrow_font)
        self._arrow_left = QRectF(rect.left() + 6, 4, 28, 28)
        self._arrow_right = QRectF(rect.right() - 34, 4, 28, 28)
        painter.setPen(MUTED_COLOR)
        painter.drawText(self._arrow_left, Qt.AlignmentFlag.AlignCenter, "‹")
        at_latest = (self._year, self._month) >= (checkin_today().year, checkin_today().month)
        painter.setPen(QColor("#cbd5e1") if at_latest else MUTED_COLOR)
        painter.drawText(self._arrow_right, Qt.AlignmentFlag.AlignCenter, "›")

        # weekday row
        cell_width = (rect.width() - 2 * MARGIN) / 7.0
        painter.setFont(tiny)
        painter.setPen(MUTED_COLOR)
        for index, label in enumerate(WEEKDAYS):
            cell = QRectF(MARGIN + index * cell_width, HEADER_HEIGHT, cell_width, WEEKDAY_HEIGHT)
            painter.drawText(cell, Qt.AlignmentFlag.AlignCenter, label)

        # grid
        today = checkin_today()
        today_key = today.isoformat()
        first_weekday, days_in_month = calendar.monthrange(self._year, self._month)
        rows = (first_weekday + days_in_month + 6) // 7
        self._cells = []
        grid_top = HEADER_HEIGHT + WEEKDAY_HEIGHT + 6
        painter.setFont(tiny)
        for day in range(1, days_in_month + 1):
            slot = first_weekday + day - 1
            row, column = divmod(slot, 7)
            key = f"{self._year:04d}-{self._month:02d}-{day:02d}"
            cell = QRectF(
                MARGIN + column * cell_width,
                grid_top + row * CELL_HEIGHT,
                cell_width,
                CELL_HEIGHT,
            )
            self._cells.append((cell, key))
            is_today = key == today_key
            in_range = CHECKIN_START <= key <= today_key
            checked_here = key in self._days
            perfect_here = key in self._perfect
            center_x = cell.center().x()
            dot_center = QPointF(center_x, cell.top() + 13)

            if is_today:
                radius = TODAY_RADIUS
                if checked_here and perfect_here:
                    color = DONE_PERFECT_COLOR
                elif checked_here:
                    color = DONE_COLOR
                else:
                    color = TODAY_TODO_COLOR
                halo = QColor(color)
                halo.setAlpha(36)
                painter.setBrush(halo)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.drawEllipse(dot_center, radius + 4, radius + 4)
                label_color = TEXT_COLOR if checked_here else TODAY_TODO_COLOR
            elif in_range:
                radius = DOT_RADIUS
                if perfect_here:
                    color = DONE_PERFECT_COLOR
                elif checked_here:
                    color = DONE_COLOR
                else:
                    color = MISSED_COLOR
                label_color = FAINT_COLOR
            else:
                radius = DOT_RADIUS
                color = OUT_COLOR
                label_color = QColor("#c3ccd8")

            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(color)
            painter.drawEllipse(dot_center, radius, radius)

            painter.setPen(label_color)
            painter.drawText(
                QRectF(cell.left(), cell.top() + 23, cell.width(), 14),
                Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter,
                str(day),
            )

        # legend
        legend_top = rect.bottom() - LEGEND_HEIGHT + 6
        painter.setPen(QPen(LINE_COLOR, 1))
        painter.drawLine(
            QPointF(MARGIN, legend_top - 4),
            QPointF(rect.right() - MARGIN, legend_top - 4),
        )
        painter.setFont(small)
        x = MARGIN
        for color, label in (
            (DONE_COLOR, "打卡"),
            (DONE_PERFECT_COLOR, "全部记住"),
            (MISSED_COLOR, "未打卡"),
            (TODAY_TODO_COLOR, "今天未打卡"),
            (OUT_COLOR, "统计外"),
        ):
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(color)
            painter.drawEllipse(QPointF(x + 5, legend_top + 9), 5, 5)
            painter.setPen(MUTED_COLOR)
            painter.drawText(
                QRectF(x + 14, legend_top, 90, 18),
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                label,
            )
            x += 14 + painter.fontMetrics().horizontalAdvance(label) + 18
        painter.end()

    # -- interaction --------------------------------------------------------
    def mousePressEvent(self, event) -> None:  # noqa: N802
        point = event.position()
        if self._arrow_left.contains(point):
            self._shift_month(-1)
            event.accept()
            return
        if self._arrow_right.contains(point):
            self._shift_month(1)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        point = event.position()
        for cell, key in self._cells:
            if cell.contains(point):
                count = self._days.get(key)
                if count is None:
                    self.setToolTip(f"{key} · 未打卡")
                elif key in self._perfect:
                    self.setToolTip(f"{key} · 已打卡 {count} 词 · 全部记住")
                else:
                    self.setToolTip(f"{key} · 已打卡 {count} 词")
                break
        else:
            self.setToolTip("")
        super().mouseMoveEvent(event)
