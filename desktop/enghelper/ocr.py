"""Baidu OCR client (handwriting / accurate / standard) with image preparation.

Docs:
  * 手写文字识别   https://cloud.baidu.com/doc/OCR/s/hk3h7y2qq
  * 通用文字识别   https://cloud.baidu.com/doc/OCR/s/Ek3h7xypm

The client only needs ``api_key`` + ``secret_key``; an access token is fetched
through the OAuth endpoint and cached for its lifetime.
"""

from __future__ import annotations

import base64
import io
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import requests
from PIL import Image, ImageOps, UnidentifiedImageError

TOKEN_URL = "https://aip.baidubce.com/oauth/2.0/token"
ENDPOINTS: dict[str, str] = {
    "handwriting": "https://aip.baidubce.com/rest/2.0/ocr/v1/handwriting",
    "accurate_basic": "https://aip.baidubce.com/rest/2.0/ocr/v1/accurate_basic",
    "general_basic": "https://aip.baidubce.com/rest/2.0/ocr/v1/general_basic",
}
MODE_LABELS: dict[str, str] = {
    "handwriting": "手写文字识别",
    "accurate_basic": "印刷体（高精度）",
    "general_basic": "印刷体（标准）",
}

# Baidu returns numeric error codes; map the ones users actually hit.
ERROR_HINTS: dict[int, str] = {
    0: "成功",
    4: "请求达到上限（OpenAPI 请求量限制）",
    17: "今日请求量已达上限",
    18: "请求过于频繁（QPS 超限），请稍后再试",
    19: "请求总量已达上限",
    100: "无效的 access_token",
    110: "access_token 无效或已过期",
    111: "access_token 已过期",
    216015: "模块关闭（请在百度智能云控制台开通手写文字识别）",
    216100: "请求缺少必要参数",
    216101: "请求参数不完整",
    216102: "请求 body 为空",
    216200: "图片为空",
    216201: "图片格式错误（支持 JPG/PNG/BMP）",
    216202: "图片大小超限（Base64 后需小于 4MB）",
    216203: "图片长宽比或尺寸不符合要求",
    216204: "图片尺寸不符合要求（最短边至少 15px）",
    216205: "图片尺寸不符合要求（最长边最大 4096px）",
    216630: "识别失败，请检查图片清晰度",
    282003: "缺少必要参数",
    282110: "图片下载失败",
}

IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".bmp", ".webp"}


class OcrError(RuntimeError):
    """OCR failure with an optional Baidu error code."""

    def __init__(self, message: str, code: int | None = None) -> None:
        super().__init__(message)
        self.code = code


@dataclass
class OcrLine:
    words: str
    probability: float = 1.0
    direction: int = 0
    # (left, top, right, bottom) in the recognised image's own coordinates.
    # Baidu fills it from ``words_result[].location``; PP-OCR from its detector.
    box: tuple[int, int, int, int] | None = None


def prepare_image(
    data: bytes,
    *,
    max_side: int = 4000,
    max_b64_bytes: int = 3_600_000,
    min_side: int = 20,
) -> bytes:
    """Normalise an image for Baidu: RGB JPEG, bounded size, under 4MB base64."""
    try:
        image = Image.open(io.BytesIO(data))
        image = ImageOps.exif_transpose(image)
    except (UnidentifiedImageError, OSError) as exc:
        raise OcrError("无法解析图片，请确认文件是 JPG/PNG/BMP 等常见格式") from exc
    if image.mode not in ("RGB", "L"):
        if "A" in image.mode or (image.mode == "P" and "transparency" in image.info):
            rgba = image.convert("RGBA")
            background = Image.new("RGB", rgba.size, "white")
            background.paste(rgba, mask=rgba.split()[3])
            image = background
        else:
            image = image.convert("RGB")
    width, height = image.size
    if width < 1 or height < 1:
        raise OcrError("图片尺寸无效")
    scale = min(1.0, max_side / max(width, height))
    if scale < 1.0:
        image = image.resize((max(1, int(width * scale)), max(1, int(height * scale))), Image.LANCZOS)

    for _ in range(8):
        buffer = io.BytesIO()
        image.save(buffer, format="JPEG", quality=90, optimize=True)
        encoded = base64.b64encode(buffer.getvalue())
        if len(encoded) <= max_b64_bytes:
            return buffer.getvalue()
        image = image.resize(
            (max(min_side, int(image.width * 0.8)), max(min_side, int(image.height * 0.8))),
            Image.LANCZOS,
        )
    raise OcrError("图片过大，压缩后仍超过百度 OCR 的 4MB 限制")


def rotate_image(data: bytes, direction: int) -> bytes:
    """Rotate an image so its text is upright (Baidu ``direction`` semantics)."""
    if direction not in (1, 2, 3):
        return data
    angles = {1: 90, 2: 180, 3: 270}
    try:
        image = Image.open(io.BytesIO(data))
        image = image.rotate(angles[direction], expand=True)
        buffer = io.BytesIO()
        image.convert("RGB").save(buffer, format="JPEG", quality=92)
        return buffer.getvalue()
    except OSError:
        return data


def _error_message(payload: dict[str, Any]) -> str:
    code = payload.get("error_code")
    try:
        code_int = int(code) if code is not None else None
    except (TypeError, ValueError):
        code_int = None
    hint = ERROR_HINTS.get(code_int) if code_int is not None else None
    detail = str(payload.get("error_msg") or "").strip()
    if hint:
        return f"{hint}（错误码 {code_int}: {detail}）" if detail else f"{hint}（错误码 {code_int}）"
    return f"百度 OCR 返回错误 {code_int or code}: {detail}" if detail else "百度 OCR 调用失败"


