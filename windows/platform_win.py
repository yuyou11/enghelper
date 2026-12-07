"""Windows-specific setup for the EngHelper desktop application.

The Qt application itself is shared with the Linux build and lives in
``desktop/enghelper``; this module only adds what Windows needs:

* data directories (``%APPDATA%`` / ``%LOCALAPPDATA%``) for the frozen build,
  while a source checkout keeps everything inside the repository;
* a taskbar identity so the window groups under its own icon instead of
  ``python.exe``;
* a HiDPI rounding policy that keeps 125 %/150 % scaling crisp;
* the frame strategy: KWin's compositor shadow does not exist here, so the
  frameless window runs with ``ShadowMode.OFF`` (rounded corners, no shadow)
  unless ``ENGHELPER_WIN_FRAME`` asks for ``painted`` or ``native``.

Nothing in here is imported by the Linux entry point, so ``desktop/`` keeps
behaving exactly as before.
"""

from __future__ import annotations

import ctypes
import logging
import os
import sys
from pathlib import Path

LOG = logging.getLogger(__name__)

APP_USER_MODEL_ID = "Shark.EngHelper.Desktop"
FRAME_ENV = "ENGHELPER_WIN_FRAME"
DEFAULT_FRAME = "shadow"
FRAME_CHOICES = ("shadow", "off", "painted", "native")


def is_frozen() -> bool:
    """True when running from a PyInstaller bundle."""
    return bool(getattr(sys, "frozen", False))


def bundle_root() -> Path:
    """Directory that holds bundled read-only data (exe dir or ``_MEIPASS``)."""
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        return Path(meipass)
    if is_frozen():
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def _appdata() -> Path:
    return Path(os.environ.get("APPDATA") or (Path.home() / "AppData" / "Roaming"))


def _localappdata() -> Path:
    return Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local"))


def bootstrap(repo_root: Path) -> dict[str, str]:
    """Prepare ``sys.path`` and the environment; return the effective settings.

    A source checkout keeps the Linux defaults (``config.json`` and ``data/``
    at the repository root) so the two platforms share one working tree.  A
    frozen build stores user data under ``%APPDATA%`` / ``%LOCALAPPDATA%`` and
    reads the dictionary and OCR models from the bundle.
    """
    desktop = repo_root / "desktop"
    for entry in (str(repo_root), str(desktop), str(repo_root / "windows")):
        if entry not in sys.path:
            sys.path.insert(0, entry)

    settings: dict[str, str] = {"mode": "source"}
    if is_frozen():
        root = bundle_root()
        data_dir = _localappdata() / "EngHelper"
        config_path = _appdata() / "EngHelper" / "config.json"
        os.environ.setdefault("ENGHELPER_DATA_DIR", str(data_dir))
        os.environ.setdefault("ENGHELPER_CONFIG", str(config_path))
        os.environ.setdefault("ENGHELPER_ECDICT", str(root / "data" / "ecdict.db"))
        os.environ.setdefault("ENGHELPER_OCR_DIR", str(root / "data" / "ocr" / "ppocr"))
        os.environ.setdefault("ENGHELPER_PHRASES_DIR", str(root / "data" / "phrases"))
        settings = {
            "mode": "frozen",
            "bundle": str(root),
            "data_dir": str(data_dir),
            "config": str(config_path),
        }
    LOG.debug("windows bootstrap: %s", settings)
    return settings


def configure_qt() -> None:
    """Qt settings that must be applied before ``QApplication`` exists."""
    from PyQt6.QtCore import Qt
    from PyQt6.QtGui import QGuiApplication

    # PassThrough keeps 125 % at 1.25 instead of rounding up to 150 %: the
    # frameless window's 1 px border and 10 px corners stay visually even.
    QGuiApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )


def install_taskbar_identity() -> None:
    """Give the process its own AppUserModelID (taskbar grouping + icon)."""
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_USER_MODEL_ID)
    except (AttributeError, OSError) as exc:  # pragma: no cover - non-Windows
        LOG.debug("cannot set AppUserModelID: %s", exc)


