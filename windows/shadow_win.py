"""Native Windows drop shadow for the frameless main window.

The Linux build gets its shadow from KWin's ``KWindowShadow``; Windows has no
such client API.  A Qt frameless window is a ``WS_POPUP``, and DWM draws no
shadow for popups — that is why the window looked flat.

The trick used here: give the window ``WS_THICKFRAME`` back (a normal frame),
then answer ``WM_NCCALCSIZE`` with 0 so the client area still covers the whole
window.  DWM then treats it like any other top-level window: it draws the
frame shadow, enables Aero snap / Win+arrow and — on Windows 11 — the rounded
corners, while the painted UI is unchanged.

Everything is best-effort: if any Win32 call fails the window simply stays
flat and the caller keeps the previous mode.
"""

from __future__ import annotations

import ctypes
import logging
from ctypes import wintypes

from PyQt6.QtCore import QAbstractNativeEventFilter, QCoreApplication

LOG = logging.getLogger(__name__)

user32 = ctypes.WinDLL("user32", use_last_error=True)
dwmapi = ctypes.WinDLL("dwmapi", use_last_error=True)

GWL_STYLE = -16
GWL_EXSTYLE = -20
WS_EX_LAYERED = 0x00080000
WS_POPUP = 0x80000000
WS_THICKFRAME = 0x00040000
WS_CAPTION = 0x00C00000
WS_SYSMENU = 0x00080000
WS_MINIMIZEBOX = 0x00020000
WS_MAXIMIZEBOX = 0x00010000

SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOZORDER = 0x0004
SWP_NOACTIVATE = 0x0010
SWP_FRAMECHANGED = 0x0020

WM_NCCALCSIZE = 0x0083
DWMWA_EXTENDED_FRAME_BOUNDS = 9
MONITOR_DEFAULTTONEAREST = 2


class MARGINS(ctypes.Structure):
    _fields_ = [
        ("cxLeftWidth", ctypes.c_int),
        ("cxRightWidth", ctypes.c_int),
        ("cyTopHeight", ctypes.c_int),
        ("cyBottomHeight", ctypes.c_int),
    ]


class RECT(ctypes.Structure):
    _fields_ = [
        ("left", wintypes.LONG),
        ("top", wintypes.LONG),
        ("right", wintypes.LONG),
        ("bottom", wintypes.LONG),
    ]


class MONITORINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("rcMonitor", RECT),
        ("rcWork", RECT),
        ("dwFlags", wintypes.DWORD),
    ]


class NCCALCSIZE_PARAMS(ctypes.Structure):
    _fields_ = [
        ("rgrc", RECT * 3),
        ("lppos", ctypes.c_void_p),
    ]


def _window_style(hwnd: int) -> int:
    getter = getattr(user32, "GetWindowLongPtrW", None) or user32.GetWindowLongW
    getter.restype = ctypes.c_ssize_t
    getter.argtypes = [wintypes.HWND, ctypes.c_int]
    return int(getter(wintypes.HWND(hwnd), GWL_STYLE))


def _set_window_style(hwnd: int, style: int) -> None:
    setter = getattr(user32, "SetWindowLongPtrW", None) or user32.SetWindowLongW
    setter.restype = ctypes.c_ssize_t
    setter.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
    setter(wintypes.HWND(hwnd), GWL_STYLE, style)


def _client_rect_of_work_area(hwnd: int) -> tuple[int, int, int, int] | None:
    monitor = user32.MonitorFromWindow(wintypes.HWND(hwnd), MONITOR_DEFAULTTONEAREST)
    if not monitor:
        return None
    info = MONITORINFO()
    info.cbSize = ctypes.sizeof(info)
    if not user32.GetMonitorInfoW(wintypes.HMONITOR(monitor), ctypes.byref(info)):
        return None
    work = info.rcWork
    return work.left, work.top, work.right, work.bottom


