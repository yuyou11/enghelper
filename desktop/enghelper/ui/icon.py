"""Application icon and small vector glyphs shared by the desktop UI."""

from __future__ import annotations

import math
from pathlib import Path

from PyQt6.QtCore import QPointF, Qt
from PyQt6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap

# Rendered twice and downscaled by Qt so the strokes stay crisp on HiDPI screens.
_RATIO = 2


def app_icon() -> QIcon:
    path = Path(__file__).with_name("enghelper.png")
    return QIcon(str(path)) if path.is_file() else QIcon()


def _canvas(size: float, color: str, ratio: int) -> tuple[QPixmap, QPainter]:
    pixmap = QPixmap(round(size * ratio), round(size * ratio))
    pixmap.setDevicePixelRatio(ratio)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.translate(size / 2, size / 2)
    pen = QPen(QColor(color))
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    painter.setPen(pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    return pixmap, painter


def gear_pixmap(size: int = 20, color: str = "#64748b", ratio: int = _RATIO) -> QPixmap:
    """Stroke-style gear (Feather ``settings``): ring, eight teeth, centre hub."""
    pixmap, painter = _canvas(size, color, ratio)
    pen = painter.pen()
    pen.setWidthF(size * 0.085)
    painter.setPen(pen)
    ring = size * 0.262
    painter.drawEllipse(QPointF(0, 0), ring, ring)
    for index in range(8):
        angle = math.radians(index * 45)
        cos, sin = math.cos(angle), math.sin(angle)
        painter.drawLine(
            QPointF(size * 0.30 * cos, size * 0.30 * sin),
            QPointF(size * 0.415 * cos, size * 0.415 * sin),
        )
    pen.setWidthF(size * 0.075)
    painter.setPen(pen)
    hub = size * 0.095
    painter.drawEllipse(QPointF(0, 0), hub, hub)
    painter.end()
    return pixmap


def chevron_pixmap(
    size: int = 16,
    color: str = "#6b7280",
    direction: str = "left",
    ratio: int = _RATIO,
) -> QPixmap:
    pixmap, painter = _canvas(size, color, ratio)
    pen = painter.pen()
    pen.setWidthF(size * 0.115)
    painter.setPen(pen)
    if direction == "right":
        points = [(-0.22, -0.30), (0.22, 0.0), (-0.22, 0.30)]
    else:
        points = [(0.22, -0.30), (-0.22, 0.0), (0.22, 0.30)]
    painter.drawPolyline([QPointF(x * size, y * size) for x, y in points])
    painter.end()
    return pixmap


def gear_icon(size: int = 20, color: str = "#64748b") -> QIcon:
    return QIcon(gear_pixmap(size, color))


def chevron_icon(size: int = 16, color: str = "#6b7280", direction: str = "left") -> QIcon:
    return QIcon(chevron_pixmap(size, color, direction))
