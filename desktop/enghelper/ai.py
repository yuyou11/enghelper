"""OpenAI-compatible chat clients for sentence translation.

Presets cover DeepSeek and OpenCode Go.  OpenCode Go is an OpenAI-compatible
gateway whose chat route lives under ``/openai/v1/chat/completions`` and which
requires an ``x-opencode-session`` header for routing/caching; its model
catalog (``/v1/models``) also publishes a per-model ``base_url``.
"""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass, field
from typing import Any

import requests

SYSTEM_PROMPT_EN2ZH = (
    "你是一位面向中文母语学习者的资深英语老师。请翻译用户给出的英文内容，并给出学习提示。\n"
    "输出要求：\n"
    "1. 先用 **译文** 给出通顺、忠实的中文翻译，不要逐词罗列；\n"
    "2. 若原文有习语、歧义或口语色彩，用 **补充** 说明另一种译法或语气（没有则省略本节）；\n"
    "3. 用 **要点** 列出 1-4 条关键单词、短语或语法提示，每条单独一行；\n"
    "4. 全部使用 Markdown，简洁克制，不要输出与翻译无关的内容。"
)

SYSTEM_PROMPT_ZH2EN = (
    "你是一位面向中文母语学习者的资深英语老师。请把用户给出的中文翻译成自然、地道的英文，并给出学习提示。\n"
    "输出要求：\n"
    "1. 先用 **译文** 给出英文译文，意译优先，不要逐词硬译；\n"
    "2. 若中文有歧义、口语色彩或更地道的表达，用 **补充** 说明另一种说法（没有则省略本节）；\n"
    "3. 用 **要点** 列出 1-4 条关键英文单词、搭配或语法提示，每条单独一行，英文词后附简短中文解释；\n"
    "4. 全部使用 Markdown，简洁克制，不要输出与翻译无关的内容。"
)

SYSTEM_PROMPTS = {"en2zh": SYSTEM_PROMPT_EN2ZH, "zh2en": SYSTEM_PROMPT_ZH2EN}

OPENCODE_SESSION_HEADER = "x-opencode-session"


class AIError(RuntimeError):
    """Chat/completion failure with context about the provider."""

    def __init__(self, message: str, *, status: int | None = None, provider: str = "") -> None:
        prefix = f"{provider}： " if provider else ""
        super().__init__(prefix + message)
        self.status = status
        self.provider = provider


@dataclass
class Provider:
    key: str
    label: str
    chat_base_url: str
    api_key: str
    model: str
    models_url: str = ""
    extra_headers: dict[str, str] = field(default_factory=dict)
    model_bases: dict[str, str] = field(default_factory=dict)
    timeout: float = 120.0
    proxy: str = ""

    @classmethod
    def from_config(cls, key: str, data: dict[str, Any], *, timeout: float = 120.0, proxy: str = "") -> "Provider":
        headers = data.get("extra_headers") or {}
        if not isinstance(headers, dict):
            headers = {}
        bases = data.get("model_bases") or {}
        if not isinstance(bases, dict):
            bases = {}
        return cls(
            key=key,
            label=str(data.get("label") or key),
            chat_base_url=str(data.get("chat_base_url") or "").strip(),
            api_key=str(data.get("api_key") or "").strip(),
            model=str(data.get("model") or "").strip(),
            models_url=str(data.get("models_url") or "").strip(),
            extra_headers={str(k): str(v) for k, v in headers.items() if v is not None},
            model_bases={str(k): str(v) for k, v in bases.items() if isinstance(v, str) and v},
            timeout=float(timeout or 120),
            proxy=str(proxy or "").strip(),
        )

    @property
    def chat_url(self) -> str:
        base = self.chat_base_url.rstrip("/")
        if not base:
            return ""
        if base.endswith("/chat/completions"):
            return base
        return f"{base}/chat/completions"

    @property
    def resolved_models_url(self) -> str:
        if self.models_url:
            return self.models_url
        base = self.chat_base_url.rstrip("/")
        if base.endswith("/chat/completions"):
            base = base[: -len("/chat/completions")]
        return f"{base}/models" if base else ""


@dataclass
class ModelInfo:
    id: str
    name: str = ""
    base_url: str = ""


