#!/usr/bin/env python3
"""Verify the window frame on Windows and capture what the user actually sees.

``window.grab()`` never contains the drop shadow (the compositor draws it), so
this tool grabs the screen around the real main window and saves it to
``windows/build/shadow-check.png``.

    windows\\.venv\\Scripts\\python.exe windows\\scripts\\shadow_check.py
    windows\\.venv\\Scripts\\python.exe windows\\scripts\\shadow_check.py --maximized
"""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

MAXIMIZED = "--maximized" in sys.argv[1:]

WINDOWS_DIR = Path(__file__).resolve().parent.parent
REPO_ROOT = WINDOWS_DIR.parent

sys.path.insert(0, str(WINDOWS_DIR))
sys.path.insert(0, str(REPO_ROOT / "desktop"))
os.environ.setdefault("ENGHELPER_LOG", "WARNING")

import platform_win  # noqa: E402
import shadow_win  # noqa: E402

platform_win.bootstrap(REPO_ROOT)
platform_win.configure_qt()

workdir = Path(tempfile.mkdtemp(prefix="enghelper-shadow-"))
os.environ["ENGHELPER_CONFIG"] = str(workdir / "config.json")
os.environ["ENGHELPER_DATA_DIR"] = str(workdir)

from PIL import ImageGrab  # noqa: E402
from PyQt6.QtTest import QTest  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

app = QApplication(sys.argv)
mode = platform_win.install_frame_policy()

from enghelper.config import Config  # noqa: E402
from enghelper.ui.context import AppContext  # noqa: E402
from enghelper.ui.main_window import MainWindow  # noqa: E402
from enghelper.ui.theme import apply as apply_theme  # noqa: E402

apply_theme(app)
config = Config(workdir / "config.json")
config.set("ecdict_db", str(REPO_ROOT / "data" / "ecdict.db"))
config.save()

window = MainWindow(AppContext(config))
window.resize(1180, 800)
window.show()
installed = platform_win.install_native_shadow(window)
QTest.qWait(900)
if MAXIMIZED:
    window.showMaximized()
    QTest.qWait(900)

hwnd = int(window.winId())
style, ex_style = shadow_win.styles(hwnd)
rect = shadow_win.window_rect(hwnd)

print(f"frame mode     : {mode}")
print(f"dwm shadow     : {installed}")
print(f"thick frame    : {(style & shadow_win.WS_THICKFRAME) != 0}")
print(f"layered        : {(ex_style & shadow_win.WS_EX_LAYERED) != 0}")
print(f"window rect    : {rect}")

if rect and not MAXIMIZED:
    pad = 40
    box = (rect[0] - pad, rect[1] - pad, rect[2] + pad, rect[3] + pad)
    out = WINDOWS_DIR / "build" / "shadow-check.png"
    out.parent.mkdir(parents=True, exist_ok=True)
    ImageGrab.grab(bbox=box, all_screens=True).save(out)
    print(f"screenshot     : {out}")
else:
    available = window.screen().availableGeometry()
    print(f"available      : {available.x()},{available.y()} {available.width()}x{available.height()}")
    print(f"geometry       : {window.geometry()}")

window.close()
print("done")
