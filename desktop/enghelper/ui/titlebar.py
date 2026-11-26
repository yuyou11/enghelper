"""The tab row doubles as the title bar: drag, double-click, window menu."""

from __future__ import annotations

from PyQt6.QtCore import (
    QEasingCurve,
    QEvent,
    QObject,
    QPoint,
    QRectF,
    Qt,
    QVariantAnimation,
)
from PyQt6.QtGui import QColor, QContextMenuEvent, QMouseEvent, QPainter, QPainterPath, QPen
from PyQt6.QtWidgets import QApplication, QMenu, QTabBar, QTabWidget

CAPSULE_COLOR = QColor("#e8ecf2")
PILL_COLOR = QColor("#ffffff")
PILL_BORDER_COLOR = QColor(0, 0, 0, 15)
TAB_TEXT_COLOR = QColor("#5b6675")
TAB_ACTIVE_TEXT_COLOR = QColor("#1d4ed8")
PILL_ANIMATION_MS = 180
# The pill covers the tab's margin box; keep in sync with `QTabBar::tab`
# in ui/theme.py (`margin: 6px 2px`).
PILL_INSET = (2, 6, -2, -6)


class TitleTabBar(QTabBar):
    """QTabBar whose empty area behaves like a Breeze title bar.

    The selected-tab pill is painted here instead of by the stylesheet so it
    can slide between tabs.  Settings is a hidden page: while it is current no
    visible tab is selected, so the pill and its tab keep their highlight until
    settings are closed.
    """

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._press_pos: QPoint | None = None
        self._dragging = False
        self._pill_index: int | None = None
        self._pill_rect = QRectF()
        self._anim_from = QRectF()
        self._anim_to = QRectF()
        self._pill_anim = QVariantAnimation(self)
        self._pill_anim.setStartValue(0.0)
        self._pill_anim.setEndValue(1.0)
        self._pill_anim.setDuration(PILL_ANIMATION_MS)
        self._pill_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._pill_anim.valueChanged.connect(self._advance_pill)
        self.currentChanged.connect(self._on_current_changed)

    # -- helpers -------------------------------------------------------------
    def _is_blank(self, pos: QPoint) -> bool:
        return self.tabAt(pos) < 0

    def _window(self):
        return self.window()

    def _handle(self):
        window = self._window()
        return window.windowHandle() if window is not None else None

    # -- selection pill ------------------------------------------------------
    def _tab_pill_rect(self, index: int) -> QRectF:
        rect = self.tabRect(index)
        if not rect.isValid():
            return QRectF()
        return QRectF(rect.adjusted(*PILL_INSET))

    def _on_current_changed(self, index: int) -> None:
        if index < 0:
            return
        if not self.isTabVisible(index):
            # The hidden settings page became current.  No visible tab is
            # selected now, but the pill must not disappear or move: keep the
            # last visible tab highlighted until settings are closed.
            return
        target = self._tab_pill_rect(index)
        self._pill_index = index
        self._refresh_tab_colors()
        if not target.isValid() or not self._pill_rect.isValid():
            self._pill_anim.stop()
            self._pill_rect = target
            self.update()
            return
        self._animate_pill(target)

    def _animate_pill(self, target: QRectF) -> None:
        self._pill_anim.stop()
        self._anim_from = QRectF(self._pill_rect)
        self._anim_to = QRectF(target)
        if self._anim_from == self._anim_to:
            self._pill_rect = QRectF(target)
            self.update()
            return
        self._pill_anim.start()

    def _advance_pill(self, value) -> None:
        progress = float(value)
        self._pill_rect = QRectF(
            self._anim_from.x() + (self._anim_to.x() - self._anim_from.x()) * progress,
            self._anim_from.y() + (self._anim_to.y() - self._anim_from.y()) * progress,
            self._anim_from.width() + (self._anim_to.width() - self._anim_from.width()) * progress,
            self._anim_from.height() + (self._anim_to.height() - self._anim_from.height()) * progress,
        )
        self.update()

    def tabInserted(self, index: int) -> None:  # noqa: N802
        super().tabInserted(index)
        self._refresh_tab_colors()

    def _refresh_tab_colors(self) -> None:
        for index in range(self.count()):
            active = index == self._pill_index
            self.setTabTextColor(index, TAB_ACTIVE_TEXT_COLOR if active else TAB_TEXT_COLOR)

    # -- painting ------------------------------------------------------------
    def paintEvent(self, event) -> None:  # noqa: N802
        """Draw the segmented-control capsule and the sliding pill."""
        rects = [self.tabRect(i) for i in range(self.count()) if self.isTabVisible(i)]
        painter = QPainter(self)
        try:
            if rects:
                self._paint_capsule(painter, rects[0], rects[-1])
                if self._pill_rect.isValid():
                    self._paint_pill(painter, self._pill_rect)
        finally:
            painter.end()
        super().paintEvent(event)

    def _paint_capsule(self, painter: QPainter, first, last) -> None:
        if not (first.isValid() and last.isValid()):
            return
        height = self.height() - 8
        if height <= 10:
            return
        rect = QRectF(first.left() + 1, 4.0, last.right() + 1 - first.left() - 1, float(height))
        radius = height / 2.0
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(CAPSULE_COLOR)
        painter.drawRoundedRect(rect, radius, radius)
        painter.restore()

    @staticmethod
    def _paint_pill(painter: QPainter, rect: QRectF) -> None:
        radius = rect.height() / 2.0
        path = QPainterPath()
        path.addRoundedRect(rect, radius, radius)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(PILL_COLOR)
        painter.drawPath(path)
        painter.setPen(QPen(PILL_BORDER_COLOR, 1.0))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(path)
        painter.restore()

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._pill_anim.stop()
        if self._pill_index is not None:
            rect = self._tab_pill_rect(self._pill_index)
            if rect.isValid():
                self._pill_rect = rect
        self.update()

    # -- mouse ---------------------------------------------------------------
    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self._press_pos = event.position().toPoint()
            self._dragging = False
            super().mousePressEvent(event)  # tab clicks still select
            if self._is_blank(self._press_pos):
                event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if self._press_pos is not None and event.buttons() & Qt.MouseButton.LeftButton:
            distance = (event.position().toPoint() - self._press_pos).manhattanLength()
            if distance >= QApplication.startDragDistance():
                handle = self._handle()
                self._press_pos = None
                self._dragging = True
                if handle is not None:
                    handle.startSystemMove()
                return
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if self._press_pos is not None and event.button() == Qt.MouseButton.LeftButton:
            self._press_pos = None
            self._dragging = False
            if self._is_blank(event.position().toPoint()):
                event.accept()
                return
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton and self._is_blank(event.position().toPoint()):
            window = self._window()
            if window is not None:
                if window.isMaximized():
                    window.showNormal()
                else:
                    window.showMaximized()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def contextMenuEvent(self, event: QContextMenuEvent) -> None:  # noqa: N802
        if not self._is_blank(event.pos()):
            super().contextMenuEvent(event)
            return
        window = self._window()
        if window is None:
            return
        menu = QMenu(self)
        minimize = menu.addAction("最小化")
        maximize = menu.addAction("还原" if window.isMaximized() else "最大化")
        menu.addSeparator()
        close = menu.addAction("关闭")
        chosen = menu.exec(event.globalPos())
        if chosen is minimize:
            window.showMinimized()
        elif chosen is maximize:
            if window.isMaximized():
                window.showNormal()
            else:
                window.showMaximized()
        elif chosen is close:
            window.close()