def frame_mode() -> str:
    """Frame strategy from ``ENGHELPER_WIN_FRAME`` (``off`` by default)."""
    raw = (os.environ.get(FRAME_ENV) or DEFAULT_FRAME).strip().lower()
    if raw not in FRAME_CHOICES:
        LOG.warning("unknown %s=%r, using %s", FRAME_ENV, raw, DEFAULT_FRAME)
        return DEFAULT_FRAME
    return raw


def install_frame_policy(mode: str | None = None) -> str:
    """Tell the shared frameless controller how to behave on Windows.

    ``shadow``  -- native DWM shadow + Windows 11 rounded corners (default):
                   the client is opaque and square, the compositor owns the
                   corner radius.  Call :func:`install_native_shadow` after
                   the window is shown.
    ``off``     -- frameless with the app's own 10 px corners, no shadow.
    ``painted`` -- the Linux fallback that paints the shadow inside the
                   window; keeps the 24/18/24/30 padding.
    ``native``  -- skip the frameless window entirely and keep the Windows
                   decorations; the tab row still works as a title bar.

    Must run after ``enghelper.ui.main_window`` is importable and before the
    first ``MainWindow`` is constructed.
    """
    chosen = mode or frame_mode()
    from enghelper.ui import main_window
    from enghelper.ui.frameless import FramelessController, ShadowMode

    if chosen == "shadow":
        # The KWin controller would notice there is no compositor shadow and
        # switch to its painted fallback, which adds 24/18/24/30 px of padding
        # we do not want (DWM draws the shadow outside the window instead).
        _patch_opaque_frame(FramelessController)
        target = ShadowMode.OFF
    elif chosen == "painted":
        target = ShadowMode.PAINTED
    elif chosen == "native":
        target = None
    else:
        target = ShadowMode.OFF

    if target is None:
        _patch_native_frame(FramelessController)
        LOG.info("windows frame: native")
        return chosen

    original_init = FramelessController.__init__

    def patched_init(self, window, shadow_mode=ShadowMode.AUTO):
        if shadow_mode == ShadowMode.AUTO:
            shadow_mode = target
        original_init(self, window, shadow_mode)

    FramelessController.__init__ = patched_init
    LOG.info("windows frame: %s (shadow mode %s)", chosen, target)
    return chosen


def install_native_shadow(window) -> bool:
    """Add DWM's frame shadow to a window created with the ``shadow`` mode."""
    if frame_mode() != "shadow" and not os.environ.get(FRAME_ENV):
        return False
    from shadow_win import install

    return install(window)


def _patch_opaque_frame(controller_cls) -> None:
    """Opaque, square client: DWM draws the shadow and the rounded corners.

    The Linux controller paints a 10 px rounded background over a translucent
    window.  Windows already rounds and shadows every top-level window through
    DWM once it has a real frame, so the client paints edge-to-edge and lets
    the compositor do the decoration.
    """
    from PyQt6.QtCore import Qt

    original_install = controller_cls.install

    def install(self) -> None:
        original_install(self)
        window = self.window
        window.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, False)
        window.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, False)

    original_update = controller_cls.update

    def update(self) -> None:
        original_update(self)
        if self._radius:
            self._radius = 0
            self.window.update()

    controller_cls.install = install
    controller_cls.update = update


def _patch_native_frame(controller_cls) -> None:
    """Replace the frameless hooks with a plain, system-decorated window."""
    from PyQt6.QtGui import QColor

    white = QColor("#ffffff")

    def install(self) -> None:
        self._installed = True

    def attach(self) -> None:
        return None

    def paint(self, painter) -> None:
        painter.fillRect(self.window.rect(), white)

    controller_cls.install = install
    controller_cls.attach = attach
    controller_cls.paint = paint
    LOG.info("windows frame: native decorations")