class _ShadowEventFilter(QAbstractNativeEventFilter):
    """Keeps the client area edge-to-edge while the frame provides the shadow."""

    def nativeEventFilter(self, event_type, message):  # noqa: N802 - Qt signature
        if bytes(event_type) not in (b"windows_generic_MSG", b"windows_dispatcher_MSG"):
            return False, 0
        try:
            msg = wintypes.MSG.from_address(int(message))
        except (TypeError, ValueError):  # pragma: no cover - defensive
            return False, 0
        if msg.message != WM_NCCALCSIZE or not msg.wParam:
            return False, 0

        params = ctypes.cast(msg.lParam, ctypes.POINTER(NCCALCSIZE_PARAMS)).contents
        if user32.IsZoomed(msg.hWnd):
            # A maximised client that covers the whole window would also cover
            # the taskbar; clamp it to the monitor work area instead.
            rect = _client_rect_of_work_area(int(msg.hWnd))
        else:
            # Client area = the entire window: the frame exists only so DWM
            # draws the shadow, it must not eat any pixels.
            rect = window_rect(int(msg.hWnd))
        if rect is not None:
            left, top, right, bottom = rect
            params.rgrc[0] = RECT(left, top, right, bottom)
        return True, 0


_installed: dict[int, _ShadowEventFilter] = {}


def install(window) -> bool:
    """Give ``window`` DWM's native frame shadow.  Returns True on success."""
    try:
        hwnd = int(window.winId())
    except (RuntimeError, TypeError, ValueError) as exc:
        LOG.debug("no native handle: %s", exc)
        return False
    if not hwnd:
        return False
    if hwnd in _installed:
        return True

    try:
        # The filter must already be listening when SetWindowPos sends the
        # frame-shrinking WM_NCCALCSIZE; otherwise the client keeps the frame
        # inset and the window shows a black border band.
        event_filter = _ShadowEventFilter()
        QCoreApplication.instance().installNativeEventFilter(event_filter)
        _installed[hwnd] = event_filter

        style = _window_style(hwnd)
        _set_window_style(
            hwnd,
            (style & ~WS_POPUP)
            | WS_THICKFRAME
            | WS_CAPTION
            | WS_SYSMENU
            | WS_MINIMIZEBOX
            | WS_MAXIMIZEBOX,
        )

        margins = MARGINS(1, 1, 1, 1)
        dwmapi.DwmExtendFrameIntoClientArea(wintypes.HWND(hwnd), ctypes.byref(margins))

        user32.SetWindowPos(
            wintypes.HWND(hwnd),
            None,
            0,
            0,
            0,
            0,
            SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE | SWP_FRAMECHANGED,
        )
        # Qt computed its layout for the old (frameless) client size; ask for a
        # fresh pass so the widgets use the full window again.
        user32.SetWindowPos(
            wintypes.HWND(hwnd),
            None,
            0,
            0,
            0,
            0,
            SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE,
        )
    except (OSError, AttributeError, ctypes.ArgumentError) as exc:
        LOG.warning("native shadow unavailable: %s", exc)
        if hwnd in _installed:
            QCoreApplication.instance().removeNativeEventFilter(_installed.pop(hwnd))
        return False

    LOG.info("native DWM shadow installed for hwnd 0x%x", hwnd)
    return True


def extended_frame_bounds(hwnd: int) -> tuple[int, int, int, int] | None:
    """Window rect including the DWM shadow; used by the smoke test."""
    rect = RECT()
    result = dwmapi.DwmGetWindowAttribute(
        wintypes.HWND(hwnd),
        ctypes.c_uint(DWMWA_EXTENDED_FRAME_BOUNDS),
        ctypes.byref(rect),
        ctypes.sizeof(rect),
    )
    if result != 0:
        return None
    return rect.left, rect.top, rect.right, rect.bottom


def window_rect(hwnd: int) -> tuple[int, int, int, int] | None:
    """Plain Win32 window rect (physical pixels, excludes the shadow)."""
    rect = RECT()
    if not user32.GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(rect)):
        return None
    return rect.left, rect.top, rect.right, rect.bottom


def styles(hwnd: int) -> tuple[int, int]:
    """``(style, exstyle)`` of the window, for diagnostics."""
    ex_getter = getattr(user32, "GetWindowLongPtrW", None) or user32.GetWindowLongW
    ex_getter.restype = ctypes.c_ssize_t
    ex_getter.argtypes = [wintypes.HWND, ctypes.c_int]
    ex_style = int(ex_getter(wintypes.HWND(hwnd), GWL_EXSTYLE))
    return _window_style(hwnd), ex_style
