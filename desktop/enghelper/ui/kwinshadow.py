"""Compositor-drawn window shadow through KF6's KWindowShadow.

The shadow is *not* painted by the application: nine-patch tiles are handed to
KWin through ``libenghelperkwin`` and the compositor draws them around (and,
through the transparent rounded corners, behind) the window.

Geometry (logical pixels, identical to :mod:`enghelper.ui.frameless`):

* padding ``(24, 18, 24, 30)`` -- how far the shadow sticks out; the 12 px
  difference between top and bottom is a 6 px downward offset, because KF6's
  ``KWindowShadow`` has no ``setOffset()``.
* every tile is ``padding + radius`` in size so that its inner 10 px fall
  inside the window: KWin renders that part *behind* the window, which is what
  makes the shadow follow the rounded corner instead of the bounding box.
"""

from __future__ import annotations

import ctypes
import logging
import os
from pathlib import Path

import numpy as np
from PyQt6.QtGui import QGuiApplication, QWindow

try:  # PyQt6 >= 6.0 ships its own sip wrapper
    from PyQt6 import sip
except ImportError:  # pragma: no cover - extremely old PyQt6
    sip = None  # type: ignore[assignment]

LOG = logging.getLogger(__name__)

# -- shared geometry ---------------------------------------------------------

PAD_LEFT = 24
PAD_TOP = 18
PAD_RIGHT = 24
PAD_BOTTOM = 30
CORNER_RADIUS = 10

BLUR_SIGMA = 10.0
# The shadow is at ~50% of this right at the window edge, i.e. the edge
# opacity is ACTIVE_STRENGTH / 2 ~= 0.28.
ACTIVE_STRENGTH = 0.55
INACTIVE_STRENGTH = 0.32

_TILE_TOP_LEFT = 0
_TILE_TOP = 1
_TILE_TOP_RIGHT = 2
_TILE_LEFT = 3
_TILE_RIGHT = 4
_TILE_BOTTOM_LEFT = 5
_TILE_BOTTOM = 6
_TILE_BOTTOM_RIGHT = 7

_EDGE = 8  # width of the stretched edge tiles; any small value works
# Corner tiles are enlarged along the edges so that the rounded corner has
# decayed before the tile ends; otherwise a seam is visible where the
# corner quad meets the stretched edge quad.
_CORNER_OVERLAP = int(np.ceil(2.2 * BLUR_SIGMA)) + 4


def library_path() -> Path | None:
    """Locate ``libenghelperkwin.so`` (env override, package dir, system dirs)."""
    override = os.environ.get("ENGHELPER_KWIN_SHADOW_LIB")
    candidates = []
    if override:
        candidates.append(Path(override))
    here = Path(__file__).resolve().parent
    candidates.append(here.parent / "native" / "libenghelperkwin.so")
    candidates.append(here / "libenghelperkwin.so")
    candidates.append(Path("/usr/lib64/libenghelperkwin.so"))
    candidates.append(Path("/usr/lib/libenghelperkwin.so"))
    candidates.append(Path("libenghelperkwin.so"))
    for candidate in candidates:
        try:
            if candidate.is_file():
                return candidate
        except OSError:
            continue
    return None


_LIB_CACHE: ctypes.CDLL | None | bool = False


def _load_library() -> ctypes.CDLL | None:
    global _LIB_CACHE
    if _LIB_CACHE is not False:
        return _LIB_CACHE  # type: ignore[return-value]
    _LIB_CACHE = None
    if QGuiApplication.platformName() not in {"wayland", "xcb", "xcb-egl"}:
        LOG.debug("KWin shadow unavailable on platform %r", QGuiApplication.platformName())
        return None
    path = library_path()
    if path is None:
        LOG.info("libenghelperkwin.so not found; using the fallback shadow")
        return None
    try:
        lib = ctypes.CDLL(str(path))
    except OSError as exc:  # pragma: no cover - broken install
        LOG.warning("cannot load %s: %s", path, exc)
        return None
    lib.eh_shadow_new.restype = ctypes.c_void_p
    lib.eh_shadow_new.argtypes = []
    lib.eh_shadow_set_window.restype = ctypes.c_int
    lib.eh_shadow_set_window.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    lib.eh_shadow_set_tile.restype = ctypes.c_int
    lib.eh_shadow_set_tile.argtypes = [
        ctypes.c_void_p,
        ctypes.c_int,
        ctypes.POINTER(ctypes.c_ubyte),
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
    ]
    lib.eh_shadow_set_padding.restype = ctypes.c_int
    lib.eh_shadow_set_padding.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int]
    lib.eh_shadow_create.restype = ctypes.c_int
    lib.eh_shadow_create.argtypes = [ctypes.c_void_p]
    lib.eh_shadow_destroy.restype = None
    lib.eh_shadow_destroy.argtypes = [ctypes.c_void_p]
    lib.eh_shadow_free.restype = None
    lib.eh_shadow_free.argtypes = [ctypes.c_void_p]
    _LIB_CACHE = lib
    return lib


