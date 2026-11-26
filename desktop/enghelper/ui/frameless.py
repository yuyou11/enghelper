"""Frameless main window: rounded corners, compositor shadow, resize zones.

Only the top-level main window is affected; dialogs keep their system
decorations.  KWin draws the drop shadow through
:class:`enghelper.ui.kwinshadow.KWinShadow`; this module owns the geometry
contract:

* ``W`` -- the window geometry, painted here: rounded background, 1 px border.
* ``F`` -- window geometry expanded by the shadow padding; only KWin knows it
  (the painted fallback reproduces it inside the window instead).
* ``I`` -- the Wayland input region: ``W`` minus the four corner notches, plus
  the 6 px resize band.

Maximised and full-screen windows collapse ``W``/``I`` to a plain rectangle:
radius 0, no border, no input mask, shadow destroyed.  Tiled windows drop the
corner radius but keep the shadow -- Plasma's tile gap is sized for it.
"""

from __future__ import annotations

import logging

from PyQt6.QtCore import QEvent, QObject, QPoint, QRect, QRectF, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import (
    QColor,
    QGuiApplication,
    QImage,
    QPainter,
    QPainterPath,
    QPen,
    QRegion,
)
from PyQt6.QtWidgets import QApplication, QMainWindow, QWidget

from .kwinshadow import (
    CORNER_RADIUS,
    PAD_BOTTOM,
    PAD_LEFT,
    PAD_RIGHT,
    PAD_TOP,
    build_tiles,
)

LOG = logging.getLogger(__name__)

CHROME_COLOR = QColor("#f5f6f8")
CONTENT_COLOR = QColor("#ffffff")
BORDER_COLOR = QColor(0, 0, 0, 0x26)

RESIZE_MARGIN = 6
EDGE_TOLERANCE = 12

SHADOW_RETRY_INTERVAL_MS = 50
SHADOW_RETRY_COUNT = 40


class ShadowMode:
    AUTO = "auto"
    KWIN = "kwin"
    PAINTED = "painted"
    OFF = "off"


