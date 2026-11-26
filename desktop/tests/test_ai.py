"""AI provider client tests using a fake HTTP session."""

from __future__ import annotations

import unittest

try:
    from helpers import FakeResponse, FakeSession
except ImportError:
    from tests.helpers import FakeResponse, FakeSession

from enghelper.ai import AIError, Provider, Translator


def provider(**overrides) -> Provider:
    base = dict(
        key="deepseek",
        label="DeepSeek",
        chat_base_url="https://api.deepseek.com/v1",
        api_key="sk-test",
        model="deepseek-chat",
    )
    base.update(overrides)
    return Provider(**base)


def chat_response(content="你好") -> FakeResponse:
    return FakeResponse({"choices": [{"message": {"role": "assistant", "content": content}}]})


OPENCODE_BASE = "https://opencode.ai/inference/go/openai/v1"


class ProviderTests(unittest.TestCase):
    def test_chat_url_appends_path(self):
        self.assertEqual(provider().chat_url, "https://api.deepseek.com/v1/chat/completions")

    def test_chat_url_not_doubled(self):
        url = "https://api.deepseek.com/v1/chat/completions"
        self.assertEqual(provider(chat_base_url=url).chat_url, url)

    def test_opencode_official_base(self):
        p = provider(chat_base_url=OPENCODE_BASE)
        self.assertEqual(p.chat_url, OPENCODE_BASE + "/chat/completions")

    def test_models_url_derived(self):
        self.assertEqual(provider(models_url="").resolved_models_url, "https://api.deepseek.com/v1/models")
        self.assertEqual(
            provider(chat_base_url=OPENCODE_BASE, models_url="").resolved_models_url,
            "https://opencode.ai/inference/go/openai/v1/models",
        )


