#!/usr/bin/env python3
"""Generate ``packaging/enghelper.ico`` from the shared PNG icon.

PyInstaller and Inno Setup both want an ``.ico``; the repository only keeps the
PNG that the Qt application loads at runtime, so the build derives the icon
instead of storing a second copy.

    windows\\.venv\\Scripts\\python.exe windows\\packaging\\make_icon.py [--force]
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

PACKAGING = Path(__file__).resolve().parent
ROOT = PACKAGING.parent.parent
SOURCE = ROOT / "desktop" / "enghelper" / "ui" / "enghelper.png"
TARGET = PACKAGING / "enghelper.ico"
SIZES = [(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--force", action="store_true", help="overwrite an existing icon")
    args = parser.parse_args()

    if not SOURCE.is_file():
        print(f"missing source icon {SOURCE}", file=sys.stderr)
        return 1
    if TARGET.is_file() and not args.force and TARGET.stat().st_mtime >= SOURCE.stat().st_mtime:
        print(f"{TARGET} is up to date")
        return 0

    from PIL import Image

    with Image.open(SOURCE) as image:
        icon = image.convert("RGBA")
        # Square canvas keeps Windows from stretching a non-square bitmap.
        side = max(icon.width, icon.height)
        canvas = Image.new("RGBA", (side, side), (0, 0, 0, 0))
        canvas.paste(icon, ((side - icon.width) // 2, (side - icon.height) // 2))
        canvas.save(TARGET, format="ICO", sizes=SIZES)

    print(f"wrote {TARGET} ({TARGET.stat().st_size} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
