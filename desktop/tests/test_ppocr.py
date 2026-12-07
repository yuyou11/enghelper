"""Tests for the desktop PP-OCRv6_tiny engine."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

import numpy as np
from PIL import Image

try:
    from helpers import REPO_ROOT
except ImportError:
    from tests.helpers import REPO_ROOT

from enghelper.config import Config
from enghelper.ocr import OcrError
from enghelper.ppocr import (
    Box,
    PPOCREngine,
    _component_boxes,
    _ctc_decode,
    _drop_contained,
    _reading_order,
    describe_model,
)


class DecodeTests(unittest.TestCase):
    keys = ["a", "b", "c"]

    def _probabilities(self, ids: list[int], classes: int = 5) -> np.ndarray:
        probabilities = np.full((len(ids), classes), 1e-6, dtype=np.float32)
        for frame, index in enumerate(ids):
            probabilities[frame, index] = 1.0
        return probabilities

    def test_collapses_repeats_and_drops_blanks(self):
        text, confidence = _ctc_decode(
            self._probabilities([0, 0, 1, 1, 0, 2, 4, 3]), self.keys
        )
        self.assertEqual(text, "ab c")
        self.assertGreater(confidence, 0.99)

    def test_blank_sequence_is_empty(self):
        text, confidence = _ctc_decode(self._probabilities([0, 0, 0]), self.keys)
        self.assertEqual(text, "")
        self.assertEqual(confidence, 0.0)

    def test_space_is_the_last_class(self):
        text, _ = _ctc_decode(self._probabilities([1, 4, 2]), self.keys)
        self.assertEqual(text, "a b")


class PostProcessTests(unittest.TestCase):
    def test_component_boxes_from_probability_map(self):
        probability = np.zeros((100, 120), dtype=np.float32)
        probability[20:40, 30:60] = 0.9
        boxes = _component_boxes(probability)
        self.assertEqual(len(boxes), 1)
        x0, y0, x1, y1, score = boxes[0]
        self.assertEqual((x0, y0, x1, y1), (30, 20, 60, 40))
        self.assertAlmostEqual(score, 0.9, places=5)

    def test_reading_order_sorts_by_line_then_column(self):
        boxes = [
            Box(200, 10, 300, 50, 1.0),
            Box(10, 12, 100, 52, 1.0),
            Box(20, 100, 120, 140, 1.0),
        ]
        ordered = _reading_order(boxes)
        self.assertEqual([box.x0 for box in ordered], [10, 200, 20])

    def test_contained_box_is_dropped(self):
        big = Box(0, 0, 400, 100, 1.0)
        small = Box(180, 20, 240, 60, 1.0)
        self.assertEqual(_drop_contained([big, small]), [big])


class BoxPassthroughTests(unittest.TestCase):
    def test_recognized_lines_carry_detector_boxes(self):
        """The detector already returns original-image coordinates; keep them."""
        engine = PPOCREngine(REPO_ROOT / "data" / "ocr" / "ppocr", threads=1)
        engine._load = lambda: None  # noqa: SLF001 - unit-test seam
        engine._det = object()  # noqa: SLF001
        engine._rec = object()  # noqa: SLF001
        engine._keys = ["a"]  # noqa: SLF001
        engine._detect = lambda image: [Box(10, 20, 110, 60, 0.9)]  # noqa: SLF001
        engine._recognize_line = lambda image, box: ("hello", 0.95)  # noqa: SLF001

        lines = engine.recognize_image(Image.new("RGB", (200, 100), "white"))
        self.assertEqual(len(lines), 1)
        self.assertEqual(lines[0].words, "hello")
        self.assertEqual(lines[0].box, (10, 20, 110, 60))
        self.assertEqual((lines[0].box[2] - lines[0].box[0]), 100)


class ConfigTests(unittest.TestCase):
    def test_local_engine_and_model_dir_defaults(self):
        with tempfile.TemporaryDirectory() as directory:
            config = Config(Path(directory) / "config.json")
            self.assertEqual(config.ocr_engine(), "local")
            self.assertFalse(config.get("ocr.cloud_enabled"))
            self.assertTrue(str(config.ocr_model_dir).endswith("ppocr"))

    def test_retired_pylaia_path_falls_back_to_ppocr(self):
        with tempfile.TemporaryDirectory() as directory:
            config = Config(Path(directory) / "config.json")
            config.set("ocr.local.model_dir", "data/ocr/pylaia-iam")
            self.assertTrue(str(config.ocr_model_dir).endswith("ppocr"))

    def test_legacy_ocr_section_keeps_defaults(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "config.json"
            path.write_text(json.dumps({"ocr": {"api_key": "k"}}), encoding="utf-8")
            config = Config(path)
            self.assertEqual(config.ocr_engine(), "local")
            self.assertEqual(config.get("ocr.local.threads"), 4)


class ModelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.model_dir = REPO_ROOT / "data" / "ocr" / "ppocr"
        cls.engine = PPOCREngine(cls.model_dir, threads=1)
        if cls.engine.missing_files():
            raise unittest.SkipTest("PP-OCRv6 model is not installed")
        try:
            import onnxruntime  # noqa: F401
        except ImportError as exc:  # pragma: no cover - optional dependency
            raise unittest.SkipTest(f"onnxruntime is not installed: {exc}")

    def test_detector_output_shape(self):
        self.engine._load()
        tensor = np.zeros((1, 3, 64, 96), dtype=np.float32)
        output = self.engine._det.run(None, {"x": tensor})[0]
        self.assertEqual(output.shape[:2], (1, 1))

    def test_blank_image_is_reported(self):
        with self.assertRaises(OcrError):
            self.engine.recognize_image(Image.new("RGB", (400, 300), "white"))

    def test_describe_model(self):
        info = describe_model(self.model_dir)
        self.assertTrue(info["installed"])
        self.assertGreater(info["bytes"], 1_000_000)


if __name__ == "__main__":
    unittest.main()
