"""Breeze-style minimise / maximise / close buttons for the frameless title row."""

from __future__ import annotations

from PyQt6.QtCore import QPointF, QRectF, QSize, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QPainter, QPainterPath, QPen
from PyQt6.QtWidgets import QAbstractButton, QHBoxLayout, QWidget

HIT_SIZE = QSize(32, 28)
ICON_BOX = 12.0
HOVER_DIAMETER = 26

BUTTON_GAP = 6
GEAR_GAP = 12

ICON_COLOR = QColor("#3f4b5b")
HOVER_BACKGROUND = QColor(15, 23, 42, 22)
PRESSED_BACKGROUND = QColor(15, 23, 42, 40)
CLOSE_HOVER = QColor("#da4453")
CLOSE_PRESSED = QColor("#c03645")


class WindowButton(QAbstractButton):
    """A flat icon button with a circular hover disc (Breeze metrics)."""

    def __init__(self, icon_name: str, tooltip: str, danger: bool = False, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._icon_name = icon_name
        self._danger = danger
        self._inactive = False
        self.setFixedSize(HIT_SIZE)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setCursor(Qt.CursorShape.ArrowCursor)
        # No hover tooltip: the glyphs are self-explanatory and the default
        # black tooltip box looks out of place in the title row.
        self.setAccessibleName(tooltip)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)

    def set_icon_name(self, name: str) -> None:
        if name == self._icon_name:
            return
        self._icon_name = name
        self.update()

    def set_inactive(self, inactive: bool) -> None:
        if inactive == self._inactive:
            return
        self._inactive = inactive
        self.update()

    def _accent(self, hovered: bool) -> QColor:
        # The close glyph turns white only on the red hover disc.
        if self._danger and hovered:
            return QColor("#ffffff")
        return ICON_COLOR

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setOpacity(0.6 if self._inactive else 1.0)

        rect = QRectF(self.rect())
        center = rect.center()
        hovered = self.underMouse() and self.isEnabled()
        pressed = self.isDown() and hovered

        if hovered:
            if self._danger:
                background = CLOSE_PRESSED if pressed else CLOSE_HOVER
            else:
                background = PRESSED_BACKGROUND if pressed else HOVER_BACKGROUND
            path = QPainterPath()
            path.addEllipse(QPointF(center), HOVER_DIAMETER / 2.0, HOVER_DIAMETER / 2.0)
            painter.fillPath(path, background)

        color = self._accent(hovered)
        self._paint_glyph(painter, center, color)
        painter.end()

    def _paint_glyph(self, painter: QPainter, center: QPointF, color: QColor) -> None:
        """Draw the Breeze window-control glyph ourselves.

        Qt themes are unreliable here: this KF6 Breeze build aliases
        ``window-minimize`` to ``go-down`` and ``window-maximize`` to
        ``go-up``, which rendered chevrons instead of a bar and a square.
        """
        pen = QPen(color, 1.4)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)

        half = ICON_BOX / 2.0
        left = center.x() - half
        right = center.x() + half
        top = center.y() - half
        bottom = center.y() + half

        if self._icon_name == "window-close":
            painter.drawLine(QPointF(left + 1, top + 1), QPointF(right - 1, bottom - 1))
            painter.drawLine(QPointF(right - 1, top + 1), QPointF(left + 1, bottom - 1))
        elif self._icon_name == "window-minimize":
            y = center.y() + half - 1.2
            painter.drawLine(QPointF(left + 1.4, y), QPointF(right - 1.4, y))
        elif self._icon_name == "window-restore":
            offset = 2.6
            painter.drawRect(QRectF(left + 0.6, top + 0.6, ICON_BOX - offset - 1.2, ICON_BOX - offset - 1.2))
            painter.drawRect(
                QRectF(left + 0.6 + offset, top + 0.6 + offset, ICON_BOX - offset - 1.2, ICON_BOX - offset - 1.2)
            )
        else:  # window-maximize
            painter.drawRoundedRect(
                QRectF(left + 1.2, top + 1.2, ICON_BOX - 2.4, ICON_BOX - 2.4), 1.2, 1.2
            )


class WindowButtons(QWidget):
    minimize_requested = pyqtSignal()
    maximize_requested = pyqtSignal()
    close_requested = pyqtSignal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(BUTTON_GAP)
        self.minimize_button = WindowButton("window-minimize", "最小化")
        self.maximize_button = WindowButton("window-maximize", "最大化")
        self.close_button = WindowButton("window-close", "关闭", danger=True)
        for button in (self.minimize_button, self.maximize_button, self.close_button):
            layout.addWidget(button, 0, Qt.AlignmentFlag.AlignVCenter)
        self.minimize_button.clicked.connect(self.minimize_requested)
        self.maximize_button.clicked.connect(self.maximize_requested)
        self.close_button.clicked.connect(self.close_requested)
        self.setFixedHeight(HIT_SIZE.height())
        self.set_inactive(False)

    def set_maximized(self, maximized: bool) -> None:
        self.maximize_button.set_icon_name("window-restore" if maximized else "window-maximize")
        self.maximize_button.setAccessibleName("还原" if maximized else "最大化")

    def set_inactive(self, inactive: bool) -> None:
        for button in (self.minimize_button, self.maximize_button, self.close_button):
            button.set_inactive(inactive)
