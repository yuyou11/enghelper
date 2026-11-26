#!/usr/bin/env python3
"""EngHelper entry point for Windows.

The application itself is the shared PyQt6 code in ``desktop/enghelper``; this
module only performs the Windows setup (see :mod:`platform_win`) and then runs
the same window the Linux build uses.

Source checkout::

    windows\\.venv\\Scripts\\python.exe windows\\main.py
    windows\\.venv\\Scripts\\python.exe windows\\main.py --config D:\\tmp\\config.json

Frozen (PyInstaller): the bundled ``EngHelper.exe`` runs exactly this code
with ``sys.frozen`` set, so user data lands in ``%APPDATA%``/``%LOCALAPPDATA%``.
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parent

if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import platform_win  # noqa: E402  - needs windows/ on sys.path first


def parse_args(argv: list[str]) -> argparse.Namespace:
    from enghelper import __version__

    parser = argparse.ArgumentParser(description="EngHelper 英语辅学工具（Windows）")
    parser.add_argument(
        "--config",
        type=Path,
        default=None,
        help="配置文件路径（开发时默认项目根目录的 config.json）",
    )
    parser.add_argument("--frame", choices=platform_win.FRAME_CHOICES, default=None,
                        help="窗口边框策略：off（默认）/ painted / native")
    parser.add_argument("--version", action="version", version=f"EngHelper {__version__} (Windows)")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    settings = platform_win.bootstrap(REPO_ROOT)
    args = parse_args(list(sys.argv[1:] if argv is None else argv))
    if args.frame:
        os.environ[platform_win.FRAME_ENV] = args.frame

    logging.basicConfig(
        level=os.environ.get("ENGHELPER_LOG", "WARNING").upper(),
        format="%(levelname)s %(name)s: %(message)s",
    )
    logging.getLogger(__name__).debug("bootstrap: %s", settings)

    platform_win.configure_qt()

    from PyQt6.QtWidgets import QApplication, QMessageBox

    app = QApplication(sys.argv)
    app.setApplicationName("EngHelper")
    app.setApplicationDisplayName("EngHelper · 英语辅学")
    app.setOrganizationName("Shark")
    app.setDesktopFileName("enghelper")

    platform_win.install_taskbar_identity()
    platform_win.install_frame_policy()

    from enghelper import __version__
    from enghelper.config import Config, ConfigError
    from enghelper.ui.context import AppContext
    from enghelper.ui.icon import app_icon
    from enghelper.ui.main_window import MainWindow
    from enghelper.ui.theme import apply as apply_theme

    app.setApplicationVersion(__version__)
    app.setWindowIcon(app_icon())
    apply_theme(app)

    try:
        config = Config(args.config)
    except ConfigError as exc:
        QMessageBox.critical(None, "配置错误", str(exc))
        return 2

    try:
        context = AppContext(config)
    except Exception as exc:  # noqa: BLE001 - surface startup failures in a dialog
        QMessageBox.critical(None, "启动失败", f"初始化失败：{exc}")
        return 1

    window = MainWindow(context)
    window.show()
    platform_win.install_native_shadow(window)
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
