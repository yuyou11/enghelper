"""Offline PP-OCRv6_tiny text detection + recognition (ONNX Runtime).

This is the desktop counterpart of the Android ``PpOcrEngine``: the same
``PP-OCRv6_tiny_det`` / ``PP-OCRv6_tiny_rec`` graphs and the same 6,904-character
dictionary.  Photos are processed entirely on the machine with onnxruntime;
no cloud key or network access is involved.

Pipeline: resize to a 960 px long side (multiples of 32) -> DBNet probability
map -> connected components -> unclip boxes -> crop each line -> CTC decode.
"""

from __future__ import annotations

import io
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageOps, UnidentifiedImageError

from .ocr import IMAGE_SUFFIXES, OcrError, OcrLine

DET_FILE = "det.onnx"
REC_FILE = "rec.onnx"
KEYS_FILE = "ppocr_keys.txt"

DET_LIMIT = 1440
DET_THRESHOLD = 0.20
DET_BOX_SCORE = 0.40
DET_UNCLIP_RATIO = 1.4
REC_HEIGHT = 48
REC_MIN_WIDTH = 8
REC_MAX_WIDTH = 3200
DEFAULT_THREADS = 4

# Paddle detection preprocessing.
DET_MEAN = np.array([0.485, 0.456, 0.406], dtype=np.float32)
DET_STD = np.array([0.229, 0.224, 0.225], dtype=np.float32)


@dataclass
class Box:
    x0: int
    y0: int
    x1: int
    y1: int
    score: float

    @property
    def width(self) -> int:
        return self.x1 - self.x0

    @property
    def height(self) -> int:
        return self.y1 - self.y0

    @property
    def area(self) -> int:
        return max(1, self.width * self.height)