class BaiduOCRClient:
    """Minimal synchronous client with token caching and one retry on expiry."""

    def __init__(
        self,
        api_key: str,
        secret_key: str,
        *,
        app_id: str = "",
        mode: str = "handwriting",
        detect_direction: bool = True,
        timeout: float = 45.0,
        session: requests.Session | None = None,
    ) -> None:
        self.api_key = (api_key or "").strip()
        self.secret_key = (secret_key or "").strip()
        self.app_id = (app_id or "").strip()
        self.mode = mode if mode in ENDPOINTS else "handwriting"
        self.detect_direction = detect_direction
        self.timeout = timeout
        self._session = session or requests.Session()
        self._token: str | None = None
        self._token_expires_at = 0.0

    # -- auth ------------------------------------------------------------
    def _fetch_token(self) -> str:
        if not self.api_key or not self.secret_key:
            raise OcrError("尚未配置百度 OCR 的 API Key / Secret Key，请到「设置 → 百度 OCR」填写")
        try:
            response = self._session.post(
                TOKEN_URL,
                params={
                    "grant_type": "client_credentials",
                    "client_id": self.api_key,
                    "client_secret": self.secret_key,
                },
                timeout=self.timeout,
            )
        except requests.RequestException as exc:
            raise OcrError(f"无法连接百度 OCR 服务：{exc}") from exc
        try:
            payload = response.json()
        except ValueError as exc:
            raise OcrError(f"百度 OCR 鉴权返回了非 JSON 内容（HTTP {response.status_code}）") from exc
        if not isinstance(payload, dict) or payload.get("error"):
            detail = ""
            if isinstance(payload, dict):
                detail = str(payload.get("error_description") or payload.get("error") or "")
            raise OcrError(f"百度 OCR 鉴权失败：{detail or response.status_code}")
        token = str(payload.get("access_token") or "")
        if not token:
            raise OcrError("百度 OCR 鉴权失败：响应中没有 access_token")
        expires_in = float(payload.get("expires_in") or 2592000)
        self._token = token
        self._token_expires_at = time.time() + max(60.0, expires_in - 120)
        return token

    def access_token(self, *, refresh: bool = False) -> str:
        if refresh or not self._token or time.time() >= self._token_expires_at:
            return self._fetch_token()
        return self._token

    # -- recognition -----------------------------------------------------
    def recognize_bytes(self, data: bytes, *, mode: str | None = None) -> list[OcrLine]:
        endpoint = ENDPOINTS[mode or self.mode]
        prepared = prepare_image(data)
        payload = self._request(endpoint, prepared)
        lines = self._parse(payload)
        direction = int(payload.get("direction") or 0)
        if direction and self.detect_direction and lines:
            # Re-run once on a rotated copy when the page itself was sideways.
            rotated = rotate_image(prepared, direction)
            if rotated is not prepared:
                payload = self._request(endpoint, rotated)
                lines = self._parse(payload)
        return lines

    def recognize_file(self, path: str | Path, *, mode: str | None = None) -> list[OcrLine]:
        file_path = Path(path)
        if not file_path.exists():
            raise OcrError(f"图片不存在：{file_path}")
        if file_path.suffix.lower() not in IMAGE_SUFFIXES:
            raise OcrError(f"不支持的图片格式：{file_path.suffix}（支持 JPG/PNG/BMP/WEBP）")
        try:
            data = file_path.read_bytes()
        except OSError as exc:
            raise OcrError(f"读取图片失败：{exc}") from exc
        return self.recognize_bytes(data, mode=mode)

    def _request(self, endpoint: str, prepared: bytes) -> dict[str, Any]:
        token = self.access_token()
        for attempt in (0, 1):
            try:
                response = self._session.post(
                    endpoint,
                    params={"access_token": token},
                    data={
                        "image": base64.b64encode(prepared).decode("ascii"),
                        "detect_direction": "true" if self.detect_direction else "false",
                        "probability": "true",
                    },
                    timeout=self.timeout,
                )
            except requests.RequestException as exc:
                raise OcrError(f"请求百度 OCR 失败：{exc}") from exc
            try:
                payload = response.json()
            except ValueError as exc:
                raise OcrError(f"百度 OCR 返回了非 JSON 内容（HTTP {response.status_code}）") from exc
            if not isinstance(payload, dict):
                raise OcrError("百度 OCR 返回了无法识别的数据")
            code = payload.get("error_code")
            if code in (110, 111, 100) and attempt == 0:
                token = self.access_token(refresh=True)
                continue
            if code not in (None, 0, "0"):
                raise OcrError(_error_message(payload), code=int(code) if code is not None else None)
            return payload
        raise OcrError("百度 OCR access_token 失效，请稍后再试")

    @staticmethod
    def _parse(payload: dict[str, Any]) -> list[OcrLine]:
        direction = int(payload.get("direction") or 0)
        lines: list[OcrLine] = []
        for item in payload.get("words_result") or []:
            if isinstance(item, str):
                text = item
                prob = 1.0
                box = None
            else:
                text = str(item.get("words") or "")
                probability = item.get("probability")
                prob = float(probability.get("average", 1.0)) if isinstance(probability, dict) else 1.0
                box = _baidu_box(item.get("location"))
            text = text.strip()
            if text:
                lines.append(OcrLine(words=text, probability=prob, direction=direction, box=box))
        return lines


def _baidu_box(location: Any) -> tuple[int, int, int, int] | None:
    """Convert Baidu's ``{left, top, width, height}`` into an (l, t, r, b) box."""
    if not isinstance(location, dict):
        return None
    try:
        left = int(location["left"])
        top = int(location["top"])
        width = int(location["width"])
        height = int(location["height"])
    except (KeyError, TypeError, ValueError):
        return None
    if width <= 0 or height <= 0:
        return None
    return left, top, left + width, top + height
