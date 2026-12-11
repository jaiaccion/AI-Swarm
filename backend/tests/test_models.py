import asyncio

import pytest

from app.core.llm import gateway


def test_options_contract():
    assert gateway.MODEL_IDS == ["groq", "claude", "codex", "gemini", "qwen", "llama3.2"]
    assert gateway.option_for("qwen")["model"] == "qwen2.5"
    assert gateway.option_for("claude")["provider"] == "anthropic"


def test_resolve_explicit_provider():
    assert asyncio.run(gateway.resolve_model("groq", "x")) == ("groq", "x")
    assert asyncio.run(gateway.resolve_model("groq", None))[0] == "groq"


def test_resolve_none_set(monkeypatch):
    async def none():
        return None
    monkeypatch.setattr(gateway, "get_active_model", none)
    with pytest.raises(gateway.ProviderNotConfigured):
        asyncio.run(gateway.resolve_model(None, None))


def test_resolve_active(monkeypatch):
    async def act():
        return "llama3.2"
    monkeypatch.setattr(gateway, "get_active_model", act)
    assert asyncio.run(gateway.resolve_model(None, None)) == ("ollama", "llama3.2")