class PPOCREngine:
    """PP-OCRv6 tiny detector + recogniser backed by ONNX Runtime."""

    def __init__(self, model_dir: str | Path, *, threads: int = DEFAULT_THREADS) -> None:
        self.model_dir = Path(model_dir)
        self.threads = max(1, min(int(threads or DEFAULT_THREADS), os.cpu_count() or 1))
        self._det: Any = None
        self._rec: Any = None
        self._keys: list[str] | None = None

    # -- setup -----------------------------------------------------------
    def missing_files(self) -> list[str]:
        return [
            path.name
            for path in (
                self.model_dir / DET_FILE,
                self.model_dir / REC_FILE,
                self.model_dir / KEYS_FILE,
            )
            if not path.is_file() or path.stat().st_size == 0
        ]

    def _load_keys(self) -> list[str]:
        text = (self.model_dir / KEYS_FILE).read_text(encoding="utf-8")
        keys = text.split("\n")
        while keys and keys[-1] == "":
            keys.pop()
        if not keys:
            raise OcrError("PP-OCR 字符表为空")
        return keys

    def _load(self) -> None:
        if self._det is not None and self._rec is not None:
            return
        missing = self.missing_files()
        if missing:
            raise OcrError(
                "本地 PP-OCR 模型未安装（缺少 "
                + "、".join(missing)
                + "），请重新安装软件或运行 scripts/fetch_ocr_models.py。"
            )
        try:
            import onnxruntime as ort
        except ImportError as exc:  # pragma: no cover - install specific
            raise OcrError(
                "缺少 onnxruntime，本地文字识别不可用。\n请安装：pip install onnxruntime numpy"
            ) from exc
        options = ort.SessionOptions()
        options.intra_op_num_threads = self.threads
        options.inter_op_num_threads = 1
        options.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        self._det = ort.InferenceSession(
            str(self.model_dir / DET_FILE),
            sess_options=options,
            providers=["CPUExecutionProvider"],
        )
        self._rec = ort.InferenceSession(
            str(self.model_dir / REC_FILE),
            sess_options=options,
            providers=["CPUExecutionProvider"],
        )
        self._keys = self._load_keys()

    # -- recognition -----------------------------------------------------
    def recognize_bytes(self, data: bytes) -> list[OcrLine]:
        try:
            image = Image.open(io.BytesIO(data))
            image = ImageOps.exif_transpose(image).convert("RGB")
        except (UnidentifiedImageError, OSError) as exc:
            raise OcrError("无法解析图片，请确认文件是 JPG/PNG/BMP 等常见格式") from exc
        return self.recognize_image(image)

    def recognize_file(self, path: str | Path) -> list[OcrLine]:
        file_path = Path(path)
        if not file_path.is_file():
            raise OcrError(f"图片不存在：{file_path}")
        if file_path.suffix.lower() not in IMAGE_SUFFIXES:
            raise OcrError(
                f"不支持的图片格式：{file_path.suffix}（支持 JPG/PNG/BMP/WEBP）"
            )
        try:
            data = file_path.read_bytes()
        except OSError as exc:
            raise OcrError(f"读取图片失败：{exc}") from exc
        return self.recognize_bytes(data)

    def recognize_image(self, image: Image.Image) -> list[OcrLine]:
        self._load()
        assert self._det is not None and self._rec is not None and self._keys is not None
        if image.width < 8 or image.height < 8:
            raise OcrError("图片太小，无法识别")
        rgb = image.convert("RGB")
        boxes = self._detect(rgb)
        if not boxes:
            raise OcrError("没有在图片中找到文字")

        lines: list[OcrLine] = []
        for box in boxes:
            text, score = self._recognize_line(rgb, box)
            if not text:
                continue
            if len(text) <= 1 and score < 0.75:
                continue
            lines.append(
                OcrLine(
                    words=text,
                    probability=score,
                    box=(box.x0, box.y0, box.x1, box.y1),
                )
            )
        if not lines:
            raise OcrError("识别结果为空，请换一张更清晰的图片")
        return lines

    # -- detection -------------------------------------------------------
    def _detect(self, image: Image.Image) -> list[Box]:
        width, height = image.size
        ratio = min(1.0, DET_LIMIT / float(max(width, height)))
        resized_width = max(32, int(round(width * ratio / 32.0)) * 32)
        resized_height = max(32, int(round(height * ratio / 32.0)) * 32)
        resized = image.resize((resized_width, resized_height), Image.Resampling.BICUBIC)

        array = np.asarray(resized, dtype=np.float32)[:, :, ::-1] / 255.0
        array = (array - DET_MEAN) / DET_STD
        tensor = array.transpose(2, 0, 1)[None, ...]
        probability = self._det.run(None, {"x": tensor})[0][0, 0]

        boxes: list[Box] = []
        scale_x = width / float(resized_width)
        scale_y = height / float(resized_height)
        for x0, y0, x1, y1, score in _component_boxes(probability):
            box_width = x1 - x0
            box_height = y1 - y0
            if score < DET_BOX_SCORE or box_width < 3 or box_height < 3:
                continue
            distance = (box_width * box_height) * DET_UNCLIP_RATIO / (
                2.0 * (box_width + box_height)
            )
            left = max(0, int((x0 - distance) * scale_x))
            top = max(0, int((y0 - distance) * scale_y))
            right = min(width, int((x1 + 1 + distance) * scale_x))
            bottom = min(height, int((y1 + 1 + distance) * scale_y))
            if right - left < 4 or bottom - top < 4:
                continue
            boxes.append(Box(left, top, right, bottom, score))

        boxes = _reading_order(boxes)
        return _drop_contained(boxes)

    # -- recognition -----------------------------------------------------
    def _recognize_line(self, image: Image.Image, box: Box) -> tuple[str, float]:
        crop = image.crop((box.x0, box.y0, box.x1, box.y1))
        width = int(round(crop.width * REC_HEIGHT / max(crop.height, 1)))
        width = max(REC_MIN_WIDTH, min(REC_MAX_WIDTH, width))
        resized = crop.resize((width, REC_HEIGHT), Image.Resampling.BICUBIC)

        array = np.asarray(resized, dtype=np.float32)[:, :, ::-1] / 255.0
        array = (array - 0.5) / 0.5
        probabilities = self._rec.run(
            None, {"x": array.transpose(2, 0, 1)[None, ...]}
        )[0][0]
        return _ctc_decode(probabilities, self._keys or [])


# ---------------------------------------------------------------------------
# Post-processing helpers
# ---------------------------------------------------------------------------
def _ctc_decode(probabilities: np.ndarray, keys: list[str]) -> tuple[str, float]:
    """Greedy CTC: argmax per frame, collapse repeats, drop blanks."""
    ids = probabilities.argmax(axis=1)
    scores = probabilities.max(axis=1)
    pieces: list[str] = []
    kept: list[float] = []
    previous = -1
    for index, value in enumerate(ids.tolist()):
        if value != previous and value != 0:
            if value == len(keys) + 1:
                pieces.append(" ")
            elif value <= len(keys):
                pieces.append(keys[value - 1])
            kept.append(float(scores[index]))
        previous = value
    text = " ".join("".join(pieces).split())
    return text, float(np.mean(kept)) if kept else 0.0


def _row_runs(row: np.ndarray) -> list[tuple[int, int]]:
    if not row.any():
        return []
    edges = np.diff(np.concatenate(([0], row.astype(np.int8), [0])))
    starts = np.flatnonzero(edges == 1)
    ends = np.flatnonzero(edges == -1) - 1
    return list(zip(starts.tolist(), ends.tolist()))