class TitleTabWidget(QTabWidget):
    """QTabWidget whose empty title strip also drags the window.

    The tab bar only spans the tabs themselves; the grey strip to the right of
    the capsule belongs to the QTabWidget, so presses there never reach
    :class:`TitleTabBar`.  This subclass handles that strip the same way.
    """

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._press_pos: QPoint | None = None

    def _toggle_maximized(self) -> None:
        window = self.window()
        if window is None:
            return
        if window.isMaximized():
            window.showNormal()
        else:
            window.showMaximized()

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self._press_pos = event.position().toPoint()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if self._press_pos is not None and event.buttons() & Qt.MouseButton.LeftButton:
            if (event.position().toPoint() - self._press_pos).manhattanLength() >= QApplication.startDragDistance():
                handle = self.window().windowHandle()
                self._press_pos = None
                if handle is not None:
                    handle.startSystemMove()
                return
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if self._press_pos is not None and event.button() == Qt.MouseButton.LeftButton:
            self._press_pos = None
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self._toggle_maximized()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

class TitleDragFilter(QObject):
    """Makes the inert background of the title row behave like a title bar.

    Installed on the corner widgets (which only host buttons) so dragging the
    gaps around the avatar or the window buttons also moves the window.
    """

    def __init__(self, window, parent: QObject | None = None) -> None:
        super().__init__(parent if parent is not None else window)
        self._window = window
        self._press_pos: QPoint | None = None

    def eventFilter(self, obj: QObject, event) -> bool:  # noqa: N802
        kind = event.type()
        if kind == QEvent.Type.MouseButtonPress and event.button() == Qt.MouseButton.LeftButton:
            self._press_pos = event.position().toPoint()
            return False
        if kind == QEvent.Type.MouseButtonDblClick and event.button() == Qt.MouseButton.LeftButton:
            self._press_pos = None
            if self._window.isMaximized():
                self._window.showNormal()
            else:
                self._window.showMaximized()
            return True
        if kind == QEvent.Type.MouseMove and self._press_pos is not None:
            if event.buttons() & Qt.MouseButton.LeftButton:
                if (event.position().toPoint() - self._press_pos).manhattanLength() >= QApplication.startDragDistance():
                    handle = self._window.windowHandle()
                    self._press_pos = None
                    if handle is not None:
                        handle.startSystemMove()
                    return True
            return False
        if kind == QEvent.Type.MouseButtonRelease:
            self._press_pos = None
        return False
