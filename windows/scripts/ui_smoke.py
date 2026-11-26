#!/usr/bin/env python3
"""Headless smoke test for the Windows build.

Builds the real main window, renders one frame to ``windows/build/smoke.png``
and reports the geometry, so a broken import or a crashed startup shows up
without opening a window on the desktop.

    windows\\.venv\\Scripts\\python.exe windows\\scripts\\ui_smoke.py
    windows\\.venv\\Scripts\\python.exe windows\\scripts\\ui_smoke.py --visible
    windows\\.venv\\Scripts\\python.exe windows\\scripts\\ui_smoke.py --visible --maximized

``--visible`` uses the native Windows platform plugin (real fonts, real frame)
and closes the window again right after the screenshot.  ``--maximized``
exercises the maximised frameless state (radius 0, no transparent margins).
"""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

VISIBLE = "--visible" in sys.argv[1:]
MAXIMIZED = "--maximized" in sys.argv[1:]

WINDOWS_DIR = Path(__file__).resolve().parent.parent
REPO_ROOT = WINDOWS_DIR.parent

sys.path.insert(0, str(WINDOWS_DIR))
sys.path.insert(0, str(REPO_ROOT / "desktop"))

if not VISIBLE:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("ENGHELPER_LOG", "WARNING")

import platform_win  # noqa: E402

platform_win.bootstrap(REPO_ROOT)
platform_win.configure_qt()

# Isolate the run: a throw-away config + data dir, the real dictionary.
workdir = Path(tempfile.mkdtemp(prefix="enghelper-smoke-"))
os.environ["ENGHELPER_CONFIG"] = str(workdir / "config.json")
os.environ["ENGHELPER_DATA_DIR"] = str(workdir)

from PyQt6.QtWidgets import QApplication  # noqa: E402

app = QApplication(sys.argv)
platform_win.install_taskbar_identity()
frame = platform_win.install_frame_policy()

from enghelper import __version__  # noqa: E402
from enghelper.config import Config  # noqa: E402
from enghelper.ui.context import AppContext  # noqa: E402
from enghelper.ui.main_window import MainWindow  # noqa: E402
from enghelper.ui.theme import apply as apply_theme  # noqa: E402

apply_theme(app)
config = Config(workdir / "config.json")
config.set("ecdict_db", str(REPO_ROOT / "data" / "ecdict.db"))
config.save()

context = AppContext(config)
window = MainWindow(context)
window.resize(1180, 800)
window.show()
if VISIBLE:
    from PyQt6.QtTest import QTest

    QTest.qWait(700)  # let the compositor resolve the frame + fonts
    if MAXIMIZED:
        window.showMaximized()
        QTest.qWait(700)
else:
    for _ in range(5):
        app.processEvents()

out = WINDOWS_DIR / "build" / "smoke.png"
out.parent.mkdir(parents=True, exist_ok=True)
assert window.grab().save(str(out)), f"cannot write {out}"

print(f"version   : {__version__}")
print(f"frame     : {frame}")
print(f"platform  : {app.platformName()}")
print(f"tabs      : {window.tabs.count()} -> {[window.tabs.tabText(i) for i in range(window.tabs.count())]}")
entry = context.dictdb().lookup("abandon")
print(f"lookup    : {entry.word if entry else 'MISS'} -> {(entry.translation or '')[:24] if entry else ''}")
print(f"wordbooks : {context.store.names()}")
print(f"geometry  : {window.width()}x{window.height()}")
print(f"screenshot: {out}")
print("smoke OK")
