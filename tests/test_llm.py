"""Выбор провайдера и модели LLM."""

from __future__ import annotations

import unittest

from app.llm import (
    default_model,
    llm_base_url,
    llm_key_setting,
    resolve_model,
    resolve_provider,
)


class LlmResolveTests(unittest.TestCase):
    def test_default_provider_is_grok(self) -> None:
        self.assertEqual(resolve_provider(""), "grok")
        self.assertEqual(resolve_model(""), "grok-3-mini")

    def test_provider_from_deepseek_model(self) -> None:
        self.assertEqual(resolve_provider("", "deepseek-flash"), "deepseek")
        self.assertEqual(resolve_model("deepseek-v4-pro", "deepseek"), "deepseek-v4-pro")

    def test_legacy_deepseek_aliases(self) -> None:
        self.assertEqual(resolve_model("deepseek-chat", "deepseek"), "deepseek-flash")
        self.assertEqual(resolve_model("deepseek-reasoner", "deepseek"), "deepseek-flash")

    def test_unknown_model_falls_back_to_provider_default(self) -> None:
        self.assertEqual(resolve_model("unknown", "deepseek"), default_model("deepseek"))
        self.assertEqual(resolve_model("unknown", "grok"), default_model("grok"))

    def test_endpoint_and_key_follow_provider(self) -> None:
        self.assertEqual(llm_base_url("deepseek"), "https://api.deepseek.com")
        self.assertEqual(llm_key_setting("deepseek"), "deepseek_api_key")
        self.assertEqual(llm_key_setting("grok"), "xai_api_key")