class TranslatorTests(unittest.TestCase):
    def setUp(self):
        self.session = FakeSession()

    def test_translate_sends_prompt_and_returns_markdown(self):
        self.session.post_queue = [chat_response("**译文**\n你好")]
        translator = Translator(provider(), session=self.session)
        result = translator.translate("Hello")
        self.assertIn("译文", result)
        call = self.session.calls[0]
        self.assertEqual(call["url"], "https://api.deepseek.com/v1/chat/completions")
        self.assertEqual(call["headers"]["Authorization"], "Bearer sk-test")
        body = call["json"]
        self.assertEqual(body["model"], "deepseek-chat")
        self.assertEqual(body["messages"][0]["role"], "system")
        self.assertIn("译文", body["messages"][0]["content"])
        self.assertEqual(body["messages"][1]["content"], "Hello")
        self.assertFalse(body["stream"])

    def test_opencode_session_header_is_added(self):
        self.session.post_queue = [chat_response("ok")]
        p = provider(
            key="opencode_go",
            label="OpenCode Go",
            chat_base_url=OPENCODE_BASE,
            extra_headers={"x-opencode-session": ""},
        )
        Translator(p, session=self.session).chat([{"role": "user", "content": "hi"}])
        headers = self.session.calls[0]["headers"]
        self.assertTrue(headers["x-opencode-session"])
        self.assertEqual(headers["Authorization"], "Bearer sk-test")

    def test_explicit_session_header_is_preserved(self):
        self.session.post_queue = [chat_response("ok")]
        p = provider(chat_base_url=OPENCODE_BASE, extra_headers={"x-opencode-session": "abc"})
        Translator(p, session=self.session).chat([{"role": "user", "content": "hi"}])
        self.assertEqual(self.session.calls[0]["headers"]["x-opencode-session"], "abc")

    def test_model_base_url_override(self):
        self.session.post_queue = [chat_response("ok")]
        p = provider(chat_base_url=OPENCODE_BASE, model_bases={"custom-model": "https://proxy.example/v1"})
        Translator(p, session=self.session).chat([{"role": "user", "content": "hi"}], model="custom-model")
        self.assertEqual(self.session.calls[0]["url"], "https://proxy.example/v1/chat/completions")

    def test_http_error_is_readable(self):
        self.session.post_queue = [
            FakeResponse(
                {"error": {"type": "authentication_error", "message": "OpenCode Go requires an API key"}},
                status_code=401,
            )
        ]
        translator = Translator(provider(), session=self.session)
        with self.assertRaises(AIError) as ctx:
            translator.chat([{"role": "user", "content": "hi"}])
        message = str(ctx.exception)
        self.assertIn("API Key", message)
        self.assertIn("OpenCode Go requires an API key", message)
        self.assertEqual(ctx.exception.status, 401)

    def test_missing_api_key_fails_before_network(self):
        translator = Translator(provider(api_key=""), session=self.session)
        with self.assertRaises(AIError):
            translator.chat([{"role": "user", "content": "hi"}])
        self.assertEqual(self.session.calls, [])

    def test_zh2en_uses_english_prompt(self):
        self.session.post_queue = [chat_response("**译文**\nHello")]
        translator = Translator(provider(), session=self.session)
        translator.translate("你好", direction="zh2en")
        body = self.session.calls[0]["json"]
        self.assertEqual(body["messages"][1]["content"], "你好")
        self.assertIn("英文", body["messages"][0]["content"])
        self.assertIn("译文", body["messages"][0]["content"])

    def test_en2zh_is_the_default_direction(self):
        self.session.post_queue = [chat_response("你好")]
        translator = Translator(provider(), session=self.session)
        translator.translate("Hello")
        body = self.session.calls[0]["json"]
        self.assertIn("中文翻译", body["messages"][0]["content"])

    def test_custom_prompt_wins_over_direction(self):
        self.session.post_queue = [chat_response("ok")]
        translator = Translator(provider(), session=self.session)
        translator.translate("Hello", system_prompt="自定义提示词", direction="zh2en")
        body = self.session.calls[0]["json"]
        self.assertEqual(body["messages"][0]["content"], "自定义提示词")

    def test_missing_session_error_hint(self):
        self.session.post_queue = [
            FakeResponse(
                {"type": "error", "error": {"type": "MissingSessionID", "message": "missing x-opencode-session"}},
                status_code=400,
            )
        ]
        translator = Translator(provider(chat_base_url=OPENCODE_BASE, extra_headers={}), session=self.session)
        # The fallback header injection means this request already carries the
        # header; a gateway that still refuses must surface a clear hint.
        with self.assertRaises(AIError) as ctx:
            translator.translate("Hello")
        self.assertIn("x-opencode-session", str(ctx.exception))

    def test_empty_content_raises(self):
        self.session.post_queue = [FakeResponse({"choices": [{"message": {"content": "   "}}]})]
        with self.assertRaises(AIError):
            Translator(provider(), session=self.session).chat([{"role": "user", "content": "hi"}])

    def test_list_models_filters_unsupported_protocols(self):
        payload = {
            "object": "list",
            "data": [
                {
                    "id": "deepseek-v4.1-flash",
                    "name": "DeepSeek V4.1 Flash",
                    "api": {"chat-completions": {"base_url": OPENCODE_BASE}},
                },
                {
                    "id": "claude-haiku",
                    "api": {"messages": {"base_url": "https://opencode.ai/inference/go/anthropic/v1"}},
                },
                {"id": "plain-model"},
            ],
        }
        self.session.get_queue = [FakeResponse(payload)]
        translator = Translator(
            provider(chat_base_url=OPENCODE_BASE, models_url="https://opencode.ai/inference/go/v1/models"),
            session=self.session,
        )
        models = translator.list_models()
        self.assertEqual([model.id for model in models], ["deepseek-v4.1-flash", "plain-model"])
        self.assertEqual(models[0].base_url, OPENCODE_BASE)
        # discovered base is reused for the next chat call
        self.session.post_queue = [chat_response("ok")]
        translator.chat([{"role": "user", "content": "hi"}], model="deepseek-v4.1-flash")
        self.assertEqual(self.session.calls[-1]["url"], OPENCODE_BASE + "/chat/completions")

    def test_list_models_accepts_string_ids(self):
        self.session.get_queue = [FakeResponse({"data": ["a", "b"]})]
        models = Translator(provider(models_url="https://x/v1/models"), session=self.session).list_models()
        self.assertEqual([model.id for model in models], ["a", "b"])

    def test_list_models_http_error(self):
        self.session.get_queue = [FakeResponse({"error": {"message": "bad key"}}, status_code=401)]
        with self.assertRaises(AIError) as ctx:
            Translator(provider(models_url="https://x/v1/models"), session=self.session).list_models()
        self.assertIn("API Key", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
