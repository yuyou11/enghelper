#!/usr/bin/env python3
"""Fetch the PP-OCRv6_tiny ONNX models used by the desktop app.

The two graphs are hosted by PaddlePaddle on the Hugging Face mirror:

  * det: https://hf-mirror.com/PaddlePaddle/PP-OCRv6_tiny_det_onnx
  * rec: https://hf-mirror.com/PaddlePaddle/PP-OCRv6_tiny_rec_onnx

The character dictionary (``ppocr_keys.txt``) is versioned in this repository;
only the large ``.onnx`` files are downloaded.  Android ships the same files
under ``mobile/assets/ppocr``.

Usage:
    python3 scripts/fetch_ocr_models.py [--output data/ocr/ppocr] [--force]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "desktop"))
from enghelper import __version__  # noqa: E402 - needs desktop/ on sys.path

MIRROR = "https://hf-mirror.com"
SOURCES = {
    "det.onnx": f"{MIRROR}/PaddlePaddle/PP-OCRv6_tiny_det_onnx/resolve/main/inference.onnx",
    "rec.onnx": f"{MIRROR}/PaddlePaddle/PP-OCRv6_tiny_rec_onnx/resolve/main/inference.onnx",
}


def download(name: str, url: str, target: Path) -> None:
    print(f"downloading {url}")
    request = urllib.request.Request(
        url, headers={"User-Agent": f"enghelper/{__version__} (+scripts/fetch_ocr_models.py)"}
    )
    with urllib.request.urlopen(request, timeout=180) as response, target.open("wb") as out:
        while True:
            chunk = response.read(1 << 20)
            if not chunk:
                break
            out.write(chunk)


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output",
        type=Path,
        default=ROOT / "data" / "ocr" / "ppocr",
        help="destination directory",
    )
    parser.add_argument("--force", action="store_true", help="re-download existing files")
    args = parser.parse_args()
    output: Path = args.output
    output.mkdir(parents=True, exist_ok=True)

    for name, url in SOURCES.items():
        target = output / name
        if target.exists() and target.stat().st_size > 0 and not args.force:
            print(f"keep {target} ({target.stat().st_size / 1e6:.1f} MB)")
            continue
        temporary = target.with_suffix(target.suffix + ".part")
        download(name, url, temporary)
        temporary.replace(target)
        print(f"wrote {target} ({target.stat().st_size / 1e6:.1f} MB)")

    keys = output / "ppocr_keys.txt"
    if not keys.is_file():
        raise SystemExit(
            f"缺少字符表 {keys}；它随仓库提供，请勿删除（或从 PaddleOCR 的 "
            "PP-OCRv6_tiny_rec inference.yml 重新生成）"
        )

    meta_path = output / "meta.json"
    if meta_path.is_file():
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        meta["files"] = {
            name: {"sha256": sha256(output / name), "bytes": (output / name).stat().st_size}
            for name in ("det.onnx", "rec.onnx", "ppocr_keys.txt")
            if (output / name).is_file()
        }
        meta_path.write_text(
            json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
    print("done")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