def _component_boxes(probability: np.ndarray) -> list[tuple[int, int, int, int, float]]:
    """8-connected components of the DBNet probability map via run union-find."""
    mask = probability >= DET_THRESHOLD
    height, width = mask.shape
    parent: list[int] = []
    stats: list[list[float]] = []  # x0, y0, x1, y1, area, sum

    def make(x0: int, y0: int, x1: int, y1: int, area: int, total: float) -> int:
        label = len(parent)
        parent.append(label)
        stats.append([x0, y0, x1, y1, area, total])
        return label

    def find(label: int) -> int:
        root = label
        while parent[root] != root:
            root = parent[root]
        while parent[label] != root:
            parent[label], label = root, parent[label]
        return root

    def union(a: int, b: int) -> None:
        root_a, root_b = find(a), find(b)
        if root_a == root_b:
            return
        sa, sb = stats[root_a], stats[root_b]
        sa[0] = min(sa[0], sb[0])
        sa[1] = min(sa[1], sb[1])
        sa[2] = max(sa[2], sb[2])
        sa[3] = max(sa[3], sb[3])
        sa[4] += sb[4]
        sa[5] += sb[5]
        parent[root_b] = root_a

    labels_by_row: list[list[tuple[int, int, int]]] = []
    previous: list[tuple[int, int, int]] = []
    for y in range(height):
        row = mask[y]
        if not row.any():
            previous = []
            continue
        current: list[tuple[int, int, int]] = []
        index = 0
        for start, end in _row_runs(row):
            total = float(probability[y, start : end + 1].sum())
            label = make(start, y, end + 1, y + 1, end - start + 1, total)
            while index < len(previous) and previous[index][1] < start - 1:
                index += 1
            probe = index
            while probe < len(previous) and previous[probe][0] <= end + 1:
                union(label, previous[probe][2])
                probe += 1
            current.append((start, end, label))
        labels_by_row.append(current)
        previous = current

    boxes: list[tuple[int, int, int, int, float]] = []
    for runs in labels_by_row:
        for _, _, label in runs:
            root = find(label)
            if parent[root] != root:
                continue
            x0, y0, x1, y1, area, total = stats[root]
            boxes.append((int(x0), int(y0), int(x1), int(y1), total / max(1.0, area)))
    # Deduplicate roots that were merged after their runs were collected.
    unique: dict[tuple[int, int, int, int], float] = {}
    for x0, y0, x1, y1, score in boxes:
        key = (x0, y0, x1, y1)
        if key not in unique or score > unique[key]:
            unique[key] = score
    return [(x0, y0, x1, y1, score) for (x0, y0, x1, y1), score in unique.items()]


def _reading_order(boxes: list[Box]) -> list[Box]:
    if not boxes:
        return []
    ordered = sorted(boxes, key=lambda box: (box.y0, box.x0))
    heights = sorted(box.height for box in boxes)
    tolerance = max(6.0, 0.5 * heights[len(heights) // 2])
    lines: list[list[Box]] = []
    for box in ordered:
        if lines and abs(box.y0 - lines[-1][0].y0) <= tolerance:
            lines[-1].append(box)
        else:
            lines.append([box])
    result: list[Box] = []
    for line in lines:
        result.extend(sorted(line, key=lambda box: box.x0))
    return result


def _drop_contained(boxes: list[Box]) -> list[Box]:
    kept: list[Box] = []
    for box in boxes:
        centre_x = (box.x0 + box.x1) / 2.0
        centre_y = (box.y0 + box.y1) / 2.0
        inside = False
        for other in boxes:
            if other is box or other.area <= box.area * 1.05:
                continue
            margin = 0.04 * ((other.width + other.height) / 2.0)
            if (
                other.x0 - margin <= centre_x <= other.x1 + margin
                and other.y0 - margin <= centre_y <= other.y1 + margin
            ):
                inside = True
                break
        if not inside:
            kept.append(box)
    return kept


def describe_model(model_dir: str | Path) -> dict[str, Any]:
    directory = Path(model_dir)
    installed = all(
        (directory / name).is_file()
        for name in (DET_FILE, REC_FILE, KEYS_FILE)
    )
    info: dict[str, Any] = {
        "dir": str(directory),
        "installed": installed,
        "bytes": 0,
        "error": "",
    }
    if installed:
        info["bytes"] = sum(
            (directory / name).stat().st_size for name in (DET_FILE, REC_FILE, KEYS_FILE)
        )
    try:
        import onnxruntime  # noqa: F401
    except ImportError:
        info["error"] = "缺少 onnxruntime"
    return info