class FramelessController(QObject):
    """Owns the frameless state of one top-level QMainWindow."""

    active_changed = pyqtSignal(bool)

    def __init__(self, window: QMainWindow, mode: str = ShadowMode.AUTO) -> None:
        super().__init__(window)
        self.window = window
        self.mode = mode
        self._installed = False
        self._attached = False
        self._shadow = None
        self._shadow_failures = 0
        self._fallback = False
        self._maximized = False
        self._fullscreen = False
        self._tiled = False
        self._active = True
        self._radius = CORNER_RADIUS
        self._mask_platform = QGuiApplication.platformName() == "wayland"
        self._painted_tiles: dict[float, list[QImage]] = {}
        self._app_filter = False

    # -- installation --------------------------------------------------------
    def install(self) -> None:
        """Make the window frameless.  Must run before the window is shown."""
        if self._installed:
            return
        window = self.window
        window.setWindowFlag(Qt.WindowType.FramelessWindowHint, True)
        window.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        window.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        window.setContentsMargins(0, 0, 0, 0)
        window.installEventFilter(self)
        app = QApplication.instance()
        if app is not None:
            app.installEventFilter(self)
            self._app_filter = True
        self._installed = True

    def attach(self) -> None:
        """Wire post-show state: window handle signals and the compositor shadow.

        Safe to call before show(); it only does real work once the window is
        visible, because KWindowShadow needs an existing platform surface.
        """
        handle = self.window.windowHandle()
        if handle is None or not self.window.isVisible():
            return
        if not self._attached:
            handle.activeChanged.connect(self._on_active_changed)
            self._attached = True
            if self.mode == ShadowMode.PAINTED:
                self._enter_fallback()
            elif self.mode != ShadowMode.OFF:
                self._create_shadow()
        self.update()

    def shutdown(self) -> None:
        """Release the C++ shadow before the platform window goes away."""
        if self._shadow is not None:
            close = getattr(self._shadow, "close", None)
            if callable(close):
                close()
            self._shadow = None
        if self._app_filter:
            app = QApplication.instance()
            if app is not None:
                app.removeEventFilter(self)
            self._app_filter = False

    # -- state ---------------------------------------------------------------
    def update(self) -> None:
        window = self.window
        handle = window.windowHandle()
        if handle is None:
            return
        self._maximized = window.isMaximized()
        self._fullscreen = window.isFullScreen()
        self._tiled = self._detect_tiled()
        self._active = bool(handle.isActive())
        self._radius = 0 if (self._maximized or self._fullscreen or self._tiled) else CORNER_RADIUS
        self.active_changed.emit(self._active)
        self._update_input_region()
        self._apply_shadow()
        window.update()

    @property
    def radius(self) -> int:
        return self._radius

    @property
    def fallback(self) -> bool:
        return self._fallback

    @property
    def tiled(self) -> bool:
        return self._tiled

    def _detect_tiled(self) -> bool:
        """Best-effort tiling detection (KWin exposes no tile state to clients)."""
        if self._maximized or self._fullscreen:
            return False
        screen = self.window.screen()
        if screen is None:
            return False
        available = screen.availableGeometry()
        frame = self.window.frameGeometry()
        tol = EDGE_TOLERANCE
        flush_left = abs(frame.left() - available.left()) <= tol
        flush_right = abs(frame.right() - available.right()) <= tol
        flush_top = abs(frame.top() - available.top()) <= tol
        flush_bottom = abs(frame.bottom() - available.bottom()) <= tol
        if (flush_left or flush_right) and flush_top and flush_bottom:
            return True
        if (flush_top or flush_bottom) and flush_left and flush_right:
            return True
        return False

    # -- painting ------------------------------------------------------------
    def paint(self, painter: QPainter) -> None:
        window = self.window
        dpr = max(1.0, float(window.devicePixelRatioF()))
        radius = float(self._radius)
        frame = QRectF(self._frame_rect())

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        if self._fallback and self._shadow is None and radius > 0:
            self._paint_shadow_tiles(painter)

        header = float(self._header_height())
        if radius > 0:
            path = self._rounded_path(frame, radius)
            painter.fillPath(path, CONTENT_COLOR)
            if header > 0:
                painter.save()
                painter.setClipPath(path)
                painter.fillRect(QRectF(frame.left(), frame.top(), frame.width(), header), CHROME_COLOR)
                painter.restore()
            pen = QPen(BORDER_COLOR, 1.0)
            pen.setCosmetic(True)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            inset = 0.5 / dpr
            painter.drawPath(self._rounded_path(frame.adjusted(inset, inset, -inset, -inset), radius))
        else:
            painter.fillRect(frame, CONTENT_COLOR)
            if header > 0:
                painter.fillRect(QRectF(frame.left(), frame.top(), frame.width(), header), CHROME_COLOR)
        painter.restore()

    @staticmethod
    def _rounded_path(rect: QRectF, radius: float) -> QPainterPath:
        path = QPainterPath()
        path.setFillRule(Qt.FillRule.WindingFill)
        path.addRoundedRect(rect, radius, radius)
        return path

    def _frame_rect(self) -> QRect:
        """Window geometry (``W``); the painted area of this controller."""
        if self._fallback:
            return self.window.rect().adjusted(PAD_LEFT, PAD_TOP, -PAD_RIGHT, -PAD_BOTTOM)
        return self.window.rect()

    def _header_height(self) -> int:
        """Height of the chrome band (the tab row) inside the painted frame.

        The tab bar sits in window coordinates, so in painted-shadow fallback
        mode its bottom already includes the top shadow padding; subtract the
        frame origin, otherwise the band would run PAD_TOP past the tab row.
        """
        tabs = getattr(self.window, "tabs", None)
        if tabs is None:
            return 0
        bar = tabs.tabBar()
        if bar is None or not bar.isVisible():
            return 0
        bottom = bar.mapTo(self.window, QPoint(0, bar.height())).y()
        return max(0, bottom - self._frame_rect().top())

    # -- input region --------------------------------------------------------
    def _input_region(self) -> QRegion:
        """Rounded window region: the four corner notches stay click-through.

        The resize band lives inside the rounded rectangle, so resizing from
        the edges keeps working; only the few pixels of the corner notch that
        fall outside the arc are excluded from the input region.
        """
        rect = self._frame_rect()
        if self._radius <= 0 or rect.isEmpty():
            return QRegion(rect)
        path = self._rounded_path(QRectF(rect), float(self._radius))
        return QRegion(path.toFillPolygon().toPolygon())

    def _update_input_region(self) -> None:
        handle = self.window.windowHandle()
        if handle is None or not self._mask_platform:
            # X11: QWindow.setMask() sets the *bounding* shape and would clip
            # the antialiased corners into a staircase.
            return
        if self._radius <= 0 and not self._fallback:
            handle.setMask(QRegion())
            return
        handle.setMask(self._input_region())

    # -- shadow --------------------------------------------------------------
    def _create_shadow(self) -> None:
        from .kwinshadow import KWinShadow

        handle = self.window.windowHandle()
        if handle is None:
            return
        shadow = KWinShadow(handle)
        if not getattr(shadow, "available", False):
            LOG.info("KWin window shadow unavailable; using the painted fallback")
            self._enter_fallback()
            return
        self._shadow = shadow
        self._shadow_failures = 0
        self._apply_shadow()

    def _apply_shadow(self) -> None:
        if self._shadow is None:
            return
        if self._maximized or self._fullscreen:
            self._shadow.destroy()
            return
        if getattr(self._shadow, "created", False) and getattr(self._shadow, "_active", None) == self._active:
            return
        if self._shadow.apply(self._active):
            self._shadow_failures = 0
            return
        self._schedule_shadow_retry()

    def _schedule_shadow_retry(self) -> None:
        self._shadow_failures += 1
        if self._shadow_failures <= SHADOW_RETRY_COUNT:
            # The Wayland shadow manager binds asynchronously; retry shortly.
            QTimer.singleShot(SHADOW_RETRY_INTERVAL_MS, self._retry_shadow)
            return
        LOG.warning("KWin rejected the window shadow; falling back to painted")
        self._enter_fallback()

    def _retry_shadow(self) -> None:
        if self._shadow is None or self.mode == ShadowMode.OFF:
            return
        if self._shadow.apply(self._active):
            self._shadow_failures = 0
            self.window.update()
            return
        self._schedule_shadow_retry()

    def _enter_fallback(self) -> None:
        if self._fallback or self.mode == ShadowMode.OFF:
            return
        self._fallback = True
        if self._shadow is not None:
            close = getattr(self._shadow, "close", None)
            if callable(close):
                close()
            self._shadow = None
        self.window.setContentsMargins(PAD_LEFT, PAD_TOP, PAD_RIGHT, PAD_BOTTOM)
        self._update_input_region()
        self.window.update()

    # -- painted fallback ----------------------------------------------------
    def _tiles_for(self) -> list[QImage]:
        strength = 0.55 if self._active else 0.32
        cached = self._painted_tiles.get(strength)
        if cached is not None:
            return cached
        images: list[QImage] = []
        for _index, rgba, width, height in build_tiles(strength):
            images.append(QImage(rgba, width, height, width * 4, QImage.Format.Format_RGBA8888).copy())
        self._painted_tiles[strength] = images
        return images

    def _paint_shadow_tiles(self, painter: QPainter) -> None:
        tiles = self._tiles_for()
        tl, top, tr, left, right, bl, bottom, br = tiles
        outer = QRectF(self._frame_rect()).adjusted(-PAD_LEFT, -PAD_TOP, PAD_RIGHT, PAD_BOTTOM)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        # Corners first, then the stretched edges between them (same nine-patch
        # layout KWin computes for KWindowShadow).
        painter.drawImage(QRectF(outer.left(), outer.top(), tl.width(), tl.height()), tl)
        painter.drawImage(QRectF(outer.right() - tr.width() + 1, outer.top(), tr.width(), tr.height()), tr)
        painter.drawImage(QRectF(outer.left(), outer.bottom() - bl.height() + 1, bl.width(), bl.height()), bl)
        painter.drawImage(
            QRectF(outer.right() - br.width() + 1, outer.bottom() - br.height() + 1, br.width(), br.height()),
            br,
        )
        top_x0 = outer.left() + tl.width()
        top_x1 = outer.right() - tr.width() + 1
        painter.drawImage(QRectF(top_x0, outer.top(), top_x1 - top_x0, top.height()), top)
        bottom_x0 = outer.left() + bl.width()
        bottom_x1 = outer.right() - br.width() + 1
        painter.drawImage(
            QRectF(bottom_x0, outer.bottom() - bottom.height() + 1, bottom_x1 - bottom_x0, bottom.height()),
            bottom,
        )
        left_y0 = outer.top() + tl.height()
        left_y1 = outer.bottom() - bl.height() + 1
        painter.drawImage(QRectF(outer.left(), left_y0, left.width(), left_y1 - left_y0), left)
        right_y0 = outer.top() + tr.height()
        right_y1 = outer.bottom() - br.height() + 1
        painter.drawImage(
            QRectF(outer.right() - right.width() + 1, right_y0, right.width(), right_y1 - right_y0),
            right,
        )
        painter.restore()

    # -- events --------------------------------------------------------------
    def eventFilter(self, obj: QObject, event: QEvent) -> bool:  # noqa: N802
        etype = event.type()
        if obj is self.window:
            if etype in (
                QEvent.Type.WindowStateChange,
                QEvent.Type.Resize,
                QEvent.Type.Show,
                QEvent.Type.DevicePixelRatioChange,
            ):
                QTimer.singleShot(0, self.update)
            return False
        if etype == QEvent.Type.MouseButtonPress and isinstance(obj, QWidget):
            return self._maybe_start_resize(obj, event)
        return False

    def _maybe_start_resize(self, widget: QWidget, event: QEvent) -> bool:
        if self._radius <= 0:
            return False
        if widget.window() is not self.window:
            return False
        if widget.inherits("QScrollBar"):
            return False
        handle = self.window.windowHandle()
        if handle is None:
            return False
        global_pos = event.globalPosition().toPoint() if hasattr(event, "globalPosition") else self.window.cursor().pos()
        local = self.window.mapFromGlobal(global_pos)
        rect = self._frame_rect()
        edges = []
        if 0 <= local.x() < rect.left() + RESIZE_MARGIN:
            edges.append(Qt.Edge.LeftEdge)
        if rect.right() - RESIZE_MARGIN < local.x() <= rect.right():
            edges.append(Qt.Edge.RightEdge)
        if 0 <= local.y() < rect.top() + RESIZE_MARGIN:
            edges.append(Qt.Edge.TopEdge)
        if rect.bottom() - RESIZE_MARGIN < local.y() <= rect.bottom():
            edges.append(Qt.Edge.BottomEdge)
        if not edges:
            return False
        combined = edges[0]
        for edge in edges[1:]:
            combined |= edge
        handle.startSystemResize(combined)
        return True

    # -- window state --------------------------------------------------------
    def _on_active_changed(self) -> None:
        handle = self.window.windowHandle()
        self._active = bool(handle is not None and handle.isActive())
        if self._shadow is not None and getattr(self._shadow, "created", False):
            self._shadow.apply(self._active)
        self.active_changed.emit(self._active)
        self.window.update()

    def _on_dpr_changed(self) -> None:
        # Shadow tiles are in logical pixels (the Wayland shm path carries no
        # scale); only the painted border needs to be laid out again.
        self.window.update()
