# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for the Windows build.

Entry point is ``windows/main.py``; the application code stays in
``desktop/enghelper`` so both platforms share one implementation.  The
dictionary (118 MB) and the PP-OCR models are bundled next to the exe, which is
why the build is a one-directory bundle (``--onedir``) rather than a single
file: a 150 MB self-extracting exe would unpack on every launch.

    python -m PyInstaller --noconfirm --clean windows\packaging\enghelper.spec ^
        --distpath dist\windows --workpath windows\build\pyinstaller
"""

from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files

ROOT = Path(SPECPATH).resolve().parent.parent  # windows/packaging -> repo root
WINDOWS = ROOT / "windows"
DESKTOP = ROOT / "desktop"

# collect_data_files imports the package, so the source tree must be importable.
import sys

sys.path.insert(0, str(DESKTOP))

datas = [
    (str(ROOT / "data" / "ecdict.db"), "data"),
    (str(ROOT / "data" / "ocr" / "ppocr"), "data/ocr/ppocr"),
]
# cloud_ca.crt and ui/enghelper.png are resolved relative to the package files.
datas += collect_data_files("enghelper", includes=["cloud_ca.crt", "ui/*.png", "*.json"])

hiddenimports = [
    "platform_win",
    "shadow_win",
    "enghelper.ui.account_page",
    "enghelper.ui.admin_dict",
    "enghelper.ui.checkin_calendar",
    "enghelper.ui.recite",
    "enghelper.ui.settings_dialog",
]

excludes = [
    # Nothing in the app touches these, and each one is tens of MB.
    "PyQt6.QtWebEngineCore",
    "PyQt6.QtWebEngineWidgets",
    "PyQt6.QtWebEngineQuick",
    "PyQt6.QtQml",
    "PyQt6.QtQuick",
    "PyQt6.QtQuick3D",
    "PyQt6.QtMultimedia",
    "PyQt6.QtMultimediaWidgets",
    "PyQt6.QtDesigner",
    "PyQt6.QtHelp",
    "PyQt6.QtSql",
    "PyQt6.QtPdf",
    "PyQt6.QtBluetooth",
    "PyQt6.QtPositioning",
    "tkinter",
]

icon_path = WINDOWS / "packaging" / "enghelper.ico"

a = Analysis(
    [str(WINDOWS / "main.py")],
    pathex=[str(DESKTOP), str(WINDOWS)],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
    optimize=0,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="EngHelper",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=str(icon_path) if icon_path.is_file() else None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="EngHelper",
)