def _proxies(proxy: str) -> dict[str, str] | None:
    if not proxy:
        return None
    return {"http": proxy, "https": proxy}


def _error_detail(response: requests.Response) -> str:
    """Extract a readable message from common gateway error envelopes."""
    text = (response.text or "").strip()
    try:
        payload = response.json()
    except ValueError:
        return text[:300] or response.reason
    if isinstance(payload, dict):
        error = payload.get("error")
        if isinstance(error, dict):
            message = error.get("message") or error.get("type") or error.get("code")
            if message:
                return str(message)[:300]
        if isinstance(error, str) and error:
            return error[:300]
        for key in ("message", "detail", "error_description"):
            if payload.get(key):
                return str(payload[key])[:300]
    return text[:300] or response.reason


def _status_hint(status: int) -> str:
    return {
        400: "请求被拒绝（请检查模型名与参数）",
        401: "API Key 无效或未填写",
        403: "没有访问权限（账号可能未开通该模型）",
        404: "接口地址或模型不存在",
        429: "请求过于频繁或额度已用尽",
        500: "服务端错误，请稍后重试",
        502: "网关错误，请稍后重试",
        503: "服务暂不可用，请稍后重试",
    }.get(status, f"HTTP {status}")


class Translator:
    """Translate English sentences through one configured provider."""

    def __init__(self, provider: Provider, *, session: requests.Session | None = None) -> None:
        self.provider = provider
        self._session = session or requests.Session()
        self._session_id = uuid.uuid4().hex
        self._model_bases: dict[str, str] = dict(provider.model_bases)

    # -- request plumbing -------------------------------------------------
    def _headers(self) -> dict[str, str]:
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "EngHelper/0.1",
        }
        if self.provider.api_key:
            headers["Authorization"] = f"Bearer {self.provider.api_key}"
        for key, value in self.provider.extra_headers.items():
            if key.lower() == OPENCODE_SESSION_HEADER and not value:
                value = self._session_id
            if value:
                headers[key] = value
        has_session = any(key.lower() == OPENCODE_SESSION_HEADER for key in headers)
        # The official gateway rejects requests without this routing header.
        if not has_session and "opencode.ai" in self.provider.chat_base_url:
            headers[OPENCODE_SESSION_HEADER] = self._session_id
        return headers

    def set_model_bases(self, mapping: dict[str, str]) -> None:
        self._model_bases.update({k: v for k, v in mapping.items() if v})

    def _base_url_for(self, model: str) -> str:
        base = self._model_bases.get(model) or self.provider.chat_base_url
        base = base.rstrip("/")
        return base if base.endswith("/chat/completions") else f"{base}/chat/completions"

    def chat(self, messages: list[dict[str, str]], *, model: str | None = None, temperature: float = 0.3) -> str:
        model = (model or self.provider.model).strip()
        if not self.provider.chat_base_url:
            raise AIError("未配置 API 地址，请到「设置 → AI 服务」填写", provider=self.provider.label)
        if not model:
            raise AIError("未选择模型，请到「设置 → AI 服务」填写或拉取模型列表", provider=self.provider.label)
        if not self.provider.api_key:
            raise AIError("未填写 API Key，请到「设置 → AI 服务」填写", provider=self.provider.label)
        url = self._base_url_for(model)
        payload = {
            "model": model,
            "messages": messages,
            "temperature": temperature,
            "stream": False,
        }
        try:
            response = self._session.post(
                url,
                headers=self._headers(),
                json=payload,
                timeout=(15, self.provider.timeout),
                proxies=_proxies(self.provider.proxy),
            )
        except requests.Timeout as exc:
            raise AIError(f"请求超时（{self.provider.timeout:.0f}s），请检查网络或代理", provider=self.provider.label) from exc
        except requests.RequestException as exc:
            raise AIError(f"网络请求失败：{exc}", provider=self.provider.label) from exc

        if response.status_code >= 400:
            detail = _error_detail(response)
            raise AIError(
                f"{_status_hint(response.status_code)}：{detail}",
                status=response.status_code,
                provider=self.provider.label,
            )
        try:
            data = response.json()
        except ValueError as exc:
            raise AIError("接口返回了非 JSON 内容，可能是网关地址填写有误", provider=self.provider.label) from exc
        choices = data.get("choices") if isinstance(data, dict) else None
        if not choices:
            detail = data.get("error") if isinstance(data, dict) else None
            raise AIError(f"接口没有返回可用的回答：{detail or data}", provider=self.provider.label)
        message = choices[0].get("message") or {}
        content = message.get("content")
        if isinstance(content, list):  # some gateways return content parts
            content = "".join(str(part.get("text", "")) for part in content if isinstance(part, dict))
        content = (content or "").strip()
        if not content:
            reasoning = (message.get("reasoning_content") or "").strip()
            if reasoning:
                content = reasoning
        if not content:
            raise AIError("模型返回了空内容，请换个模型或稍后重试", provider=self.provider.label)
        return content

    # -- higher level ------------------------------------------------------
    def translate(
        self,
        text: str,
        *,
        system_prompt: str | None = None,
        direction: str = "en2zh",
    ) -> str:
        text = (text or "").strip()
        if not text:
            raise AIError("请输入需要翻译的内容", provider=self.provider.label)
        prompt = (system_prompt or "").strip() or SYSTEM_PROMPTS.get(direction, SYSTEM_PROMPT_EN2ZH)
        messages = [
            {"role": "system", "content": prompt},
            {"role": "user", "content": text},
        ]
        try:
            return self.chat(messages, temperature=0.2)
        except AIError as exc:
            if "MissingSessionID" in str(exc):
                raise AIError(
                    "网关要求 x-opencode-session 请求头，请在设置中为该服务补充该请求头",
                    provider=self.provider.label,
                ) from exc
            raise

    def list_models(self, *, timeout: float | None = None) -> list[ModelInfo]:
        url = self.provider.resolved_models_url
        if not url:
            raise AIError("未配置模型目录地址（models_url）", provider=self.provider.label)
        headers = self._headers()
        headers.pop("Content-Type", None)
        try:
            response = self._session.get(
                url,
                headers=headers,
                timeout=(10, timeout or min(self.provider.timeout, 45)),
                proxies=_proxies(self.provider.proxy),
            )
        except requests.RequestException as exc:
            raise AIError(f"获取模型列表失败：{exc}", provider=self.provider.label) from exc
        if response.status_code >= 400:
            raise AIError(
                f"获取模型列表失败（{_status_hint(response.status_code)}）：{_error_detail(response)}",
                status=response.status_code,
                provider=self.provider.label,
            )
        try:
            payload = response.json()
        except ValueError as exc:
            raise AIError("模型目录返回了非 JSON 内容", provider=self.provider.label) from exc
        raw = payload.get("data") if isinstance(payload, dict) else payload
        if not isinstance(raw, list):
            raise AIError("模型目录格式无法识别", provider=self.provider.label)
        models: list[ModelInfo] = []
        for item in raw:
            if isinstance(item, str):
                models.append(ModelInfo(id=item, name=item))
                continue
            if not isinstance(item, dict):
                continue
            model_id = str(item.get("id") or item.get("model") or "").strip()
            if not model_id:
                continue
            api = item.get("api")
            base_url = ""
            if isinstance(api, dict) and api:
                chat_api = api.get("chat-completions") or api.get("chat_completions")
                if not isinstance(chat_api, dict):
                    continue  # only chat-completions models fit this app
                base_url = str(chat_api.get("base_url") or "")
            models.append(
                ModelInfo(
                    id=model_id,
                    name=str(item.get("name") or model_id),
                    base_url=base_url.strip(),
                )
            )
        models.sort(key=lambda model: model.id)
        for model in models:
            if model.base_url:
                self._model_bases[model.id] = model.base_url
        return models


def provider_from_config(config: Any, key: str | None = None) -> Provider:
    """Build a :class:`Provider` from the app configuration."""
    provider_key = key or config.active_provider_key()
    providers = config.providers()
    data = providers.get(provider_key) or providers["deepseek"]
    return Provider.from_config(
        provider_key,
        data,
        timeout=float(config.get("ai.timeout", 120) or 120),
        proxy=str(config.get("ai.proxy", "") or ""),
    )
