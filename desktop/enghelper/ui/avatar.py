"""Avatar rendering and the avatar picker dialog."""

from __future__ import annotations

import base64
import io
from pathlib import Path

from PyQt6.QtCore import QRect, Qt
from PyQt6.QtGui import QColor, QFont, QImage, QPainter, QPainterPath, QPixmap
from PyQt6.QtWidgets import (
    QDialog,
    QFileDialog,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ..account import AVATAR_PRESETS
from .widgets import muted, show_error

AVATAR_BG = "#dbeafe"
AVATAR_FG = "#1d4ed8"
AVATAR_SIZE = 180


def image_file_to_data_url(path: str | Path, size: int = AVATAR_SIZE) -> str:
    """Center-crop an image to a square JPEG and return a data URL."""
    from PIL import Image

    with Image.open(path) as image:
        image = image.convert("RGB")
        width, height = image.size
        scale = max(size / width, size / height)
        resized = image.resize((max(1, round(width * scale)), max(1, round(height * scale))), Image.LANCZOS)
        left = (resized.width - size) // 2
        top = (resized.height - size) // 2
        cropped = resized.crop((left, top, left + size, top + size))
        buffer = io.BytesIO()
        cropped.save(buffer, "JPEG", quality=82)
    return "data:image/jpeg;base64," + base64.b64encode(buffer.getvalue()).decode("ascii")


def avatar_pixmap(value: str, username: str, size: int = 56) -> QPixmap:
    """Render an emoji / data-URL image / initial as a circular avatar."""
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
    painter.setBrush(QColor(AVATAR_BG))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.drawEllipse(0, 0, size, size)

    value = str(value or "").strip()
    drawn = False
    if value.startswith("data:image/"):
        try:
            payload = value.split(",", 1)[1]
            image = QImage()
            image.loadFromData(base64.b64decode(payload))
            if not image.isNull():
                scaled = QPixmap.fromImage(image).scaled(
                    size,
                    size,
                    Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                    Qt.TransformationMode.SmoothTransformation,
                )
                clip = QPainterPath()
                clip.addEllipse(0, 0, size, size)
                painter.setClipPath(clip)
                x = max(0, (scaled.width() - size) // 2)
                y = max(0, (scaled.height() - size) // 2)
                painter.drawPixmap(0, 0, scaled, x, y, size, size)
                drawn = True
        except (ValueError, IndexError):
            drawn = False

    if not drawn:
        font = QFont()
        font.setPixelSize(max(14, int(size * 0.48)))
        painter.setFont(font)
        painter.setPen(QColor(AVATAR_FG))
        text = value if value and not value.startswith("data:") else (str(username or "?").strip()[:1] or "?").upper()
        painter.drawText(QRect(0, 0, size, size), Qt.AlignmentFlag.AlignCenter, text)

    painter.end()
    return pixmap


class AvatarDialog(QDialog):
    """Pick one of the built-in emoji, a local image, or fall back to the initial."""

    def __init__(self, current: str, username: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.avatar = str(current or "")
        self.username = username
        self.setWindowTitle("设置头像")
        self.setModal(True)
        self.resize(380, 420)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 14)
        layout.setSpacing(10)

        self.preview = QLabel()
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview.setPixmap(avatar_pixmap(self.avatar, self.username, 96))
        layout.addWidget(self.preview)
        layout.addWidget(muted("选一个图案，或从电脑里挑一张图片（会裁成 180×180 的圆图）。"))

        grid = QGridLayout()
        grid.setSpacing(8)
        for index, emoji in enumerate(AVATAR_PRESETS):
            button = QPushButton(emoji)
            button.setFixedSize(56, 52)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setStyleSheet(
                "QPushButton { font-size: 20pt; background: #f8fafc; border: 1px solid #e5e7eb;"
                " border-radius: 8px; }"
                "QPushButton:hover { background: #eff6ff; border-color: #93c5fd; }"
            )
            button.clicked.connect(lambda _=False, value=emoji: self._choose(value))
            grid.addWidget(button, index // 4, index % 4)
        layout.addLayout(grid)

        row = QHBoxLayout()
        pick = QPushButton("从图片选择…")
        pick.setStyleSheet(
            "QPushButton { background: #2563eb; color: white; border: none; border-radius: 6px;"
            " padding: 6px 14px; font-weight: 600; }"
            "QPushButton:hover { background: #1d4ed8; }"
        )
        pick.clicked.connect(self._pick_image)
        reset = QPushButton("用首字")
        reset.clicked.connect(lambda: self._choose(""))
        cancel = QPushButton("取消")
        cancel.clicked.connect(self.reject)
        row.addWidget(pick)
        row.addWidget(reset)
        row.addStretch(1)
        row.addWidget(cancel)
        layout.addLayout(row)

    def _choose(self, value: str) -> None:
        self.avatar = value
        self.accept()

    def _pick_image(self) -> None:
        file, _ = QFileDialog.getOpenFileName(
            self, "选择头像图片", "", "图片 (*.png *.jpg *.jpeg *.webp *.bmp);;所有文件 (*)"
        )
        if not file:
            return
        try:
            self._choose(image_file_to_data_url(file))
        except Exception as exc:  # noqa: BLE001
            show_error(self, "头像处理失败", f"{exc}")
