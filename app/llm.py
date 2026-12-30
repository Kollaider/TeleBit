"""Выбор провайдера LLM и общий вызов Chat Completions."""

from __future__ import annotations

from openai import AsyncOpenAI

from app.config import (
    DEEPSEEK_BASE_URL,
    DEEPSEEK_MODELS,
    DEFAULT_DEEPSEEK_MODEL,
    DEFAULT_GROK_MODEL,
    DEFAULT_LLM_PROVIDER,
    GROK_MODELS,
    LLM_PROVIDERS,
    XAI_BASE_URL,
)

_DEEPSEEK_ALIASES = {
    "deepseek-chat": DEFAULT_DEEPSEEK_MODEL,
    "deepseek-reasoner": DEFAULT_DEEPSEEK_MODEL,
    "deepseek-v4-flash": DEFAULT_DEEPSEEK_MODEL,
    "deepseek-v4-flash-vision-exp": DEFAULT_DEEPSEEK_MODEL,
}


def provider_for_model(model: str) -> str:
    value = (model or "").strip()
    if value in DEEPSEEK_MODELS or value in _DEEPSEEK_ALIASES or value.startswith("deepseek-"):
        return "deepseek"
    return "grok"


def resolve_provider(provider: str = "", model: str = "") -> str:
    value = (provider or "").strip().lower()
    if value in LLM_PROVIDERS:
        return value
    if (model or "").strip():
        return provider_for_model(model)
    return DEFAULT_LLM_PROVIDER


def models_for_provider(provider: str) -> tuple[str, ...]:
    return DEEPSEEK_MODELS if resolve_provider(provider) == "deepseek" else GROK_MODELS


def default_model(provider: str) -> str:
    return DEFAULT_DEEPSEEK_MODEL if resolve_provider(provider) == "deepseek" else DEFAULT_GROK_MODEL


def resolve_model(name: str, provider: str = "") -> str:
    value = (name or "").strip()
    resolved_provider = resolve_provider(provider, value)
    allowed = models_for_provider(resolved_provider)
    if value in allowed:
        return value
    if resolved_provider == "deepseek" and value in _DEEPSEEK_ALIASES:
        return _DEEPSEEK_ALIASES[value]
    return default_model(resolved_provider)


def llm_base_url(provider: str) -> str:
    return DEEPSEEK_BASE_URL if resolve_provider(provider) == "deepseek" else XAI_BASE_URL


def llm_label(provider: str) -> str:
    return "DeepSeek" if resolve_provider(provider) == "deepseek" else "Grok"


def llm_key_env_name(provider: str) -> str:
    return "DEEPSEEK_API_KEY" if resolve_provider(provider) == "deepseek" else "XAI_API_KEY"


def llm_key_setting(provider: str) -> str:
    return "deepseek_api_key" if resolve_provider(provider) == "deepseek" else "xai_api_key"


async def complete_json(
    *,
    api_key: str,
    model: str,
    provider: str,
    messages: list[dict[str, str]],
    timeout: float,
) -> str:
    resolved_provider = resolve_provider(provider, model)
    resolved_model = resolve_model(model, resolved_provider)
    client = AsyncOpenAI(
        api_key=api_key,
        base_url=llm_base_url(resolved_provider),
        timeout=timeout,
    )
    kwargs: dict = {
        "model": resolved_model,
        "temperature": 0,
        "response_format": {"type": "json_object"},
        "messages": messages,
    }
    # У DeepSeek thinking включён по умолчанию; для JSON-разбора сигналов он не нужен.
    if resolved_provider == "deepseek":
        kwargs["extra_body"] = {"thinking": {"type": "disabled"}}
    response = await client.chat.completions.create(**kwargs)
    return str(response.choices[0].message.content or "")
