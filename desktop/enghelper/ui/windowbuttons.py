"""Breeze-style minimise / maximise / close buttons for the frameless title row."""

from __future__ import annotations

from PyQt6.QtCore import QPointF, QRectF, QSize, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPixmap
from PyQt6.QtWidgets import QAbstractButton, QHBoxLayout, QStyle, QWidget

HIT_SIZE = QSize(32, 28)
ICON_SIZE = 16
HOVER_DIAMETER = 26

BUTTON_GAP = 6
GEAR_GAP = 12

ICON_COLOR = QColor("#3f4b5b")
HOVER_BACKGROUND = QColor(15, 23, 42, 22)
PRESSED_BACKGROUND = QColor(15, 23, 42, 40)
CLOSE_HOVER = QColor("#da4453")
CLOSE_PRESSED = QColor("#c03645")
FALLBACK_ICONS = {
    "window-minimize": QStyle.StandardPixmap.SP_TitleBarMinButton,
    "window-maximize": QStyle.StandardPixmap.SP_TitleBarMaxButton,
    "window-restore": QStyle.StandardPixmap.SP_TitleBarNormalButton,
    "window-close": QStyle.StandardPixmap.SP_TitleBarCloseButton,
}


def _icon(name: str) -> QIcon:
    icon = QIcon.fromTheme(name)
    if not icon.isNull():
        return icon
    pixmap = FALLBACK_ICONS.get(name)
    if pixmap is None:
        return QIcon()
    from PyQt6.QtWidgets import QApplication

    style = QApplication.style()
    return style.standardIcon(pixmap) if style is not None else QIcon()


def _tinted(icon: QIcon, color: QColor, size: int = ICON_SIZE) -> QPixmap:
    pixmap = icon.pixmap(QSize(size, size))
    if pixmap.isNull():
        return pixmap
    painter = QPainter(pixmap)
    painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceIn)
    painter.fillRect(pixmap.rect(), color)
    painter.end()
    return pixmap


class WindowButton(QAbstractButton):
    """A flat icon button with a circular hover disc (Breeze metrics)."""

    def __init__(self, icon_name: str, tooltip: str, danger: bool = False, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._icon_name = icon_name
        self._icon = _icon(icon_name)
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
        self._icon = _icon(name)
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
            radius = HOVER_DIAMETER / 2.0
            path = QPainterPath()
            path.addEllipse(QPointF(center), radius, radius)
            painter.fillPath(path, background)

        color = self._accent(hovered)
        pixmap = _tinted(self._icon, color)
        if not pixmap.isNull():
            target = QRectF(
                center.x() - ICON_SIZE / 2.0,
                center.y() - ICON_SIZE / 2.0,
                ICON_SIZE,
                ICON_SIZE,
            )
            painter.drawPixmap(target.toRect(), pixmap)
        painter.end()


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