def _box_blur_1d(data: np.ndarray, radius: int, axis: int) -> np.ndarray:
    """Box blur along one axis with edge replication (numpy only)."""
    if radius <= 0:
        return data
    moved = np.moveaxis(data, axis, 0)
    length = moved.shape[0]
    padded = np.empty((length + 2 * radius,) + moved.shape[1:], dtype=moved.dtype)
    padded[:radius] = moved[0]
    padded[radius : radius + length] = moved
    padded[radius + length :] = moved[-1]
    cumulative = np.cumsum(padded, axis=0, dtype=np.float64)
    cumulative = np.concatenate([np.zeros((1,) + moved.shape[1:]), cumulative], axis=0)
    window = 2 * radius + 1
    out = (cumulative[window:] - cumulative[:-window]) / window
    return np.moveaxis(out.astype(data.dtype, copy=False), 0, axis)


def _blur(mask: np.ndarray, sigma: float) -> np.ndarray:
    """Approximate a Gaussian with three box passes (sigma in pixels)."""
    radius = max(1, int(round((np.sqrt(4.0 * sigma * sigma + 1.0) - 1.0) / 2.0)))
    for _ in range(3):
        mask = _box_blur_1d(mask, radius, 0)
        mask = _box_blur_1d(mask, radius, 1)
    return mask


def _silhouette(xs: np.ndarray, ys: np.ndarray, left: float, top: float,
                right: float, bottom: float, radius: float) -> np.ndarray:
    """Coverage of a rounded rectangle (``left``/``top`` may be +/-inf)."""
    inside = (xs >= left) & (xs <= right) & (ys >= top) & (ys <= bottom)
    corners = (
        (left, top, xs < left + radius, ys < top + radius, 1.0, 1.0),
        (right, top, xs > right - radius, ys < top + radius, -1.0, 1.0),
        (left, bottom, xs < left + radius, ys > bottom - radius, 1.0, -1.0),
        (right, bottom, xs > right - radius, ys > bottom - radius, -1.0, -1.0),
    )
    for cx, cy, near_x, near_y, sx, sy in corners:
        if cx in (float("-inf"), float("inf")) or cy in (float("-inf"), float("inf")):
            continue
        arc_x = cx + sx * radius
        arc_y = cy + sy * radius
        outside_arc = (xs - arc_x) ** 2 + (ys - arc_y) ** 2 > radius * radius
        inside &= ~(near_x & near_y & outside_arc)
    return inside


def _tile_alpha(size: tuple[int, int], left: float, top: float, right: float,
                bottom: float, strength: float) -> np.ndarray:
    """Blurred shadow coverage for one tile, cropped to ``size``."""
    width, height = size
    margin = int(np.ceil(3.0 * BLUR_SIGMA)) + 2
    canvas_w = width + 2 * margin
    canvas_h = height + 2 * margin
    xs = np.arange(canvas_w, dtype=np.float32) - margin
    ys = np.arange(canvas_h, dtype=np.float32) - margin
    gx, gy = np.meshgrid(xs, ys)
    mask = _silhouette(gx, gy, left, top, right, bottom, CORNER_RADIUS)
    coverage = _blur(mask.astype(np.float32), BLUR_SIGMA)
    coverage = coverage[margin : margin + height, margin : margin + width]
    return np.clip(coverage * strength, 0.0, 1.0)


def _tile_rgba(alpha: np.ndarray) -> tuple[bytes, int, int]:
    height, width = alpha.shape
    rgba = np.zeros((height, width, 4), dtype=np.uint8)
    rgba[..., 3] = np.round(alpha * 255.0).astype(np.uint8)
    return rgba.tobytes(), width, height


