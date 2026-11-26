"""Settings page for optional wordbook sync (account lives in the cloud)."""

from __future__ import annotations

from PyQt6.QtWidgets import (
    QCheckBox,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ..cloud import CLOUD_SERVER
from ..sync import SyncError
from .context import AppContext
from .widgets import muted, status_label

SECONDARY_BUTTON = (
    "QPushButton { background: #ffffff; color: #374151; border: 1px solid #d1d5db;"
    " border-radius: 6px; padding: 5px 12px; }"
    "QPushButton:hover { background: #f9fafb; border-color: #9ca3af; }"
    "QPushButton:disabled { color: #9ca3af; }"
)

CARD_STYLE = (
    "QGroupBox { font-weight: 600; color: #374151; border: 1px solid #e5e7eb;"
    " border-radius: 8px; margin-top: 10px; padding-top: 10px; background: white; }"
    "QGroupBox::title { subcontrol-origin: margin; left: 12px; padding: 0 4px; }"
)


class SyncPage(QWidget):
    def __init__(self, context: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.context = context
        self.engine = context.sync
        self._build()
        self.engine.status_changed.connect(self._on_status)
        self.engine.state_changed.connect(self.refresh_status)
        self.context.account_changed.connect(self.refresh_status)
        self.refresh_status()

    # -- UI ----------------------------------------------------------------
    def _build(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)

        status_group = QGroupBox("同步状态")
        status_group.setStyleSheet(CARD_STYLE)
        status_box = QVBoxLayout(status_group)
        self.server_label = QLabel()
        self.account_label = QLabel()
        self.last_label = QLabel()
        for label in (self.server_label, self.account_label, self.last_label):
            label.setStyleSheet("color: #374151; font-size: 9.5pt;")
            status_box.addWidget(label)
        self.sync_status = status_label("")
        self.sync_status.setWordWrap(True)
        status_box.addWidget(self.sync_status)
        layout.addWidget(status_group)

        option_group = QGroupBox("互联网数据同步")
        option_group.setStyleSheet(CARD_STYLE)
        option_box = QVBoxLayout(option_group)
        self.enable_check = QCheckBox("启用互联网数据同步（默认关闭）")
        self.enable_check.toggled.connect(self._toggle_enabled)
        option_box.addWidget(self.enable_check)
        option_box.addWidget(
            muted(
                "登录云端账号后即可打开。同步词库（单词、释义、掌握、备注、删除）和头像；"
                "API Key、OCR 密钥、本机设置不会上传。每次修改只上传变化的条目，"
                "启动和每 3 分钟自动拉取。"
            )
        )
        sync_row = QHBoxLayout()
        self.sync_now_btn = QPushButton("立即同步")
        self.sync_now_btn.setStyleSheet(SECONDARY_BUTTON)
        self.sync_now_btn.clicked.connect(self.engine.sync_now)
        sync_row.addWidget(self.sync_now_btn)
        sync_row.addStretch(1)
        option_box.addLayout(sync_row)
        layout.addWidget(option_group)

        layout.addWidget(
            muted(
                f"同步服务器固定为 {CLOUD_SERVER}（内置地址，不可修改）。"
                "账号注册 / 登录在「账户」页完成；头像登录后始终与云端一致。"
            )
        )
        layout.addStretch(1)

    # -- state -------------------------------------------------------------
    def refresh_status(self) -> None:
        state = self.engine.state
        account = self.context.account.account
        logged_in = bool(state.token and state.server_url)
        self.server_label.setText(f"服务器：{state.server_url or CLOUD_SERVER}（内置）")
        self.account_label.setText(f"账号：{account.username if account else '未登录'}")
        self.last_label.setText(f"上次同步：{state.last_sync or '从未同步'}")
        self.enable_check.blockSignals(True)
        self.enable_check.setChecked(bool(state.enabled and logged_in))
        self.enable_check.blockSignals(False)
        self.enable_check.setEnabled(logged_in)
        self.sync_now_btn.setEnabled(logged_in)
        self.sync_status.setText(self.engine.status_text())

    def _on_status(self, message: str) -> None:
        self.sync_status.setText(message or self.engine.status_text())
        self.last_label.setText(f"上次同步：{self.engine.state.last_sync or '从未同步'}")

    # -- actions -----------------------------------------------------------
    def _toggle_enabled(self, checked: bool) -> None:
        try:
            self.engine.set_enabled(bool(checked))
        except SyncError as exc:
            self.enable_check.blockSignals(True)
            self.enable_check.setChecked(False)
            self.enable_check.blockSignals(False)
            self.sync_status.setText(str(exc))
            return
        self.refresh_status()
