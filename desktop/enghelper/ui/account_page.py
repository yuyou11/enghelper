"""Cloud account page: login / register / logout and avatar."""

from __future__ import annotations

import time

from PyQt6.QtCore import QSize, Qt
from PyQt6.QtGui import QIcon
from PyQt6.QtWidgets import (
    QDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from ..account import AccountError
from ..cloud import CLOUD_SERVER, cloud_client
from .avatar import AvatarDialog, avatar_pixmap
from .checkin_calendar import CheckinCalendar
from .context import AppContext
from .widgets import run_task, status_label

PRIMARY_BUTTON = (
    "QPushButton { background: #2563eb; color: white; border: none; border-radius: 6px;"
    " padding: 7px 18px; font-weight: 600; }"
    "QPushButton:hover { background: #1d4ed8; }"
    "QPushButton:disabled { background: #93c5fd; }"
)
SECONDARY_BUTTON = (
    "QPushButton { background: #ffffff; color: #374151; border: 1px solid #d1d5db;"
    " border-radius: 6px; padding: 6px 14px; }"
    "QPushButton:hover { background: #f9fafb; border-color: #9ca3af; }"
)
DANGER_BUTTON = (
    "QPushButton { background: #ffffff; color: #b91c1c; border: 1px solid #fecaca;"
    " border-radius: 6px; padding: 6px 14px; }"
    "QPushButton:hover { background: #fef2f2; }"
)


class AccountPage(QWidget):
    """Cloud account page; the profile is cached locally for display."""

    def __init__(self, context: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.context = context
        self.store = context.account
        self._busy = False
        self._checkins_busy = False
        self._checkins_fetched_at = 0.0
        self._build()
        self.context.account_changed.connect(self.refresh)
        self.refresh()

    # -- UI ----------------------------------------------------------------
    def _build(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 16, 20, 16)
        layout.setSpacing(0)
        layout.addStretch(1)

        # A centered card half the width of the settings content area.
        self.card = QFrame()
        self.card.setObjectName("accountCard")
        self.card.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred
        )
        card_layout = QVBoxLayout(self.card)
        card_layout.setContentsMargins(24, 22, 24, 20)
        card_layout.setSpacing(12)
        self.stack = QStackedWidget()
        self.stack.addWidget(self._build_register_page())
        self.stack.addWidget(self._build_login_page())
        self.stack.addWidget(self._build_profile_page())
        card_layout.addWidget(self.stack)

        self.status = status_label("")
        self.status.setWordWrap(True)
        card_layout.addWidget(self.status)

        row = QHBoxLayout()
        row.setSpacing(0)
        row.addStretch(1)
        row.addWidget(self.card, 2)
        row.addStretch(1)
        layout.addLayout(row)
        layout.addStretch(1)

        # Check-in calendar: written by the phone, read here (no check-in UI).
        self.checkin_card = QFrame()
        self.checkin_card.setObjectName("checkinCard")
        checkin_layout = QVBoxLayout(self.checkin_card)
        checkin_layout.setContentsMargins(16, 14, 16, 12)
        checkin_layout.setSpacing(8)
        checkin_title = QLabel("打卡记录")
        checkin_title.setStyleSheet("font-size: 12pt; font-weight: 700; color: #111827;")
        checkin_layout.addWidget(checkin_title)
        self.checkin_calendar = CheckinCalendar()
        checkin_layout.addWidget(self.checkin_calendar)
        self.checkin_status = QLabel("")
        self.checkin_status.setStyleSheet("color: #6b7280; font-size: 9pt;")
        self.checkin_status.setWordWrap(True)
        checkin_layout.addWidget(self.checkin_status)
        self.checkin_card.setStyleSheet(
            "QFrame#checkinCard { background: #ffffff; border: 1px solid #e5e7eb;"
            " border-radius: 10px; }"
        )
        self.checkin_card.setVisible(False)
        checkin_row = QHBoxLayout()
        checkin_row.setSpacing(0)
        checkin_row.addStretch(1)
        checkin_row.addWidget(self.checkin_card, 2)
        checkin_row.addStretch(1)
        layout.addSpacing(14)
        layout.addLayout(checkin_row)
        self.card.setStyleSheet(
            "QFrame#accountCard { background: transparent; border: none; }"
        )

    def _build_register_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        self.register_avatar = QLabel()
        self.register_avatar.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.register_avatar)

        form = QFormLayout()
        form.setSpacing(8)
        self.register_username = QLineEdit()
        self.register_username.setMaxLength(20)
        self.register_username.setPlaceholderText("2-20 位字母、数字、中文或下划线")
        self.register_password = QLineEdit()
        self.register_password.setEchoMode(QLineEdit.EchoMode.Password)
        self.register_password.setMaxLength(64)
        self.register_password.setPlaceholderText("至少 6 位")
        self.register_invite = QLineEdit()
        self.register_invite.setMaxLength(20)
        self.register_invite.setPlaceholderText("口令由作者提供，可含连字符")
        form.addRow("账号", self.register_username)
        form.addRow("密码", self.register_password)
        form.addRow("口令", self.register_invite)
        layout.addLayout(form)

        self.register_btn = QPushButton("注册并登录")
        self.register_btn.setStyleSheet(PRIMARY_BUTTON)
        self.register_btn.clicked.connect(self._register)
        self.register_password.returnPressed.connect(self._register)
        self.register_invite.returnPressed.connect(self._register)
        layout.addWidget(self.register_btn)

        back_row = QHBoxLayout()
        back_row.addStretch(1)
        self.register_back_link = QLabel(
            '<a href="login" style="color:#2563eb; text-decoration:none;">已有账号？返回登录</a>'
        )
        self.register_back_link.setTextFormat(Qt.TextFormat.RichText)
        self.register_back_link.linkActivated.connect(lambda _href: self._show_login())
        back_row.addWidget(self.register_back_link)
        layout.addLayout(back_row)

        self.register_username.textChanged.connect(self._update_register_avatar)
        return page

    def _build_login_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        self.login_avatar = QLabel()
        self.login_avatar.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.login_avatar)

        form = QFormLayout()
        form.setSpacing(8)
        self.login_username = QLineEdit()
        self.login_username.setMaxLength(20)
        self.login_password = QLineEdit()
        self.login_password.setEchoMode(QLineEdit.EchoMode.Password)
        self.login_password.setPlaceholderText("输入密码")
        form.addRow("账号", self.login_username)
        form.addRow("密码", self.login_password)
        layout.addLayout(form)

        self.login_btn = QPushButton("登录")
        self.login_btn.setStyleSheet(PRIMARY_BUTTON)
        self.login_btn.clicked.connect(self._login)
        self.login_password.returnPressed.connect(self._login)
        layout.addWidget(self.login_btn)

        link_row = QHBoxLayout()
        link_row.addStretch(1)
        self.login_register_link = QLabel(
            '<a href="register" style="color:#2563eb; text-decoration:none;">没有账号？点击注册</a>'
        )
        self.login_register_link.setTextFormat(Qt.TextFormat.RichText)
        self.login_register_link.linkActivated.connect(lambda _href: self._show_register())
        link_row.addWidget(self.login_register_link)
        layout.addLayout(link_row)
        return page

    def _build_profile_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        self.profile_avatar_btn = QPushButton()
        self.profile_avatar_btn.setIconSize(QSize(128, 128))
        self.profile_avatar_btn.setFixedSize(132, 132)
        self.profile_avatar_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.profile_avatar_btn.setToolTip("更换头像")
        self.profile_avatar_btn.setStyleSheet(self._profile_avatar_style(False))
        self.profile_avatar_btn.clicked.connect(self._change_avatar)
        avatar_row = QHBoxLayout()
        avatar_row.addStretch(1)
        avatar_row.addWidget(self.profile_avatar_btn)
        avatar_row.addStretch(1)
        layout.addLayout(avatar_row)

        self.profile_name = QLabel()
        self.profile_name.setStyleSheet("font-size: 14pt; font-weight: 700; color: #111827;")
        self.profile_name.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.profile_name)


        row = QHBoxLayout()
        self.logout_btn = QPushButton("退出登录")
        self.logout_btn.setStyleSheet(SECONDARY_BUTTON)
        self.logout_btn.clicked.connect(self._logout)
        self.profile_delete_btn = QPushButton("删除云端账户")
        self.profile_delete_btn.setStyleSheet(DANGER_BUTTON)
        self.profile_delete_btn.clicked.connect(self._delete)
        row.addWidget(self.logout_btn)
        row.addWidget(self.profile_delete_btn)
        layout.addLayout(row)
        return page

    # -- state -------------------------------------------------------------
    @staticmethod
    def _profile_avatar_style(is_admin: bool) -> str:
        if is_admin:
            return (
                "QPushButton { background: transparent; border: 4px solid #eab308;"
                " border-radius: 68px; padding: 0; }"
                "QPushButton:hover { background: #fffbeb; border-color: #facc15; }"
            )
        return (
            "QPushButton { background: transparent; border: none;"
            " border-radius: 66px; padding: 0; }"
            "QPushButton:hover { background: #eff6ff; }"
        )

    def _load_checkins(self, *, force: bool = False) -> None:
        token = self.context.sync.state.token
        if not token:
            self.checkin_card.setVisible(False)
            return
        self.checkin_card.setVisible(True)
        now = time.monotonic()
        if self._checkins_busy or (not force and now - self._checkins_fetched_at < 20):
            return
        self._checkins_busy = True
        self._checkins_fetched_at = now
        client = cloud_client(token)

        def job():
            fetch = getattr(client, "checkins", None)
            return fetch() if callable(fetch) else {}

        def ok(days):
            self._checkins_busy = False
            self.checkin_calendar.set_days(days or {})
            self.checkin_status.setText("打卡记录随云端账户同步；打卡仍在手机端进行。")

        def fail(message):
            self._checkins_busy = False
            self.checkin_status.setText(f"打卡记录加载失败：{message}")

        run_task(self, job, ok, fail)

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        if self.context.sync.state.token and self.store.account is not None:
            self._load_checkins()

    def refresh(self) -> None:
        account = self.store.account
        logged_in = bool(self.context.sync.state.token and account is not None)
        self.register_avatar.setVisible(False)
        if logged_in:
            # Only hit the network when the page is actually on screen; the
            # fetch is repeated on show so opening settings refreshes it.
            if self.isVisible():
                self._load_checkins()
        else:
            self.checkin_card.setVisible(False)
        if logged_in and account is not None:
            self.stack.setCurrentIndex(2)
            is_admin = bool(account.is_admin)
            self.profile_avatar_btn.setFixedSize(136 if is_admin else 132, 136 if is_admin else 132)
            self.profile_avatar_btn.setStyleSheet(self._profile_avatar_style(is_admin))
            self.profile_avatar_btn.setIcon(QIcon(avatar_pixmap(account.avatar, account.username, 128)))
            self.profile_name.setText(account.username)
            return

        self.stack.setCurrentIndex(1)
        self.login_username.setText(account.username if account else "")
        self.login_password.clear()
        self.login_avatar.setVisible(account is not None)
        if account:
            self.login_avatar.setPixmap(avatar_pixmap(account.avatar, account.username, 56))
        self.login_register_link.setVisible(True)
        self.register_back_link.setVisible(True)

    def _show_register(self) -> None:
        self.stack.setCurrentIndex(0)
        self.register_username.setText(
            self.login_username.text().strip() or (self.store.account.username if self.store.account else "")
        )
        self.register_password.clear()
        self.register_invite.clear()
        self.register_back_link.setVisible(True)
        self.register_avatar.setVisible(False)
        self._update_register_avatar()
        self.register_username.setFocus()

    def _show_login(self) -> None:
        self.stack.setCurrentIndex(1)
        self.login_username.setText(self.register_username.text().strip())
        self.login_password.clear()
        self.login_avatar.setVisible(self.store.account is not None)
        self.login_username.setFocus()

    def _update_register_avatar(self) -> None:
        account = self.store.account
        avatar = account.avatar if account else ""
        username = self.register_username.text().strip() or (account.username if account else "")
        self.register_avatar.setPixmap(avatar_pixmap(avatar, username, 56))

    def _say(self, text: str, *, ok: bool = False) -> None:
        self.status.setText(text)
        self.status.setStyleSheet(
            f"color: {'#047857' if ok else '#b91c1c'}; font-size: 9.5pt;"
        )

    def _set_busy(self, busy: bool, text: str = "") -> None:
        self._busy = busy
        self.login_btn.setEnabled(not busy)
        self.register_btn.setEnabled(not busy)
        if text:
            self._say(text)

    def _adopt(self, data: dict) -> None:
        token = str(data.get("token") or "")
        if not token:
            raise AccountError("服务器没有返回登录令牌")
        username = str(data.get("username") or "")
        self.context.sync.set_credentials(CLOUD_SERVER, username, token)
        try:
            self.context.account.adopt_cloud(data)
        except AccountError:
            raise
        self.context.account_changed.emit()
        self.refresh()
        if self.context.sync.state.enabled:
            self.context.sync.sync_now()
        elif self.store.account and self.store.account.avatar and not data.get("avatar"):
            # Migrate a pre-cloud local avatar to the new cloud profile.
            self.context.sync.upload_profile()

    # -- actions -----------------------------------------------------------
    def _register(self) -> None:
        if self._busy:
            return
        username = self.register_username.text().strip()
        password = self.register_password.text()
        invite = self.register_invite.text()
        if not username or not password or not invite.strip():
            self._say("请填写账号、密码和口令")
            return
        self._set_busy(True, "正在注册云端账户…")

        def job():
            return cloud_client().register(username, password, invite)

        def ok(result) -> None:
            self._set_busy(False)
            try:
                self._adopt(result if isinstance(result, dict) else {})
            except Exception as exc:  # noqa: BLE001
                self._say(f"注册失败：{exc}")
                return
            self.register_password.clear()
            self.register_invite.clear()
            self._say("注册成功，已登录云端账户", ok=True)

        def fail(message: str) -> None:
            self._set_busy(False)
            self._say(f"注册失败：{message}")

        run_task(self, job, ok, fail)

    def _login(self) -> None:
        if self._busy:
            return
        username = self.login_username.text().strip()
        password = self.login_password.text()
        if not username or not password:
            self._say("请输入账号和密码")
            return
        self._set_busy(True, "正在登录云端账户…")

        def job():
            return cloud_client().login(username, password)

        def ok(result) -> None:
            self._set_busy(False)
            try:
                self._adopt(result if isinstance(result, dict) else {})
            except Exception as exc:  # noqa: BLE001
                self._say(f"登录失败：{exc}")
                return
            self.login_password.clear()
            self._say("已登录云端账户", ok=True)

        def fail(message: str) -> None:
            self._set_busy(False)
            self._say(f"登录失败：{message}")

        run_task(self, job, ok, fail)

    def _logout(self) -> None:
        self.context.sync.disconnect()
        self.store.logout()
        self.refresh()
        self.context.account_changed.emit()
        self._say("已退出登录", ok=True)

    def _delete(self) -> None:
        confirm = QMessageBox.question(
            self,
            "删除云端账户",
            "这会删除服务器上的账号、头像和同步数据，且不可恢复。\n确定删除吗？",
        )
        if confirm != QMessageBox.StandardButton.Yes:
            return
        token = self.context.sync.state.token
        if not token:
            return
        self._set_busy(True, "正在删除云端账户…")

        def job():
            cloud_client(token).delete_account()

        def ok(_result) -> None:
            self._set_busy(False)
            self.context.sync.disconnect()
            self.store.delete()
            self.refresh()
            self.context.account_changed.emit()
            self._say("云端账户已删除", ok=True)

        def fail(message: str) -> None:
            self._set_busy(False)
            self._say(f"删除失败：{message}")

        run_task(self, job, ok, fail)

    def _change_avatar(self) -> None:
        account = self.store.account
        if account is None:
            return
        dialog = AvatarDialog(account.avatar, account.username, self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        try:
            self.store.set_avatar(dialog.avatar)
        except AccountError as exc:
            self._say(str(exc))
            return
        self.refresh()
        self.context.account_changed.emit()
        self.context.sync.upload_profile()
        self._say("头像已更新，正在同步到云端…", ok=True)
