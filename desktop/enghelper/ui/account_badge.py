"""Circular account badge at the left end of the title row.

Shows the signed-in avatar (emoji or image) and falls back to the application
icon when nobody is signed in; clicking it opens the account settings page.
"""

from __future__ import annotations

from PyQt6.QtCore import QPointF, QRectF, QSize, Qt
from PyQt6.QtGui import QColor, QPainter, QPainterPath, QPen, QPixmap
from PyQt6.QtWidgets import QAbstractButton, QWidget

from .avatar import avatar_pixmap
from .icon import app_icon

BADGE_SIZE = 34
AVATAR_SIZE = 26
HOVER_SIZE = 34


def _circular(source: QPixmap, size: int, ratio: float) -> QPixmap:
    """Center-crop ``source`` to a square and clip it to a circle.

    Everything is rendered in device pixels; the result carries ``ratio`` so
    callers can draw it with ``drawPixmap(QPointF, pixmap)`` in logical units.
    """
    pixels = max(1, round(size * ratio))
    if source.isNull():
        return QPixmap()
    scaled = source.scaled(
        pixels,
        pixels,
        Qt.AspectRatioMode.KeepAspectRatioByExpanding,
        Qt.TransformationMode.SmoothTransformation,
    )
    out = QPixmap(pixels, pixels)
    out.setDevicePixelRatio(ratio)
    out.fill(Qt.GlobalColor.transparent)
    painter = QPainter(out)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
    path = QPainterPath()
    path.addEllipse(QRectF(0, 0, size, size))
    painter.setClipPath(path)
    painter.drawPixmap(QRectF(0, 0, size, size), scaled, QRectF(scaled.rect()))
    painter.end()
    return out


class AccountBadge(QAbstractButton):
    def __init__(self, context, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.context = context
        self._pixmap: QPixmap | None = None
        self._signed_in = False
        self.setFixedSize(BADGE_SIZE, BADGE_SIZE)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.refresh()
        self.context.account_changed.connect(self.refresh)

    # -- state ---------------------------------------------------------------
    def refresh(self) -> None:
        account = self.context.account.account
        ratio = max(1.0, float(self.devicePixelRatioF()))
        if account is not None:
            self._signed_in = True
            self._pixmap = avatar_pixmap(
                account.avatar, account.username, round(AVATAR_SIZE * ratio)
            )
            self._pixmap.setDevicePixelRatio(ratio)
            tooltip = f"账户：{account.username}"
        else:
            self._signed_in = False
            pixels = round(AVATAR_SIZE * ratio)
            self._pixmap = _circular(app_icon().pixmap(pixels, pixels), AVATAR_SIZE, ratio)
            tooltip = "未登录 · 点击登录"
        self.setToolTip(tooltip)
        self.setAccessibleName(tooltip)
        self.update()

    # -- painting ------------------------------------------------------------
    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        center = QPointF(self.rect().center())

        if self.underMouse():
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(15, 23, 42, 20))
            painter.drawEllipse(center, HOVER_SIZE / 2.0, HOVER_SIZE / 2.0)

        # A thin white ring separates the icon from the hairline outline.
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#ffffff"))
        painter.drawEllipse(center, AVATAR_SIZE / 2.0 + 2.0, AVATAR_SIZE / 2.0 + 2.0)

        if self._pixmap is not None and not self._pixmap.isNull():
            painter.drawPixmap(
                QPointF(
                    center.x() - AVATAR_SIZE / 2.0,
                    center.y() - AVATAR_SIZE / 2.0,
                ),
                self._pixmap,
            )

        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QColor(0, 0, 0, 30), 1))
        painter.drawEllipse(center, AVATAR_SIZE / 2.0 + 2.0, AVATAR_SIZE / 2.0 + 2.0)
        painter.end()
