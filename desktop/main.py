#!/usr/bin/env python3
"""EngHelper entry point.

Usage:  python3 desktop/main.py [--config PATH]
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
from pathlib import Path

from PyQt6.QtWidgets import QApplication, QMessageBox

from enghelper import __version__
from enghelper.config import Config, ConfigError
from enghelper.ui.context import AppContext
from enghelper.ui.icon import app_icon
from enghelper.ui.main_window import MainWindow
from enghelper.ui.theme import apply as apply_theme


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="EngHelper 英语辅学工具")
    parser.add_argument(
        "--config",
        type=Path,
        default=None,
        help="配置文件路径（默认使用项目根目录的 config.json）",
    )
    parser.add_argument("--version", action="version", version=f"EngHelper {__version__}")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(list(sys.argv[1:] if argv is None else argv))
    logging.basicConfig(
        level=os.environ.get("ENGHELPER_LOG", "WARNING").upper(),
        format="%(levelname)s %(name)s: %(message)s",
    )
    app = QApplication(sys.argv)
    app.setApplicationName("EngHelper")
    app.setApplicationVersion(__version__)
    app.setDesktopFileName("enghelper")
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
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
