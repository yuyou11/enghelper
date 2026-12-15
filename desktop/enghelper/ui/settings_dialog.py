"""Settings tab: account, sync, dictionary, OCR, AI, admin and help."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

from PyQt6.QtCore import QSize, Qt, QUrl, pyqtSignal
from PyQt6.QtGui import QDesktopServices, QGuiApplication, QIcon
from PyQt6.QtWidgets import (
    QCheckBox,
    QFrame,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QStackedWidget,
    QTextBrowser,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from .. import __version__
from ..cloud import cloud_client
from ..ai import Provider, Translator
from ..ocr import MODE_LABELS, BaiduOCRClient
from .account_page import AccountPage
from .avatar import avatar_pixmap
from .context import AppContext
from .icon import chevron_icon
from .sync_page import SyncPage
from .widgets import ACCENT, muted, run_task, status_label

SECONDARY_BUTTON = (
    "QPushButton { background: #ffffff; color: #374151; border: 1px solid #d1d5db;"
    " border-radius: 6px; padding: 5px 12px; }"
    "QPushButton:hover { background: #f9fafb; border-color: #9ca3af; }"
    "QPushButton:disabled { color: #9ca3af; }"
)

HINT = "color: #6b7280; font-size: 9.5pt;"


class SettingsTabs(QWidget):
    """A left navigation list plus a right content stack."""

    currentChanged = pyqtSignal(int)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self.nav = QListWidget()
        self.nav.setObjectName("settingsNav")
        self.nav.setFixedWidth(190)
        self.nav.setSpacing(2)
        self.nav.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.stack = QStackedWidget()
        self.stack.setObjectName("settingsStack")
        self.right = QWidget()
        right_layout = QVBoxLayout(self.right)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.setSpacing(0)
        right_layout.addWidget(self.stack, 1)
        self._right_layout = right_layout
        layout.addWidget(self.nav)
        layout.addWidget(self.right, 1)
        self.setStyleSheet(
            "QListWidget#settingsNav { background: #f8fafc; border: none;"
            " border-right: 1px solid #e5e7eb; padding: 10px 8px; outline: none; }"
            "QListWidget#settingsNav::item { color: #4b5563; padding: 10px 12px;"
            " border-radius: 8px; margin: 2px 0; }"
            "QListWidget#settingsNav::item:hover { background: #eef2f7; color: #111827; }"
            "QListWidget#settingsNav::item:selected { background: #e8efff; color: #1d4ed8;"
            " font-weight: 600; }"
            "QStackedWidget#settingsStack { background: #ffffff; }"
        )
        self.nav.currentRowChanged.connect(self._on_row_changed)
        self._pages: list[QWidget] = []

    def setFooterWidget(self, widget: QWidget) -> None:
        self._right_layout.addWidget(widget)

    def addTab(self, widget: QWidget, text: str) -> int:
        # Every section scrolls instead of squashing its widgets when the window
        # is short (the app allows down to 940x640).
        scroll = QScrollArea()
        scroll.setObjectName("settingsScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setStyleSheet(
            "QScrollArea, QScrollArea > QWidget > QWidget { background: transparent; }"
        )
        scroll.viewport().setAutoFillBackground(False)
        # Long descriptive labels must wrap, otherwise they dictate a minimum
        # width wider than the viewport and text gets clipped on narrow windows.
        for label in widget.findChildren(QLabel):
            if not label.wordWrap() and len(label.text()) > 40:
                label.setWordWrap(True)
        scroll.setWidget(widget)
        hint = widget.minimumSizeHint().height()
        if hint > 0:
            widget.setMinimumHeight(hint)
        index = self.stack.addWidget(scroll)
        self._pages.append(widget)
        item = QListWidgetItem(text)
        item.setSizeHint(QSize(0, 44))
        self.nav.addItem(item)
        if index == 0:
            self.nav.setCurrentRow(0)
        return index

    def indexOf(self, widget: QWidget) -> int:
        if widget in self._pages:
            return self._pages.index(widget)
        return self.stack.indexOf(widget)

    def count(self) -> int:
        return self.stack.count()

    def widget(self, index: int) -> QWidget | None:
        if 0 <= index < len(self._pages):
            return self._pages[index]
        return self.stack.widget(index)

    def tabText(self, index: int) -> str:
        item = self.nav.item(index)
        return item.text() if item is not None else ""

    def setTabIcon(self, index: int, icon: QIcon) -> None:
        item = self.nav.item(index)
        if item is not None:
            item.setIcon(icon)

    def setTabVisible(self, index: int, visible: bool) -> None:
        item = self.nav.item(index)
        if item is None:
            return
        was_current = self.currentIndex() == index
        item.setHidden(not visible)
        if not visible and (was_current or self.currentIndex() < 0):
            for candidate in range(self.count()):
                candidate_item = self.nav.item(candidate)
                if candidate_item is not None and not candidate_item.isHidden():
                    self.setCurrentIndex(candidate)
                    break

    def isTabVisible(self, index: int) -> bool:
        item = self.nav.item(index)
        return bool(item is not None and not item.isHidden())

    def currentIndex(self) -> int:
        return self.nav.currentRow()

    def setCurrentIndex(self, index: int) -> None:
        if index < 0 or index >= self.count():
            return
        item = self.nav.item(index)
        if item is not None and item.isHidden():
            return
        if self.nav.currentRow() == index:
            self.stack.setCurrentIndex(index)
            return
        self.nav.setCurrentRow(index)

    def setCurrentWidget(self, widget: QWidget) -> None:
        index = self.indexOf(widget)
        if index >= 0:
            self.setCurrentIndex(index)

    def _on_row_changed(self, row: int) -> None:
        if row < 0:
            return
        self.stack.setCurrentIndex(row)
        self.currentChanged.emit(row)


class SettingsTab(QWidget):
    """Settings embedded as a normal main-window tab."""

    admin_add_requested = pyqtSignal()
    admin_modify_requested = pyqtSignal()

    def __init__(self, context: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.context = context
        self.draft: dict[str, Any] = copy.deepcopy(context.config.data)
        self._current_provider: str = str(self.draft.get("ai", {}).get("active_provider", "deepseek"))
        self._invite_busy = False
        self._build_ui()
        self._load_all()
        self.context.account_changed.connect(self._refresh_account_icon)
        self.context.account_changed.connect(self.refresh_admin_visibility)
        self.context.sync.state_changed.connect(self.refresh_admin_visibility)
        self.refresh_admin_visibility()

    # -- draft helpers -----------------------------------------------------
    def _get(self, dotted: str, default: Any = None) -> Any:
        node: Any = self.draft
        for part in dotted.split("."):
            if not isinstance(node, dict) or part not in node:
                return default
            node = node[part]
        return node

    def _set(self, dotted: str, value: Any) -> None:
        parts = dotted.split(".")
        node = self.draft
        for part in parts[:-1]:
            child = node.get(part)
            if not isinstance(child, dict):
                child = {}
                node[part] = child
            node = child
        node[parts[-1]] = value

    # -- UI ------------------------------------------------------------------
    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self.tabs = SettingsTabs()
        self.account_page = AccountPage(self.context)
        self.sync_page = SyncPage(self.context)
        paths_page = self._build_paths_tab()
        ocr_page = self._build_ocr_tab()
        ai_page = self._build_ai_tab()
        general_page = self._build_general_tab()
        self.tabs.addTab(self.account_page, "账户")
        self.tabs.addTab(self.sync_page, "数据同步")
        self.tabs.addTab(paths_page, "词典与数据")
        self.tabs.addTab(ocr_page, "手写 OCR")
        self.tabs.addTab(ai_page, "AI 服务")
        self.tabs.addTab(general_page, "通用")
        self.admin_page = self._build_admin_tab()
        self.admin_index = self.tabs.addTab(self.admin_page, "管理员")
        self.help_page = self._build_help_tab()
        self.help_index = self.tabs.addTab(self.help_page, "帮助")
        self._config_indexes = {
            self.tabs.indexOf(page) for page in (paths_page, ocr_page, ai_page, general_page)
        }
        layout.addWidget(self.tabs, 1)
        self._refresh_account_icon()

        self.footer = QWidget()
        footer = QHBoxLayout(self.footer)
        footer.setContentsMargins(14, 6, 14, 10)
        footer.setSpacing(10)
        self.save_status = status_label("")
        self.save_btn = QPushButton("保存设置")
        self.save_btn.setStyleSheet(
            f"QPushButton {{ background: {ACCENT}; color: white; border: none; border-radius: 6px;"
            " padding: 6px 22px; font-weight: 600; }"
            "QPushButton:hover { background: #1d4ed8; }"
        )
        self.save_btn.clicked.connect(self._save)
        footer.addWidget(self.save_status, 1)
        footer.addWidget(self.save_btn)
        self.tabs.setFooterWidget(self.footer)
        self.tabs.currentChanged.connect(self._tab_changed)
        self._tab_changed(0)

    def _build_admin_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)
        title = QLabel("管理员工具")
        title.setStyleSheet("font-size: 14pt; font-weight: 700; color: #111827;")
        layout.addWidget(title)
        layout.addWidget(
            muted("当前账号有云端词库管理权限；普通账号看不到这个标签页。")
        )
        self.admin_add_btn = QPushButton("词库扩容…")
        self.admin_add_btn.setStyleSheet(
            f"QPushButton {{ background: {ACCENT}; color: white; border: none; border-radius: 6px;"
            " padding: 8px 22px; font-weight: 600; }"
            "QPushButton:hover { background: #1d4ed8; }"
        )
        self.admin_add_btn.clicked.connect(self.admin_add_requested.emit)
        self.admin_modify_btn = QPushButton("词库修改…")
        self.admin_modify_btn.setStyleSheet(
            "QPushButton { background: #ffffff; color: #374151; border: 1px solid #d1d5db;"
            " border-radius: 6px; padding: 7px 22px; }"
            "QPushButton:hover { background: #f9fafb; border-color: #9ca3af; }"
        )
        self.admin_modify_btn.clicked.connect(self.admin_modify_requested.emit)
        row = QHBoxLayout()
        row.addWidget(self.admin_add_btn)
        row.addWidget(self.admin_modify_btn)
        row.addStretch(1)
        layout.addLayout(row)

        invite_box = QGroupBox("注册口令")
        invite_layout = QVBoxLayout(invite_box)
        invite_layout.setSpacing(8)
        invite_layout.addWidget(muted(
            "生成或更换普通用户 / 管理员注册口令；保存后立即生效，旧口令作废，"
            "新口令只显示这一次，请立刻发给需要注册的人。"
        ))
        self.invite_labels: dict[str, QLabel] = {}
        for kind, label in (("user", "普通用户口令"), ("admin", "管理员口令")):
            invite_row = QHBoxLayout()
            invite_row.setSpacing(8)
            name = QLabel(f"<b>{label}</b>")
            name.setMinimumWidth(96)
            status = QLabel("读取中…")
            status.setStyleSheet("color: #6b7280; font-size: 9.5pt;")
            status.setWordWrap(True)
            self.invite_labels[kind] = status
            generate_btn = QPushButton("生成新口令")
            generate_btn.setStyleSheet(SECONDARY_BUTTON)
            generate_btn.clicked.connect(
                lambda _checked=False, key=kind: self._rotate_invite(key)
            )
            custom_btn = QPushButton("自定义…")
            custom_btn.setStyleSheet(SECONDARY_BUTTON)
            custom_btn.clicked.connect(
                lambda _checked=False, key=kind: self._custom_invite(key)
            )
            invite_row.addWidget(name)
            invite_row.addWidget(status, 1)
            invite_row.addWidget(generate_btn)
            invite_row.addWidget(custom_btn)
            invite_layout.addLayout(invite_row)

        output_row = QHBoxLayout()
        output_row.setSpacing(8)
        self.invite_output = QLineEdit()
        self.invite_output.setReadOnly(True)
        self.invite_output.setPlaceholderText("新口令会显示在这里（只显示一次）")
        self.invite_output.setVisible(False)
        self.invite_copy_btn = QPushButton("复制")
        self.invite_copy_btn.setStyleSheet(SECONDARY_BUTTON)
        self.invite_copy_btn.setVisible(False)
        self.invite_copy_btn.clicked.connect(self._copy_invite)
        output_row.addWidget(self.invite_output, 1)
        output_row.addWidget(self.invite_copy_btn)
        invite_layout.addLayout(output_row)
        self.invite_status = status_label("")
        self.invite_status.setWordWrap(True)
        invite_layout.addWidget(self.invite_status)
        layout.addWidget(invite_box)
        layout.addStretch(1)
        return page

    # -- invite management -------------------------------------------------
    def _apply_invite_status(self, invites: Any) -> None:
        for item in invites or []:
            if not isinstance(item, dict):
                continue
            label = self.invite_labels.get(str(item.get("kind") or ""))
            if label is None:
                continue
            if not item.get("active"):
                label.setText("未启用")
                continue
            parts = [str(item.get("source") or "内置")]
            if item.get("updated_at"):
                parts.append(f"更新于 {item['updated_at']}")
            if item.get("updated_by"):
                parts.append(f"操作人 {item['updated_by']}")
            label.setText(" · ".join(parts))

    def refresh_invites(self) -> None:
        if self._invite_busy:
            return
        token = self.context.sync.state.token
        if not token:
            self.invite_status.setText("请先登录管理员账号")
            return
        self.invite_status.setText("正在读取口令状态…")

        def job():
            return cloud_client(token).invites()

        def ok(result: object) -> None:
            data = result if isinstance(result, dict) else {}
            self._apply_invite_status(data.get("invites"))
            self.invite_status.setText("")

        def fail(message: str) -> None:
            self.invite_status.setText(f"读取失败：{message}")

        run_task(self, job, ok, fail)

    def _rotate_invite(self, kind: str, code: str = "") -> None:
        if self._invite_busy:
            return
        token = self.context.sync.state.token
        if not token:
            self.invite_status.setText("请先登录管理员账号")
            return
        label = "管理员" if kind == "admin" else "普通用户"
        self._invite_busy = True
        self.invite_status.setText(f"正在更新{label}口令…")

        def job():
            return cloud_client(token).rotate_invite(kind, code)

        def ok(result: object) -> None:
            self._invite_busy = False
            data = result if isinstance(result, dict) else {}
            new_code = str(data.get("code") or "")
            self.invite_output.setVisible(True)
            self.invite_copy_btn.setVisible(True)
            self.invite_output.setText(new_code)
            self.invite_output.setFocus()
            self.invite_output.selectAll()
            self.invite_status.setText(
                f"已更新{label}口令：{new_code}（只显示这一次）"
            )
            self._apply_invite_status(data.get("invites"))

        def fail(message: str) -> None:
            self._invite_busy = False
            self.invite_status.setText(f"更新失败：{message}")

        run_task(self, job, ok, fail)

    def _custom_invite(self, kind: str) -> None:
        label = "管理员" if kind == "admin" else "普通用户"
        text, accepted = QInputDialog.getText(
            self,
            f"自定义{label}口令",
            "6-32 位字母或数字（会统一转大写，忽略空格和连字符）：",
            QLineEdit.EchoMode.Normal,
            "",
        )
        if not accepted:
            return
        code = str(text or "").strip()
        if not code:
            self.invite_status.setText("口令不能为空")
            return
        self._rotate_invite(kind, code)

    def _copy_invite(self) -> None:
        code = self.invite_output.text().strip()
        if not code:
            return
        QGuiApplication.clipboard().setText(code)
        self.invite_status.setText("已复制到剪贴板")

    def _build_help_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)
        view = QTextBrowser()
        view.setOpenExternalLinks(True)
        view.setFrameShape(QTextBrowser.Shape.NoFrame)
        view.setStyleSheet("QTextBrowser { background: transparent; border: none; }")
        view.setHtml(
            "<h2>使用说明</h2>"
            "<ol>"
            "<li><b>单词查询</b>：输入英文或中文释义，回车查词；点「加入当前词库」收藏。</li>"
            "<li><b>AI 翻译</b>：在「AI 服务」填好 API Key，粘贴句子后按 Ctrl+Enter；"
            "也可以点「图片识别」选照片，识别文字自动填进输入框；译文下的生词可勾选入库。</li>"
            "<li><b>手写建库</b>：添加或拖入手写照片，点「开始识别」，勾选后加入词库；"
            "默认由本地 PP-OCRv6 模型离线识别，「生成词表」可导出 Word / Excel / TXT。</li>"
            "<li><b>单词库</b>：新建多个词库并切换当前词库；「导出」生成 JSON / CSV，"
            "「导入」把分享文件加进来，「词表」把整库转成标准词形再导出。</li>"
            "<li><b>记词</b>：在单词库点「记词」进入全屏练习，只抽当前词库的未掌握单词，"
            "记对会自动标为已掌握。</li>"
            "<li><b>账户</b>：在「账户」页登录云端账号；不登录也能使用查词、翻译、识别和词库。</li>"
            "</ol>"
            "<h2>关于 EngHelper</h2>"
            f"<p><b>EngHelper {__version__}</b></p>"
            "<p>一个离线的英语辅学小工具：ECDICT 查词、AI 双向句子翻译、"
            "手写图片识别建库、多词库管理、全屏记词、词表导出与本机账户。</p>"
            "<p>词典数据来自 <a href='https://github.com/skywind3000/ECDICT'>ECDICT</a>（MIT 许可）；"
            "手写识别默认使用本地 PP-OCRv6_tiny 模型（PaddlePaddle，Apache-2.0），"
            "云端百度 OCR 可选且默认关闭；AI 翻译可接 DeepSeek、OpenCode Go 等兼容接口。</p>"
            "<p>ICP 备案：<a href='https://beian.miit.gov.cn/'>浙ICP备2026111970号</a></p>"
        )
        layout.addWidget(view, 1)
        return page

    def refresh_admin_visibility(self) -> None:
        account = self.context.account.account
        is_admin = bool(account and account.is_admin and self.context.sync.state.token)
        self.tabs.setTabVisible(self.admin_index, is_admin)
        if not is_admin and self.tabs.currentIndex() == self.admin_index:
            self.tabs.setCurrentIndex(0)

    def _refresh_account_icon(self) -> None:
        account = self.context.account.account
        if account is None:
            self.tabs.setTabIcon(0, QIcon())
            return
        self.tabs.setTabIcon(0, QIcon(avatar_pixmap(account.avatar, account.username, 18)))

    def _tab_changed(self, index: int) -> None:
        # Account/sync/admin/help changes are applied immediately; the save
        # button only belongs to the configuration tabs.
        config_tab = index in self._config_indexes
        self.footer.setVisible(config_tab)
        self.save_btn.setVisible(config_tab)
        self.save_status.setText("")
        if index == self.admin_index:
            self.refresh_invites()

    def _build_paths_tab(self) -> QWidget:
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)

        ecdict_group = QGroupBox("ECDICT 词典数据库")
        ecdict_layout = QVBoxLayout(ecdict_group)
        row = QHBoxLayout()
        self.ecdict_edit = QLineEdit()
        self.ecdict_edit.setPlaceholderText("例如 data/ecdict.db（相对路径以项目根目录为准）")
        browse = QPushButton("浏览…")
        browse.setStyleSheet(SECONDARY_BUTTON)
        browse.clicked.connect(self._browse_ecdict)
        check = QPushButton("检查")
        check.setStyleSheet(SECONDARY_BUTTON)
        check.clicked.connect(self._check_dict)
        row.addWidget(self.ecdict_edit, 1)
        row.addWidget(browse)
        row.addWidget(check)
        ecdict_layout.addLayout(row)
        self.ecdict_status = status_label("")
        ecdict_layout.addWidget(self.ecdict_status)
        ecdict_layout.addWidget(
            muted("ECDICT（MIT 许可）是离线词典；文件缺失时无法查词，但 AI 翻译仍可使用。")
        )
        layout.addWidget(ecdict_group)

        wordbook_group = QGroupBox("个人单词库目录")
        wordbook_layout = QVBoxLayout(wordbook_group)
        row2 = QHBoxLayout()
        self.wordbook_dir_edit = QLineEdit()
        browse2 = QPushButton("浏览…")
        browse2.setStyleSheet(SECONDARY_BUTTON)
        browse2.clicked.connect(self._browse_wordbooks)
        row2.addWidget(self.wordbook_dir_edit, 1)
        row2.addWidget(browse2)
        wordbook_layout.addLayout(row2)
        self.wordbook_status = status_label("")
        wordbook_layout.addWidget(self.wordbook_status)
        wordbook_layout.addWidget(
            muted("每个单词库是目录中的一个 JSON 文件；导出/导入都使用同一种格式。")
        )
        layout.addWidget(wordbook_group)
        layout.addStretch(1)
        return widget

    def _build_ocr_tab(self) -> QWidget:
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)

        title = QLabel("本地文字识别（PP-OCRv6_tiny · 离线）")
        title.setStyleSheet("font-weight: 700;")
        layout.addWidget(title)
        layout.addWidget(
            muted(
                "默认使用 PP-OCRv6_tiny 检测 + 识别模型处理照片：完全离线，不消耗云端额度，"
                "也不需要填写任何密钥。模型文件随软件提供，路径为 data/ocr/ppocr。"
            )
        )

        self.local_status = status_label("")
        self.local_status.setWordWrap(True)
        layout.addWidget(self.local_status)

        local_row = QHBoxLayout()
        self.local_check_btn = QPushButton("检查模型")
        self.local_check_btn.setStyleSheet(SECONDARY_BUTTON)
        self.local_check_btn.clicked.connect(self._refresh_local_ocr)
        self.local_open_btn = QPushButton("打开模型目录")
        self.local_open_btn.setStyleSheet(SECONDARY_BUTTON)
        self.local_open_btn.clicked.connect(self._open_local_ocr_dir)
        local_row.addWidget(self.local_check_btn)
        local_row.addWidget(self.local_open_btn)
        local_row.addStretch(1)
        layout.addLayout(local_row)

        divider = QLabel()
        divider.setFixedHeight(1)
        divider.setStyleSheet("background: #e5e7eb;")
        layout.addWidget(divider)

        cloud_title = QLabel("云端 OCR（百度智能云，可选）")
        cloud_title.setStyleSheet("font-weight: 700;")
        layout.addWidget(cloud_title)
        self.cloud_check = QCheckBox("启用云端 OCR（默认关闭）")
        self.cloud_check.setToolTip(
            "开启后，「手写建库」的识别引擎里才会出现百度云端选项；关闭时只使用本地模型。"
        )
        self.cloud_check.toggled.connect(self._update_cloud_enabled)
        layout.addWidget(self.cloud_check)

        self.cloud_box = QWidget()
        cloud_layout = QVBoxLayout(self.cloud_box)
        cloud_layout.setContentsMargins(0, 0, 0, 0)
        cloud_layout.setSpacing(8)
        form = QFormLayout()
        form.setSpacing(8)
        self.ocr_appid_edit = QLineEdit()
        self.ocr_key_edit = QLineEdit()
        self.ocr_secret_edit = QLineEdit()
        self.ocr_secret_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.ocr_mode_combo = QComboBox()
        for key, label in MODE_LABELS.items():
            self.ocr_mode_combo.addItem(label, key)
        self.ocr_direction_check = QCheckBox("自动检测图片方向（横拍/倒拍自动纠正）")
        form.addRow("AppID", self.ocr_appid_edit)
        form.addRow("API Key", self.ocr_key_edit)
        form.addRow("Secret Key", self.ocr_secret_edit)
        form.addRow("识别模式", self.ocr_mode_combo)
        form.addRow("", self.ocr_direction_check)
        cloud_layout.addLayout(form)

        row = QHBoxLayout()
        self.ocr_test_btn = QPushButton("测试鉴权")
        self.ocr_test_btn.setStyleSheet(SECONDARY_BUTTON)
        self.ocr_test_btn.clicked.connect(self._test_ocr)
        self.ocr_status = status_label("")
        row.addWidget(self.ocr_test_btn)
        row.addWidget(self.ocr_status, 1)
        cloud_layout.addLayout(row)

        hint = QLabel(
            "到 <a href='https://console.bce.baidu.com/ai/#/ai/ocr/overview/index'>百度智能云控制台</a> "
            "创建应用后获取 API Key / Secret Key，并确认已开通「手写文字识别」。<br>"
            "官方文档：<a href='https://cloud.baidu.com/doc/OCR/s/hk3h7y2qq'>手写文字识别</a> · "
            "<a href='https://cloud.baidu.com/doc/OCR/s/Ek3h7xypm'>通用文字识别</a>"
        )
        hint.setOpenExternalLinks(True)
        hint.setStyleSheet(HINT)
        hint.setWordWrap(True)
        cloud_layout.addWidget(hint)
        layout.addWidget(self.cloud_box)
        layout.addStretch(1)
        self._update_cloud_enabled(False)
        return widget

    def _update_cloud_enabled(self, enabled: bool | None = None) -> None:
        if enabled is None:
            enabled = self.cloud_check.isChecked()
        self.cloud_box.setEnabled(bool(enabled))

    def _refresh_local_ocr(self) -> None:
        try:
            from ..ppocr import describe_model

            info = describe_model(self.context.config.ocr_model_dir)
        except Exception as exc:  # noqa: BLE001 - missing numpy/onnxruntime is common
            self.local_status.setText(f"本地识别不可用：{exc}")
            self.local_status.setStyleSheet("color: #b91c1c; font-size: 9.5pt;")
            return
        if info["error"]:
            self.local_status.setText(
                f"模型已安装，但运行环境不完整：{info['error']}。"
                "请安装 onnxruntime 后重启（pip install onnxruntime numpy）。"
            )
            self.local_status.setStyleSheet("color: #b45309; font-size: 9.5pt;")
            return
        if not info["installed"]:
            self.local_status.setText(
                f"未找到本地模型（{info['dir']}）。本地识别需要 model.onnx 与 syms.txt，"
                "可重新运行 scripts/fetch_ocr_models.py 生成。"
            )
            self.local_status.setStyleSheet("color: #b91c1c; font-size: 9.5pt;")
            return
        size = info["bytes"] / 1e6
        self.local_status.setText(f"模型已就绪 · {size:.1f} MB · 离线识别可用 · {info['dir']}")
        self.local_status.setStyleSheet("color: #047857; font-size: 9.5pt;")

    def _open_local_ocr_dir(self) -> None:
        path = self.context.config.ocr_model_dir
        path.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))

    def _build_ai_tab(self) -> QWidget:
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)

        provider_row = QHBoxLayout()
        provider_row.addWidget(QLabel("服务商"))
        self.provider_combo = QComboBox()
        provider_row.addWidget(self.provider_combo, 1)
        self.reset_provider_btn = QPushButton("恢复默认地址")
        self.reset_provider_btn.setStyleSheet(SECONDARY_BUTTON)
        self.reset_provider_btn.clicked.connect(self._reset_provider)
        provider_row.addWidget(self.reset_provider_btn)
        layout.addLayout(provider_row)

        form = QFormLayout()
        form.setSpacing(8)
        self.provider_label_edit = QLineEdit()
        self.chat_base_edit = QLineEdit()
        self.models_url_edit = QLineEdit()
        self.api_key_edit = QLineEdit()
        self.api_key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.model_combo = QComboBox()
        self.model_combo.setEditable(True)
        self.headers_edit = QPlainTextEdit()
        self.headers_edit.setPlaceholderText('{"X-Custom-Header": "value"}')
        self.headers_edit.setFixedHeight(58)
        form.addRow("显示名称", self.provider_label_edit)
        form.addRow("Chat 地址", self.chat_base_edit)
        form.addRow("模型目录", self.models_url_edit)
        form.addRow("API Key", self.api_key_edit)
        form.addRow("默认模型", self.model_combo)
        form.addRow("额外请求头", self.headers_edit)
        layout.addLayout(form)

        row = QHBoxLayout()
        self.ai_test_btn = QPushButton("测试连接 / 拉取模型")
        self.ai_test_btn.setStyleSheet(SECONDARY_BUTTON)
        self.ai_test_btn.clicked.connect(self._test_ai)
        self.ai_status = status_label("")
        self.ai_status.setWordWrap(True)
        row.addWidget(self.ai_test_btn)
        row.addWidget(self.ai_status, 1)
        layout.addLayout(row)

        hint = QLabel(
            "Chat 地址需包含版本路径，例如 DeepSeek：<code>https://api.deepseek.com/v1</code>；"
            "OpenCode Go：<code>https://opencode.ai/inference/go/openai/v1</code>。<br>"
            "OpenCode Go 的请求必须带 <code>x-opencode-session</code> 头；留空时程序会自动生成一个会话 ID。"
            "模型目录留空表示按 Chat 地址推导。<br>"
            "额外请求头使用 JSON 对象格式，值留空会自动填充。"
        )
        hint.setStyleSheet(HINT)
        hint.setWordWrap(True)
        layout.addWidget(hint)
        layout.addStretch(1)
        return widget

    def _build_general_tab(self) -> QWidget:
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)

        form = QFormLayout()
        form.setSpacing(8)
        self.proxy_edit = QLineEdit()
        self.proxy_edit.setPlaceholderText("例如 http://127.0.0.1:7890，留空表示直连")
        self.timeout_spin = QSpinBox()
        self.timeout_spin.setRange(10, 600)
        self.timeout_spin.setSuffix(" 秒")
        self.filter_check = QCheckBox("默认过滤常见虚词（the / a / is …）")
        form.addRow("网络代理", self.proxy_edit)
        form.addRow("请求超时", self.timeout_spin)
        form.addRow("", self.filter_check)
        layout.addLayout(form)

        layout.addWidget(QLabel("自定义翻译提示词（留空使用默认）"))
        self.system_prompt_edit = QPlainTextEdit()
        self.system_prompt_edit.setPlaceholderText("例如：请用简洁的口语中文翻译，并指出原文中的短语搭配…")
        self.system_prompt_edit.setFixedHeight(120)
        layout.addWidget(self.system_prompt_edit)

        row = QHBoxLayout()
        open_config_btn = QPushButton("打开配置文件所在目录")
        open_config_btn.setStyleSheet(SECONDARY_BUTTON)
        open_config_btn.clicked.connect(
            lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.context.config.path.parent)))
        )
        row.addWidget(open_config_btn)
        row.addStretch(1)
        layout.addLayout(row)
        layout.addWidget(
            muted("配置保存在项目根目录的 config.json（权限 600，已被 .gitignore 忽略），请勿提交到公开仓库。")
        )
        layout.addStretch(1)
        return widget

    # -- loading -----------------------------------------------------------
    def _load_all(self) -> None:
        self.ecdict_edit.setText(str(self._get("ecdict_db", "")))
        self.wordbook_dir_edit.setText(str(self._get("wordbook_dir", "")))
        self._check_dict()
        self._update_wordbook_status()

        self.cloud_check.setChecked(bool(self._get("ocr.cloud_enabled", False)))
        self._update_cloud_enabled(self.cloud_check.isChecked())
        self._refresh_local_ocr()
        self.ocr_appid_edit.setText(str(self._get("ocr.app_id", "")))
        self.ocr_key_edit.setText(str(self._get("ocr.api_key", "")))
        self.ocr_secret_edit.setText(str(self._get("ocr.secret_key", "")))
        index = self.ocr_mode_combo.findData(str(self._get("ocr.mode", "handwriting")))
        self.ocr_mode_combo.setCurrentIndex(max(0, index))
        self.ocr_direction_check.setChecked(bool(self._get("ocr.detect_direction", True)))

        self._load_provider_list()
        self._load_provider_fields(self._current_provider)

        self.proxy_edit.setText(str(self._get("ai.proxy", "")))
        self.timeout_spin.setValue(int(self._get("ai.timeout", 120) or 120))
        self.filter_check.setChecked(bool(self._get("ui.filter_stopwords", True)))
        self.system_prompt_edit.setPlainText(str(self._get("ai.system_prompt", "")))

    def _load_provider_list(self) -> None:
        providers = self._get("ai.providers", {}) or {}
        self.provider_combo.blockSignals(True)
        self.provider_combo.clear()
        for key, data in providers.items():
            self.provider_combo.addItem(str(data.get("label") or key), key)
        index = self.provider_combo.findData(self._current_provider)
        if index < 0 and self.provider_combo.count():
            index = 0
            self._current_provider = str(self.provider_combo.itemData(0))
        self.provider_combo.setCurrentIndex(max(0, index))
        self.provider_combo.blockSignals(False)
        self.provider_combo.currentIndexChanged.connect(self._provider_switched)

    def _load_provider_fields(self, key: str) -> None:
        data = (self._get("ai.providers", {}) or {}).get(key, {}) or {}
        self.provider_label_edit.setText(str(data.get("label") or key))
        self.chat_base_edit.setText(str(data.get("chat_base_url") or ""))
        self.models_url_edit.setText(str(data.get("models_url") or ""))
        self.api_key_edit.setText(str(data.get("api_key") or ""))
        self.model_combo.clear()
        model = str(data.get("model") or "")
        if model:
            self.model_combo.addItem(model)
        self.model_combo.setCurrentText(model)
        headers = data.get("extra_headers") or {}
        self.headers_edit.setPlainText(json.dumps(headers, ensure_ascii=False, indent=2) if headers else "")

    def _commit_provider_fields(self) -> bool:
        key = self._current_provider
        headers: dict[str, str] = {}
        raw = self.headers_edit.toPlainText().strip()
        if raw:
            try:
                parsed = json.loads(raw)
            except json.JSONDecodeError as exc:
                QMessageBox.warning(self, "请求头格式错误", f"额外请求头不是合法 JSON：\n{exc}")
                return False
            if not isinstance(parsed, dict):
                QMessageBox.warning(self, "请求头格式错误", "额外请求头必须是 JSON 对象。")
                return False
            headers = {str(k): "" if v is None else str(v) for k, v in parsed.items()}
        self._set(
            f"ai.providers.{key}",
            {
                "label": self.provider_label_edit.text().strip() or key,
                "chat_base_url": self.chat_base_edit.text().strip(),
                "models_url": self.models_url_edit.text().strip(),
                "api_key": self.api_key_edit.text().strip(),
                "model": self.model_combo.currentText().strip(),
                "extra_headers": headers,
                "model_bases": (self._get(f"ai.providers.{key}.model_bases", {}) or {}),
            },
        )
        return True

    def _provider_switched(self, index: int) -> None:
        if index < 0:
            return
        key = str(self.provider_combo.itemData(index))
        if key == self._current_provider:
            return
        if not self._commit_provider_fields():
            self.provider_combo.blockSignals(True)
            previous = self.provider_combo.findData(self._current_provider)
            self.provider_combo.setCurrentIndex(max(0, previous))
            self.provider_combo.blockSignals(False)
            return
        self._current_provider = key
        self._load_provider_fields(key)

    def _reset_provider(self) -> None:
        from ..config import DEFAULT_PROVIDERS

        preset = DEFAULT_PROVIDERS.get(self._current_provider)
        if not preset:
            QMessageBox.information(self, "无默认配置", "该服务商没有内置默认值，请手动填写。")
            return
        self.chat_base_edit.setText(str(preset["chat_base_url"]))
        self.models_url_edit.setText(str(preset["models_url"]))
        self.provider_label_edit.setText(str(preset["label"]))
        self.model_combo.setCurrentText(str(preset["model"]))
        self.headers_edit.setPlainText(json.dumps(preset["extra_headers"], ensure_ascii=False, indent=2))
        self.ai_status.setText("已恢复默认地址（API Key 不变）")

    # -- actions -----------------------------------------------------------
    def _browse_ecdict(self) -> None:
        file, _ = QFileDialog.getOpenFileName(self, "选择 ecdict.db", "", "SQLite 数据库 (*.db);;所有文件 (*)")
        if file:
            self.ecdict_edit.setText(file)
            self._check_dict()

    def _browse_wordbooks(self) -> None:
        directory = QFileDialog.getExistingDirectory(self, "选择单词库目录", str(self.context.config.wordbook_dir))
        if directory:
            self.wordbook_dir_edit.setText(directory)
            self._update_wordbook_status()

    def _check_dict(self) -> None:
        raw = self.ecdict_edit.text().strip()
        path = Path(raw).expanduser()
        if raw and not path.is_absolute():
            from ..config import PROJECT_ROOT

            path = PROJECT_ROOT / path
        if not path.exists():
            self.ecdict_status.setText(f"未找到：{path}")
            self.ecdict_status.setStyleSheet("color: #b91c1c; font-size: 9.5pt;")
            return
        try:
            import sqlite3

            with sqlite3.connect(f"file:{path}?mode=ro", uri=True) as conn:
                count = conn.execute("SELECT count(*) FROM stardict").fetchone()[0]
            self.ecdict_status.setText(f"可用：{count:,} 条词条 · {path}")
            self.ecdict_status.setStyleSheet("color: #047857; font-size: 9.5pt;")
        except Exception as exc:  # noqa: BLE001
            self.ecdict_status.setText(f"无法读取词典：{exc}")
            self.ecdict_status.setStyleSheet("color: #b91c1c; font-size: 9.5pt;")

    def _update_wordbook_status(self) -> None:
        raw = self.wordbook_dir_edit.text().strip()
        path = Path(raw).expanduser()
        if raw and not path.is_absolute():
            from ..config import PROJECT_ROOT

            path = PROJECT_ROOT / path
        count = len(list(path.glob("*.json"))) if path.exists() else 0
        self.wordbook_status.setText(f"目录中有 {count} 个单词库文件 · {path}")

    def _test_ocr(self) -> None:
        self.ocr_test_btn.setEnabled(False)
        self.ocr_status.setText("正在连接百度 OCR…")
        api_key = self.ocr_key_edit.text().strip()
        secret = self.ocr_secret_edit.text().strip()

        def job():
            client = BaiduOCRClient(api_key, secret)
            client.access_token()
            return True

        def ok(_) -> None:
            self.ocr_test_btn.setEnabled(True)
            self.ocr_status.setText("鉴权成功，可以开始识别")
            self.ocr_status.setStyleSheet("color: #047857; font-size: 9.5pt;")

        def fail(message: str) -> None:
            self.ocr_test_btn.setEnabled(True)
            self.ocr_status.setText(f"失败：{message}")
            self.ocr_status.setStyleSheet("color: #b91c1c; font-size: 9.5pt;")

        run_task(self, job, ok, fail)

    def _draft_provider(self, key: str) -> Provider:
        data = (self._get("ai.providers", {}) or {}).get(key, {}) or {}
        return Provider.from_config(
            key,
            data,
            timeout=float(self._get("ai.timeout", 120) or 120),
            proxy=str(self._get("ai.proxy", "") or ""),
        )

    def _test_ai(self) -> None:
        if not self._commit_provider_fields():
            return
        key = self._current_provider
        self.ai_test_btn.setEnabled(False)
        self.ai_status.setText("正在请求模型目录…")
        self.ai_status.setStyleSheet(HINT)

        def job():
            provider = self._draft_provider(key)
            translator = Translator(provider)
            models = translator.list_models()
            return [(model.id, model.base_url) for model in models]

        def ok(result) -> None:
            self.ai_test_btn.setEnabled(True)
            models = list(result)
            bases = {model_id: base for model_id, base in models if base}
            if bases:
                self._set(f"ai.providers.{key}.model_bases", bases)
            current = self.model_combo.currentText().strip()
            self.model_combo.blockSignals(True)
            self.model_combo.clear()
            for model_id, _ in models:
                self.model_combo.addItem(model_id)
            self.model_combo.setEditable(True)
            self.model_combo.setCurrentText(current or (models[0][0] if models else ""))
            self.model_combo.blockSignals(False)
            self.ai_status.setText(f"连接成功，获取到 {len(models)} 个模型")
            self.ai_status.setStyleSheet("color: #047857; font-size: 9.5pt;")

        def fail(message: str) -> None:
            self.ai_test_btn.setEnabled(True)
            self.ai_status.setText(f"失败：{message}")
            self.ai_status.setStyleSheet("color: #b91c1c; font-size: 9.5pt;")

        run_task(self, job, ok, fail)

    # -- save ---------------------------------------------------------------
    def _save(self) -> None:
        if not self._commit_provider_fields():
            return
        self._set("ecdict_db", self.ecdict_edit.text().strip() or "data/ecdict.db")
        self._set("wordbook_dir", self.wordbook_dir_edit.text().strip() or "data/wordbooks")
        cloud_enabled = self.cloud_check.isChecked()
        self._set("ocr.cloud_enabled", cloud_enabled)
        if not cloud_enabled:
            self._set("ocr.engine", "local")
        self._set("ocr.app_id", self.ocr_appid_edit.text().strip())
        self._set("ocr.api_key", self.ocr_key_edit.text().strip())
        self._set("ocr.secret_key", self.ocr_secret_edit.text().strip())
        self._set("ocr.mode", str(self.ocr_mode_combo.currentData() or "handwriting"))
        self._set("ocr.detect_direction", self.ocr_direction_check.isChecked())
        self._set("ai.active_provider", self._current_provider)
        self._set("ai.proxy", self.proxy_edit.text().strip())
        self._set("ai.timeout", int(self.timeout_spin.value()))
        self._set("ai.system_prompt", self.system_prompt_edit.toPlainText().strip())
        self._set("ui.filter_stopwords", self.filter_check.isChecked())

        if self._get("current_wordbook", "") not in self._list_wordbook_names():
            self._set("current_wordbook", "")

        self.context.config.data = self.draft
        try:
            self.context.config.save()
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "保存失败", str(exc))
            return
        self.context.reload_from_config()
        self.save_status.setText("设置已保存")
        self.save_status.setStyleSheet("color: #047857; font-size: 9.5pt;")

    def _list_wordbook_names(self) -> list[str]:
        directory = Path(str(self._get("wordbook_dir", ""))).expanduser()
        if not directory.is_absolute():
            from ..config import PROJECT_ROOT

            directory = PROJECT_ROOT / directory
        names: list[str] = []
        for path in directory.glob("*.json"):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                names.append(str(data.get("name") or path.stem))
            except (OSError, json.JSONDecodeError):
                continue
        return names


# Backwards-compatible name for callers that still import SettingsDialog.
SettingsDialog = SettingsTab


class SettingsPage(QWidget):
    """Settings as a full page, opened from the gear in the tab-bar corner.

    Mirrors the mobile app: the main window swaps its tab pane for this page and
    the header carries a back button instead of keeping "设置" as a peer tab.
    """

    back_requested = pyqtSignal()

    def __init__(self, context: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("settingsPage")
        self.context = context

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        header = QWidget()
        header.setObjectName("settingsHeader")
        row = QHBoxLayout(header)
        row.setContentsMargins(12, 8, 14, 8)
        row.setSpacing(10)
        self.back_btn = QToolButton()
        self.back_btn.setObjectName("settingsBack")
        self.back_btn.setToolTip("返回（Esc）")
        self.back_btn.setIcon(chevron_icon(16, "#4b5563"))
        self.back_btn.setIconSize(QSize(16, 16))
        self.back_btn.setFixedSize(32, 32)
        self.back_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.back_btn.clicked.connect(self.back_requested.emit)
        self.title_label = QLabel("设置")
        self.title_label.setObjectName("settingsTitle")
        row.addWidget(self.back_btn)
        row.addWidget(self.title_label)
        row.addStretch(1)
        layout.addWidget(header)

        self.settings = SettingsTab(context, self)
        layout.addWidget(self.settings, 1)

        self.setStyleSheet(
            "QWidget#settingsHeader { background: #ffffff; border-bottom: 1px solid #e5e7eb; }"
            "QLabel#settingsTitle { font-size: 13pt; font-weight: 700; color: #111827; }"
            "QToolButton#settingsBack { background: #ffffff; border: 1px solid #e5e7eb;"
            " border-radius: 8px; }"
            "QToolButton#settingsBack:hover { background: #eff6ff; border-color: #bfdbfe; }"
            "QToolButton#settingsBack:focus { background: #eff6ff; border-color: #2563eb; }"
            "QToolButton#settingsBack:pressed { background: #dbeafe; }"
        )
