"""Baidu OCR client tests using a fake HTTP session."""

from __future__ import annotations

import base64
import io
import tempfile
import unittest
from pathlib import Path

from PIL import Image

try:
    from helpers import FakeResponse, FakeSession
except ImportError:
    from tests.helpers import FakeResponse, FakeSession

from enghelper.ocr import BaiduOCRClient, OcrError, prepare_image


def make_image(width=800, height=400, color="white") -> bytes:
    image = Image.new("RGB", (width, height), color)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


TOKEN = {"access_token": "tok-123", "expires_in": 2592000}


class PrepareImageTests(unittest.TestCase):
    def test_downscales_large_image(self):
        data = make_image(9000, 6000)
        prepared = prepare_image(data)
        image = Image.open(io.BytesIO(prepared))
        self.assertLessEqual(max(image.size), 4000)
        self.assertLessEqual(len(base64.b64encode(prepared)), 3_600_000)

    def test_rejects_non_image(self):
        with self.assertRaises(OcrError):
            prepare_image(b"not an image")

    def test_transparent_image_is_flattened_onto_white(self):
        image = Image.new("RGBA", (200, 120), (0, 0, 0, 0))
        buffer = io.BytesIO()
        image.save(buffer, format="PNG")
        prepared = prepare_image(buffer.getvalue())
        self.assertEqual(Image.open(io.BytesIO(prepared)).convert("RGB").getpixel((5, 5)), (255, 255, 255))

    def test_keeps_small_image_untouched_size(self):
        data = make_image(300, 100)
        prepared = prepare_image(data)
        self.assertEqual(Image.open(io.BytesIO(prepared)).size, (300, 100))


class BaiduOCRClientTests(unittest.TestCase):
    def setUp(self):
        self.session = FakeSession()
        self.client = BaiduOCRClient("key", "secret", session=self.session)

    def test_recognize_parses_lines_and_probability(self):
        self.session.post_queue = [
            FakeResponse(TOKEN),
            FakeResponse(
                {
                    "words_result": [
                        {
                            "words": "abandon",
                            "probability": {"average": 0.98},
                            "location": {"left": 10, "top": 20, "width": 100, "height": 30},
                        },
                        {"words": "banana"},
                    ],
                    "words_result_num": 2,
                    "direction": 0,
                }
            ),
        ]
        lines = self.client.recognize_bytes(make_image())
        self.assertEqual([line.words for line in lines], ["abandon", "banana"])
        self.assertAlmostEqual(lines[0].probability, 0.98)
        self.assertEqual(lines[0].box, (10, 20, 110, 50))
        self.assertIsNone(lines[1].box)

        token_call, ocr_call = self.session.calls
        self.assertEqual(token_call["url"], "https://aip.baidubce.com/oauth/2.0/token")
        self.assertEqual(token_call["params"]["client_id"], "key")
        self.assertEqual(token_call["params"]["client_secret"], "secret")
        self.assertIn("handwriting", ocr_call["url"])
        self.assertEqual(ocr_call["params"]["access_token"], "tok-123")
        self.assertTrue(ocr_call["data"]["image"])
        self.assertEqual(ocr_call["data"]["detect_direction"], "true")

    def test_invalid_location_is_ignored(self):
        self.session.post_queue = [
            FakeResponse(TOKEN),
            FakeResponse(
                {
                    "words_result": [
                        {"words": "zero", "location": {"left": 5, "top": 6, "width": 0, "height": 9}},
                        {"words": "text", "location": {"left": "x", "top": 1}},
                    ]
                }
            ),
        ]
        lines = self.client.recognize_bytes(make_image())
        self.assertEqual([line.box for line in lines], [None, None])

    def test_token_is_cached_across_calls(self):
        self.session.post_queue = [
            FakeResponse(TOKEN),
            FakeResponse({"words_result": [{"words": "one"}]}),
            FakeResponse({"words_result": [{"words": "two"}]}),
        ]
        self.client.recognize_bytes(make_image())
        self.client.recognize_bytes(make_image())
        token_calls = [call for call in self.session.calls if "oauth" in call["url"]]
        self.assertEqual(len(token_calls), 1)

    def test_refreshes_expired_token_once(self):
        self.session.post_queue = [
            FakeResponse(TOKEN),
            FakeResponse({"error_code": 110, "error_msg": "Access token invalid or no longer valid"}),
            FakeResponse({"access_token": "tok-456", "expires_in": 2592000}),
            FakeResponse({"words_result": [{"words": "ok"}]}),
        ]
        lines = self.client.recognize_bytes(make_image())
        self.assertEqual([line.words for line in lines], ["ok"])
        self.assertEqual(self.session.calls[-1]["params"]["access_token"], "tok-456")

    def test_error_codes_are_translated(self):
        self.session.post_queue = [
            FakeResponse(TOKEN),
            FakeResponse({"error_code": 216015, "error_msg": "module closed"}),
        ]
        with self.assertRaises(OcrError) as ctx:
            self.client.recognize_bytes(make_image())
        self.assertIn("开通", str(ctx.exception))
        self.assertEqual(ctx.exception.code, 216015)

    def test_missing_credentials_fail_fast(self):
        client = BaiduOCRClient("", "", session=self.session)
        with self.assertRaises(OcrError) as ctx:
            client.recognize_bytes(make_image())
        self.assertIn("API Key", str(ctx.exception))
        self.assertEqual(self.session.calls, [])

    def test_auth_error_is_reported(self):
        self.session.post_queue = [
            FakeResponse({"error": "invalid_client", "error_description": "unknown client id"})
        ]
        with self.assertRaises(OcrError) as ctx:
            self.client.recognize_bytes(make_image())
        self.assertIn("unknown client id", str(ctx.exception))

    def test_recognize_file_checks_suffix(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "notes.txt"
            path.write_text("hello")
            with self.assertRaises(OcrError):
                self.client.recognize_file(path)

    def test_mode_selects_endpoint(self):
        self.session.post_queue = [
            FakeResponse(TOKEN),
            FakeResponse({"words_result": [{"words": "fine"}]}),
        ]
        self.client.recognize_bytes(make_image(), mode="accurate_basic")
        self.assertIn("accurate_basic", self.session.calls[-1]["url"])


if __name__ == "__main__":
    unittest.main()