def build_tiles(strength: float) -> list[tuple[int, bytes, int, int]]:
    """Return ``(index, rgba, width, height)`` for the eight KWindowShadow tiles.

    Coordinates are tile-local; ``left``/``top``/``right``/``bottom`` describe
    where the window silhouette sits inside the tile.  A value of +/-inf means
    "the window continues past this tile", which yields a straight edge.
    """
    inf = float("inf")
    r = CORNER_RADIUS
    # Each tile is anchored to one corner of the outer (shadow) rect and is
    # `padding + radius` long on both axes.  Hence the window's edges sit at
    # `padding` from the outer sides and at `radius` from the inner sides.
    over = _CORNER_OVERLAP
    layout = {
        _TILE_TOP_LEFT: (PAD_LEFT + r + over, PAD_TOP + r + over),
        _TILE_TOP: (_EDGE, PAD_TOP + r),
        _TILE_TOP_RIGHT: (PAD_RIGHT + r + over, PAD_TOP + r + over),
        _TILE_LEFT: (PAD_LEFT + r, _EDGE),
        _TILE_RIGHT: (PAD_RIGHT + r, _EDGE),
        _TILE_BOTTOM_LEFT: (PAD_LEFT + r + over, PAD_BOTTOM + r + over),
        _TILE_BOTTOM: (_EDGE, PAD_BOTTOM + r),
        _TILE_BOTTOM_RIGHT: (PAD_RIGHT + r + over, PAD_BOTTOM + r + over),
    }
    anchored = {
        _TILE_TOP_LEFT: (True, True, False, False),
        _TILE_TOP: (False, True, False, False),
        _TILE_TOP_RIGHT: (False, True, True, False),
        _TILE_LEFT: (True, False, False, False),
        _TILE_RIGHT: (False, False, True, False),
        _TILE_BOTTOM_LEFT: (True, False, False, True),
        _TILE_BOTTOM: (False, False, False, True),
        _TILE_BOTTOM_RIGHT: (False, False, True, True),
    }
    tiles = []
    for index in range(8):
        size = layout[index]
        left_on, top_on, right_on, bottom_on = anchored[index]
        width, height = size
        left = PAD_LEFT if left_on else -inf
        top = PAD_TOP if top_on else -inf
        right = (width - PAD_RIGHT) if right_on else inf
        bottom = (height - PAD_BOTTOM) if bottom_on else inf
        alpha = _tile_alpha(size, left, top, right, bottom, strength)
        rgba, width, height = _tile_rgba(alpha)
        tiles.append((index, rgba, width, height))
    return tiles


class KWinShadow:
    """Owns one C++ KWindowShadow plus its tiles."""

    def __init__(self, window: QWindow) -> None:
        self._library = _load_library()
        self._window = window
        self._handle: int | None = None
        self._created = False
        self._active: bool | None = None
        self._tiles: dict[float, list[tuple[int, bytes, int, int]]] = {}
        self._pointer: int | None = None
        if self._library is None or sip is None:
            return
        try:
            self._pointer = int(sip.unwrapinstance(window))
        except (TypeError, ValueError):  # pragma: no cover - defensive
            self._pointer = None
        if not self._pointer:
            return
        self._handle = self._library.eh_shadow_new()
        if not self._handle:
            return
        self._library.eh_shadow_set_window(self._handle, ctypes.c_void_p(self._pointer))
        self._library.eh_shadow_set_padding(self._handle, PAD_LEFT, PAD_TOP, PAD_RIGHT, PAD_BOTTOM)

    # -- state ---------------------------------------------------------------
    @property
    def available(self) -> bool:
        return bool(self._handle)

    @property
    def created(self) -> bool:
        return self._created

    def _upload_tiles(self, strength: float) -> bool:
        assert self._library is not None and self._handle is not None
        tiles = self._tiles.get(strength)
        if tiles is None:
            tiles = build_tiles(strength)
            self._tiles[strength] = tiles
        for index, rgba, width, height in tiles:
            buffer = ctypes.create_string_buffer(rgba, len(rgba))
            pointer = ctypes.cast(buffer, ctypes.POINTER(ctypes.c_ubyte))
            if not self._library.eh_shadow_set_tile(self._handle, index, pointer, width, height, width * 4):
                return False
        return True

    def apply(self, active: bool = True) -> bool:
        """(Re)create the shadow.  Returns False if KWindow rejected it."""
        if not self.available:
            return False
        assert self._library is not None and self._handle is not None
        strength = ACTIVE_STRENGTH if active else INACTIVE_STRENGTH
        if self._created and self._active == active:
            return True
        self.destroy()
        if not self._upload_tiles(strength):
            return False
        if not self._library.eh_shadow_create(self._handle):
            # The Wayland shadow manager binds asynchronously; the caller retries.
            LOG.debug("KWindowShadow::create() not ready yet")
            return False
        self._created = True
        self._active = active
        LOG.info("compositor window shadow created (active=%s)", active)
        return True

    def destroy(self) -> None:
        if self.available and self._library is not None and self._handle is not None:
            self._library.eh_shadow_destroy(self._handle)
        self._created = False
        self._active = None

    def close(self) -> None:
        if self._library is not None and self._handle is not None:
            self._library.eh_shadow_free(self._handle)
            self._handle = None
        self._created = False
        self._window = None  # type: ignore[assignment]
